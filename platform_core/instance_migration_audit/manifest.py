"""Manifest integrity, streaming JSONL output and bounded external sorting."""
from __future__ import annotations

import hashlib
import heapq
import json
import os
import re
import shutil
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping

from .contracts import (
    ALLOWED_OUTPUT_FILES,
    FORMAT_VERSION,
    TOOL_VERSION,
    canonical_json,
    sha256_text,
)
from .io import (
    AuditError,
    PathSafetyError,
    is_link_like,
    prepare_output_dir,
    read_json_if_exists,
    redact_value,
    replace_new_file,
    safe_join,
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class IntegrityStream:
    """Write a JSONL stream while calculating its integrity metadata."""

    def __init__(self, path: Path):
        self.path = path
        self.relative_name = path.name
        self._handle = path.open("x", encoding="utf-8", newline="\n")
        self._sha = hashlib.sha256()
        self.records = 0
        self.bytes = 0
        self.duplicate_keys: list[dict[str, Any]] = []

    def write_record(self, record: Mapping[str, Any], *, sort_key: str | None = None) -> None:
        text = canonical_json(record) + "\n"
        encoded = text.encode("utf-8")
        self._handle.write(text)
        self._sha.update(encoded)
        self.records += 1
        self.bytes += len(encoded)

    def write_lines(self, lines: Iterable[str]) -> None:
        for text in lines:
            self._handle.write(text)
            encoded = text.encode("utf-8")
            self._sha.update(encoded)
            self.bytes += len(encoded)
            self.records += 1

    def flush(self) -> None:
        if not self._handle.closed:
            self._handle.flush()

    def close(self) -> dict[str, Any]:
        if not self._handle.closed:
            self._handle.flush()
            os.fsync(self._handle.fileno())
            self._handle.close()
        return {
            "name": self.relative_name,
            "records": self.records,
            "bytes": self.bytes,
            "sha256": self._sha.hexdigest(),
            "completed": True,
        }

    def abort(self) -> dict[str, Any]:
        try:
            if not self._handle.closed:
                self._handle.flush()
                os.fsync(self._handle.fileno())
                self._handle.close()
        except Exception:
            pass
        return {
            "name": self.relative_name,
            "records": self.records,
            "bytes": self.bytes,
            "sha256": self._sha.hexdigest(),
            "completed": False,
        }


class StreamingSorter:
    """Bounded-memory deterministic external sorter inside the report folder."""

    def __init__(self, work_dir: Path, name: str, *, chunk_records: int = 2000, max_open: int = 32):
        self.work_dir = work_dir
        self.name = name
        self.chunk_records = max(1, int(chunk_records))
        self.max_open = max(2, int(max_open))
        self._chunk: list[tuple[str, str]] = []
        self._files: list[Path] = []

    @staticmethod
    def _line_key(record: Mapping[str, Any], key_field: str = "stable_key") -> tuple[str, str]:
        key = str(record.get(key_field) or "")
        return key, canonical_json(record)

    def add(self, record: Mapping[str, Any], *, key_field: str = "stable_key") -> None:
        self._chunk.append(self._line_key(record, key_field))
        if len(self._chunk) >= self.chunk_records:
            self._flush_chunk()

    def _flush_chunk(self) -> None:
        if not self._chunk:
            return
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self._chunk.sort()
        path = self.work_dir / f"{self.name}-{len(self._files):06d}.chunk.jsonl"
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            for key, line in self._chunk:
                handle.write(json.dumps([key, line], ensure_ascii=False) + "\n")
        self._files.append(path)
        self._chunk = []

    def _iter_file(self, path: Path) -> Iterator[tuple[str, str]]:
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                key, record_text = json.loads(line)
                yield str(key), str(record_text)

    def sorted_records(self) -> Iterator[dict[str, Any]]:
        self._flush_chunk()
        files = list(self._files)
        if not files:
            return iter(())
        # Multi-pass bounded merge if too many chunks exist.
        pass_no = 0
        while len(files) > self.max_open:
            next_files: list[Path] = []
            for start in range(0, len(files), self.max_open):
                batch = files[start:start + self.max_open]
                merge_path = self.work_dir / f"{self.name}-merge-{pass_no}-{start}.jsonl"
                with merge_path.open("x", encoding="utf-8", newline="\n") as out:
                    for key, record_text in self._merge_iterators([self._iter_file(path) for path in batch]):
                        out.write(json.dumps([key, record_text], ensure_ascii=False) + "\n")
                next_files.append(merge_path)
            files = next_files
            pass_no += 1
        merged = self._merge_iterators([self._iter_file(path) for path in files])
        for _key, record_text in merged:
            yield json.loads(record_text)

    @staticmethod
    def _merge_iterators(iterators: list[Iterator[tuple[str, str]]]) -> Iterator[tuple[str, str]]:
        heap: list[tuple[str, str, int, Iterator[tuple[str, str]]]] = []
        for index, iterator in enumerate(iterators):
            try:
                key, record_text = next(iterator)
                heapq.heappush(heap, (key, record_text, index, iterator))
            except StopIteration:
                continue
        while heap:
            key, record_text, index, iterator = heapq.heappop(heap)
            yield key, record_text
            try:
                next_key, next_text = next(iterator)
                heapq.heappush(heap, (next_key, next_text, index, iterator))
            except StopIteration:
                continue

    def cleanup(self) -> None:
        for path in self._files:
            try:
                path.unlink()
            except OSError:
                pass
        self._chunk = []

    def count_final_files(self) -> int:
        return len(self._files)


class ManifestOutput:
    """Report writer that publishes manifest.json only after all streams close."""

    def __init__(
        self,
        output_dir: Path,
        *,
        source_root: Path | None,
        command: str,
        metadata: Mapping[str, Any] | None = None,
        chunk_records: int = 2000,
    ):
        self.output_dir = prepare_output_dir(output_dir, source_root)
        self.source_root = source_root
        self.command = command
        self.metadata = dict(metadata or {})
        self.started_at = utc_now()
        self.work_dir = Path(tempfile.mkdtemp(prefix=".work-", dir=str(self.output_dir)))
        self._streams: dict[str, IntegrityStream] = {}
        self._sorters: dict[str, StreamingSorter] = {}
        self._closed_files: dict[str, dict[str, Any]] = {}
        self._sorter_duplicates: dict[str, list[str]] = {}
        self._complete = False
        self._manifest_finished = False
        self._chunk_records = chunk_records

    def stream(self, name: str) -> IntegrityStream:
        if name not in ALLOWED_OUTPUT_FILES or name == "summary.md":
            raise AuditError("INVALID_OUTPUT_FILE", "清单流名称不在允许集合内")
        if name in self._streams:
            return self._streams[name]
        path = self.output_dir / name
        stream = IntegrityStream(path)
        self._streams[name] = stream
        return stream

    def sorter(self, name: str, *, key_field: str = "stable_key") -> StreamingSorter:
        if name not in self._sorters:
            sorter = StreamingSorter(self.work_dir, name + "-" + uuid.uuid4().hex[:8], chunk_records=self._chunk_records)
            self._sorters[name] = sorter
        return self._sorters[name]

    def add_sorted_stream(
        self,
        sorter_name: str,
        record: Mapping[str, Any],
        *,
        key_field: str = "stable_key",
    ) -> None:
        self.sorter(sorter_name).add(record, key_field=key_field)

    def finalize_sorted_stream(
        self,
        sorter_name: str,
        *,
        output_name: str,
        key_field: str = "stable_key",
        duplicate_finding_callback: Callable[[str, Mapping[str, Any]], None] | None = None,
        dedupe: bool = False,
    ) -> IntegrityStream:
        sorter = self._sorters.get(sorter_name) or self.sorter(sorter_name)
        stream = self.stream(output_name)
        # Records are yielded in sorted key order, so equal keys are adjacent.
        # Exact duplicate detection therefore needs O(1) memory, independent of
        # the total number of assets/relationships/findings.
        previous_key = ""
        has_previous = False
        duplicate_count = 0
        for record in sorter.sorted_records():
            key = str(record.get(key_field) or "")
            duplicate = has_previous and key == previous_key
            if duplicate:
                duplicate_count += 1
                if duplicate_finding_callback is not None:
                    duplicate_finding_callback(key, record)
                # Inventory keeps duplicates visible for compare rejection;
                # path-check opts into local dedupe (repeated source rows).
                if dedupe:
                    continue
            else:
                previous_key = key
                has_previous = True
            stream.write_record(record)
        if duplicate_count:
            self._sorter_duplicates[output_name] = [f"{duplicate_count} duplicate stable key(s)"]
        sorter.cleanup()
        return stream

    def write_summary(self, text: str) -> None:
        path = self.output_dir / "summary.md"
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())

    def finish(
        self,
        *,
        scope: Mapping[str, Any],
        coverage: Mapping[str, Any],
        consistency: Mapping[str, Any],
        findings_summary: Mapping[str, int],
        extra: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Publish completed manifest after all declared files are written."""
        files: dict[str, dict[str, Any]] = {}
        for name, stream in list(self._streams.items()):
            files[name] = stream.close()
        summary_path = self.output_dir / "summary.md"
        if summary_path.is_file():
            data = summary_path.read_bytes()
            files["summary.md"] = {
                "name": "summary.md",
                "records": None,
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "completed": True,
            }
        if "summary.md" not in files:
            raise AuditError("SUMMARY_MISSING", "报告缺少 summary.md")
        finished_at = utc_now()
        manifest_core = {
            "format_version": FORMAT_VERSION,
            "tool_version": TOOL_VERSION,
            "command": self.command,
            "completed": True,
            "status": "COMPLETE",
            "scope": redact_value(dict(scope)),
            "coverage": redact_value(dict(coverage)),
            "consistency": redact_value(dict(consistency)),
            "started_at": self.started_at,
            "finished_at": finished_at,
            "files": files,
            "counts": {
                "assets": files.get("assets.jsonl", {}).get("records", 0) or 0,
                "relationships": files.get("relationships.jsonl", {}).get("records", 0) or 0,
                "findings": files.get("findings.jsonl", {}).get("records", 0) or 0,
                "diff": files.get("diff.jsonl", {}).get("records", 0) or 0,
            },
            "findings_summary": dict(findings_summary),
            **dict(extra or {}),
        }
        manifest = redact_value(manifest_core)
        manifest["manifest_id"] = sha256_text(canonical_json(manifest))
        replace_new_file(self.output_dir / "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        self._complete = True
        self._manifest_finished = True
        try:
            shutil.rmtree(self.work_dir)
        except OSError:
            pass
        return manifest

    def abort(self, error: BaseException | None = None) -> dict[str, Any] | None:
        """Close partial files and publish an explicitly incomplete manifest."""
        if self._manifest_finished:
            return None
        files: dict[str, dict[str, Any]] = {}
        for name, stream in list(self._streams.items()):
            files[name] = stream.abort()
        summary_path = self.output_dir / "summary.md"
        if summary_path.is_file() and "summary.md" not in files:
            data = summary_path.read_bytes()
            files["summary.md"] = {
                "name": "summary.md",
                "records": None,
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "completed": False,
            }
        for sorter in self._sorters.values():
            sorter.cleanup()
        try:
            shutil.rmtree(self.work_dir)
        except OSError:
            pass
        manifest_core = {
            "format_version": FORMAT_VERSION,
            "tool_version": TOOL_VERSION,
            "command": self.command,
            "completed": False,
            "status": "INCOMPLETE",
            "error": redact_value({"type": type(error).__name__ if error else "Interrupted", "message": str(error or "interrupted")}),
            "scope": redact_value(dict(self.metadata.get("scope") or {})),
            "coverage": redact_value(dict(self.metadata.get("coverage") or {"complete": False})),
            "consistency": redact_value(dict(self.metadata.get("consistency") or {"state": "UNKNOWN"})),
            "started_at": self.started_at,
            "finished_at": utc_now(),
            "files": files,
            "counts": {"assets": files.get("assets.jsonl", {}).get("records", 0) or 0,
                       "relationships": files.get("relationships.jsonl", {}).get("records", 0) or 0,
                       "findings": files.get("findings.jsonl", {}).get("records", 0) or 0,
                       "diff": files.get("diff.jsonl", {}).get("records", 0) or 0},
            "findings_summary": {},
        }
        manifest = redact_value(manifest_core)
        manifest["manifest_id"] = sha256_text(canonical_json(manifest))
        target = self.output_dir / "manifest.json"
        if not target.exists():
            try:
                replace_new_file(target, json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
            except Exception:
                pass
        return manifest


def manifest_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ManifestValidationError(AuditError):
    def __init__(self, issues: list[str], message: str = "清单完整性校验失败"):
        super().__init__("MANIFEST_INVALID", message, exit_code=3, details={"issues": issues})
        self.issues = issues


def _validate_manifest_file_name(name: Any) -> str:
    if not isinstance(name, str) or not name or name in {".", ".."}:
        raise ManifestValidationError(["MANIFEST_FILE_NAME_INVALID"])
    if "/" in name or "\\" in name or ":" in name or "\x00" in name:
        raise ManifestValidationError(["MANIFEST_FILE_NAME_INVALID"])
    if name not in ALLOWED_OUTPUT_FILES:
        raise ManifestValidationError([f"MANIFEST_FILE_NAME_NOT_ALLOWED:{name}"])
    return name


def validate_manifest(manifest_dir: str | Path, *, require_inventory: bool = True) -> dict[str, Any]:
    """Validate manifest and all declared files without trusting self-reports."""
    root = Path(manifest_dir)
    if is_link_like(root) or not root.is_dir():
        raise ManifestValidationError(["MANIFEST_DIRECTORY_MISSING_OR_LINK"])
    manifest_path = root / "manifest.json"
    if is_link_like(manifest_path) or not manifest_path.is_file():
        raise ManifestValidationError(["MANIFEST_FILE_MISSING"])
    value, error = read_json_if_exists(manifest_path, root)
    if error or not isinstance(value, dict):
        raise ManifestValidationError(["MANIFEST_INVALID_JSON"])
    issues: list[str] = []
    required = {
        "format_version", "tool_version", "manifest_id", "completed", "status",
        "scope", "coverage", "consistency", "started_at", "finished_at", "files",
    }
    missing = sorted(key for key in required if key not in value)
    if missing:
        issues.extend(f"MANIFEST_MISSING_FIELD:{key}" for key in missing)
    if value.get("format_version") != FORMAT_VERSION:
        issues.append("MANIFEST_FORMAT_UNSUPPORTED")
    if value.get("completed") is not True:
        issues.append("MANIFEST_NOT_COMPLETED")
    if value.get("status") != "COMPLETE":
        issues.append("MANIFEST_STATUS_NOT_COMPLETE")
    files = value.get("files")
    if not isinstance(files, dict) or not files:
        issues.append("MANIFEST_FILES_MISSING")
        files = {}
    allowed_seen: set[str] = set()
    total_counts: dict[str, int] = {}
    for raw_name, recorded in files.items():
        try:
            name = _validate_manifest_file_name(raw_name)
        except ManifestValidationError as error:
            issues.extend(error.issues)
            continue
        if name in allowed_seen:
            issues.append(f"MANIFEST_DUPLICATE_FILE:{name}")
        allowed_seen.add(name)
        if not isinstance(recorded, dict):
            issues.append(f"MANIFEST_FILE_META_INVALID:{name}")
            continue
        path = safe_join(root, name)
        if is_link_like(path) or not path.is_file():
            issues.append(f"MANIFEST_FILE_MISSING:{name}")
            continue
        actual_bytes = 0
        digest = hashlib.sha256()
        count = 0
        key_field = ""
        duplicate_prefix = ""
        if name == "assets.jsonl":
            key_field = "stable_key"
            duplicate_prefix = "MANIFEST_DUPLICATE_ASSET_KEY"
        elif name == "relationships.jsonl":
            key_field = "relationship_key"
            duplicate_prefix = "MANIFEST_DUPLICATE_RELATIONSHIP_KEY"
        key_sorter: StreamingSorter | None = None
        key_tmp: tempfile.TemporaryDirectory | None = None
        if key_field:
            key_tmp = tempfile.TemporaryDirectory(prefix="instance-migration-manifest-validate-")
            key_sorter = StreamingSorter(Path(key_tmp.name), name.replace(".", "_"), chunk_records=4000)
        try:
            with path.open("rb") as handle:
                if name.endswith(".jsonl"):
                    for index, raw_line in enumerate(handle, start=1):
                        actual_bytes += len(raw_line)
                        digest.update(raw_line)
                        if not raw_line.endswith(b"\n"):
                            issues.append(f"MANIFEST_FILE_TRUNCATED_LINE:{name}")
                        try:
                            line = raw_line.decode("utf-8")
                        except UnicodeDecodeError:
                            issues.append(f"MANIFEST_FILE_NOT_UTF8:{name}:{index}")
                            continue
                        if not line.strip():
                            issues.append(f"MANIFEST_FILE_BLANK_LINE:{name}:{index}")
                            continue
                        try:
                            record = json.loads(line)
                        except ValueError:
                            issues.append(f"MANIFEST_FILE_INVALID_JSON:{name}:{index}")
                            continue
                        if not isinstance(record, dict):
                            issues.append(f"MANIFEST_FILE_RECORD_NOT_OBJECT:{name}:{index}")
                            continue
                        if key_field:
                            key = str(record.get(key_field) or "")
                            if not key:
                                issues.append(
                                    "MANIFEST_ASSET_KEY_MISSING" if name == "assets.jsonl"
                                    else "MANIFEST_RELATIONSHIP_KEY_MISSING"
                                )
                                # Preserve the historical line-index suffix only for
                                # missing keys so existing tests remain stable.
                                if key_field == "stable_key":
                                    issues[-1] = f"MANIFEST_ASSET_KEY_MISSING:{index}"
                                else:
                                    issues[-1] = f"MANIFEST_RELATIONSHIP_KEY_MISSING:{index}"
                            elif key_sorter is not None:
                                key_sorter.add({key_field: key}, key_field=key_field)
                        count += 1
                else:
                    for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                        actual_bytes += len(chunk)
                        digest.update(chunk)
            if key_sorter is not None:
                previous_key = ""
                have_previous = False
                duplicate_reported = False
                for key_record in key_sorter.sorted_records():
                    candidate = str(key_record.get(key_field) or "")
                    if have_previous and candidate == previous_key:
                        if not duplicate_reported:
                            issues.append(f"{duplicate_prefix}:{candidate}")
                            duplicate_reported = True
                    else:
                        previous_key = candidate
                        have_previous = True
        except OSError:
            issues.append(f"MANIFEST_FILE_UNREADABLE:{name}")
            continue
        finally:
            if key_sorter is not None:
                key_sorter.cleanup()
            if key_tmp is not None:
                key_tmp.cleanup()
        expected_bytes = recorded.get("bytes")
        expected_sha = str(recorded.get("sha256") or "")
        if expected_bytes != actual_bytes:
            issues.append(f"MANIFEST_FILE_BYTES_MISMATCH:{name}")
        actual_sha = digest.hexdigest()
        if not expected_sha or expected_sha != actual_sha:
            issues.append(f"MANIFEST_FILE_SHA_MISMATCH:{name}")
        if recorded.get("completed") is not True:
            issues.append(f"MANIFEST_FILE_MARKED_INCOMPLETE:{name}")
        if name.endswith(".jsonl"):
            total_counts[name] = count
            if recorded.get("records") != count:
                issues.append(f"MANIFEST_FILE_RECORD_COUNT_MISMATCH:{name}")
    counts = value.get("counts")
    if isinstance(counts, dict):
        for key, file_name in (("assets", "assets.jsonl"), ("relationships", "relationships.jsonl"), ("findings", "findings.jsonl"), ("diff", "diff.jsonl")):
            if file_name in files and counts.get(key) != total_counts.get(file_name, files.get(file_name, {}).get("records")):
                issues.append(f"MANIFEST_COUNTS_MISMATCH:{key}")
    if require_inventory:
        for required_file in ("assets.jsonl", "relationships.jsonl", "findings.jsonl", "summary.md"):
            if required_file not in files:
                issues.append(f"MANIFEST_REQUIRED_FILE_MISSING:{required_file}")
    # Verify manifest_id over the complete final (redacted) body excluding
    # manifest_id itself. Missing, null, blank, wrong-format or non-canonical
    # identifiers must never pass.
    supplied_raw = value.get("manifest_id")
    supplied_id = supplied_raw if isinstance(supplied_raw, str) else ""
    if not isinstance(supplied_raw, str) or re.fullmatch(r"[0-9a-f]{64}", supplied_raw) is None:
        issues.append("MANIFEST_ID_INVALID")
    else:
        body = {key: item for key, item in value.items() if key != "manifest_id"}
        recomputed = sha256_text(canonical_json(body))
        if supplied_id != recomputed:
            issues.append("MANIFEST_ID_MISMATCH")
    if issues:
        raise ManifestValidationError(issues)
    return value
