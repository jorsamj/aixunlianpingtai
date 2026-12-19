"""Streaming, resumable download of ChangLian historical weight files.

This module owns the transfer and local integrity evidence only. Registering the
resulting file as a ModelArtifact remains the model-artifact owner's job.

Local cache identity is ``(connection scope, weight id, content key)``: the same
remote Weight ID may legitimately change content, and two providers may expose
the same numeric Weight ID. A deterministic per-Weight-ID path therefore cannot
describe both, and replacing bytes in place would break a historical version, a
finished task manifest or a frozen training input that still points at the old
file. Every distinct content identity gets its own directory; an older file is
never deleted by a later download.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import socket
import time
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlparse

import requests

ALLOWED_SUFFIXES = {
    ".pt", ".pth", ".onnx", ".rknn", ".bmodel", ".engine", ".om",
    ".pdmodel", ".pdparams", ".paddle", ".zip", ".tar", ".gz",
}
CHUNK_SIZE = 1024 * 1024
CHECKPOINT_SCHEMA = 2
LOCK_STALE_SECONDS = 6 * 60 * 60
CACHE_LAYOUT_VERSION = 2
DOWNLOAD_LOCK_NAME = "download.lock"


class WeightDownloadError(RuntimeError):
    pass


def _host_is_private(host: str) -> bool:
    try:
        addresses = {row[4][0] for row in socket.getaddrinfo(host, None)}
    except OSError as error:
        raise WeightDownloadError(f"download host cannot be resolved: {host}") from error
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return True
    return False


def _safe_url(url: str, *, allow_private: bool) -> str:
    parsed = urlparse(str(url or "").strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise WeightDownloadError("weight file URL must be an absolute HTTP(S) URL")
    if parsed.username or parsed.password:
        raise WeightDownloadError("weight file URL must not contain credentials")
    if not allow_private and _host_is_private(parsed.hostname):
        raise WeightDownloadError("weight file URL resolves to a private address")
    return parsed.geturl()


def _safe_suffix(file_name: str) -> str:
    suffix = Path(str(file_name or "")).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise WeightDownloadError(f"unsupported weight file type: {suffix or '<none>'}")
    return suffix


def _sha256_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    total = 0
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(CHUNK_SIZE), b""):
            digest.update(chunk)
            total += len(chunk)
    return digest.hexdigest(), total


def _write_status(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(dict(value), ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, path)


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _url_identity(url: str) -> str:
    """Bind a partial file to its object without persisting the signed URL."""
    return hashlib.sha256(str(url).encode("utf-8")).hexdigest()


def _parse_content_range(value: str) -> tuple[int, int, int] | None:
    match = re.fullmatch(r"bytes\s+(\d+)-(\d+)/(\d+)", str(value or "").strip())
    if not match:
        return None
    start, end, total = (int(part) for part in match.groups())
    if end < start or total <= end:
        return None
    return start, end, total


def _discard(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    except OSError as error:
        raise WeightDownloadError(f"cannot remove stale download state: {error}") from error


def _segment(value: Any, fallback: str = "unknown") -> str:
    """One directory-safe path segment; never lets a remote id escape its root."""
    text = re.sub(r"[^A-Za-z0-9._-]+", "-", str(value or "").strip()).strip("-._")
    if not text:
        return fallback
    return text[:120]


def content_identity(*, remote_sha256: Any, expected_size: Any) -> str:
    """Directory key for one immutable content identity of a remote Weight.

    A verified remote digest is the only identity that can prove two downloads
    are the same bytes. Without one, size is the best available evidence and is
    recorded as such, never presented as a digest match.
    """
    digest = str(remote_sha256 or "").strip().lower()
    if digest:
        return f"sha256-{digest}"
    try:
        size = int(expected_size or 0)
    except (TypeError, ValueError):
        size = 0
    return f"size-{size}" if size > 0 else "unverified"


def cache_root(
    *,
    data_dir: Path | str,
    cache_scope: str,
    weight_id: str,
    content_key: str,
) -> Path:
    """``external_weight_downloads/<connection scope>/<weight id>/<content key>``."""
    return (
        Path(data_dir)
        / "external_weight_downloads"
        / _segment(cache_scope, "default")
        / _segment(weight_id)
        / _segment(content_key, "unverified")
    )


def legacy_cache_root(*, data_dir: Path | str, weight_id: str) -> Path:
    """Pre-v42 layout owned by one Weight ID only; read for reuse, never deleted."""
    return Path(data_dir) / "external_weight_downloads" / _segment(weight_id)


def download_lock_location(*, data_dir: Path, weight: Mapping[str, Any], downloaded_path: Path) -> Path | None:
    """Identify the existing transfer lock for a proven current-layout cache path."""
    scope, weight_id, key = (str(weight.get(field) or "") for field in ("cache_scope", "weight_id", "content_key"))
    if not (scope and weight_id and key):
        return None
    root = cache_root(data_dir=data_dir, cache_scope=scope, weight_id=weight_id, content_key=key)
    suffix = downloaded_path.suffix
    if downloaded_path.parent != root or suffix not in ALLOWED_SUFFIXES or downloaded_path.name != f"weight{suffix}":
        return None
    return root / DOWNLOAD_LOCK_NAME


def _quarantine(path: Path) -> Path:
    """Move corrupt bytes aside; a content-addressed name is never reused by another identity."""
    stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
    destination = path.with_name(f"{path.name}.replaced-{stamp}-{os.urandom(4).hex()}")
    try:
        os.replace(path, destination)
    except OSError as error:
        raise WeightDownloadError(f"cannot set aside stale local content: {error}") from error
    return destination


def _acquire_lock(path: Path) -> None:
    """One writer per weight; a stale lock from a dead process may be reclaimed."""
    for attempt in range(2):
        try:
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            if attempt:
                raise WeightDownloadError("weight download is already in progress")
            try:
                age = time.time() - path.stat().st_mtime
            except OSError:
                age = 0.0
            if age < LOCK_STALE_SECONDS:
                raise WeightDownloadError("weight download is already in progress")
            _discard(path)
            continue
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(str(os.getpid()))
        return


def _release_lock(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def download_weight(
    *,
    data_dir: Path,
    weight: Mapping[str, Any],
    url: str,
    allow_private: bool = False,
    max_bytes: int = 4 * 1024 * 1024 * 1024,
    timeout: tuple[float, float] = (10, 120),
    cache_scope: str = "default",
    weak_identity_scope: str = "",
) -> dict[str, Any]:
    """Download one weight into a content-addressed staging directory.

    The destination binds ``(connection scope, weight id, content identity)``, so
    a changed remote digest never reuses - or destroys - the bytes of the older
    identity. A complete local file of *this* identity is reused. A partial file
    is resumed only when the server proves the same object with a matching
    ``Content-Range`` and an ``If-Range`` validator; otherwise the transfer
    restarts from zero.
    """
    weight_id = str(weight.get("weight_id") or "").strip()
    file_name = str(weight.get("file_name") or "").strip()
    if not weight_id or not file_name:
        raise WeightDownloadError("weight_id and file_name are required")
    suffix = _safe_suffix(file_name)
    safe_url = _safe_url(url, allow_private=allow_private)
    remote_sha = str(weight.get("file_sha256") or "").strip().lower()
    expected_size = int(weight.get("file_size") or 0)

    content_key = content_identity(remote_sha256=remote_sha, expected_size=expected_size)
    if not remote_sha and weak_identity_scope:
        weak_key = hashlib.sha256(f"{weak_identity_scope}\n{content_key}".encode("utf-8")).hexdigest()[:24]
        content_key = f"unproven-{weak_key}"
    root = cache_root(
        data_dir=data_dir, cache_scope=cache_scope,
        weight_id=weight_id, content_key=content_key,
    )
    target = root / f"weight{suffix}"
    part = root / f"weight{suffix}.part"
    checkpoint_path = root / f"weight{suffix}.part.json"
    status_path = root / "status.json"
    lock_path = root / DOWNLOAD_LOCK_NAME
    root.mkdir(parents=True, exist_ok=True)

    def complete(path: Path, sha: str, size: int, origin: str) -> dict[str, Any]:
        status = {
            "weight_id": weight_id, "status": "DOWNLOADED", "file_name": file_name,
            "path": str(path), "sha256": sha, "size_bytes": size,
            "remote_sha256": remote_sha,
            "remote_sha256_verified": bool(remote_sha) and sha == remote_sha,
            "remote_sha256_missing": not remote_sha,
            "source_host": urlparse(safe_url).hostname,
            "cache_scope": _segment(cache_scope, "default"),
            "content_key": content_key,
            "cache_origin": origin,
            "cache_layout": CACHE_LAYOUT_VERSION,
        }
        _write_status(status_path, status)
        return status

    if target.is_file():
        local_sha, local_size = _sha256_file(target)
        if (remote_sha and local_sha != remote_sha) or (
            expected_size and local_size != expected_size
        ):
            # The path is derived from the expected digest, so a mismatch can only
            # be local corruption. Set it aside instead of deleting evidence.
            _quarantine(target)
            _discard(checkpoint_path)
        else:
            return complete(target, local_sha, local_size, "content")

    # Pre-v42 single-path cache: reuse it when it proves this exact identity, and
    # never rewrite or delete it otherwise - a historical version or a frozen
    # task may still reference those bytes.
    legacy_target = legacy_cache_root(data_dir=data_dir, weight_id=weight_id) / f"weight{suffix}"
    if (remote_sha or not weak_identity_scope) and legacy_target.is_file() and legacy_target != target:
        legacy_sha, legacy_size = _sha256_file(legacy_target)
        if (not remote_sha or legacy_sha == remote_sha) and (
            not expected_size or legacy_size == expected_size
        ):
            return complete(legacy_target, legacy_sha, legacy_size, "legacy")

    url_id = _url_identity(safe_url)
    _acquire_lock(lock_path)
    try:
        checkpoint = _read_json(checkpoint_path)
        if checkpoint is not None and not _checkpoint_matches(
            checkpoint,
            weight_id=weight_id,
            url_id=url_id,
            remote_sha=remote_sha,
            expected_size=expected_size,
            content_key=content_key,
        ):
            checkpoint = None
            _discard(checkpoint_path)
        if not part.is_file():
            checkpoint = None
            _discard(checkpoint_path)
        elif checkpoint is None:
            # A partial file without a trustworthy checkpoint cannot be resumed.
            _discard(part)
        offset = part.stat().st_size if part.is_file() else 0
        if max_bytes and offset > max_bytes:
            raise WeightDownloadError("partial weight file exceeds the configured limit")

        headers: dict[str, str] = {}
        if offset:
            headers["Range"] = f"bytes={offset}-"
            validator = str(
                (checkpoint or {}).get("etag")
                or (checkpoint or {}).get("last_modified")
                or ""
            )
            if validator:
                headers["If-Range"] = validator
        try:
            response = requests.get(
                safe_url, stream=True, timeout=timeout, headers=headers,
                allow_redirects=False,
            )
        except requests.RequestException as error:
            raise WeightDownloadError(f"weight download request failed: {error}") from error

        with response:
            status_code = response.status_code
            if status_code == 416:
                _discard(part)
                _discard(checkpoint_path)
                raise WeightDownloadError(
                    "weight server rejected the partial range; retry the download"
                )
            if status_code not in {200, 206}:
                raise WeightDownloadError(
                    f"weight download failed with HTTP {status_code}"
                )
            response_etag = str(response.headers.get("ETag") or "")
            response_modified = str(response.headers.get("Last-Modified") or "")
            total_bytes = 0
            if status_code == 206:
                if not offset or checkpoint is None:
                    _discard(part)
                    _discard(checkpoint_path)
                    raise WeightDownloadError(
                        "weight server returned a partial body without a resumable local file"
                    )
                parsed = _parse_content_range(
                    str(response.headers.get("Content-Range") or "")
                )
                if parsed is None:
                    _discard(part)
                    _discard(checkpoint_path)
                    raise WeightDownloadError(
                        "weight server returned no usable Content-Range"
                    )
                start, _end, total_bytes = parsed
                if start != offset:
                    _discard(part)
                    _discard(checkpoint_path)
                    raise WeightDownloadError(
                        "weight partial range does not start at the local offset"
                    )
                recorded_total = int(checkpoint.get("total_bytes") or 0)
                if expected_size and total_bytes != expected_size:
                    _discard(part)
                    _discard(checkpoint_path)
                    raise WeightDownloadError(
                        "weight object size changed since the partial download"
                    )
                if recorded_total and recorded_total != total_bytes:
                    _discard(part)
                    _discard(checkpoint_path)
                    raise WeightDownloadError(
                        "weight object identity changed since the partial download"
                    )
                recorded_etag = str(checkpoint.get("etag") or "")
                if recorded_etag and response_etag and recorded_etag != response_etag:
                    _discard(part)
                    _discard(checkpoint_path)
                    raise WeightDownloadError(
                        "weight object ETag changed since the partial download"
                    )
                mode = "ab"
                etag = response_etag or recorded_etag
                modified = response_modified or str(checkpoint.get("last_modified") or "")
            else:
                # A full body means the object changed or ranges are unsupported;
                # never append it to bytes from a different version.
                mode = "wb"
                offset = 0
                total_bytes = int(response.headers.get("Content-Length") or 0)
                etag = response_etag
                modified = response_modified
            declared = total_bytes or int(response.headers.get("Content-Length") or 0)
            if max_bytes and declared > max_bytes:
                raise WeightDownloadError("weight file exceeds the configured size limit")
            _write_status(checkpoint_path, {
                "schema": CHECKPOINT_SCHEMA, "weight_id": weight_id,
                "file_name": file_name, "url_sha256": url_id, "etag": etag,
                "last_modified": modified, "total_bytes": total_bytes,
                "size_bytes": offset, "remote_sha256": remote_sha,
                "expected_size": expected_size, "content_key": content_key,
            })
            written = offset
            digest = hashlib.sha256()
            if mode == "ab":
                with part.open("rb") as existing:
                    for chunk in iter(lambda: existing.read(CHUNK_SIZE), b""):
                        digest.update(chunk)
            with part.open(mode) as stream:
                for chunk in response.iter_content(CHUNK_SIZE):
                    if not chunk:
                        continue
                    written += len(chunk)
                    if max_bytes and written > max_bytes:
                        raise WeightDownloadError(
                            "weight file exceeds the configured size limit"
                        )
                    digest.update(chunk)
                    stream.write(chunk)
                stream.flush()
                os.fsync(stream.fileno())
        local_sha = digest.hexdigest()
        if total_bytes and written != total_bytes:
            raise WeightDownloadError(
                f"weight transfer incomplete: expected {total_bytes}, got {written}"
            )
        if expected_size and written != expected_size:
            _discard(part)
            _discard(checkpoint_path)
            raise WeightDownloadError(
                f"weight size mismatch: expected {expected_size}, got {written}"
            )
        if remote_sha and local_sha != remote_sha:
            _discard(part)
            _discard(checkpoint_path)
            raise WeightDownloadError(
                f"weight SHA256 mismatch: remote {remote_sha}, local {local_sha}"
            )
        os.replace(part, target)
        _discard(checkpoint_path)
        status = {
            "weight_id": weight_id, "status": "DOWNLOADED", "file_name": file_name,
            "path": str(target), "sha256": local_sha, "size_bytes": written,
            "remote_sha256": remote_sha,
            "remote_sha256_verified": bool(remote_sha),
            "remote_sha256_missing": not remote_sha,
            "source_host": urlparse(safe_url).hostname,
            "cache_scope": _segment(cache_scope, "default"),
            "content_key": content_key,
            "cache_origin": "downloaded",
            "cache_layout": CACHE_LAYOUT_VERSION,
        }
        _write_status(status_path, status)
        return status
    finally:
        _release_lock(lock_path)


def _checkpoint_matches(
    checkpoint: Mapping[str, Any],
    *,
    weight_id: str,
    url_id: str,
    remote_sha: str,
    expected_size: int,
    content_key: str,
) -> bool:
    """A resume checkpoint must belong to this weight, URL and content identity."""
    if str(checkpoint.get("weight_id") or "") != weight_id:
        return False
    if str(checkpoint.get("url_sha256") or "") != url_id:
        return False
    if str(checkpoint.get("remote_sha256") or "") != remote_sha:
        return False
    if str(checkpoint.get("content_key") or content_key) != content_key:
        return False
    recorded_size = int(checkpoint.get("expected_size") or 0)
    return not (expected_size and recorded_size and recorded_size != expected_size)
