"""Streaming, resumable download of ChangLian historical weight files.

This module owns the transfer and local integrity evidence only. Registering the
resulting file as a ModelArtifact remains the model-artifact owner's job.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import socket
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlparse

import requests

ALLOWED_SUFFIXES = {
    ".pt", ".pth", ".onnx", ".rknn", ".bmodel", ".engine", ".om",
    ".pdmodel", ".pdparams", ".paddle", ".zip", ".tar", ".gz",
}
CHUNK_SIZE = 1024 * 1024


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


def download_weight(
    *,
    data_dir: Path,
    weight: Mapping[str, Any],
    url: str,
    allow_private: bool = False,
    max_bytes: int = 4 * 1024 * 1024 * 1024,
    timeout: tuple[float, float] = (10, 120),
) -> dict[str, Any]:
    """Download one weight into a staging directory with resumable evidence.

    The destination is deterministic per weight id. A complete local file with a
    matching remote SHA (when present) is reused; otherwise a partial file is
    resumed with an HTTP Range request.
    """
    weight_id = str(weight.get("weight_id") or "").strip()
    file_name = str(weight.get("file_name") or "").strip()
    if not weight_id or not file_name:
        raise WeightDownloadError("weight_id and file_name are required")
    suffix = _safe_suffix(file_name)
    safe_url = _safe_url(url, allow_private=allow_private)
    remote_sha = str(weight.get("file_sha256") or "").strip().lower()
    expected_size = int(weight.get("file_size") or 0)

    root = Path(data_dir) / "external_weight_downloads" / weight_id
    target = root / f"weight{suffix}"
    part = root / f"weight{suffix}.part"
    status_path = root / "status.json"
    root.mkdir(parents=True, exist_ok=True)

    if target.is_file():
        local_sha, local_size = _sha256_file(target)
        if remote_sha and local_sha != remote_sha:
            target.unlink()
        elif expected_size and local_size != expected_size:
            target.unlink()
        else:
            status = {
                "weight_id": weight_id, "status": "DOWNLOADED", "file_name": file_name,
                "path": str(target), "sha256": local_sha, "size_bytes": local_size,
                "remote_sha256": remote_sha,
                "remote_sha256_verified": bool(remote_sha) and local_sha == remote_sha,
                "remote_sha256_missing": not remote_sha,
                "source_host": urlparse(safe_url).hostname,
            }
            _write_status(status_path, status)
            return status

    offset = part.stat().st_size if part.is_file() else 0
    if max_bytes and offset > max_bytes:
        raise WeightDownloadError("partial weight file exceeds the configured limit")
    headers = {"Range": f"bytes={offset}-"} if offset else {}
    try:
        response = requests.get(
            safe_url, stream=True, timeout=timeout, headers=headers,
            allow_redirects=False,
        )
    except requests.RequestException as error:
        raise WeightDownloadError(f"weight download request failed: {error}") from error
    with response:
        if response.status_code not in {200, 206}:
            raise WeightDownloadError(f"weight download failed with HTTP {response.status_code}")
        mode = "ab" if offset and response.status_code == 206 else "wb"
        if mode == "wb":
            offset = 0
        declared = int(response.headers.get("Content-Length") or 0)
        if mode == "ab" and declared:
            declared += offset
        if max_bytes and declared > max_bytes:
            raise WeightDownloadError("weight file exceeds the configured size limit")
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
                    raise WeightDownloadError("weight file exceeds the configured size limit")
                digest.update(chunk)
                stream.write(chunk)
            stream.flush()
            os.fsync(stream.fileno())
    local_sha = digest.hexdigest()
    if expected_size and written != expected_size:
        raise WeightDownloadError(
            f"weight size mismatch: expected {expected_size}, got {written}"
        )
    if remote_sha and local_sha != remote_sha:
        raise WeightDownloadError(
            f"weight SHA256 mismatch: remote {remote_sha}, local {local_sha}"
        )
    os.replace(part, target)
    status = {
        "weight_id": weight_id, "status": "DOWNLOADED", "file_name": file_name,
        "path": str(target), "sha256": local_sha, "size_bytes": written,
        "remote_sha256": remote_sha,
        "remote_sha256_verified": bool(remote_sha),
        "remote_sha256_missing": not remote_sha,
        "source_host": urlparse(safe_url).hostname,
    }
    _write_status(status_path, status)
    return status
