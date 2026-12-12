"""Agent-side portable Ultralytics TRAINING runner.

The runner is deliberately database-free. It consumes only the fenced HTTP
execution lease payload, task-local files and short-lived object-storage URLs.
It reuses the platform's train_worker.py so local and remote training share one
training implementation and one artifact-verification contract.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping
from types import SimpleNamespace
from urllib.parse import urlparse

import requests

from .node_agent_settlement import (
    TERMINAL_TASK_STATUSES,
    recover_and_verify,
    settlement_of,
    no_launch_evidence,
    canonical_digest,
    resource_wait_receipt_error,
    strict_int,
)
from .node_agent_supervisor_gate import (
    assert_direct_remote_launch_permitted,
    SupervisorExecutionBoundaryRequired,
    SupervisorExecutionBoundaryInvalid,
)
from .node_agent_executor_runtime import (
    AgentExecutionWorkdir,
    ExecutionLeaseMonitor,
    NodeExecutorHTTPError,
    RemoteExecutionFenced,
    RemoteExecutionLease,
)
from .remote_training_results import create_training_result_archive
from .remote_training_transport import (
    RemoteTrainingTransportError,
    extract_training_bundle_archive,
)
from .resource_discovery import OFFICIAL_DOWNLOADABLE_MODELS
from .task_runtime.process_control import (
    ProcessController,
    ProcessIdentity,
    launch_process,
)
from .training_devices import normalize_training_device
from .training_precision import TrainingPrecisionError, normalize_training_precision


_TRANSFER_CHUNK_BYTES = 1024 * 1024
_MAX_REMOTE_LOG_FORWARD_BYTES = 60 * 1024
_MAX_PROGRESS_HEARTBEAT_SECONDS = 1.0
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


_SETTLED_TASK_STATUSES = TERMINAL_TASK_STATUSES

class AgentTrainingRuntimeError(RuntimeError):
    pass


@dataclass(frozen=True)
class AgentTrainingOutcome:
    task_id: str
    generation: int
    status: str
    result_ref: str = ""
    error: str = ""
    resource_wait_receipt: dict | None = None


class _MonitoredUploadBody:
    def __init__(
        self,
        path: Path,
        assert_active: Callable[[], None],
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
                    raise AgentTrainingRuntimeError(
                        "training result changed while uploading"
                    )
                yield chunk
        if sent != self.size_bytes:
            raise AgentTrainingRuntimeError(
                "training result size changed while uploading"
            )


def _absolute_http_url(value: object, field: str) -> str:
    url = str(value or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise AgentTrainingRuntimeError(f"{field} must be an absolute http(s) URL")
    if parsed.username or parsed.password:
        raise AgentTrainingRuntimeError(f"{field} must not contain userinfo")
    return url


def _safe_filename(value: object, fallback: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        raw = fallback
    if (
        "/" in raw
        or "\\" in raw
        or raw in {".", ".."}
        or Path(raw).name != raw
    ):
        raise AgentTrainingRuntimeError("portable file_name must be a basename")
    return raw[:240]


def _expected_evidence(contract: Mapping[str, Any]) -> tuple[int, str]:
    try:
        size = int(contract.get("size_bytes"))
    except (TypeError, ValueError) as error:
        raise AgentTrainingRuntimeError("download size_bytes is invalid") from error
    digest = str(contract.get("sha256") or "").strip().lower()
    if size <= 0 or not _SHA256.fullmatch(digest):
        raise AgentTrainingRuntimeError("download content evidence is incomplete")
    return size, digest


def _sha256_file(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(_TRANSFER_CHUNK_BYTES), b""):
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


def _read_json(path: Path, default: Any) -> Any:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default
    return value


def _sealed_initialization_receipt(path: Path, generation: int) -> dict | None:
    """Bind this attempt's receipt to the remote generation it will travel with.

    The worker writes the receipt; the Agent owns the transport identity, so it
    adds ``execution_generation`` and re-seals the digest with the same formal
    digest owner (no second receipt algorithm). A node that never initialized has
    no file and contributes nothing - never a synthesized receipt.
    """
    receipt = _read_json(path, None)
    if not isinstance(receipt, dict) or not receipt:
        return None
    from .training_transfer_plan import receipt_digest

    sealed = dict(receipt)
    sealed["execution_generation"] = int(generation)
    sealed["receipt_digest"] = receipt_digest(sealed)
    return sealed


def _tail_log_text(path: Path, *, max_chars: int = 6000) -> str:
    """Read only a bounded UTF-8 suffix from a potentially large runtime log."""
    try:
        size = int(path.stat().st_size)
        if size <= 0:
            return ""
        max_chars = max(1, int(max_chars))
        max_bytes = max(4096, max_chars * 4 + 4)
        start = max(0, size - max_bytes)
        with path.open("rb") as stream:
            stream.seek(start)
            raw = stream.read(max_bytes)
        return raw.decode("utf-8", errors="replace")[-max_chars:].strip()
    except (OSError, ValueError):
        return ""


def _atomic_write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
    )
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as stream:
            descriptor = -1
            json.dump(dict(value), stream, ensure_ascii=False, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        temporary.unlink(missing_ok=True)


def _primitive(value: object, default: Any) -> Any:
    if value is None:
        return default
    return value if isinstance(value, (str, int, float, bool)) else default


class AgentTrainingRunner:
    def __init__(
        self,
        client,
        workdirs: AgentExecutionWorkdir,
        *,
        runtime_root: str | Path,
        ultralytics_python: str | Path | None = None,
        transfer_session: requests.Session | None = None,
        heartbeat_interval: float = 5.0,
        transfer_timeout: float = 600.0,
        process_poll_interval: float = 0.2,
        resource_resolver=None,
        mother_model_install_dir: str | Path | None = None,
        recovery_coordinator=None,
        on_process_started=None,
        require_stop_proof: bool = False,
    ) -> None:
        self.client = client
        self.workdirs = workdirs
        self.runtime_root = Path(runtime_root).expanduser().resolve()
        self.ultralytics_python = Path(
            ultralytics_python or sys.executable
        ).expanduser().resolve()
        self.transfer_session = transfer_session or requests.Session()
        self.heartbeat_interval = max(1.0, float(heartbeat_interval))
        self.transfer_timeout = max(30.0, float(transfer_timeout))
        self.process_poll_interval = max(0.05, float(process_poll_interval))
        self.resource_resolver = resource_resolver or self._resolve_resource_contract_subprocess
        self.mother_model_install_dir = (
            Path(mother_model_install_dir).expanduser()
            if mother_model_install_dir and str(mother_model_install_dir).strip()
            else None
        )
        self.controller = ProcessController()
        self._identity_lock = threading.Lock()
        self._active_identity: ProcessIdentity | None = None
        self._active_lease: RemoteExecutionLease | None = None
        self._shutdown_event = threading.Event()
        self._recovery_error = ""
        self._shutdown_error = ""
        self._recovery_coordinator = recovery_coordinator
        self._on_process_started = on_process_started
        self._require_stop_proof = bool(require_stop_proof)
        self._resource_wait_pending = False
        self._launch_boundary_entered = False
        self._last_process_identity = None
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

    def _set_active_process(
        self,
        lease: RemoteExecutionLease,
        identity: ProcessIdentity,
    ) -> None:
        with self._identity_lock:
            self._active_lease = lease
            self._active_identity = identity
            self._last_process_identity = identity

    def _publish_active_process(self, identity: ProcessIdentity) -> None:
        callback = self._on_process_started
        if callable(callback):
            callback(identity)

    def _register_start_identity(self, lease: RemoteExecutionLease, identity: ProcessIdentity) -> None:
        if not self._require_stop_proof:
            return
        self.client.record_start_identity(
            lease,
            {
                "pid": int(identity.pid),
                "create_time": float(identity.create_time),
                "command_hash": str(identity.command_hash),
            },
        )

    def _clear_active_process(self) -> None:
        with self._identity_lock:
            self._active_lease = None
            self._active_identity = None

    def _active_process(
        self,
    ) -> tuple[RemoteExecutionLease | None, ProcessIdentity | None]:
        with self._identity_lock:
            return self._active_lease, self._active_identity

    def _recover_persisted_processes(self) -> bool:
        if self._recovery_coordinator is not None:
            # One node-level coordinator owns the recovery scan. Runners only
            # consume its verdict; they must not independently terminate shared
            # persisted process records.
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
                f"persisted training process identity is unsafe or unreadable: {error}"
            )
            return False
        if os.name == "nt" and records:
            # CREATE_NEW_PROCESS_GROUP is not a Windows Job Object. After a
            # Node Agent restart we no longer own the original child handles,
            # and a departed leader PID does not prove SDK/DataLoader children
            # exited. Never erase the persisted identity or admit a new task
            # without a durable OS job boundary and verified cleanup.
            self._recovery_error = (
                "Windows training recovery lacks Job Object descendant stop proof; "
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
                    "stale training process cleanup could not be verified: "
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
                        "training execution is not centrally settled; the original "
                        f"process identity is retained: {problem}"
                    )
                    return False
            try:
                # Settled: the trusted-stop witness goes before the unique
                # ProcessIdentity so an interruption keeps the recovery witness.
                self.workdirs.clear_stop_evidence(
                    str(record["task_id"]), int(record["generation"]),
                )
                self.workdirs.clear_process_identity_record(
                    str(record["task_id"]),
                    int(record["generation"]),
                )
            except (OSError, ValueError) as error:
                self._recovery_error = (
                    "stale training process identity cleanup could not be persisted: "
                    f"{type(error).__name__}: {error}"
                )
                return False
            recovered_lease = SimpleNamespace(task_id=str(record["task_id"]), generation=int(record["generation"]))
            try:
                recovered_dir = self.workdirs.path_for(recovered_lease)
            except (OSError, ValueError) as error:
                self._recovery_error = f"recovered training workspace is unsafe or unreadable: {type(error).__name__}"
                return False
            execution = _read_json(recovered_dir / "execution.json", {})
            if not isinstance(execution, dict):
                self._recovery_error = "recovered training execution metadata is invalid"
                return False
            if execution.get("kind") == "TRAINING":
                self._cleanup_training_workdir(recovered_lease, trainer_started=True, committed=False)
        self._recovery_error = ""
        return True

    def _record_execution_failure(self, lease, outcome: str, error: BaseException) -> None:
        """Persist bounded, secret-free evidence of why this execution stopped.

        Without it an operator sees a dead worker, a cleared ProcessIdentity and
        a released workspace with nothing explaining which guard fired. Only
        codes and the exception message are recorded; no lease token, no Node
        token, no credential material.
        """
        try:
            workdir = self.workdirs.path_for(lease)
        except (OSError, ValueError):
            return
        record = {
            "task_id": str(lease.task_id),
            "generation": int(lease.generation),
            "outcome": str(outcome),
            "error_type": type(error).__name__,
            "error": str(error)[:1500],
            "recovery_error": str(self._recovery_error or "")[:600],
            "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        try:
            self.workdirs._atomic_write_json(workdir / "execution-error.json", record)
        except (OSError, ValueError):
            pass  # Diagnostics must never mask the real failure.

    def _cleanup_training_workdir(self, lease, *, trainer_started, committed, model_evidence=None):
        """Process death is proven by the caller; retain uncommitted recovery evidence."""
        from .training_workspace_lifecycle import TrainingWorkspaceLifecycle
        try:
            workdir = self.workdirs.path_for(lease)
        except (OSError, ValueError):
            return  # No safe audit path; never mask an already committed result.
        receipt = workdir / "workspace-cleanup.json"
        try:
            # Reject links, shared hardlinks and special files before any removal.
            TrainingWorkspaceLifecycle._tree_bytes(workdir)
            checkpoints = [path for path in workdir.rglob("*")
                           if path.suffix.lower() == ".pt" and "input" not in path.relative_to(workdir).parts[:1]]
            unarchived = []
            if committed:
                archived = {(item["size_bytes"], item["sha256"]) for item in model_evidence or ()
                            if isinstance(item, Mapping) and type(item.get("size_bytes")) is int
                            and item["size_bytes"] > 0 and isinstance(item.get("sha256"), str)
                            and re.fullmatch(r"[0-9a-f]{64}", item["sha256"])}
                sizes = {size for size, _digest in archived}
                for path in checkpoints:
                    try:
                        if path.stat().st_size in sizes and _sha256_file(path) in archived:
                            continue
                    except (OSError, ValueError):
                        pass  # Unreadable weights remain unverified and retained.
                    unarchived.append(path.relative_to(workdir).as_posix())
                if not unarchived:
                    self.workdirs.cleanup(lease)
                    return
            elif not trainer_started and not checkpoints:
                self.workdirs.cleanup(lease)
                return
            if checkpoints and not committed:
                self.workdirs._atomic_write_json(receipt, {
                    "task_id": lease.task_id, "generation": lease.generation,
                    "status": "retained", "blockers": ["RECOVERY_DEPENDENCY"],
                    "physical_space_released": None,
                })
                return
            source, detached = workdir / "input", workdir / ".input-reclaim"
            if source.exists():
                if detached.exists():
                    raise OSError("previous input cleanup pending")
                os.replace(source, detached)
            size = TrainingWorkspaceLifecycle._tree_bytes(detached)
            if detached.exists():
                shutil.rmtree(detached)
            # Failure logs, config, result files and execution lineage stay intact.
            self.workdirs._atomic_write_json(receipt, {
                "task_id": lease.task_id, "generation": lease.generation,
                "status": "deleted", "scope": "agent_input_only",
                "deleted_logical_bytes": size, "physical_space_released": None,
                **({"blockers": ["UNARCHIVED_CHECKPOINT"],
                    "retained_checkpoint_refs": unarchived} if unarchived else {}),
            })
        except (OSError, ValueError):
            # Cleanup must never turn a confirmed training result into failure.
            try:
                self.workdirs._atomic_write_json(receipt, {
                    "task_id": lease.task_id, "generation": lease.generation,
                    "status": "retryable", "blockers": ["CLEANUP_UNVERIFIED"],
                    "physical_space_released": None,
                })
            except OSError:
                pass  # Retain files when even the local audit write is unavailable.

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
            return "original training process identity is unavailable"
        _status, error = settlement_of(
            self.client,
            record,
            node_id=self._node_id(),
            expected_status=expected,
        )
        return error

    def _central_settlement(self, lease) -> bool:
        """Whether the control plane already settled this exact execution."""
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
        """Record a verified local stop without discarding the original identity.

        The durable ProcessIdentity is the only local witness that a specific
        PID/create_time existed. Deleting it before the control plane confirms
        the stop proof leaves the task RUNNING with its GPU Hold HELD and no
        evidence that could ever prove otherwise, so the verified stop is
        recorded *next to* the identity and the identity is cleared only after
        an authoritative central answer.
        """
        try:
            workdir = self.workdirs.path_for(lease)
            assignment_generation, gpu_uuid = self._assignment_identity(lease)
        except (OSError, ValueError, AttributeError, TypeError):
            return False
        record = {
            "task_id": str(lease.task_id),
            "execution_attempt": int(lease.generation),
            "assignment_generation": int(assignment_generation or 0),
            "gpu_uuid": str(gpu_uuid or ""),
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
                workdir / "process-stop-verified.json", record
            )
        except (OSError, ValueError):
            # Never mask the stop result with a diagnostics failure - but never
            # report the stop as persisted either.
            return False
        return True

    def _confirm_stop_cleanup(self, lease) -> None:
        """Drop the local recovery evidence now that the control plane agrees.

        Only callers holding an authoritative terminal answer may remove it;
        clearing it earlier destroys the only evidence a restart needs. The
        trusted-stop witness is removed before the ProcessIdentity so that an
        interruption leaves the unique recovery witness behind.
        """
        try:
            self.workdirs.clear_stop_evidence(str(lease.task_id), int(lease.generation))
        except (OSError, ValueError) as error:
            self._recovery_error = (
                "training stop evidence cleanup could not be persisted: "
                f"{type(error).__name__}: {error}"
            )
            return
        try:
            self.workdirs.clear_process_identity(lease)
        except (OSError, ValueError) as error:
            self._recovery_error = (
                "training process identity cleanup could not be persisted: "
                f"{type(error).__name__}: {error}"
            )

    def _terminate_active(self, *, strict: bool = False, graceful: bool = False) -> bool:
        lease, identity = self._active_process()
        if identity is None:
            return True
        try:
            self.controller.terminate_tree(identity, timeout=8.0)
        except ProcessLookupError:
            pass
        except PermissionError as error:
            self._recovery_error = (
                "training process cleanup could not be verified: "
                f"{type(error).__name__}: {error}"
            )
            if strict:
                raise RemoteExecutionFenced(self._recovery_error) from error
            return False
        if lease is not None:
            persisted = self._persist_stop_evidence(
                lease, identity, reason="graceful_shutdown" if graceful else "terminate_active"
            )
            if graceful:
                # Only release the unique recovery witness once the stop proof is
                # durably written, accepted by the control plane AND the
                # execution is actually settled; otherwise keep the identity so
                # a restart can still prove what happened.
                confirmed = False
                try:
                    confirmed = self._submit_stop_proof(lease)
                except Exception as error:  # best effort: never block shutdown
                    self._shutdown_error = (
                        "graceful shutdown could not confirm the stop proof: "
                        f"{type(error).__name__}: {error}"
                    )
                else:
                    if not confirmed:
                        self._shutdown_error = (
                            "stop proof was not confirmed by the control plane; "
                            "the original process identity is retained"
                        )
                if not persisted:
                    self._shutdown_error = (
                        "the verified local stop could not be persisted; the original "
                        "process identity is retained"
                    )
                elif confirmed and not self._shutdown_error and self._central_settlement(lease):
                    self._confirm_stop_cleanup(lease)
                elif confirmed and not self._shutdown_error:
                    self._shutdown_error = (
                        "the control plane accepted the stop proof but has not "
                        "settled the execution; the original process identity is retained"
                    )
            elif not persisted:
                self._shutdown_error = (
                    "the verified local stop could not be persisted; the original "
                    "process identity is retained"
                )
        self._clear_active_process()
        return True

    def request_shutdown(self) -> None:
        self._shutdown_event.set()
        self._terminate_active(graceful=True)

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
        resource_resolution: Mapping[str, Any] | None = None,
        runtime_resources: Mapping[str, Any] | None = None,
    ) -> None:
        monitor.beat(
            progress=max(0.0, min(100.0, float(progress))),
            stage=str(stage),
            current_item=current_item or None,
            resource_resolution=resource_resolution,
            runtime_resources=runtime_resources,
        )
        self._assert_active(monitor)

    def _append_log(self, lease: RemoteExecutionLease, text: str) -> None:
        value = str(text or "")
        if not value:
            return
        encoded = value.encode("utf-8", errors="replace")
        if len(encoded) > _MAX_REMOTE_LOG_FORWARD_BYTES:
            encoded = encoded[-_MAX_REMOTE_LOG_FORWARD_BYTES:]
            value = encoded.decode("utf-8", errors="replace")
        try:
            self.client.append_log(lease, value)
        except Exception:
            # Execution ownership is fenced by heartbeat, not log delivery.
            pass

    def _forward_log_delta(
        self,
        lease: RemoteExecutionLease,
        path: Path,
        offset: int,
        *,
        max_chunks: int = 4,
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
                for _ in range(max(1, int(max_chunks))):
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
        *, source_response_factory=None,
    ) -> Path:
        if source_response_factory is None and str(contract.get("method") or "GET").upper() != "GET":
            raise AgentTrainingRuntimeError("portable download method must be GET")
        url = (_absolute_http_url(contract.get("url"), "download.url")
            if source_response_factory is None else None)
        headers = contract.get("headers")
        if headers is None:
            headers = {}
        if not isinstance(headers, Mapping):
            raise AgentTrainingRuntimeError("download headers must be an object")
        expected_size, expected_sha = _expected_evidence(contract)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_name(f".{destination.name}.download")
        temporary.unlink(missing_ok=True)
        try:
            response = (source_response_factory() if source_response_factory is not None else self.transfer_session.get(
                url,
                headers={str(key): str(value) for key, value in headers.items()},
                stream=True,
                timeout=self.transfer_timeout,
                allow_redirects=False,
            ))
        except requests.RequestException as error:
            raise AgentTrainingRuntimeError(
                f"portable download failed: {type(error).__name__}: {error}"
            ) from error
        try:
            if not (200 <= int(response.status_code) < 300):
                raise AgentTrainingRuntimeError(
                    f"portable download returned HTTP {response.status_code}"
                )
            digest = hashlib.sha256()
            written = 0
            with temporary.open("xb") as stream:
                for chunk in response.iter_content(chunk_size=_TRANSFER_CHUNK_BYTES):
                    self._assert_active(monitor)
                    if not chunk:
                        continue
                    written += len(chunk)
                    if written > expected_size:
                        raise AgentTrainingRuntimeError(
                            "download exceeded expected size"
                        )
                    digest.update(chunk)
                    stream.write(chunk)
                stream.flush()
                os.fsync(stream.fileno())
            if written != expected_size:
                raise AgentTrainingRuntimeError(
                    "download size does not match durable evidence"
                )
            if digest.hexdigest() != expected_sha:
                raise AgentTrainingRuntimeError(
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

    def _materialize_indexed_inputs(self, lease, workdir, monitor):
        from .training_tasks import materialize_portable_dataset, resolve_remote_training_bundle, resolve_training_input_freeze
        from .training_splits import SplitRequest
        self._assert_active(monitor)
        body = self.client.training_inputs_manifest(lease)
        self._assert_active(monitor)
        frozen = body.get("freeze")
        inputs = lease.payload["inputs"]
        if (not isinstance(frozen, Mapping) or inputs.get("type") != "frozen-manifest-v1"
                or frozen.get("source_input_freeze_id") != inputs.get("input_freeze_id")):
            raise AgentTrainingRuntimeError("frozen input origin identity changed")
        split = frozen.get("split") or {}
        request = SplitRequest.from_payload(split, mode_key="mode")
        rows, _schema, _manifest, snapshot = resolve_training_input_freeze(
            frozen, request, seed=split["seed"], supplement_candidate_set=body.get("supplement_candidate_set"),
        )
        if (snapshot["snapshot_id"] != lease.payload["snapshot_id"]
                or snapshot["dataset_revision_id"] != lease.payload["dataset_revision_id"]):
            raise AgentTrainingRuntimeError("frozen dataset identity changed")
        if (lease.payload.get("counts") != snapshot.get("counts")
                or int(lease.payload.get("dataset_bytes") or 0) != sum(int(row["size_bytes"]) for row in rows)):
            raise AgentTrainingRuntimeError("frozen dataset budget/counts changed")
        # One bounded download buffer, not a complete second source dataset.
        buffer = workdir / "input" / "source-image"
        def materialize(row):
            self._assert_active(monitor)
            return self._download({"size_bytes": row["size_bytes"], "sha256": row["content_sha256"]},
                buffer, monitor, source_response_factory=lambda: self.client.open_training_source(lease, row["id"]))
        def progress(done, total, _item):
            augmented=bool(_item.get('augmentation'))
            self._heartbeat(monitor, progress=(11 + 2 * done / max(1,total)) if augmented else 2 + 9 * done / max(1, total),
                stage="REMOTE_TRAINING_AUGMENTING" if augmented else "REMOTE_TRAINING_PREPARING_INPUTS", current_item=("生成跨设备增强图片 " if augmented else "已校验训练素材 ")+f"{done}/{total}")
        try:
            bundle = materialize_portable_dataset(workdir / "input", snapshot, rows,
                materialize, defer_source_reads=True, progress=progress)
            return resolve_remote_training_bundle(bundle / "manifest.json")
        finally:
            buffer.unlink(missing_ok=True)

    def _model_argument(
        self,
        payload: Mapping[str, Any],
        workdir: Path,
        monitor: ExecutionLeaseMonitor,
    ) -> str:
        model = payload.get("model")
        if not isinstance(model, Mapping):
            raise AgentTrainingRuntimeError(
                "portable training model contract is missing"
            )
        model_type = str(model.get("type") or "").strip()
        if model_type == "official":
            reference = str(model.get("reference") or "").strip()
            canonical = next(
                (
                    item
                    for item in OFFICIAL_DOWNLOADABLE_MODELS
                    if str(item).casefold() == reference.casefold()
                ),
                None,
            )
            if (
                canonical is None
                or Path(reference).is_absolute()
                or "/" in reference
                or "\\" in reference
            ):
                raise AgentTrainingRuntimeError(
                    "official training model reference is not allow-listed"
                )
            return str(canonical)
        if model_type != "object":
            raise AgentTrainingRuntimeError(
                "portable training model type is unsupported"
            )
        download = model.get("download")
        if not isinstance(download, Mapping):
            raise AgentTrainingRuntimeError(
                "portable training model download contract is missing"
            )
        file_name = _safe_filename(download.get("file_name"), "base-model.pt")
        if Path(file_name).suffix.lower() != ".pt":
            raise AgentTrainingRuntimeError(
                "portable Ultralytics base model must be a .pt file"
            )
        cached = self._copy_verified_installed_model(download, workdir, monitor)
        if cached is not None:
            self._heartbeat(
                monitor,
                progress=12,
                stage="REMOTE_TRAINING_MODEL_CACHE_VERIFIED",
                current_item="已校验本节点母模型 SHA256，复用已安装权重",
            )
            return str(cached)
        return str(
            self._download(
                download,
                workdir / "input" / "model" / file_name,
                monitor,
            )
        )

    def _copy_verified_installed_model(
        self,
        download: Mapping[str, Any],
        workdir: Path,
        monitor: ExecutionLeaseMonitor,
    ) -> Path | None:
        """Reuse only the Agent's own content-addressed install, never a user path.

        Keep a task-local copy so another installation/process cannot mutate the
        model during a long training run. Invalid or missing cache is a miss;
        the existing verified object-store download remains authoritative.
        """
        root = self.mother_model_install_dir
        if root is None or root.is_symlink() or not root.is_dir():
            return None
        expected_size, sha = _expected_evidence(download)
        source = root / f"managed-{sha}.pt"
        if source.is_symlink() or not source.is_file():
            return None
        destination = workdir / "input" / "model" / f"managed-{sha}.pt"
        temporary = destination.with_name(f".{destination.name}.copy")
        try:
            if source.stat().st_size != expected_size:
                return None
            destination.parent.mkdir(parents=True, exist_ok=True)
            # Task workspace is exclusively owned by this lease/generation.
            temporary.unlink(missing_ok=True)
            digest = hashlib.sha256()
            copied = 0
            with source.open("rb") as reader, temporary.open("xb") as writer:
                for chunk in iter(lambda: reader.read(_TRANSFER_CHUNK_BYTES), b""):
                    self._assert_active(monitor)
                    copied += len(chunk)
                    if copied > expected_size:
                        return None
                    digest.update(chunk)
                    writer.write(chunk)
                writer.flush()
                os.fsync(writer.fileno())
            if copied != expected_size or digest.hexdigest() != sha:
                return None
            self._assert_active(monitor)
            os.replace(temporary, destination)
            return destination
        except (OSError, ValueError):
            return None
        finally:
            temporary.unlink(missing_ok=True)

    @staticmethod
    def _parameter(payload: Mapping[str, Any], key: str, default: Any) -> Any:
        params = payload.get("params")
        if not isinstance(params, Mapping):
            return default
        return _primitive(params.get(key), default)

    def _resolve_resource_contract_subprocess(
        self,
        request: Mapping[str, Any],
        context: Mapping[str, Any],
        model_argument: str,
        output_path: Path,
    ) -> dict[str, Any]:
        """Run the canonical resolver in the same Python environment as Ultralytics."""
        output_path = Path(output_path)
        request_path = output_path.with_name("resource-request.json")
        context_path = output_path.with_name("resource-context.json")
        _atomic_write_json(request_path, dict(request))
        _atomic_write_json(context_path, dict(context))
        command = [
            str(self.ultralytics_python),
            "-m",
            "platform_core.training_metrics",
            "--request",
            str(request_path),
            "--context",
            str(context_path),
            "--model",
            str(model_argument),
            "--output",
            str(output_path),
        ]
        env = {
            **os.environ,
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
        }
        gpu_uuid = str(context.get("gpu_uuid") or "").strip()
        if gpu_uuid:
            # The resolver must never inspect a GPU outside this execution's
            # assignment. The trainer worker repeats the same UUID mask before
            # importing torch/ultralytics.
            env["CUDA_VISIBLE_DEVICES"] = gpu_uuid
        try:
            completed = subprocess.run(
                command,
                cwd=self.runtime_root,
                env=env,
                capture_output=True,
                text=True,
                timeout=self.transfer_timeout,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise AgentTrainingRuntimeError(
                f"RESOURCE_PREPARE_FAILED: {type(error).__name__}: {error}"
            ) from error
        if completed.returncode != 0:
            failure = _read_json(output_path, {})
            admission = failure.get("resource_admission") if isinstance(failure, dict) else None
            if isinstance(admission, dict):
                error = AgentTrainingRuntimeError(f"{admission.get('code')}: {admission.get('reason')}")
                error.resource_admission = admission
                raise error
            detail = (completed.stderr or completed.stdout or "resource resolver failed").strip()
            canonical_errors = re.findall(
                r"\b([A-Z][A-Z0-9_]{2,}):\s*([^\r\n]+)",
                detail,
            )
            if canonical_errors:
                code, message = canonical_errors[-1]
                raise AgentTrainingRuntimeError(
                    f"{code}: {message.strip()}"
                )
            raise AgentTrainingRuntimeError(
                "RESOURCE_PREPARE_FAILED: " + detail[-4000:]
            )
        resolved = _read_json(output_path, {})
        if not (
            isinstance(resolved, dict)
            and int(resolved.get("resolved_batch") or 0) > 0
            and int(
                resolved.get("resolved_workers")
                if resolved.get("resolved_workers") is not None else -1
            ) >= 0
            and str(resolved.get("resource_strategy") or "")
            == str(request.get("resource_strategy") or "auto")
        ):
            raise AgentTrainingRuntimeError(
                "RESOURCE_PREPARE_REQUIRED: remote resource contract is missing or invalid"
            )
        return dict(resolved)

    def _prepare_project(
        self,
        lease: RemoteExecutionLease,
        payload: Mapping[str, Any],
        workdir: Path,
        *,
        data_yaml: Path,
        model_argument: str,
    ) -> tuple[Path, Path, Path, list[str]]:
        if not self.ultralytics_python.is_file():
            raise AgentTrainingRuntimeError(
                "node-local Ultralytics Python runtime is unavailable"
            )
        worker = (self.runtime_root / "train_worker.py").resolve()
        if (
            not worker.is_file()
            or worker.is_symlink()
            or worker.parent != self.runtime_root
        ):
            raise AgentTrainingRuntimeError(
                "node-local train_worker.py is unavailable"
            )

        selected_device = normalize_training_device(
            payload.get("selected_device") or ""
        )
        requested_device = normalize_training_device(
            payload.get("requested_device") or "auto"
        )
        if selected_device == "auto":
            raise AgentTrainingRuntimeError(
                "remote training requires a concrete selected device"
            )
        if requested_device != "auto" and requested_device != selected_device:
            raise AgentTrainingRuntimeError(
                "remote training requested/selected device mismatch"
            )
        gpu_policy = str(
            self._parameter(payload, "gpu_policy", "exclusive") or "exclusive"
        ).strip().lower()
        if gpu_policy not in {"auto", "exclusive"}:
            raise AgentTrainingRuntimeError(
                "remote training GPU policy is unsupported; shared GPU remains disabled"
            )
        try:
            precision = normalize_training_precision(
                self._parameter(payload, "precision", "auto")
            )
        except TrainingPrecisionError as error:
            raise AgentTrainingRuntimeError(str(error)) from error

        project = (workdir / "project").resolve()
        job_dir = project / "jobs" / lease.task_id
        for directory in (
            project,
            job_dir,
            project / "models",
            project / "runs",
        ):
            directory.mkdir(parents=True, exist_ok=True)

        selected_gpu = payload.get("selected_gpu")
        gpu = dict(selected_gpu) if isinstance(selected_gpu, Mapping) else {}
        if selected_device.startswith("cuda:") and not gpu:
            raise AgentTrainingRuntimeError(
                "CUDA training assignment is missing selected GPU evidence"
            )
        if gpu and str(gpu.get("id") or "") not in {"", selected_device}:
            raise AgentTrainingRuntimeError(
                "selected GPU identity does not match selected device"
            )

        download = ((payload.get("bundle") or {}).get("download"))
        try:
            dataset_bytes = max(
                0,
                int(
                    payload.get("dataset_bytes")
                    or (
                        download.get("uncompressed_size_bytes")
                        if isinstance(download, Mapping)
                        else 0
                    )
                    or 0
                ),
            )
        except (TypeError, ValueError) as error:
            raise AgentTrainingRuntimeError(
                "remote training dataset byte evidence is invalid"
            ) from error
        decoded_dataset_bytes = payload.get("decoded_dataset_bytes")
        if decoded_dataset_bytes is not None:
            try:
                decoded_dataset_bytes = max(0, int(decoded_dataset_bytes))
            except (TypeError, ValueError) as error:
                raise AgentTrainingRuntimeError(
                    "remote training decoded dataset byte evidence is invalid"
                ) from error
        counts = payload.get("counts")
        counts = counts if isinstance(counts, Mapping) else {}
        try:
            train_image_count = max(
                1,
                int(
                    counts.get("train")
                    or counts.get("training")
                    or counts.get("train_images")
                    or 1
                ),
            )
        except (TypeError, ValueError):
            train_image_count = 1
        try:
            concurrent_reservations = max(
                1, int(payload.get("concurrent_reservations") or 1)
            )
        except (TypeError, ValueError) as error:
            raise AgentTrainingRuntimeError(
                "remote training concurrent reservation evidence is invalid"
            ) from error
        resource_context = {
            "concurrent_reservations": concurrent_reservations,
            "dataset_bytes": dataset_bytes,
            "train_image_count": train_image_count,
            "decoded_dataset_bytes": decoded_dataset_bytes,
            "remote_cache_ready": True,
            "gpu_uuid": str(gpu.get("uuid") or "") or None,
            "gpu_name": str(gpu.get("name") or "") or None,
            "gpu_index": gpu.get("index"),
            "gpu_free_bytes": int(gpu.get("memory_free_bytes") or 0),
            "gpu_total_bytes": int(gpu.get("memory_total_bytes") or 0),
            "gpu_utilization_percent": (
                int(gpu.get("utilization_percent"))
                if gpu.get("utilization_percent") is not None
                else None
            ),
        }
        resource_context_path = job_dir / "resource-context.json"
        _atomic_write_json(resource_context_path, resource_context)

        epochs = max(1, int(self._parameter(payload, "epochs", 150)))
        imgsz = max(128, int(self._parameter(payload, "imgsz", 640)))
        batch = int(self._parameter(payload, "batch", 4))
        workers = max(0, int(self._parameter(payload, "workers", 0)))
        resource_request = {
            **{
                str(key): value
                for key, value in (payload.get("params") or {}).items()
                if value is None or isinstance(value, (str, int, float, bool))
            },
            "data": str(data_yaml),
            "device": selected_device,
            "batch": batch,
            "workers": workers,
            "cache": self._parameter(payload, "cache", False),
            "imgsz": imgsz,
            "resource_strategy": str(
                self._parameter(payload, "resource_strategy", "auto") or "auto"
            ),
            "resource_profile": str(
                self._parameter(payload, "resource_profile", "performance") or "performance"
            ),
            "gpu_policy": gpu_policy,
            "precision": precision,
        }
        resolved_resources = self.resource_resolver(
            resource_request,
            resource_context,
            model_argument,
            job_dir / "resolved-resources.json",
        )
        node_id = (
            str(lease.worker_id).split(":", 1)[1].strip()
            if str(lease.worker_id).startswith("agent:")
            else ""
        )
        resolved_precision = str(
            resolved_resources.get("resolved_precision") or ""
        ).strip().lower()
        if resolved_precision not in {"fp16", "fp32"}:
            raise AgentTrainingRuntimeError(
                "RESOURCE_PREPARE_REQUIRED: remote precision was not resolved before Trainer startup"
            )
        expected_gpu_uuid = str(resource_context.get("gpu_uuid") or "").strip()
        resolved_gpu_uuid = str(resolved_resources.get("gpu_uuid") or "").strip()
        if (
            expected_gpu_uuid
            and resolved_gpu_uuid
            and expected_gpu_uuid.lower().removeprefix("gpu-")
            != resolved_gpu_uuid.lower().removeprefix("gpu-")
        ):
            raise AgentTrainingRuntimeError(
                "GPU_IDENTITY_MISMATCH: resource resolution no longer matches assigned GPU"
            )
        if not node_id:
            raise AgentTrainingRuntimeError(
                "REMOTE_TRAINING_NODE_ID_MISSING: execution lease has no Agent node identity"
            )
        resolved_resources = {
            **dict(resolved_resources),
            "node_id": node_id,
            "execution_generation": int(lease.generation),
            "assigned_device": selected_device,
            "gpu_uuid": resolved_gpu_uuid or resource_context.get("gpu_uuid"),
            "gpu_name": resolved_resources.get("gpu_name") or resource_context.get("gpu_name"),
            "gpu_index": resource_context.get("gpu_index"),
            "gpu_free_bytes_at_assignment": resource_context.get("gpu_free_bytes"),
            "gpu_total_bytes_at_assignment": resource_context.get("gpu_total_bytes"),
            "gpu_utilization_percent_at_assignment": resource_context.get(
                "gpu_utilization_percent"
            ),
        }
        _atomic_write_json(
            job_dir / "resolved-resources.json",
            resolved_resources,
        )
        run_name = f"remote_{lease.task_id}_{lease.generation}"
        runtime_stop_policy = str(
            self._parameter(payload, "runtime_stop_policy", "target_only") or "target_only"
        ).strip().lower()
        if runtime_stop_policy != "target_only":
            raise AgentTrainingRuntimeError(
                "remote training runtime_stop_policy must be target_only"
            )
        if (
            bool(self._parameter(payload, "auto_supplement", False))
            or int(self._parameter(payload, "supplement_count", 0) or 0) > 0
            or bool(self._parameter(payload, "ai_intervention_enabled", False))
        ):
            raise AgentTrainingRuntimeError(
                "remote training auto-supplement/AI intervention is not portable yet"
            )

        _atomic_write_json(
            job_dir / "job.json",
            {
                "id": lease.task_id,
                "status": "running",
                "target": "remote",
                "framework": "ultralytics",
                "algorithm_id": str(payload.get("algorithm_id") or ""),
                "snapshot_id": str(payload.get("snapshot_id") or ""),
                "dataset_revision_id": str(payload.get("dataset_revision_id") or ""),
                "execution_generation": int(lease.generation),
                "requested_device": requested_device,
                "assigned_device": selected_device,
                "selected_gpu": gpu,
                "gpu_policy": gpu_policy,
                "precision": precision,
                "resolved_precision": resolved_precision,
                "concurrent_reservations": concurrent_reservations,
                "runtime_stop_policy": runtime_stop_policy,
                "requested_resources": {
                    "resource_strategy": resource_request["resource_strategy"],
                    "resource_profile": resource_request["resource_profile"],
                    "gpu_policy": gpu_policy,
                    "precision": precision,
                    "batch": batch,
                    "workers": workers,
                    "cache": resource_request["cache"],
                },
                "resolved_resources": resolved_resources,
                "quality_gate": {
                    "runtime_stop_policy": runtime_stop_policy,
                    "eval_interval": max(0, int(self._parameter(payload, "eval_interval", 0))),
                    "metric": str(self._parameter(payload, "eval_metric", "map50") or "map50"),
                    "continue_threshold": float(self._parameter(payload, "continue_threshold", 0.0)),
                    "stop_threshold": float(self._parameter(payload, "stop_threshold", 0.0)),
                    "stage_eval_samples": max(0, int(self._parameter(payload, "val_max_samples", 0))),
                },
                "total_epochs": epochs,
                "progress_percent": 0,
                "message": "Agent 已接收远程训练任务",
            },
        )

        # MM-TRANSFER: the frozen plan travels with the task payload; the Agent
        # writes it into this attempt's workdir and hands the worker a controlled
        # path. The worker re-verifies the digest and the source checkpoint.
        transfer_plan = None
        contract = payload.get("label_contract")
        candidate_plan = (
            contract.get("transfer_plan") if isinstance(contract, Mapping) else None
        )
        transfer_plan_path: Path | None = None
        if isinstance(candidate_plan, Mapping) and candidate_plan:
            from .training_transfer_plan import TransferPlanError, verify_plan

            try:
                transfer_plan = verify_plan(candidate_plan)
            except TransferPlanError as error:
                raise AgentTrainingRuntimeError(
                    f"{error.code}: {error}") from error
            transfer_plan_path = job_dir / "model-transfer-plan.json"
            _atomic_write_json(transfer_plan_path, transfer_plan)

        command = [
            str(self.ultralytics_python),
            str(worker),
            "--project-dir",
            str(project),
            "--data",
            str(data_yaml),
            "--model",
            str(model_argument),
            "--epochs",
            str(epochs),
            "--imgsz",
            str(imgsz),
            "--batch",
            str(int(resolved_resources["resolved_batch"])),
            "--device",
            selected_device,
            "--assigned-device",
            selected_device,
            "--requested-device",
            requested_device,
            "--job-id",
            lease.task_id,
            "--run-name",
            run_name,
            "--patience",
            str(max(0, int(self._parameter(payload, "patience", 40)))),
            "--early-stopping-enabled",
            str(bool(self._parameter(payload, "early_stopping_enabled", False))).lower(),
            "--workers",
            str(int(resolved_resources["resolved_workers"])),
            "--optimizer",
            str(self._parameter(payload, "optimizer", "auto") or "auto"),
            "--lr0",
            str(float(self._parameter(payload, "lr0", 0.01))),
            "--lrf",
            str(float(self._parameter(payload, "lrf", 0.01))),
            "--weight-decay",
            str(float(self._parameter(payload, "weight_decay", 0.0005))),
            "--close-mosaic",
            str(max(0, int(self._parameter(payload, "close_mosaic", 10)))),
            "--mosaic",
            str(float(self._parameter(payload, "mosaic", 1.0))),
            "--cache",
            str(resolved_resources.get("resolved_cache", False)),
            "--resource-strategy",
            str(self._parameter(payload, "resource_strategy", "auto") or "auto"),
            "--resource-profile",
            str(self._parameter(payload, "resource_profile", "performance") or "performance"),
            "--gpu-policy",
            gpu_policy,
            "--precision",
            resolved_precision,
            "--resource-context",
            str(resource_context_path),
            "--resource-resolution",
            str(job_dir / "resolved-resources.json"),
            "--metrics-db",
            str(job_dir / "training-metrics.sqlite3"),
            "--single-cls",
            str(bool(self._parameter(payload, "single_cls", False))).lower(),
            "--pretrained",
            str(bool(self._parameter(payload, "pretrained", True))).lower(),
            "--rect",
            str(bool(self._parameter(payload, "rect", False))).lower(),
            "--amp",
            str(bool(self._parameter(payload, "amp", True))).lower(),
            "--cos-lr",
            str(bool(self._parameter(payload, "cos_lr", False))).lower(),
            "--freeze",
            str(max(0, int(self._parameter(payload, "freeze", 0)))),
            "--momentum",
            str(float(self._parameter(payload, "momentum", 0.937))),
            "--warmup-epochs",
            str(float(self._parameter(payload, "warmup_epochs", 3.0))),
            "--save-period",
            str(int(self._parameter(payload, "save_period", -1))),
            "--seed",
            str(int(self._parameter(payload, "seed", 0))),
            "--deterministic",
            str(bool(self._parameter(payload, "deterministic", True))).lower(),
            "--multi-scale",
            str(float(self._parameter(payload, "multi_scale", 0.0))),
            "--hsv-h",
            str(float(self._parameter(payload, "hsv_h", 0.015))),
            "--hsv-s",
            str(float(self._parameter(payload, "hsv_s", 0.7))),
            "--hsv-v",
            str(float(self._parameter(payload, "hsv_v", 0.4))),
            "--degrees",
            str(float(self._parameter(payload, "degrees", 0.0))),
            "--translate",
            str(float(self._parameter(payload, "translate", 0.1))),
            "--scale",
            str(float(self._parameter(payload, "scale", 0.5))),
            "--shear",
            str(float(self._parameter(payload, "shear", 0.0))),
            "--perspective",
            str(float(self._parameter(payload, "perspective", 0.0))),
            "--flipud",
            str(float(self._parameter(payload, "flipud", 0.0))),
            "--fliplr",
            str(float(self._parameter(payload, "fliplr", 0.5))),
            "--mixup",
            str(float(self._parameter(payload, "mixup", 0.0))),
            "--val-max-samples",
            str(max(0, int(self._parameter(payload, "val_max_samples", 0)))),
            "--eval-interval",
            str(max(0, int(self._parameter(payload, "eval_interval", 0)))),
            "--eval-metric",
            str(self._parameter(payload, "eval_metric", "map50") or "map50"),
            "--continue-threshold",
            str(float(self._parameter(payload, "continue_threshold", 0.0))),
            "--stop-threshold",
            str(float(self._parameter(payload, "stop_threshold", 0.0))),
            *(
                ["--time", str(float(self._parameter(payload, "time", 0.0)))]
                if self._parameter(payload, "time", None) is not None
                else []
            ),
            "--runtime-stop-policy",
            runtime_stop_policy,
            # Supplemental material/AI configuration is control-plane state and
            # is not portable yet. Never fake it on an Agent.
            "--auto-supplement",
            "false",
            "--supplement-count",
            "0",
            "--ai-intervention",
            "false",
        ]
        if lease.payload_ref:
            command.extend(['--execution-attempt',str(lease.generation),'--execution-payload-ref',
                lease.payload_ref,'--execution-anchor-ref',f'execution-inputs/v1/attempt-{lease.generation}.json'])
        if transfer_plan_path is not None:
            command.extend([
                "--transfer-plan", str(transfer_plan_path),
                "--initialization-receipt", str(job_dir / "model-initialization.json"),
            ])
        return project, job_dir / "job.json", worker, command

    def _upload_result(
        self,
        upload: Mapping[str, Any],
        result_path: Path,
        monitor: ExecutionLeaseMonitor,
        *,
        size_bytes: int,
        sha256: str,
    ) -> None:
        if str(upload.get("method") or "").upper() != "PUT":
            raise AgentTrainingRuntimeError(
                "portable training result upload method must be PUT"
            )
        url = _absolute_http_url(upload.get("url"), "upload.url")
        headers = upload.get("headers")
        if not isinstance(headers, Mapping):
            raise AgentTrainingRuntimeError(
                "training result upload headers must be an object"
            )
        normalized_headers = {
            str(key): str(value)
            for key, value in headers.items()
        }
        lowered = {
            key.lower(): value
            for key, value in normalized_headers.items()
        }
        if lowered.get("content-length") != str(int(size_bytes)):
            raise AgentTrainingRuntimeError(
                "training result upload contract does not bind Content-Length"
            )
        metadata_hashes = {
            lowered.get("x-amz-meta-sha256"),
            lowered.get("x-oss-meta-sha256"),
        }
        if sha256 not in metadata_hashes:
            raise AgentTrainingRuntimeError(
                "training result upload contract does not bind sha256 metadata"
            )
        if (
            lowered.get("if-none-match") != "*"
            and lowered.get("x-oss-forbid-overwrite", "").lower() != "true"
        ):
            raise AgentTrainingRuntimeError(
                "training result upload contract does not prevent overwrite"
            )

        body = _MonitoredUploadBody(
            result_path,
            lambda: self._assert_active(monitor),
            size_bytes,
        )
        try:
            response = self.transfer_session.put(
                url,
                headers=normalized_headers,
                data=body,
                timeout=self.transfer_timeout,
                allow_redirects=False,
            )
        except requests.RequestException as error:
            raise AgentTrainingRuntimeError(
                f"portable training result upload failed: "
                f"{type(error).__name__}: {error}"
            ) from error
        try:
            if not (200 <= int(response.status_code) < 300):
                raise AgentTrainingRuntimeError(
                    f"portable training result upload returned HTTP "
                    f"{response.status_code}"
                )
        finally:
            try:
                response.close()
            except Exception:
                pass

    def _assignment_identity(self, lease: RemoteExecutionLease) -> tuple[int, str]:
        assignment = lease.assignment if isinstance(lease.assignment, Mapping) else {}
        config = assignment.get("resolved_execution_config")
        config = config if isinstance(config, Mapping) else {}
        selected = config.get("selected_gpu")
        selected = selected if isinstance(selected, Mapping) else {}
        return int(assignment.get("generation") or 0), str(selected.get("uuid") or "")

    def _submit_no_launch_proof(self, lease: RemoteExecutionLease) -> None:
        if self._launch_boundary_entered or self.workdirs.read_process_launch_intent(lease) is not None:
            raise AgentTrainingRuntimeError("STOP_PROOF_LAUNCH_INTENT_PRESENT")
        if self.workdirs.read_process_identity(lease) is not None:
            raise AgentTrainingRuntimeError("STOP_PROOF_IDENTITY_PRESENT")
        assignment_generation, gpu_uuid = self._assignment_identity(lease)
        evidence = {
            "launch_boundary_entered": False,
            "persisted_launch_intent": False,
            "persisted_process_identity": False,
            "task_id": str(lease.task_id),
            "assignment_generation": assignment_generation,
            "execution_attempt": int(lease.generation),
            "gpu_uuid": gpu_uuid,
        }
        digest = hashlib.sha256(json.dumps(
            evidence, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")).hexdigest()
        self.client.record_stop_proof(
            lease,
            assignment_generation=assignment_generation,
            gpu_uuid=gpu_uuid,
            process_identity={},
            stop_verified=True,
            no_process_launched=True,
            no_launch_evidence={**evidence, "intent_sha256": digest},
        )

    def _submit_stop_proof(self, lease: RemoteExecutionLease) -> bool:
        """Return True only when the control plane accepted the stop proof."""
        if not self._require_stop_proof:
            # Single-slot execution: the caller has no central stop-proof
            # contract, so this is not an authoritative confirmation.
            return False
        identity = self._last_process_identity
        if identity is None:
            self._submit_no_launch_proof(lease)
            return True
        # Verify the OS process group/token boundary before attesting stop.
        self.controller.terminate_tree(identity, timeout=5.0)
        assignment_generation, gpu_uuid = self._assignment_identity(lease)
        self.client.record_stop_proof(
            lease,
            assignment_generation=assignment_generation,
            gpu_uuid=gpu_uuid,
            process_identity={
                "pid": int(identity.pid),
                "create_time": float(identity.create_time),
                "command_hash": str(identity.command_hash),
            },
            stop_verified=True,
        )
        return True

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
            self._submit_stop_proof(lease)
            body = self.client.finish(
                lease,
                status,
                result_ref=result_ref,
                error=error,
            )
        except (NodeExecutorHTTPError, OSError, requests.RequestException, AgentTrainingRuntimeError):
            body = None
        if body is not None and self._body_matches(body, lease, status) is False:
            return None
        if not self._verified_settlement(lease, status, body):
            # A lost or unexpected response is not a settlement: keep the
            # durable identity so a restart can recover idempotently.
            return None
        self._confirm_stop_cleanup(lease)
        return str(status)

    def _requeue_resource_shortage(self, lease, error):
        admission = getattr(error, "resource_admission", None)
        if not isinstance(admission, Mapping):
            return None
        record = self._execution_record(lease)
        if record is None or record.get("no_process_launched") is not True:
            return None  # Started OOM/runtime errors keep the original failure path.
        request = {
            "execution_lease_token": lease.lease_token, "execution_generation": int(lease.generation),
            "assignment_generation": record["assignment_generation"], "gpu_uuid": record["gpu_uuid"],
            "no_launch_evidence": record["no_launch_evidence"], "admission": dict(admission),
        }
        self._resource_wait_pending = True
        self._resource_wait_request_body = request
        self.workdirs._atomic_write_json(self.workdirs.path_for(lease) / "resource-wait-request.json", request)
        try:
            self.client.requeue_resource_wait(lease, request)
        except (NodeExecutorHTTPError, OSError, requests.RequestException) as failure:
            if isinstance(failure, NodeExecutorHTTPError) and failure.code == "CANCELLATION_WON":
                self._resource_wait_pending = False
                if self._finish_best_effort(lease, "CANCELLED", error="cancellation won resource requeue"):
                    self.workdirs.clear_resource_wait_request(lease.task_id, lease.generation, canonical_digest(request))
                    return AgentTrainingOutcome(lease.task_id, lease.generation, "CANCELLED")
                self._resource_wait_pending = True
                raise RemoteExecutionFenced("resource-wait cancellation is not centrally confirmed") from failure
            pass  # A committed request with a lost response is proved by its receipt.
        try:
            receipt = self.client.resource_wait_receipt(
                lease.task_id, assignment_generation=record["assignment_generation"],
                execution_generation=int(lease.generation),
            )
        except (NodeExecutorHTTPError, OSError, requests.RequestException) as failure:
            raise RemoteExecutionFenced("resource-wait settlement is unknown; evidence retained") from failure
        problem = resource_wait_receipt_error(receipt, request, node_id=self._node_id(), task_id=lease.task_id,
                                              execution_slots=int(getattr(lease, "execution_slots", 0) or 0))
        if problem:
            raise RemoteExecutionFenced(problem)
        self._resource_wait_pending = False
        try:
            self.workdirs.clear_resource_wait_request(lease.task_id, lease.generation, canonical_digest(request))
        except OSError:
            pass  # Cleanup cannot replace an already authoritative receipt.
        return AgentTrainingOutcome(lease.task_id, lease.generation, "QUEUED",
                                    error=str(receipt["resource_wait_reason"]), resource_wait_receipt=receipt)

    def _runtime_result(self, job: Mapping[str, Any]) -> dict[str, Any]:
        keys = (
            "training_outcome",
            "completion_reason",
            "early_stopping_reason",
            "early_stopping_patience",
            "best_epoch",
            "completed_epochs",
            "training_started",
            "usage_completed_epoch",
            "usage_validation_observed",
            "requested_epochs",
            "runtime_stop_policy",
            "requested_device",
            "assigned_device",
            "actual_device",
            "requested_train_params",
            "resolved_resources",
            "runtime_resources",
            "actual_train_params",
            "resolved_precision",
            "runtime_precision",
            "requested_precision",
            "amp_preflight",
            "amp_check_method",
            "amp_check_result",
            "precision_fallback_reason",
            "progress_percent",
            "finished_at",
        )
        return {
            key: job.get(key)
            for key in keys
            if job.get(key) is not None
        }

    def run(self, lease: RemoteExecutionLease) -> AgentTrainingOutcome:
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
        except Exception as error:
            if (not self._resource_wait_pending and self._require_stop_proof
                    and self._last_process_identity is None):
                try:
                    # Same unified terminal contract: the no-launch proof is
                    # submitted and the FAILED finish is verified, never trusted.
                    self._finish_best_effort(
                        lease, "FAILED", error=f"{type(error).__name__}: {error}",
                    )
                except Exception:
                    pass
            raise
        finally:
            # Only a completed run has a verified process stop receipt.  An
            # exceptional/fenced run retains ownership for node recovery.
            if coordinator is not None and completed:
                coordinator.unregister_owner(lease.task_id, lease.generation)

    def _run_owned(self, lease: RemoteExecutionLease) -> AgentTrainingOutcome:
        if not self._recover_persisted_processes():
            raise RemoteExecutionFenced(
                self._recovery_error
                or "stale training process cleanup could not be verified"
            )
        self._last_process_identity = None
        self._launch_boundary_entered = False
        self._resource_wait_pending = False
        if self._shutdown_event.is_set():
            raise RemoteExecutionFenced("Agent process shutdown requested")
        if lease.kind != "TRAINING":
            raise AgentTrainingRuntimeError(
                "AgentTrainingRunner only accepts TRAINING"
            )
        payload = lease.payload
        if (
            int(payload.get("schema_version") or 0) != 1
            or str(payload.get("task_kind") or "") != "TRAINING"
            or str(payload.get("transport") or "") != "object-storage-v1"
            or str(payload.get("framework") or "") != "ultralytics"
        ):
            raise AgentTrainingRuntimeError(
                "portable training start payload is invalid"
            )
        snapshot_id = str(payload.get("snapshot_id") or "").strip()
        if not snapshot_id:
            raise AgentTrainingRuntimeError(
                "portable training snapshot identity is missing"
            )
        dataset_revision_id = str(payload.get("dataset_revision_id") or "").strip()

        if isinstance(payload.get("inputs"), Mapping) and (payload.get("model") or {}).get("type") != "object":
            raise AgentTrainingRuntimeError("indexed training requires a verified preprovisioned model object")

        workdir = self.workdirs.prepare(lease)
        monitor = ExecutionLeaseMonitor(
            self.client,
            lease,
            interval=self.heartbeat_interval,
            on_fenced=self._terminate_active,
        )
        monitor.start()
        log_offset = 0
        trainer_started = False
        committed = False
        # Once the verified result is committed centrally, a later failure must
        # never be published as FAILED over it.
        result_committed = False
        model_evidence: list[dict[str, Any]] = []
        try:
            self._heartbeat(
                monitor,
                progress=2,
                stage="REMOTE_TRAINING_DOWNLOADING_BUNDLE",
            )
            indexed_inputs = isinstance(payload.get("inputs"), Mapping)
            if indexed_inputs:
                verified_bundle = self._materialize_indexed_inputs(lease, workdir, monitor)
            else:
                bundle = payload.get("bundle")
                if (
                    not isinstance(bundle, Mapping)
                    or str(bundle.get("type") or "") != "object"
                    or not isinstance(bundle.get("download"), Mapping)
                ):
                    raise AgentTrainingRuntimeError(
                        "portable training bundle download is missing"
                    )
                bundle_download = bundle["download"]
                archive = self._download(
                    bundle_download,
                    workdir / "input" / "training-bundle.zip",
                    monitor,
                )

                self._heartbeat(
                    monitor,
                    progress=7,
                    stage="REMOTE_TRAINING_VERIFYING_BUNDLE",
                )
                try:
                    verified_bundle = extract_training_bundle_archive(
                        archive,
                        workdir / "input" / "bundle",
                        bundle_download,
                    )
                except RemoteTrainingTransportError as error:
                    raise AgentTrainingRuntimeError(
                        f"{error.code}: {error}"
                    ) from error
            if verified_bundle.snapshot_id != snapshot_id:
                raise AgentTrainingRuntimeError(
                    "portable training bundle snapshot changed"
                )
            if (
                dataset_revision_id
                and verified_bundle.dataset_revision_id != dataset_revision_id
            ):
                raise AgentTrainingRuntimeError(
                    "portable training bundle dataset revision changed"
                )

            self._heartbeat(
                monitor,
                progress=12,
                stage="REMOTE_TRAINING_PREPARING_MODEL",
            )
            model_argument = self._model_argument(
                payload,
                workdir,
                monitor,
            )
            self._heartbeat(
                monitor,
                progress=13,
                stage="REMOTE_TRAINING_RESOLVING_RESOURCES",
                current_item="核验远程 GPU 的 Batch / Workers / Precision / Cache",
            )
            project, job_file, _worker, command = self._prepare_project(
                lease,
                payload,
                workdir,
                data_yaml=verified_bundle.data_yaml,
                model_argument=model_argument,
            )
            # The worker writes its initialization receipt next to the job file of
            # this exact attempt (the same path passed as --initialization-receipt).
            job_dir = Path(job_file).parent

            runtime_log = workdir / "runtime.log"
            self._append_log(
                lease,
                f"[agent] starting training worker "
                f"generation={lease.generation} snapshot={snapshot_id}\n",
            )
            prepared_job = _read_json(job_file, {})
            resource_resolution = (
                prepared_job.get("resolved_resources")
                if isinstance(prepared_job, Mapping)
                else None
            )
            if not isinstance(resource_resolution, Mapping):
                raise AgentTrainingRuntimeError(
                    "RESOURCE_PREPARE_REQUIRED: remote resolved resource truth is missing before Trainer spawn"
                )
            self._heartbeat(
                monitor,
                progress=15,
                stage="REMOTE_TRAINING_STARTING_WORKER",
                current_item="资源校验完成，准备启动训练器",
                resource_resolution=resource_resolution,
            )

            env = {
                **os.environ,
                "PYTHONUTF8": "1",
                "PYTHONIOENCODING": "utf-8",
            }
            if lease.payload_ref:
                env['MC_REMOTE_TRAINING_HISTORY_GATE_DIR']=str(workdir / 'formal-history-gate')

            with runtime_log.open("ab") as log:
                # Strict opt-in guard. No ordinary Popen fallback is permitted
                # when the node requires a protected OS Supervisor.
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
                        env=env,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                    )
                except Exception as error:
                    self._recovery_error = (
                        "training process launch outcome is unverified; "
                        "operator stop proof is required"
                    )
                    raise RemoteExecutionFenced(self._recovery_error) from error
                self._set_active_process(lease, launched.identity)
                trainer_started = True
                try:
                    self.workdirs.persist_process_identity(
                        lease,
                        launched.identity,
                    )
                except Exception:
                    # A launched process without durable exact identity would
                    # be unrecoverable after an Agent crash. Kill it before
                    # allowing execution to continue.
                    self._terminate_active(strict=True)
                    raise
                self._publish_active_process(launched.identity)
                # Central start-identity registration is allowed only after the
                # exact local identity is durable; otherwise a crash could leave
                # a process without a local recovery witness.
                self._register_start_identity(lease, launched.identity)
                next_projection = 0.0
                last_runtime_resources_signature = ""

                def runtime_resources_projection(job: Mapping[str, Any]) -> tuple[dict[str, Any] | None, str]:
                    raw = job.get("runtime_resources")
                    if not isinstance(raw, Mapping) or not raw:
                        return None, ""
                    projection = {
                        **dict(raw),
                        "node_id": self.client.node_id,
                        "execution_generation": lease.generation,
                    }
                    try:
                        signature = json.dumps(
                            projection,
                            ensure_ascii=False,
                            sort_keys=True,
                            separators=(",", ":"),
                            allow_nan=False,
                        )
                    except (TypeError, ValueError, OverflowError) as error:
                        raise AgentTrainingRuntimeError(
                            "REMOTE_RUNTIME_RESOURCES_INVALID: Trainer runtime resources are not finite JSON"
                        ) from error
                    return projection, signature

                try:
                    while launched.process.poll() is None:
                        self._assert_active(monitor)
                        if lease.payload_ref:
                            from .training_history_gate import service_history_gate
                            def check_history():
                                self._assert_active(monitor)
                                result=self.client.formal_test_gate(lease)
                                self._assert_active(monitor)
                                return result
                            service_history_gate(workdir / 'formal-history-gate', task_id=lease.task_id,
                                attempt=lease.generation,snapshot_id=payload['snapshot_id'],
                                payload_ref=lease.payload_ref,check_callback=check_history)
                        now = time.monotonic()
                        if now >= next_projection:
                            job = _read_json(job_file, {})
                            raw_progress = float(
                                job.get("progress_percent") or 0.0
                            ) if isinstance(job, Mapping) else 0.0
                            progress = 15.0 + (
                                max(0.0, min(100.0, raw_progress)) * 0.67
                            )
                            stage = (
                                str(job.get("startup_stage") or "")
                                if isinstance(job, Mapping)
                                else ""
                            ) or "REMOTE_TRAINING_RUNNING"
                            current_item = (
                                str(
                                    job.get("current_item")
                                    or job.get("message")
                                    or ""
                                )
                                if isinstance(job, Mapping)
                                else ""
                            )
                            runtime_projection, runtime_signature = runtime_resources_projection(
                                job if isinstance(job, Mapping) else {}
                            )
                            if runtime_signature == last_runtime_resources_signature:
                                runtime_projection = None
                            self._heartbeat(
                                monitor,
                                progress=progress,
                                stage=stage,
                                current_item=current_item,
                                runtime_resources=runtime_projection,
                            )
                            if runtime_projection is not None:
                                last_runtime_resources_signature = runtime_signature
                            log_offset = self._forward_log_delta(
                                lease,
                                runtime_log,
                                log_offset,
                            )
                            next_projection = now + _MAX_PROGRESS_HEARTBEAT_SECONDS
                        time.sleep(self.process_poll_interval)
                except (InterruptedError, RemoteExecutionFenced):
                    self._terminate_active(strict=True)
                    raise

            # Even a normally exited training leader may have left DataLoader
            # descendants behind. Exact process-group cleanup must be proven
            # before any model/result publication or terminal task mutation.
            self._terminate_active(strict=True)
            self._assert_active(monitor)
            log_offset = self._forward_log_delta(
                lease,
                runtime_log,
                log_offset,
                max_chunks=16,
            )
            job = _read_json(job_file, {})
            if not isinstance(job, Mapping):
                raise AgentTrainingRuntimeError(
                    "training worker produced no durable job result"
                )
            final_runtime_projection, final_runtime_signature = runtime_resources_projection(job)
            if (
                final_runtime_projection is not None
                and final_runtime_signature != last_runtime_resources_signature
            ):
                monitor.beat(runtime_resources=final_runtime_projection)
                self._assert_active(monitor)
                last_runtime_resources_signature = final_runtime_signature
            if launched.process.returncode != 0:
                error = str(job.get("error") or "").strip()
                if not error:
                    error = str(job.get("message") or "").strip()
                if not error:
                    error = _tail_log_text(runtime_log, max_chars=6000)
                raise AgentTrainingRuntimeError(
                    error
                    or f"training worker exited with code "
                    f"{launched.process.returncode}"
                )
            if (
                str(job.get("status") or "").lower() != "done"
                or job.get("artifact_verified") is not True
            ):
                raise AgentTrainingRuntimeError(
                    "training worker did not produce verified model artifacts"
                )

            self._heartbeat(
                monitor,
                progress=84,
                stage="REMOTE_TRAINING_PREPARING_MODEL_ARTIFACTS",
            )
            verified_source_paths = set()
            for value in job.get("verified_models") or ():
                if isinstance(value, Mapping):
                    value = (
                        value.get("path")
                        or value.get("stored_path")
                        or value.get("source")
                    )
                raw = str(value or "").strip()
                if raw:
                    verified_source_paths.add(str(Path(raw).expanduser().resolve()))

            publish_paths: list[str] = []
            role_paths: dict[str, Path] = {}
            for role, key in (("best", "best_path"), ("last", "last_path")):
                raw = str(job.get(key) or "").strip()
                if not raw:
                    continue
                path = Path(raw).expanduser().resolve()
                if (
                    str(path) not in verified_source_paths
                    or not path.is_file()
                    or path.stat().st_size <= 0
                ):
                    raise AgentTrainingRuntimeError(
                        f"training worker {role} model is not in verified_models"
                    )
                if str(path) not in publish_paths:
                    publish_paths.append(str(path))
                role_paths[role] = path
            if not publish_paths:
                raise AgentTrainingRuntimeError(
                    "training worker produced no verified best/last model"
                )

            publish_job = dict(job)
            publish_job["verified_models"] = publish_paths
            result_archive = create_training_result_archive(
                project_dir=project,
                job=publish_job,
                task_id=lease.task_id,
                execution_generation=lease.generation,
                snapshot_id=snapshot_id,
                destination=workdir / "output" / "training-result.zip",
                include_model_bytes=False,
                # The verified initialization receipt is the node's own evidence;
                # it travels inside the result manifest so the control plane never
                # re-derives or invents it. The generation is sealed into it here so
                # the receipt names the exact remote execution it belongs to.
                model_initialization=_sealed_initialization_receipt(
                    job_dir / "model-initialization.json", lease.generation),
                **({"dataset_manifest": _read_json(verified_bundle.root / "manifest.json", {}),
                    "input_freeze_id": payload["inputs"]["input_freeze_id"],
                    "dataset_root": verified_bundle.root} if indexed_inputs else {}),
            )
            local_model_by_role: dict[str, Path] = {}
            for item in result_archive.models:
                role = str(item.get("role") or "").strip().lower()
                source = role_paths.get(role)
                if source is None:
                    raise AgentTrainingRuntimeError(
                        f"training result declared unexpected model role {role or '<empty>'}"
                    )
                size_bytes, digest = _sha256_file(source)
                if (
                    int(item.get("size_bytes") or 0) != size_bytes
                    or str(item.get("sha256") or "") != digest
                ):
                    raise AgentTrainingRuntimeError(
                        f"training {role} model changed before publication"
                    )
                evidence = {
                    "role": role,
                    "file_name": str(item.get("file_name") or f"{role}.pt"),
                    "sha256": digest,
                    "size_bytes": size_bytes,
                }
                model_evidence.append(evidence)
                local_model_by_role[role] = source

            self._assert_active(monitor)
            prepared_models = self.client.prepare_training_model_uploads(
                lease,
                model_evidence,
            )
            prepared_items = prepared_models.get("items")
            if not isinstance(prepared_items, list) or len(prepared_items) != len(model_evidence):
                raise AgentTrainingRuntimeError(
                    "control plane returned invalid training model upload contracts"
                )
            prepared_by_role = {
                str(item.get("role") or "").strip().lower(): item
                for item in prepared_items
                if isinstance(item, Mapping)
            }
            if set(prepared_by_role) != set(local_model_by_role):
                raise AgentTrainingRuntimeError(
                    "control plane changed training model roles"
                )

            self._heartbeat(
                monitor,
                progress=88,
                stage="REMOTE_TRAINING_UPLOADING_MODELS",
            )
            for evidence in model_evidence:
                role = str(evidence["role"])
                prepared_item = prepared_by_role[role]
                if (
                    str(prepared_item.get("sha256") or "") != str(evidence["sha256"])
                    or int(prepared_item.get("size_bytes") or 0) != int(evidence["size_bytes"])
                    or str(prepared_item.get("file_name") or "") != str(evidence["file_name"])
                ):
                    raise AgentTrainingRuntimeError(
                        f"control plane changed {role} model evidence"
                    )
                if bool(prepared_item.get("already_uploaded")):
                    continue
                upload = prepared_item.get("upload")
                if not isinstance(upload, Mapping):
                    raise AgentTrainingRuntimeError(
                        f"control plane returned no {role} model upload contract"
                    )
                try:
                    self._upload_result(
                        upload,
                        local_model_by_role[role],
                        monitor,
                        size_bytes=int(evidence["size_bytes"]),
                        sha256=str(evidence["sha256"]),
                    )
                except AgentTrainingRuntimeError:
                    self._assert_active(monitor)
                    recovered = self.client.prepare_training_model_uploads(
                        lease,
                        model_evidence,
                    )
                    retry_items = recovered.get("items")
                    retry_by_role = {
                        str(item.get("role") or "").strip().lower(): item
                        for item in retry_items or ()
                        if isinstance(item, Mapping)
                    }
                    retry_item = retry_by_role.get(role)
                    if retry_item is None:
                        raise
                    if not bool(retry_item.get("already_uploaded")):
                        retry_upload = retry_item.get("upload")
                        if not isinstance(retry_upload, Mapping):
                            raise
                        self._upload_result(
                            retry_upload,
                            local_model_by_role[role],
                            monitor,
                            size_bytes=int(evidence["size_bytes"]),
                            sha256=str(evidence["sha256"]),
                        )

            confirmed_models = self.client.confirm_training_model_uploads(lease)
            if not bool(confirmed_models.get("confirmed")):
                raise AgentTrainingRuntimeError(
                    "control plane did not confirm training model artifacts"
                )

            self._heartbeat(
                monitor,
                progress=92,
                stage="REMOTE_TRAINING_UPLOADING_RESULT_MANIFEST",
            )
            result_contract = payload.get("result")
            if (
                not isinstance(result_contract, Mapping)
                or str(result_contract.get("type") or "") != "object"
                or str(result_contract.get("upload_protocol") or "")
                != "prepare-after-local-hash-v1"
            ):
                raise AgentTrainingRuntimeError(
                    "portable training result contract is invalid"
                )
            prepared = self.client.prepare_result_upload(
                lease,
                sha256=result_archive.sha256,
                size_bytes=result_archive.size_bytes,
            )
            if (
                str(prepared.get("sha256") or "")
                != result_archive.sha256
                or int(prepared.get("size_bytes") or 0)
                != result_archive.size_bytes
            ):
                raise AgentTrainingRuntimeError(
                    "control plane changed training result content evidence"
                )
            if not bool(prepared.get("already_uploaded")):
                upload = prepared.get("upload")
                if not isinstance(upload, Mapping):
                    raise AgentTrainingRuntimeError(
                        "control plane returned no training result upload contract"
                    )
                try:
                    self._upload_result(
                        upload,
                        result_archive.path,
                        monitor,
                        size_bytes=result_archive.size_bytes,
                        sha256=result_archive.sha256,
                    )
                except AgentTrainingRuntimeError:
                    self._assert_active(monitor)
                    recovered = self.client.prepare_result_upload(
                        lease,
                        sha256=result_archive.sha256,
                        size_bytes=result_archive.size_bytes,
                    )
                    if not bool(recovered.get("already_uploaded")):
                        retry_upload = recovered.get("upload")
                        if not isinstance(retry_upload, Mapping):
                            raise
                        self._upload_result(
                            retry_upload,
                            result_archive.path,
                            monitor,
                            size_bytes=result_archive.size_bytes,
                            sha256=result_archive.sha256,
                        )

            self._heartbeat(
                monitor,
                progress=97,
                stage="REMOTE_TRAINING_CONFIRMING_RESULT",
            )
            confirmed = self.client.confirm_result_upload(
                lease,
                runtime_result=self._runtime_result(job),
            )
            if not bool(confirmed.get("confirmed")):
                raise AgentTrainingRuntimeError(
                    "control plane did not confirm training result"
                )
            result_ref = str(confirmed.get("result_ref") or "")
            if not result_ref:
                raise AgentTrainingRuntimeError(
                    "confirmed training result has no result_ref"
                )

            # confirm_result_upload already crossed the atomic finalization gate
            # and committed the verified model/version. Keep the explicit call
            # for protocol idempotency and observability.
            result_committed = True
            self.client.begin_finalization(lease)
            report = job.get("training_report")
            report = report if isinstance(report, Mapping) else {}
            test_result = report.get("test_result")
            partial = (
                isinstance(test_result, Mapping)
                and str(test_result.get("status") or "").strip().lower() == "failed"
            )
            terminal_status = "PARTIAL_SUCCESS" if partial else "SUCCEEDED"
            self._submit_stop_proof(lease)
            # The verified result is already committed centrally: a lost or
            # unconfirmed response must never fall through to a FAILED finish.
            try:
                finish_body = self.client.finish(
                    lease,
                    terminal_status,
                    result_ref=result_ref,
                )
            except (NodeExecutorHTTPError, OSError, requests.RequestException):
                finish_body = None
            if not self._verified_settlement(lease, terminal_status, finish_body):
                raise RemoteExecutionFenced(
                    "control plane did not confirm the training terminal state "
                    "for the current execution"
                )
            # Confirmed terminal state: the durable process identity is no
            # longer the only witness and may be released.
            self._confirm_stop_cleanup(lease)
            committed = True
            return AgentTrainingOutcome(
                lease.task_id,
                lease.generation,
                terminal_status,
                result_ref=result_ref,
            )
        except InterruptedError as error:
            self._terminate_active(strict=True)
            if result_committed:
                raise RemoteExecutionFenced(
                    "the training result is committed centrally; a cancellation "
                    "must not overwrite it"
                ) from error
            self._append_log(
                lease,
                f"[agent] training cancelled: {error}\n",
            )
            finished = self._finish_best_effort(
                lease,
                "CANCELLED",
                error=str(error),
            )
            if finished is None:
                raise RemoteExecutionFenced(
                    "could not confirm CANCELLED terminal state for current training execution"
                )
            return AgentTrainingOutcome(
                lease.task_id,
                lease.generation,
                "CANCELLED",
                error=str(error),
            )
        except RemoteExecutionFenced as fenced:
            self._record_execution_failure(lease, "FENCED", fenced)
            self._terminate_active(strict=True)
            raise
        except Exception as error:
            self._record_execution_failure(
                lease, "FENCED" if result_committed else
                "RESOURCE_WAIT" if getattr(error, "resource_admission", None) and not self._launch_boundary_entered else "FAILED", error,
            )
            self._terminate_active(strict=True)
            if result_committed:
                raise RemoteExecutionFenced(
                    "the training result is committed centrally; no other "
                    "terminal state may overwrite it"
                ) from error
            try:
                self._assert_active(monitor)
            except InterruptedError as cancelled:
                message = str(cancelled)
                self._append_log(
                    lease,
                    f"[agent] training cancelled: {message}\n",
                )
                finished = self._finish_best_effort(
                    lease,
                    "CANCELLED",
                    error=message,
                )
                if finished is None:
                    raise RemoteExecutionFenced(
                        "could not confirm CANCELLED terminal state for current training execution"
                    )
                return AgentTrainingOutcome(
                    lease.task_id,
                    lease.generation,
                    "CANCELLED",
                    error=message,
                )
            except RemoteExecutionFenced:
                raise

            requeued = self._requeue_resource_shortage(lease, error)
            if requeued is not None:
                return requeued
            message = f"{type(error).__name__}: {error}"
            self._append_log(
                lease,
                f"[agent] training failed: {message}\n",
            )
            finished = self._finish_best_effort(
                lease,
                "FAILED",
                error=message,
            )
            if finished is None:
                raise RemoteExecutionFenced(
                    "could not publish FAILED terminal state for current "
                    "training execution"
                ) from error
            return AgentTrainingOutcome(
                lease.task_id,
                lease.generation,
                "FAILED",
                error=message,
            )
        finally:
            # Cleanup diagnostics must never replace the business outcome.
            try:
                monitor.stop()
                _active_lease, active_identity = self._active_process()
                if (not self._resource_wait_pending and active_identity is None
                        and self.workdirs.read_process_launch_intent(lease) is None):
                    self._cleanup_training_workdir(lease, trainer_started=trainer_started,
                        committed=committed, model_evidence=model_evidence)
            except (OSError, ValueError):
                # Unsettled evidence stays on disk for the next reconciliation.
                pass
            # If exact process cleanup could not be proven, preserve both the
            # in-memory identity and generation workdir for retry/restart
            # recovery. Never erase the only evidence of a possibly live GPU
            # process.


__all__ = [
    "AgentTrainingOutcome",
    "AgentTrainingRunner",
    "AgentTrainingRuntimeError",
]
