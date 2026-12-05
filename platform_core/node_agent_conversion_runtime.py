"""Database-free Agent-side runner for portable MODEL_CONVERSION tasks."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlparse

import requests

from .node_agent_settlement import (
    settlement_of,
    no_launch_evidence,
    strict_int,
)
from .node_agent_supervisor_gate import (
    assert_direct_remote_launch_permitted,
    SupervisorExecutionBoundaryRequired,
    SupervisorExecutionBoundaryInvalid,
)
from .rknn_runtime import RKNN_PLATFORM_CHIPS, rknn_platform_code
from .node_agent_executor_runtime import (
    AgentExecutionWorkdir,
    ExecutionLeaseMonitor,
    NodeExecutorHTTPError,
    RemoteExecutionFenced,
    RemoteExecutionLease,
)
from .task_runtime.process_control import (
    ProcessController,
    ProcessIdentity,
    launch_process,
)


_TRANSFER_CHUNK_BYTES = 1024 * 1024
_MAX_REMOTE_LOG_FORWARD_BYTES = 60 * 1024
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_SUPPORTED_SOURCE_SUFFIXES = {".pt", ".pth", ".onnx"}


class AgentConversionRuntimeError(RuntimeError):
    pass


@dataclass(frozen=True)
class AgentConversionOutcome:
    task_id: str
    generation: int
    status: str
    result_ref: str = ""
    error: str = ""


def _absolute_http_url(value: object, field: str) -> str:
    url = str(value or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise AgentConversionRuntimeError(f"{field} must be an absolute http(s) URL")
    if parsed.username or parsed.password:
        raise AgentConversionRuntimeError(f"{field} must not contain userinfo")
    return url


def _safe_filename(value: object, fallback: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return fallback
    if "/" in raw or "\\" in raw:
        raise AgentConversionRuntimeError("portable file_name must be a basename")
    name = Path(raw).name
    if not name or name in {".", ".."}:
        raise AgentConversionRuntimeError("portable file_name must be a basename")
    return name[:240]


def _expected_evidence(contract: Mapping[str, Any]) -> tuple[int, str]:
    try:
        size = int(contract.get("size_bytes"))
    except (TypeError, ValueError) as error:
        raise AgentConversionRuntimeError("download size_bytes is invalid") from error
    digest = str(contract.get("sha256") or "").strip().lower()
    if size <= 0 or not _SHA256.fullmatch(digest):
        raise AgentConversionRuntimeError("download content evidence is incomplete")
    return size, digest


def _sha256_file(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(_TRANSFER_CHUNK_BYTES), b""):
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


class _MonitoredUploadBody:
    def __init__(
        self,
        path: Path,
        assert_active,
        size_bytes: int,
    ) -> None:
        self.path = Path(path)
        self.assert_active = assert_active
        self.size_bytes = int(size_bytes)

    def __len__(self) -> int:
        return self.size_bytes

    def __iter__(self):
        sent = 0
        with self.path.open("rb") as stream:
            while True:
                self.assert_active()
                chunk = stream.read(_TRANSFER_CHUNK_BYTES)
                if not chunk:
                    break
                sent += len(chunk)
                if sent > self.size_bytes:
                    raise AgentConversionRuntimeError(
                        "conversion result changed while uploading"
                    )
                yield chunk
        if sent != self.size_bytes:
            raise AgentConversionRuntimeError(
                "conversion result size changed while uploading"
            )


class AgentConversionRunner:
    def __init__(
        self,
        client,
        workdirs: AgentExecutionWorkdir,
        *,
        runtime_root: str | Path,
        ultralytics_python: str | Path | None = None,
        rknn_python: str | Path | None = None,
        transfer_session: requests.Session | None = None,
        heartbeat_interval: float = 5.0,
        transfer_timeout: float = 600.0,
        process_poll_interval: float = 0.2,
        recovery_coordinator=None,
        on_process_started=None,
    ) -> None:
        self.client = client
        self.workdirs = workdirs
        self.runtime_root = Path(runtime_root).expanduser().resolve()
        self.ultralytics_python = Path(
            ultralytics_python or sys.executable
        ).expanduser().resolve()
        self.rknn_python = Path(
            rknn_python or sys.executable
        ).expanduser().resolve()
        self.transfer_session = transfer_session or requests.Session()
        self.heartbeat_interval = max(1.0, float(heartbeat_interval))
        self.transfer_timeout = max(30.0, float(transfer_timeout))
        self.process_poll_interval = max(0.05, float(process_poll_interval))
        self.controller = ProcessController()
        self._identity_lock = threading.Lock()
        self._active_identity: ProcessIdentity | None = None
        self._active_lease: RemoteExecutionLease | None = None
        # The launched identity survives the in-memory release: every central
        # settlement check must still bind to the process this execution owned.
        self._launch_boundary_entered = False
        self._last_process_identity: ProcessIdentity | None = None
        self._shutdown_event = threading.Event()
        self._recovery_error = ""
        self._recovery_coordinator = recovery_coordinator
        self._on_process_started = on_process_started
        self._recover_persisted_processes()

    @property
    def ready(self) -> bool:
        return not bool(self._recovery_error)

    @property
    def recovery_error(self) -> str:
        return str(self._recovery_error or "")

    def refresh_recovery(self) -> bool:
        """Re-consume the node-wide recovery verdict (coordinator-owned)."""
        return self._recover_persisted_processes()

    def _active_process(
        self,
    ) -> tuple[RemoteExecutionLease | None, ProcessIdentity | None]:
        with self._identity_lock:
            return self._active_lease, self._active_identity

    def _set_active_process(
        self,
        lease: RemoteExecutionLease,
        identity: ProcessIdentity,
    ) -> None:
        with self._identity_lock:
            self._active_lease = lease
            self._active_identity = identity
            self._last_process_identity = identity
        callback = self._on_process_started
        if callable(callback):
            callback(identity)

    def _clear_active_process(self) -> None:
        with self._identity_lock:
            self._active_lease = None
            self._active_identity = None

    def _recover_persisted_processes(self) -> bool:
        if self._recovery_coordinator is not None:
            # The node-level coordinator owns shared workdir recovery across
            # TRAINING and MODEL_CONVERSION. Individual runners only consume
            # its verdict and must not scan/terminate the same records again.
            self._recovery_error = self._recovery_coordinator.prepare()
            return not bool(self._recovery_error)
        try:
            unverified = self.workdirs.list_unverified_process_launch_intents()
            if unverified:
                self._recovery_error = (
                    "remote launch outcome is unverified; exact process identity "
                    "was not persisted for "
                    + str(unverified[0]["kind"]) + " task "
                    + str(unverified[0]["task_id"])
                )
                return False
            records = self.workdirs.list_process_identities()
        except (OSError, ValueError) as error:
            self._recovery_error = (
                f"persisted conversion process identity is unsafe or unreadable: {error}"
            )
            return False
        if os.name == "nt" and records:
            # CREATE_NEW_PROCESS_GROUP is not a Windows Job Object. After a
            # Node Agent restart we no longer own the original child handles,
            # and a departed leader PID does not prove SDK/DataLoader children
            # exited. Never erase the persisted identity or admit a new task
            # without a durable OS job boundary and verified cleanup.
            self._recovery_error = (
                "Windows conversion recovery lacks Job Object descendant stop proof; "
                "persisted process identity retained for "
                + str(records[0]["task_id"])
            )
            return False
        for record in records:
            identity = ProcessIdentity(
                pid=int(record["pid"]),
                create_time=float(record["create_time"]),
                command_hash=str(record["command_hash"]),
                group_token=str(record.get("group_token") or ""),
            )
            try:
                self.controller.terminate_tree(identity, timeout=8.0)
            except ProcessLookupError:
                pass
            except PermissionError as error:
                self._recovery_error = (
                    "stale conversion process cleanup could not be verified: "
                    f"{type(error).__name__}: {error}"
                )
                return False
            if self.client is not None:
                # The legacy no-coordinator path still needs the central fact: a
                # verified local stop is not a settlement. One authenticated,
                # fenced recovery request settles the exact original execution;
                # the refreshed status must then prove the terminal state, the
                # ProcessIdentity and the released Assignment/Hold.
                _status, problem = recover_and_verify(
                    self.client,
                    record,
                    node_id=str(getattr(self.client, "node_id", "") or ""),
                )
                if problem:
                    self._recovery_error = (
                        "conversion execution is not centrally settled; the original "
                        f"process identity is retained: {problem}"
                    )
                    return False
            try:
                # Settled: the intent marker, the trusted-stop witness and the
                # unique ProcessIdentity are released in that order, last one
                # first only when everything above succeeded.
                self.workdirs.clear_stop_evidence(
                    str(record["task_id"]), int(record["generation"]),
                )
                self.workdirs.clear_process_identity_record(
                    str(record["task_id"]),
                    int(record["generation"]),
                )
            except (OSError, ValueError) as error:
                self._recovery_error = (
                    "stale conversion process identity cleanup could not be persisted: "
                    f"{type(error).__name__}: {error}"
                )
                return False
        self._recovery_error = ""
        return True

    def _assignment_identity(self, lease) -> tuple[int, str]:
        assignment = lease.assignment if isinstance(lease.assignment, Mapping) else {}
        config = assignment.get("resolved_execution_config")
        config = config if isinstance(config, Mapping) else {}
        selected = config.get("selected_gpu")
        selected = selected if isinstance(selected, Mapping) else {}
        return int(assignment.get("generation") or 0), str(selected.get("uuid") or "")

    def _node_id(self) -> str:
        return str(getattr(self.client, "node_id", "") or "")

    def _execution_record(self, lease) -> dict[str, Any] | None:
        """The original durable execution facts this settlement must bind to."""
        identity = self._last_process_identity
        try:
            assignment_generation, gpu_uuid = self._assignment_identity(lease)
        except (TypeError, ValueError):
            return None
        record = {
            "task_id": str(lease.task_id),
            "generation": int(lease.generation),
            "assignment_generation": int(assignment_generation),
            "gpu_uuid": str(gpu_uuid or ""),
            "execution_slots": int(getattr(lease, "execution_slots", 0) or 0),
        }
        if identity is not None:
            record.update(pid=int(identity.pid), create_time=float(identity.create_time),
                          command_hash=str(identity.command_hash))
        else:
            # Identity absence alone proves nothing: the persisted launch
            # intent and the in-memory boundary must both exclude a spawn.
            try:
                if (self._launch_boundary_entered
                        or self.workdirs.read_process_launch_intent(lease) is not None
                        or self.workdirs.read_process_identity(lease) is not None):
                    return None
            except (OSError, ValueError):
                return None
            record["no_process_launched"] = True
            record["no_launch_evidence"] = no_launch_evidence(record)
        return record

    def _settlement_problem(self, lease, expected: str | None = None) -> str:
        record = self._execution_record(lease)
        if record is None:
            return "original conversion process identity is unavailable"
        status, error = settlement_of(
            self.client,
            record,
            node_id=self._node_id(),
            expected_status=expected,
        )
        return error

    def _central_settlement(self, lease) -> bool:
        return not self._settlement_problem(lease)

    @staticmethod
    def _body_matches(body, lease, expected: str) -> bool | None:
        """``True`` agrees, ``False`` contradicts, ``None`` is incomplete.

        The body is never the settlement itself; a contradictory body is a
        fail-closed answer while an incomplete one is re-verified centrally.
        """
        if not isinstance(body, Mapping):
            return None
        task = body.get("task")
        if not isinstance(task, Mapping):
            return None
        if task.get("task_id") is not None and str(task.get("task_id")) != str(lease.task_id):
            return False
        declared = task.get("status")
        if declared is not None and str(declared) != str(expected):
            return False
        attempt = task.get("execution_attempt", task.get("attempt"))
        if attempt is not None and strict_int(attempt) != int(lease.generation):
            return False
        return True

    def _verified_settlement(self, lease, expected: str, body=None) -> bool:
        """Confirm the exact expected terminal state from the control plane."""
        if body is not None and self._body_matches(body, lease, expected) is False:
            return False
        return not self._settlement_problem(lease, expected)

    def _persist_stop_evidence(self, lease, identity, *, reason: str) -> bool:
        """Record the verified local stop next to the durable process identity."""
        try:
            workdir = self.workdirs.path_for(lease)
        except (OSError, ValueError):
            return False
        try:
            assignment_generation, gpu_uuid = self._assignment_identity(lease)
        except (TypeError, ValueError):
            return False
        record = {
            "task_id": str(lease.task_id),
            "execution_attempt": int(lease.generation),
            "assignment_generation": assignment_generation,
            "gpu_uuid": gpu_uuid,
            "execution_slots": int(getattr(lease, "execution_slots", 0) or 0),
            "proof_type": "PROCESS_STOP_VERIFIED",
            "stop_verified": True,
            "no_process_launched": False,
            "reason": str(reason)[:300],
            "verified_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "process_identity": {
                "pid": int(getattr(identity, "pid", 0) or 0),
                "create_time": float(getattr(identity, "create_time", 0.0) or 0.0),
                "command_hash": str(getattr(identity, "command_hash", "") or ""),
            },
        }
        try:
            self.workdirs._atomic_write_json(
                workdir / "process-stop-verified.json", record,
            )
        except (OSError, ValueError):
            return False
        return True

    def _confirm_stop_cleanup(self, lease) -> None:
        """Drop the local recovery evidence only after an authoritative settlement.

        The trusted-stop witness is removed first: if the cleanup is interrupted
        before the ProcessIdentity is released, the identity (the unique
        recovery witness) survives and a restart converges. It is idempotent.
        """
        try:
            self.workdirs.clear_stop_evidence(str(lease.task_id), int(lease.generation))
        except (OSError, ValueError) as error:
            self._recovery_error = (
                "conversion stop evidence cleanup could not be persisted: "
                f"{type(error).__name__}: {error}"
            )
            return
        try:
            self.workdirs.clear_process_identity(lease)
        except (OSError, ValueError) as error:
            self._recovery_error = (
                "conversion process identity cleanup could not be persisted: "
                f"{type(error).__name__}: {error}"
            )

    def _terminate_active(self, *, strict: bool = False) -> bool:
        lease, identity = self._active_process()
        if identity is None:
            return True
        try:
            self.controller.terminate_tree(identity, timeout=8.0)
        except ProcessLookupError:
            pass
        except PermissionError as error:
            self._recovery_error = (
                "conversion process cleanup could not be verified: "
                f"{type(error).__name__}: {error}"
            )
            if strict:
                raise RemoteExecutionFenced(self._recovery_error) from error
            return False
        if lease is not None:
            # A verified local stop is not a central settlement: keep the durable
            # identity (the only recovery witness) and record the stop evidence.
            persisted = self._persist_stop_evidence(
                lease, identity, reason="terminate_active",
            )
            if not persisted:
                self._recovery_error = (
                    "the verified conversion stop could not be persisted; the "
                    "original process identity is retained"
                )
        self._clear_active_process()
        return True

    def request_shutdown(self) -> None:
        self._shutdown_event.set()
        self._terminate_active()

    def _assert_active(self, monitor: ExecutionLeaseMonitor) -> None:
        if self._shutdown_event.is_set():
            raise RemoteExecutionFenced("Agent process shutdown requested")
        monitor.assert_active()

    def _heartbeat(
        self,
        monitor: ExecutionLeaseMonitor,
        *,
        progress: float,
        stage: str,
        current_item: str = "",
    ) -> None:
        monitor.beat(
            progress=max(0.0, min(100.0, float(progress))),
            stage=str(stage),
            current_item=current_item or None,
        )
        self._assert_active(monitor)

    def _append_log(self, lease: RemoteExecutionLease, text: str) -> None:
        value = str(text or "")
        if not value:
            return
        encoded = value.encode("utf-8", errors="replace")
        if len(encoded) > _MAX_REMOTE_LOG_FORWARD_BYTES:
            value = encoded[-_MAX_REMOTE_LOG_FORWARD_BYTES:].decode(
                "utf-8",
                errors="replace",
            )
        try:
            self.client.append_log(lease, value)
        except Exception:
            pass

    def _forward_log_delta(
        self,
        lease: RemoteExecutionLease,
        path: Path,
        offset: int,
    ) -> int:
        try:
            size = int(path.stat().st_size)
        except OSError:
            return offset
        if size <= offset:
            return size if size < offset else offset
        current = offset
        try:
            with path.open("rb") as stream:
                stream.seek(offset)
                for _ in range(4):
                    chunk = stream.read(_MAX_REMOTE_LOG_FORWARD_BYTES)
                    if not chunk:
                        break
                    current += len(chunk)
                    self._append_log(
                        lease,
                        chunk.decode("utf-8", errors="replace"),
                    )
        except OSError:
            return offset
        return current

    def _download(
        self,
        contract: Mapping[str, Any],
        destination: Path,
        monitor: ExecutionLeaseMonitor,
    ) -> Path:
        if str(contract.get("method") or "GET").upper() != "GET":
            raise AgentConversionRuntimeError("portable download method must be GET")
        url = _absolute_http_url(contract.get("url"), "download.url")
        headers = contract.get("headers")
        if headers is None:
            headers = {}
        if not isinstance(headers, Mapping):
            raise AgentConversionRuntimeError("download headers must be an object")
        expected_size, expected_sha = _expected_evidence(contract)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_name(f".{destination.name}.download")
        temporary.unlink(missing_ok=True)
        try:
            response = self.transfer_session.get(
                url,
                headers={str(key): str(value) for key, value in headers.items()},
                stream=True,
                timeout=self.transfer_timeout,
                allow_redirects=False,
            )
        except requests.RequestException as error:
            raise AgentConversionRuntimeError(
                f"portable download failed: {type(error).__name__}: {error}"
            ) from error
        try:
            if not (200 <= int(response.status_code) < 300):
                raise AgentConversionRuntimeError(
                    f"portable download returned HTTP {response.status_code}"
                )
            header_size = str(
                getattr(response, "headers", {}).get("Content-Length") or ""
            ).strip()
            if header_size:
                try:
                    if int(header_size) != expected_size:
                        raise AgentConversionRuntimeError(
                            "download Content-Length does not match durable evidence"
                        )
                except ValueError as error:
                    raise AgentConversionRuntimeError(
                        "download Content-Length is invalid"
                    ) from error
            digest = hashlib.sha256()
            written = 0
            with temporary.open("xb") as stream:
                for chunk in response.iter_content(chunk_size=_TRANSFER_CHUNK_BYTES):
                    self._assert_active(monitor)
                    if not chunk:
                        continue
                    written += len(chunk)
                    if written > expected_size:
                        raise AgentConversionRuntimeError(
                            "download exceeded expected size"
                        )
                    digest.update(chunk)
                    stream.write(chunk)
                stream.flush()
                os.fsync(stream.fileno())
            if written != expected_size:
                raise AgentConversionRuntimeError(
                    "download size does not match durable evidence"
                )
            if digest.hexdigest() != expected_sha:
                raise AgentConversionRuntimeError(
                    "download sha256 does not match durable evidence"
                )
            os.replace(temporary, destination)
            return destination
        finally:
            temporary.unlink(missing_ok=True)
            try:
                response.close()
            except Exception:
                pass

    def _upload_result(
        self,
        upload: Mapping[str, Any],
        path: Path,
        monitor: ExecutionLeaseMonitor,
        *,
        size_bytes: int,
        sha256: str,
    ) -> None:
        if str(upload.get("method") or "").upper() != "PUT":
            raise AgentConversionRuntimeError(
                "portable result upload method must be PUT"
            )
        url = _absolute_http_url(upload.get("url"), "upload.url")
        headers = upload.get("headers")
        if not isinstance(headers, Mapping):
            raise AgentConversionRuntimeError(
                "result upload headers must be an object"
            )
        normalized = {str(key): str(value) for key, value in headers.items()}
        lowered = {key.lower(): value for key, value in normalized.items()}
        if lowered.get("content-length") != str(int(size_bytes)):
            raise AgentConversionRuntimeError(
                "result upload contract does not bind Content-Length"
            )
        if sha256 not in {
            lowered.get("x-amz-meta-sha256"),
            lowered.get("x-oss-meta-sha256"),
        }:
            raise AgentConversionRuntimeError(
                "result upload contract does not bind sha256 metadata"
            )
        if (
            lowered.get("if-none-match") != "*"
            and lowered.get("x-oss-forbid-overwrite", "").lower() != "true"
        ):
            raise AgentConversionRuntimeError(
                "result upload contract does not prevent overwrite"
            )
        try:
            response = self.transfer_session.put(
                url,
                headers=normalized,
                data=_MonitoredUploadBody(
                    path,
                    lambda: self._assert_active(monitor),
                    size_bytes,
                ),
                timeout=self.transfer_timeout,
                allow_redirects=False,
            )
        except requests.RequestException as error:
            raise AgentConversionRuntimeError(
                f"portable result upload failed: {type(error).__name__}: {error}"
            ) from error
        try:
            if not (200 <= int(response.status_code) < 300):
                raise AgentConversionRuntimeError(
                    f"portable result upload returned HTTP {response.status_code}"
                )
        finally:
            try:
                response.close()
            except Exception:
                pass

    def _finish_best_effort(
        self,
        lease: RemoteExecutionLease,
        status: str,
        *,
        result_ref: str | None = None,
        error: str | None = None,
    ) -> str | None:
        """Publish and verify one terminal state; return it only when settled."""
        if self._execution_record(lease) is None:
            # An unknown launch must retain its lease/resources and evidence;
            # never publish a terminal state before proving a process boundary.
            return None
        try:
            body = self.client.finish(
                lease,
                status,
                result_ref=result_ref,
                error=error,
            )
        except (NodeExecutorHTTPError, OSError, requests.RequestException):
            body = None
        if body is not None and self._body_matches(body, lease, status) is False:
            return None
        if not self._verified_settlement(lease, status, body):
            return None
        self._confirm_stop_cleanup(lease)
        return str(status)

    def _prepare_job(
        self,
        lease: RemoteExecutionLease,
        payload: Mapping[str, Any],
        workdir: Path,
        source_path: Path,
        calibration_dir: Path | None = None,
    ) -> tuple[Path, Path, list[str]]:
        if not self.ultralytics_python.is_file():
            raise AgentConversionRuntimeError(
                "node-local conversion Python runtime is unavailable"
            )
        worker = (self.runtime_root / "deployment_worker.py").resolve()
        if (
            not worker.is_file()
            or worker.is_symlink()
            or worker.parent != self.runtime_root
        ):
            raise AgentConversionRuntimeError(
                "node-local deployment_worker.py is unavailable"
            )
        target = str(payload.get("target") or "").strip().lower()
        if target not in {"onnx", "rockchip"}:
            raise AgentConversionRuntimeError(
                f"portable conversion target {target or '<empty>'} is unsupported"
            )
        params = payload.get("params")
        if not isinstance(params, Mapping):
            raise AgentConversionRuntimeError(
                "portable conversion parameters are missing"
            )
        allowed_param_keys = (
            "input_size", "batch", "opset", "dynamic", "simplify",
            "input_height", "input_width", "local_vendor_id", "local_chip_id", "sdk_chip_code",
            "template_id", "template_version", "constraint_id", "resource_id", "sdk_version", "source_training_precision", "parameter_sources",
            "chip", "precision", "mean", "rknn_std", "onnx_source_reused",
            "calibration_count", "calibration_snapshot", "source_color_order", "input_color_order", "csc",
        )
        safe_params = {
            key: params.get(key)
            for key in allowed_param_keys
            if key in params
        }
        if target == "rockchip":
            if not self.rknn_python.is_file():
                raise AgentConversionRuntimeError(
                    "node-local RKNN Python runtime is unavailable"
                )
            chip = str(safe_params.get("chip") or "").strip().lower()
            # Accept only canonical RKNN platforms. The node-local RKNN-Toolkit2
            # decides real support when rknn_convert_runner calls rknn.config().
            platform = rknn_platform_code(chip)
            if platform not in RKNN_PLATFORM_CHIPS:
                raise AgentConversionRuntimeError(
                    f"portable RKNN target chip {chip or '<empty>'} is unsupported"
                )
            safe_params["chip"] = platform
            precision = str(safe_params.get("precision") or "fp16").strip().lower()
            if precision not in {"fp16", "int8"}:
                raise AgentConversionRuntimeError(
                    f"portable RKNN precision {precision or '<empty>'} is unsupported"
                )
            if precision == "int8":
                if calibration_dir is None or not calibration_dir.is_dir():
                    raise AgentConversionRuntimeError(
                        "portable RKNN INT8 conversion requires downloaded calibration images"
                    )
                snapshot = str(safe_params.get("calibration_snapshot") or "").strip().lower()
                if not _SHA256.fullmatch(snapshot):
                    raise AgentConversionRuntimeError(
                        "portable RKNN INT8 calibration snapshot is invalid"
                    )
                try:
                    count = int(safe_params.get("calibration_count") or 0)
                except (TypeError, ValueError) as error:
                    raise AgentConversionRuntimeError(
                        "portable RKNN INT8 calibration_count is invalid"
                    ) from error
                actual_count = sum(
                    1 for path in calibration_dir.iterdir()
                    if path.is_file() and not path.is_symlink()
                )
                if count <= 0 or actual_count != count:
                    raise AgentConversionRuntimeError(
                        "portable RKNN INT8 calibration image count does not match the durable snapshot"
                    )
            elif calibration_dir is not None:
                raise AgentConversionRuntimeError(
                    "portable RKNN FP16 conversion must not receive calibration images"
                )
        job_dir = workdir / "conversion"
        artifacts = job_dir / "artifacts"
        artifacts.mkdir(parents=True, exist_ok=True)
        job_file = job_dir / "job.json"
        job = {
            "id": lease.task_id,
            "status": "queued",
            "stage": "等待启动",
            "progress": 0,
            "source_path": str(source_path),
            "source_name": source_path.name,
            "source_trace": dict(payload.get("source_trace") or {})
            if isinstance(payload.get("source_trace"), Mapping)
            else {},
            "target": target,
            "resource": {
                "id": "agent-rknn" if target == "rockchip" else "agent-onnx",
                "name": "Agent RKNN-Toolkit2" if target == "rockchip" else "Agent ONNX Runtime",
                "kind": "rockchip" if target == "rockchip" else "onnx",
                "mode": "local",
                "ultralytics_python": str(self.ultralytics_python),
                "python_path": str(
                    self.rknn_python
                    if target == "rockchip"
                    else self.ultralytics_python
                ),
            },
            "params": safe_params,
            "calibration_dir": str(calibration_dir) if calibration_dir is not None else "",
            "outputs": [],
        }
        job_file.write_text(
            json.dumps(job, ensure_ascii=False, sort_keys=True),
            encoding="utf-8",
        )
        command = [
            str(self.ultralytics_python),
            str(worker),
            "--job-dir",
            str(job_dir),
        ]
        return job_dir, job_file, command

    @staticmethod
    def _read_job(path: Path) -> dict[str, Any]:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return value if isinstance(value, dict) else {}

    @staticmethod
    def _verified_onnx(job_dir: Path, job: Mapping[str, Any]) -> Path:
        if str(job.get("status") or "").strip().lower() != "done":
            raise AgentConversionRuntimeError(
                "conversion worker did not reach done state"
            )
        if (
            job.get("runtime_verified") is not True
            or str(job.get("validation_status") or "") != "runtime_verified"
        ):
            raise AgentConversionRuntimeError(
                "conversion worker did not runtime-verify ONNX"
            )
        manifest_path = job_dir / "artifacts" / "manifest.json"
        if not manifest_path.is_file():
            raise AgentConversionRuntimeError(
                "conversion worker produced no manifest.json"
            )
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise AgentConversionRuntimeError(
                "conversion manifest is unreadable"
            ) from error
        if (
            not isinstance(manifest, Mapping)
            or str(manifest.get("status") or "") != "runtime_verified"
            or manifest.get("runtime_verified") is not True
            or str((manifest.get("target") or {}).get("kind") or "") != "onnx"
        ):
            raise AgentConversionRuntimeError(
                "conversion manifest is not a runtime-verified ONNX result"
            )
        candidates = sorted(
            (
                path
                for path in (job_dir / "artifacts").glob("*.onnx")
                if path.is_file() and not path.is_symlink() and path.stat().st_size > 0
            ),
            key=lambda path: path.name,
        )
        if len(candidates) != 1:
            raise AgentConversionRuntimeError(
                "conversion worker must produce exactly one ONNX artifact"
            )
        return candidates[0]

    @staticmethod
    def _verified_rknn(job_dir: Path, job: Mapping[str, Any], chip: str) -> Path:
        if str(job.get("status") or "").strip().lower() != "done":
            raise AgentConversionRuntimeError(
                "RKNN conversion worker did not reach done state"
            )
        if (
            job.get("runtime_verified") is True
            or str(job.get("validation_status") or "") != "converted_unverified"
        ):
            raise AgentConversionRuntimeError(
                "RKNN conversion must remain converted_unverified before board validation"
            )
        manifest_path = job_dir / "artifacts" / "manifest.json"
        if not manifest_path.is_file():
            raise AgentConversionRuntimeError(
                "RKNN conversion worker produced no manifest.json"
            )
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise AgentConversionRuntimeError(
                "RKNN conversion manifest is unreadable"
            ) from error
        target = manifest.get("target") if isinstance(manifest, Mapping) else None
        if (
            not isinstance(manifest, Mapping)
            or str(manifest.get("status") or "") != "converted_unverified"
            or manifest.get("hardware_verified") is True
            or not isinstance(target, Mapping)
            or str(target.get("kind") or "") != "rockchip"
            or str(target.get("chip") or "").strip().lower() != str(chip).strip().lower()
        ):
            raise AgentConversionRuntimeError(
                "RKNN conversion manifest does not match the requested Rockchip target"
            )
        candidates = sorted(
            (
                path
                for path in (job_dir / "artifacts").glob("*.rknn")
                if path.is_file()
                and not path.is_symlink()
                and path.stat().st_size > 0
            ),
            key=lambda path: path.name,
        )
        if len(candidates) != 1:
            raise AgentConversionRuntimeError(
                "conversion worker must produce exactly one RKNN artifact"
            )
        return candidates[0]

    def run(self, lease: RemoteExecutionLease) -> AgentConversionOutcome:
        coordinator = self._recovery_coordinator
        if coordinator is not None and not coordinator.register_owner(
            lease.task_id, lease.generation
        ):
            raise RemoteExecutionFenced(
                "execution is already owned by another active node slot"
            )
        completed = False
        try:
            outcome = self._run_owned(lease)
            completed = True
            return outcome
        finally:
            if coordinator is not None and completed:
                coordinator.unregister_owner(lease.task_id, lease.generation)

    def _run_owned(self, lease: RemoteExecutionLease) -> AgentConversionOutcome:
        if not self._recover_persisted_processes():
            raise RemoteExecutionFenced(
                self._recovery_error
                or "stale conversion process cleanup could not be verified"
            )
        self._last_process_identity = None
        self._launch_boundary_entered = False
        if self._shutdown_event.is_set():
            raise RemoteExecutionFenced("Agent process shutdown requested")
        if lease.kind != "MODEL_CONVERSION":
            raise AgentConversionRuntimeError(
                "AgentConversionRunner only accepts MODEL_CONVERSION"
            )
        payload = lease.payload
        target = str(payload.get("target") or "").strip().lower()
        if (
            int(payload.get("schema_version") or 0) != 1
            or str(payload.get("task_kind") or "") != "MODEL_CONVERSION"
            or str(payload.get("transport") or "") != "object-storage-v1"
            or target not in {"onnx", "rockchip"}
        ):
            raise AgentConversionRuntimeError(
                "portable conversion start payload is invalid"
            )
        source = payload.get("source")
        if (
            not isinstance(source, Mapping)
            or str(source.get("type") or "") != "object"
            or not isinstance(source.get("download"), Mapping)
        ):
            raise AgentConversionRuntimeError(
                "portable conversion source download is missing"
            )
        output = payload.get("output")
        if (
            not isinstance(output, Mapping)
            or str(output.get("type") or "") != "object"
            or str(output.get("upload_protocol") or "")
            != "prepare-after-local-hash-v1"
            or not isinstance(output.get("storage_ref"), Mapping)
        ):
            raise AgentConversionRuntimeError(
                "portable conversion output contract is invalid"
            )

        workdir = self.workdirs.prepare(lease)
        monitor = ExecutionLeaseMonitor(
            self.client,
            lease,
            interval=self.heartbeat_interval,
            on_fenced=lambda: self._terminate_active(strict=False),
        )
        monitor.start()
        log_offset = 0
        # Once the verified conversion result is committed centrally, a later
        # failure must never be published as FAILED/CANCELLED over it.
        result_committed = False
        try:
            download = source["download"]
            source_name = _safe_filename(download.get("file_name"), "source.pt")
            suffix = Path(source_name).suffix.lower()
            if suffix not in _SUPPORTED_SOURCE_SUFFIXES:
                raise AgentConversionRuntimeError(
                    f"portable {target} conversion does not support source format {suffix or '<none>'}"
                )
            self._heartbeat(
                monitor,
                progress=4,
                stage="REMOTE_CONVERSION_DOWNLOADING_SOURCE",
                current_item=source_name,
            )
            source_path = self._download(
                download,
                workdir / "input" / source_name,
                monitor,
            )
            calibration_dir = None
            params = payload.get("params")
            precision = (
                str(params.get("precision") or "fp16").strip().lower()
                if isinstance(params, Mapping)
                else "fp16"
            )
            calibration = payload.get("calibration")
            if target == "rockchip" and precision == "int8":
                if not isinstance(calibration, Mapping):
                    raise AgentConversionRuntimeError(
                        "portable RKNN INT8 calibration payload is missing"
                    )
                snapshot = str(calibration.get("snapshot_id") or "").strip().lower()
                raw_items = calibration.get("items")
                try:
                    item_count = int(calibration.get("item_count") or 0)
                except (TypeError, ValueError) as error:
                    raise AgentConversionRuntimeError(
                        "portable RKNN INT8 calibration item_count is invalid"
                    ) from error
                try:
                    params_count = int(params.get("calibration_count") or 0) if isinstance(params, Mapping) else 0
                except (TypeError, ValueError) as error:
                    raise AgentConversionRuntimeError(
                        "portable RKNN INT8 calibration_count is invalid"
                    ) from error
                if (
                    int(calibration.get("schema_version") or 0) != 1
                    or not _SHA256.fullmatch(snapshot)
                    or not isinstance(raw_items, list)
                    or item_count <= 0
                    or item_count > 1000
                    or len(raw_items) != item_count
                    or not isinstance(params, Mapping)
                    or str(params.get("calibration_snapshot") or "").strip().lower() != snapshot
                    or params_count != item_count
                ):
                    raise AgentConversionRuntimeError(
                        "portable RKNN INT8 calibration contract is invalid"
                    )
                calibration_dir = workdir / "calibration"
                calibration_dir.mkdir(parents=True, exist_ok=True)
                for index, item in enumerate(raw_items):
                    self._assert_active(monitor)
                    if not isinstance(item, Mapping) or not isinstance(item.get("download"), Mapping):
                        raise AgentConversionRuntimeError(
                            "portable RKNN calibration item download is missing"
                        )
                    image_id = str(item.get("image_id") or "").strip()
                    if not image_id:
                        raise AgentConversionRuntimeError(
                            "portable RKNN calibration image_id is missing"
                        )
                    item_download = item["download"]
                    file_name = _safe_filename(
                        item_download.get("file_name"),
                        f"calibration-{index:05d}.jpg",
                    )
                    self._heartbeat(
                        monitor,
                        progress=5 + (8.0 * float(index) / float(max(1, item_count))),
                        stage="REMOTE_CONVERSION_DOWNLOADING_CALIBRATION",
                        current_item=file_name,
                    )
                    self._download(
                        item_download,
                        calibration_dir / f"{index:05d}_{file_name}",
                        monitor,
                    )
                self._heartbeat(
                    monitor,
                    progress=13,
                    stage="REMOTE_CONVERSION_CALIBRATION_READY",
                    current_item=f"{item_count} images",
                )
            elif calibration is not None:
                raise AgentConversionRuntimeError(
                    "portable non-INT8 conversion must not receive calibration payload"
                )
            job_dir, job_file, command = self._prepare_job(
                lease,
                payload,
                workdir,
                source_path,
                calibration_dir,
            )
            runtime_log = workdir / "runtime.log"
            self._append_log(
                lease,
                f"[agent] starting {target} conversion generation={lease.generation}\n",
            )
            self._heartbeat(
                monitor,
                progress=15,
                stage="REMOTE_CONVERSION_STARTING_WORKER",
                current_item=source_name,
            )
            with runtime_log.open("ab") as log:
                # Do not fall back to Popen if a protected Supervisor is required.
                try:
                    assert_direct_remote_launch_permitted()
                except (SupervisorExecutionBoundaryRequired,
                        SupervisorExecutionBoundaryInvalid) as error:
                    raise RemoteExecutionFenced(str(error)) from error
                self._launch_boundary_entered = True
                self.workdirs.begin_process_launch(lease)
                try:
                    launched = launch_process(
                        command,
                        cwd=self.runtime_root,
                        env={
                            **os.environ,
                            "PYTHONUTF8": "1",
                            "PYTHONIOENCODING": "utf-8",
                        },
                        stdout=log,
                        stderr=subprocess.STDOUT,
                    )
                except Exception as error:
                    self._recovery_error = (
                        "conversion process launch outcome is unverified; "
                        "operator stop proof is required"
                    )
                    raise RemoteExecutionFenced(self._recovery_error) from error
                self._set_active_process(lease, launched.identity)
                try:
                    self.workdirs.persist_process_identity(
                        lease,
                        launched.identity,
                    )
                except (OSError, ValueError) as error:
                    self.controller.terminate_tree(
                        launched.identity,
                        timeout=8.0,
                    )
                    self._clear_active_process()
                    raise RemoteExecutionFenced(
                        "conversion process identity could not be persisted"
                    ) from error
                try:
                    while launched.process.poll() is None:
                        self._assert_active(monitor)
                        job = self._read_job(job_file)
                        try:
                            worker_progress = float(job.get("progress") or 0)
                        except (TypeError, ValueError):
                            worker_progress = 0.0
                        progress = 15 + max(0.0, min(100.0, worker_progress)) * 0.65
                        self._heartbeat(
                            monitor,
                            progress=progress,
                            stage="REMOTE_CONVERSION_RUNNING",
                            current_item=str(job.get("stage") or source_name),
                        )
                        log_offset = self._forward_log_delta(
                            lease,
                            runtime_log,
                            log_offset,
                        )
                        time.sleep(self.process_poll_interval)
                except (InterruptedError, RemoteExecutionFenced):
                    self._terminate_active(strict=True)
                    raise

            # A successfully exited conversion leader does not prove that its
            # detached SDK/DataLoader descendants have stopped. Keep the
            # persisted exact identity and pre-spawn intent until the same
            # process-tree/group cleanup used for training is verified.
            # An unverified cleanup must block result upload and finish.
            self._terminate_active(strict=True)
            self._assert_active(monitor)
            log_offset = self._forward_log_delta(
                lease,
                runtime_log,
                log_offset,
            )
            convert_log = job_dir / "convert.log"
            self._forward_log_delta(lease, convert_log, 0)
            if launched.process.returncode != 0:
                failed_job = self._read_job(job_file)
                if (
                    target == "rockchip"
                    and str(failed_job.get("error_code") or "") == "RKNN_ONNX_DEPENDENCY_INCOMPATIBLE"
                ):
                    raise AgentConversionRuntimeError(
                        "RKNN_ONNX_DEPENDENCY_INCOMPATIBLE: "
                        + str(failed_job.get("error") or "ONNX 依赖不兼容")
                        + " "
                        + str(failed_job.get("solution") or "")
                    )
                tail = runtime_log.read_text(
                    encoding="utf-8",
                    errors="ignore",
                )[-4000:]
                raise AgentConversionRuntimeError(
                    tail
                    or f"conversion worker exited with code {launched.process.returncode}"
                )
            job = self._read_job(job_file)
            if target == "onnx":
                output_path = self._verified_onnx(job_dir, job)
            else:
                params = payload.get("params")
                raw_chip = (
                    str(params.get("chip") or "").strip().lower()
                    if isinstance(params, Mapping)
                    else ""
                )
                output_path = self._verified_rknn(
                    job_dir, job, rknn_platform_code(raw_chip) or raw_chip
                )

            self._heartbeat(
                monitor,
                progress=83,
                stage="REMOTE_CONVERSION_VERIFYING_RESULT",
                current_item=output_path.name,
            )
            size_bytes, output_sha = _sha256_file(output_path)
            prepared = self.client.prepare_result_upload(
                lease,
                sha256=output_sha,
                size_bytes=size_bytes,
            )
            if (
                str(prepared.get("sha256") or "") != output_sha
                or int(prepared.get("size_bytes") or 0) != size_bytes
            ):
                raise AgentConversionRuntimeError(
                    "control plane changed conversion result evidence"
                )

            self._heartbeat(
                monitor,
                progress=91,
                stage="REMOTE_CONVERSION_UPLOADING_RESULT",
                current_item=output_path.name,
            )
            if not bool(prepared.get("already_uploaded")):
                upload = prepared.get("upload")
                if not isinstance(upload, Mapping):
                    raise AgentConversionRuntimeError(
                        "control plane returned no conversion result upload contract"
                    )
                try:
                    self._upload_result(
                        upload,
                        output_path,
                        monitor,
                        size_bytes=size_bytes,
                        sha256=output_sha,
                    )
                except AgentConversionRuntimeError:
                    self._assert_active(monitor)
                    recovered = self.client.prepare_result_upload(
                        lease,
                        sha256=output_sha,
                        size_bytes=size_bytes,
                    )
                    if not bool(recovered.get("already_uploaded")):
                        retry = recovered.get("upload")
                        if not isinstance(retry, Mapping):
                            raise
                        self._upload_result(
                            retry,
                            output_path,
                            monitor,
                            size_bytes=size_bytes,
                            sha256=output_sha,
                        )

            self._heartbeat(
                monitor,
                progress=97,
                stage="REMOTE_CONVERSION_CONFIRMING_RESULT",
                current_item=output_path.name,
            )
            runtime_result = {
                "ok": True,
                "engine": "onnxruntime" if target == "onnx" else "rknn-toolkit2",
                "model": output_path.name,
                "note": "runtime_verified" if target == "onnx" else "converted_unverified",
                "target": target,
            }
            if target == "rockchip":
                params = payload.get("params")
                raw_chip = (
                    str(params.get("chip") or "").strip().lower()
                    if isinstance(params, Mapping)
                    else ""
                )
                runtime_result["chip"] = rknn_platform_code(raw_chip) or raw_chip
            if isinstance(job.get("execution_evidence"), Mapping) and job["execution_evidence"]:
                runtime_result["execution_evidence"] = dict(job["execution_evidence"])
            confirmed = self.client.confirm_result_upload(
                lease,
                runtime_result=runtime_result,
            )
            if not bool(confirmed.get("confirmed")):
                raise AgentConversionRuntimeError(
                    "control plane did not confirm conversion result"
                )
            result_ref = str(confirmed.get("result_ref") or "")
            if not result_ref:
                raise AgentConversionRuntimeError(
                    "confirmed conversion result has no result_ref"
                )
            result_committed = True

            terminal_status = (
                "SUCCEEDED"
                if target == "onnx"
                else "BLOCKED_BY_HARDWARE"
            )
            self.client.begin_finalization(lease)
            # The finished result is already committed centrally: a lost or
            # unconfirmed response may never be re-published as FAILED, so this
            # path fences instead of falling through to the generic failure.
            try:
                finish_body = self.client.finish(
                    lease, terminal_status, result_ref=result_ref,
                )
            except (NodeExecutorHTTPError, OSError, requests.RequestException):
                finish_body = None
            if not self._verified_settlement(lease, terminal_status, finish_body):
                raise RemoteExecutionFenced(
                    "control plane did not confirm the conversion terminal state "
                    "for the current execution"
                )
            self._confirm_stop_cleanup(lease)
            return AgentConversionOutcome(
                lease.task_id,
                lease.generation,
                terminal_status,
                result_ref=result_ref,
            )
        except InterruptedError as error:
            self._terminate_active(strict=True)
            if result_committed:
                raise RemoteExecutionFenced(
                    "the conversion result is committed centrally; a cancellation "
                    "must not overwrite it"
                ) from error
            self._append_log(
                lease,
                f"[agent] conversion cancelled: {error}\n",
            )
            cancelled = self._finish_best_effort(
                lease,
                "CANCELLED",
                error=str(error),
            )
            if cancelled is None:
                # The control plane did not confirm the cancellation: keep the
                # durable identity and do not report a terminal outcome.
                raise RemoteExecutionFenced(
                    "control plane did not confirm the conversion cancellation"
                ) from error
            return AgentConversionOutcome(
                lease.task_id,
                lease.generation,
                "CANCELLED",
                error=str(error),
            )
        except RemoteExecutionFenced:
            self._terminate_active(strict=True)
            raise
        except Exception as error:
            self._terminate_active(strict=True)
            if result_committed:
                raise RemoteExecutionFenced(
                    "the conversion result is committed centrally; no other "
                    "terminal state may overwrite it"
                ) from error
            try:
                self._assert_active(monitor)
            except InterruptedError as cancelled:
                message = str(cancelled)
                self._append_log(
                    lease,
                    f"[agent] conversion cancelled: {message}\n",
                )
                if self._finish_best_effort(
                    lease,
                    "CANCELLED",
                    error=message,
                ) is None:
                    # Never report CANCELLED locally when the control plane did
                    # not confirm it; the durable identity is retained instead.
                    raise RemoteExecutionFenced(
                        "control plane did not confirm the conversion cancellation"
                    ) from cancelled
                return AgentConversionOutcome(
                    lease.task_id,
                    lease.generation,
                    "CANCELLED",
                    error=message,
                )
            except RemoteExecutionFenced:
                raise
            message = f"{type(error).__name__}: {error}"
            self._append_log(
                lease,
                f"[agent] conversion failed: {message}\n",
            )
            finished = self._finish_best_effort(
                lease,
                "FAILED",
                error=message,
            )
            if finished is None:
                raise RemoteExecutionFenced(
                    "could not publish FAILED terminal state for current conversion execution"
                ) from error
            return AgentConversionOutcome(
                lease.task_id,
                lease.generation,
                "FAILED",
                error=message,
            )
        finally:
            # Cleanup diagnostics must never replace the business outcome.
            try:
                monitor.stop()
                _lease, identity = self._active_process()
                if identity is None and self.workdirs.read_process_launch_intent(lease) is None:
                    # Never delete a workdir that still holds recovery evidence.
                    evidence_free = (
                        self.workdirs.read_process_identity(lease) is None
                        and not self.workdirs.read_stop_evidence_present(
                            lease.task_id, lease.generation)
                    )
                    if evidence_free:
                        self.workdirs.cleanup(lease)
            except (OSError, ValueError):
                # An unsettled attempt keeps its evidence for the next
                # reconciliation; the conversion result is already final.
                pass


__all__ = [
    "AgentConversionOutcome",
    "AgentConversionRunner",
    "AgentConversionRuntimeError",
]
