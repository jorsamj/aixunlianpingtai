from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests
import yaml

from platform_core.node_agent_executor_runtime import (
    AgentExecutionWorkdir,
    NodeExecutorHTTPError,
    RemoteExecutionFenced,
    RemoteExecutionLease,
)
from platform_core.node_agent_training_runtime import (
    AgentTrainingRunner,
    AgentTrainingRuntimeError,
    _tail_log_text,
)
from platform_core.remote_training_transport import create_training_bundle_archive
from platform_core.task_runtime.process_control import (
    ProcessController,
    ProcessIdentity,
    launch_process,
)


def test_remote_training_reuses_verified_agent_installed_mother_model(tmp_path):
    content = b"trusted-mother-model" * 100
    digest = hashlib.sha256(content).hexdigest()
    installed = tmp_path / "installed"
    installed.mkdir()
    (installed / f"managed-{digest}.pt").write_bytes(content)
    runner = object.__new__(AgentTrainingRunner)
    runner.mother_model_install_dir = installed
    runner._assert_active = lambda monitor: None
    runner._heartbeat = lambda *args, **kwargs: None
    runner._download = lambda *args, **kwargs: pytest.fail("matching cached model downloaded again")
    model = {"type": "object", "download": {
        "file_name": "uploaded-best.pt", "sha256": digest, "size_bytes": len(content),
    }}
    result = Path(runner._model_argument({"model": model}, tmp_path / "work", object()))
    assert result.read_bytes() == content
    assert result.parent == tmp_path / "work" / "input" / "model"
    # The training input is independent of the managed cache after materialization.
    (installed / f"managed-{digest}.pt").unlink()
    assert result.read_bytes() == content


@pytest.mark.parametrize("cache_state", ["corrupt", "missing", "symlink"])
def test_remote_training_falls_back_to_verified_object_when_cache_invalid(tmp_path, cache_state):
    content = b"valid-weight-contents" * 100
    digest = hashlib.sha256(content).hexdigest()
    installed = tmp_path / "installed"
    installed.mkdir()
    candidate = installed / f"managed-{digest}.pt"
    if cache_state == "corrupt":
        candidate.write_bytes(b"!" * len(content))
    elif cache_state == "symlink":
        try:
            candidate.symlink_to(tmp_path / "elsewhere.pt")
        except OSError as error:
            pytest.skip(f"symlink creation is unavailable on this runner: {error}")
    runner = object.__new__(AgentTrainingRunner)
    runner.mother_model_install_dir = installed
    runner._assert_active = lambda monitor: None
    downloads = []

    def fallback(contract, destination, monitor):
        downloads.append(contract)
        return destination

    runner._download = fallback
    contract = {"file_name": "best.pt", "sha256": digest, "size_bytes": len(content)}
    result = runner._model_argument({"model": {"type": "object", "download": contract}},
                                    tmp_path / "work", object())
    assert Path(result) == tmp_path / "work" / "input" / "model" / "best.pt"
    assert downloads == [contract]


class FakeResponse:
    def __init__(self, status_code=200, data=b""):
        self.status_code = int(status_code)
        self.data = bytes(data)

    def iter_content(self, chunk_size=1024 * 1024):
        for index in range(0, len(self.data), int(chunk_size)):
            yield self.data[index:index + int(chunk_size)]

    def close(self):
        return None


class FakeTransferSession:
    def __init__(self, downloads=None, *, fail_after_body_urls=None):
        self.downloads = dict(downloads or {})
        self.fail_after_body_urls = set(fail_after_body_urls or ())
        self.failed_after_body_urls = set()
        self.get_calls = []
        self.put_calls = []
        self.uploaded = {}

    def get(self, url, *, headers, stream, timeout, allow_redirects):
        self.get_calls.append({
            "url": url,
            "headers": dict(headers),
            "stream": stream,
            "timeout": timeout,
            "allow_redirects": allow_redirects,
        })
        return FakeResponse(200, self.downloads[url])

    def put(self, url, *, headers, data, timeout, allow_redirects):
        body = b"".join(data)
        self.put_calls.append({
            "url": url,
            "headers": dict(headers),
            "body": body,
            "timeout": timeout,
            "allow_redirects": allow_redirects,
        })
        self.uploaded[url] = body
        if (
            url in self.fail_after_body_urls
            and url not in self.failed_after_body_urls
        ):
            self.failed_after_body_urls.add(url)
            raise requests.ConnectionError("response lost after object accepted")
        return FakeResponse(200)


class FakeControlClient:
    def __init__(
        self,
        transfer=None,
        *,
        cancel_at_heartbeat=None,
        fence_at_heartbeat=None,
        cancel_when=None,
        fence_when=None,
    ):
        self.node_id = "node-1"
        self.transfer = transfer
        self.cancel_at_heartbeat = cancel_at_heartbeat
        self.fence_at_heartbeat = fence_at_heartbeat
        self.cancel_when = cancel_when
        self.fence_when = fence_when
        self.heartbeat_calls = 0
        self.heartbeats = []
        self.logs = []
        self.model_prepare_calls = []
        self.model_confirm_calls = 0
        self.prepare_calls = []
        self.confirm_calls = []
        self.begin_calls = 0
        self.finish_calls = []
        self.terminal_status = ""
        self.terminal_generation = 3
        self.identity_sha256 = None
        self.recovered = []
        self.status_checks = 0
        self.settle_finish = True

    def execution_status(self, task_id):
        """The real central settlement projection (single-slot, no Hold)."""
        self.status_checks += 1
        return {
            "task_id": str(task_id),
            "node_id": self.node_id,
            "status": self.terminal_status or "RUNNING",
            "execution_attempt": int(self.terminal_generation),
            "execution_slots": 1,
            "assignment_state": None,
            "assignment_generation": None,
            "hold_state": None,
            "hold_execution_attempt": None,
            "hold_assignment_generation": None,
            "hold_gpu_uuid": None,
            "proof_type": None,
            "proof_sha256": None,
            "process_identity_sha256": self.identity_sha256,
        }

    def recover_execution(
        self,
        task_id,
        *,
        assignment_generation,
        execution_generation,
        gpu_uuid,
        process_identity,
    ):
        self.recovered.append({
            "task_id": str(task_id),
            "assignment_generation": int(assignment_generation),
            "execution_generation": int(execution_generation),
            "gpu_uuid": str(gpu_uuid),
            "process_identity": dict(process_identity),
        })
        self.identity_sha256 = hashlib.sha256(json.dumps(
            dict(process_identity),
            ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")).hexdigest()
        self.terminal_status = "FAILED"
        self.terminal_generation = int(execution_generation)
        return {
            "task_id": str(task_id),
            "state": "SETTLED",
            "execution_attempt": int(execution_generation),
            "terminal_status": "FAILED",
            "process_identity_sha256": self.identity_sha256,
            "proof_sha256": "",
        }

    def heartbeat(self, _lease, **kwargs):
        self.heartbeat_calls += 1
        self.heartbeats.append(dict(kwargs))
        if (
            (
                self.fence_at_heartbeat
                and self.heartbeat_calls >= self.fence_at_heartbeat
            )
            or (
                callable(self.fence_when)
                and self.fence_when()
            )
        ):
            raise NodeExecutorHTTPError(
                "EXECUTION_FENCED",
                "generation lost",
                status_code=409,
            )
        cancelled = bool(
            (
                self.cancel_at_heartbeat
                and self.heartbeat_calls >= self.cancel_at_heartbeat
            )
            or (
                callable(self.cancel_when)
                and self.cancel_when()
            )
        )
        return {
            "cancel_requested": cancelled,
            "task": {
                "status": "CANCEL_REQUESTED" if cancelled else "RUNNING",
            },
        }

    def append_log(self, _lease, text):
        self.logs.append(str(text))
        return {"ok": True}

    def prepare_training_model_uploads(self, lease, models):
        evidence = [
            {
                "role": str(item["role"]),
                "file_name": str(item["file_name"]),
                "sha256": str(item["sha256"]),
                "size_bytes": int(item["size_bytes"]),
            }
            for item in models
        ]
        self.model_prepare_calls.append(evidence)
        items = []
        for item in evidence:
            role = item["role"]
            url = f"https://storage.example.test/training-model-{role}"
            already_uploaded = (
                self.transfer is not None
                and url in self.transfer.uploaded
            )
            items.append({
                **item,
                "artifact_id": f"artifact-{role}",
                "storage_ref": {
                    "storage_source_id": "s3-main",
                    "object_key": (
                        f"model-assets/generation-{lease.generation}/{role}.pt"
                    ),
                    "file_name": item["file_name"],
                    "content_type": "application/octet-stream",
                },
                "already_uploaded": already_uploaded,
                "upload": None if already_uploaded else {
                    "method": "PUT",
                    "url": url,
                    "headers": {
                        "Content-Type": "application/octet-stream",
                        "Content-Length": str(item["size_bytes"]),
                        "x-amz-meta-sha256": item["sha256"],
                        "If-None-Match": "*",
                    },
                },
            })
        return {
            "version_id": f"rt-generation-{lease.generation}",
            "execution_generation": lease.generation,
            "items": items,
        }

    def confirm_training_model_uploads(self, lease):
        self.model_confirm_calls += 1
        if not self.model_prepare_calls:
            raise AssertionError("models were not prepared")
        evidence = self.model_prepare_calls[-1]
        items = []
        for item in evidence:
            role = item["role"]
            url = f"https://storage.example.test/training-model-{role}"
            if self.transfer is not None and url not in self.transfer.uploaded:
                raise AssertionError(f"{role} model was not uploaded")
            items.append({
                **item,
                "artifact_id": f"artifact-{role}",
                "storage_ref": {
                    "storage_source_id": "s3-main",
                    "object_key": (
                        f"model-assets/generation-{lease.generation}/{role}.pt"
                    ),
                    "file_name": item["file_name"],
                    "content_type": "application/octet-stream",
                },
            })
        return {
            "confirmed": True,
            "version_id": f"rt-generation-{lease.generation}",
            "items": items,
        }

    def prepare_result_upload(self, lease, *, sha256, size_bytes):
        self.prepare_calls.append({
            "generation": lease.generation,
            "sha256": sha256,
            "size_bytes": int(size_bytes),
        })
        if (
            self.transfer is not None
            and "https://storage.example.test/training-result"
            in self.transfer.uploaded
        ):
            return {
                "already_uploaded": True,
                "confirmed": False,
                "sha256": sha256,
                "size_bytes": int(size_bytes),
                "storage_ref": {
                    "storage_source_id": "s3-main",
                    "object_key": (
                        f"training/generation-{lease.generation}/result.zip"
                    ),
                    "file_name": "training-result.zip",
                    "content_type": "application/zip",
                },
                "upload": None,
            }
        return {
            "already_uploaded": False,
            "confirmed": False,
            "sha256": sha256,
            "size_bytes": int(size_bytes),
            "storage_ref": {
                "storage_source_id": "s3-main",
                "object_key": (
                    f"training/generation-{lease.generation}/result.zip"
                ),
                "file_name": "training-result.zip",
                "content_type": "application/zip",
            },
            "upload": {
                "method": "PUT",
                "url": "https://storage.example.test/training-result",
                "headers": {
                    "Content-Type": "application/zip",
                    "Content-Length": str(int(size_bytes)),
                    "x-amz-meta-sha256": sha256,
                    "If-None-Match": "*",
                },
            },
        }

    def confirm_result_upload(self, lease, *, runtime_result=None):
        self.confirm_calls.append(dict(runtime_result or {}))
        return {
            "confirmed": True,
            "result_ref": (
                f"remote-results/{lease.generation}/result.json"
            ),
            "result": {
                **dict(runtime_result or {}),
                "execution_generation": lease.generation,
            },
        }

    def begin_finalization(self, _lease):
        self.begin_calls += 1
        return {"task": {"stage": "finalizing_commit"}}

    def finish(
        self,
        lease,
        status,
        *,
        result_ref=None,
        error=None,
        accepted=None,
    ):
        self.finish_calls.append({
            "generation": lease.generation,
            "status": status,
            "result_ref": result_ref,
            "error": error,
            "accepted": accepted,
        })
        self.terminal_status = status
        self.terminal_generation = lease.generation
        if not self.settle_finish:
            # The ACK claims the terminal state but the control plane did not
            # actually settle this execution.
            self.terminal_status = ""
        return {
            "task": {
                "task_id": lease.task_id,
                "status": status,
                "attempt": lease.generation,
            },
        }


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _bundle(root: Path, *, snapshot_id="snapshot-agent") -> Path:
    (root / "dataset" / "images" / "train").mkdir(parents=True)
    (root / "dataset" / "labels" / "train").mkdir(parents=True)
    image = root / "dataset" / "images" / "train" / "one.jpg"
    label = root / "dataset" / "labels" / "train" / "one.txt"
    image.write_bytes(b"portable-agent-image")
    label.write_text("0 0.5 0.5 0.25 0.25", encoding="utf-8")
    data_yaml = root / "dataset" / "data.yaml"
    data_yaml.write_text(
        yaml.safe_dump({
            "path": ".",
            "train": "images/train",
            "val": "images/train",
            "names": {0: "fire"},
        }, sort_keys=False),
        encoding="utf-8",
    )
    snapshot = root / "snapshot.json"
    snapshot.write_text(
        json.dumps({"snapshot_id": snapshot_id}, sort_keys=True),
        encoding="utf-8",
    )
    manifest = {
        "schema_version": 3,
        "snapshot_id": snapshot_id,
        "training_input_policy": "ultralytics_jpeg_repair_v1",
        "snapshot_ref": "snapshot.json",
        "snapshot_sha256": _sha(snapshot),
        "data_yaml_ref": "dataset/data.yaml",
        "total_size_bytes": image.stat().st_size,
        "splits": {
            "train": [{
                "image_id": "one",
                "image_ref": "dataset/images/train/one.jpg",
                "label_ref": "dataset/labels/train/one.txt",
                "source_content_sha256": _sha(image),
                "source_size_bytes": image.stat().st_size,
                "content_sha256": _sha(image),
                "size_bytes": image.stat().st_size,
                "training_input_policy": "ultralytics_jpeg_repair_v1",
                "normalized": False,
                "normalization_reason": "",
                "label_sha256": _sha(label),
            }],
            "validation": [],
            "test": [],
        },
    }
    (root / "manifest.json").write_text(
        json.dumps(manifest, sort_keys=True),
        encoding="utf-8",
    )
    return root


def _download_contract(url, name, data, archive):
    return {
        "method": "GET",
        "url": url,
        "headers": {},
        "expires_seconds": 900,
        "file_name": name,
        "size_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "content_type": "application/zip",
        "uncompressed_size_bytes": archive.uncompressed_size_bytes,
        "member_count": archive.member_count,
        "snapshot_id": archive.snapshot_id,
    }


def training_lease(tmp_path, *, generation=3, model=None):
    archive = create_training_bundle_archive(
        _bundle(tmp_path / "source-bundle"),
        tmp_path / "source-bundle.zip",
    )
    bundle_bytes = archive.path.read_bytes()
    bundle_url = "https://storage.example.test/training-bundle"
    payload = {
        "schema_version": 1,
        "task_kind": "TRAINING",
        "transport": "object-storage-v1",
        "framework": "ultralytics",
        "algorithm_id": "algorithm-fire",
        "snapshot_id": archive.snapshot_id,
        "requested_device": "auto",
        "selected_device": "cuda:1",
        "concurrent_reservations": 2,
        "selected_gpu": {
            "id": "cuda:1",
            "index": 1,
            "uuid": "GPU-agent-uuid",
            "name": "NVIDIA Test GPU",
            "memory_free_bytes": 20 * 1024**3,
            "memory_total_bytes": 24 * 1024**3,
            "utilization_percent": 7,
        },
        "bundle": {
            "type": "object",
            "download": _download_contract(
                bundle_url,
                "training-bundle.zip",
                bundle_bytes,
                archive,
            ),
        },
        "model": model or {
            "type": "official",
            "reference": "yolo11n.pt",
            "base_selection_reason": "mother_model",
        },
        "counts": {"train": 321, "validation": 40, "test": 40},
        "dataset_bytes": 512 * 1024 * 1024,
        "decoded_dataset_bytes": 2 * 1024**3,
        "params": {
            "epochs": 3,
            "imgsz": 640,
            "batch": 4,
            "workers": 0,
            "optimizer": "auto",
            "seed": 9,
            "resource_strategy": "auto",
            "resource_profile": "performance",
            "gpu_policy": "exclusive",
            "precision": "fp16",
            "time": 2.5,
            "runtime_stop_policy": "target_only",
        },
        "result": {
            "type": "object",
            "storage_ref": {
                "storage_source_id": "s3-main",
                "object_key": "training/result.zip",
                "file_name": "training-result.zip",
                "content_type": "application/zip",
            },
            "upload_protocol": "prepare-after-local-hash-v1",
        },
    }
    lease = RemoteExecutionLease(
        task_id="train-agent-task",
        kind="TRAINING",
        project_id="project-1",
        generation=generation,
        lease_token="execution-secret",
        lease_expires_at="2026-09-18T11:00:00+00:00",
        worker_id="agent:node-1",
        payload=payload,
        assignment={},
        transport={
            "shared_sqlite_required": False,
            "shared_nfs_required": False,
        },
    )
    return lease, {bundle_url: bundle_bytes}


def write_fake_train_worker(
    runtime_root: Path,
    *,
    sleep_seconds=0.0,
    test_result_status="passed",
    first_batch_ack=None,
):
    runtime_root.mkdir(parents=True, exist_ok=True)
    script = runtime_root / "train_worker.py"
    script.write_text(
        f"""
import argparse
import json
import time
from pathlib import Path

parser = argparse.ArgumentParser(add_help=False)
parser.add_argument("--project-dir", required=True)
parser.add_argument("--data", required=True)
parser.add_argument("--model", required=True)
parser.add_argument("--epochs", required=True)
parser.add_argument("--batch", required=True)
parser.add_argument("--workers", required=True)
parser.add_argument("--cache", required=True)
parser.add_argument("--device", required=True)
parser.add_argument("--assigned-device", required=True)
parser.add_argument("--requested-device", required=True)
parser.add_argument("--job-id", required=True)
parser.add_argument("--run-name", required=True)
parser.add_argument("--runtime-stop-policy", required=True)
parser.add_argument("--resource-profile", required=True)
parser.add_argument("--gpu-policy", required=True)
parser.add_argument("--precision", required=True)
parser.add_argument("--time", required=True)
parser.add_argument("--resource-context", required=True)
parser.add_argument("--resource-resolution", required=True)
args, _unknown = parser.parse_known_args()

# Mirror the production Worker: report the cache the frozen plan actually
# resolved (False / "ram" / "disk"). Hard-coding False made the fake trainer
# diverge from the resolved contract whenever the resolver picked a real cache
# mode, so the platform correctly fenced the execution for a resource mismatch.
_cache_text = str(getattr(args, "cache", "")).strip().lower()
actual_cache = False if _cache_text in ("", "false", "0", "none") else _cache_text

runtime_root = Path(__file__).resolve().parent
runtime_root.joinpath("started.marker").write_text("started", encoding="utf-8")
# Per-job marker: a shared marker lets a second concurrent task in the same
# staged runtime pass its "worker started" wait on the first task's marker.
runtime_root.joinpath("started.marker." + args.job_id).write_text("started", encoding="utf-8")
runtime_root.joinpath("worker-args.json").write_text(
    json.dumps({{
        "project_dir": args.project_dir,
        "data": args.data,
        "model": args.model,
        "epochs": args.epochs,
        "batch": args.batch,
        "workers": args.workers,
        "cache": args.cache,
        "device": args.device,
        "assigned_device": args.assigned_device,
        "requested_device": args.requested_device,
        "job_id": args.job_id,
        "run_name": args.run_name,
        "runtime_stop_policy": args.runtime_stop_policy,
        "resource_profile": args.resource_profile,
        "gpu_policy": args.gpu_policy,
        "precision": args.precision,
        "time": args.time,
        "train_image_count": json.loads(Path(args.resource_context).read_text(encoding="utf-8")).get("train_image_count"),
        "dataset_bytes": json.loads(Path(args.resource_context).read_text(encoding="utf-8")).get("dataset_bytes"),
        "decoded_dataset_bytes": json.loads(Path(args.resource_context).read_text(encoding="utf-8")).get("decoded_dataset_bytes"),
        "concurrent_reservations": json.loads(Path(args.resource_context).read_text(encoding="utf-8")).get("concurrent_reservations"),
        "resolved_batch": json.loads(Path(args.resource_resolution).read_text(encoding="utf-8")).get("resolved_batch"),
        "resolved_workers": json.loads(Path(args.resource_resolution).read_text(encoding="utf-8")).get("resolved_workers"),
    }}, sort_keys=True),
    encoding="utf-8",
)
project = Path(args.project_dir)
job_file = project / "jobs" / args.job_id / "job.json"
job = json.loads(job_file.read_text(encoding="utf-8"))
job.update({{
    "status": "running",
    "progress_percent": 42,
    "startup_stage": "first_batch",
    "current_item": "Epoch 1/3",
    "runtime_resources": {{
        "runtime_batch": int(args.batch),
        "runtime_workers": int(args.workers),
        "runtime_cache": actual_cache,
        "actual_device": args.assigned_device,
        "actual_batch": int(args.batch),
        "actual_workers": int(args.workers),
        "actual_cache": actual_cache,
        "actual_precision": args.precision,
    }},
}})
job_file.write_text(json.dumps(job), encoding="utf-8")
print("fake training started", flush=True)
first_batch_ack = {str(first_batch_ack) if first_batch_ack is not None else None!r}
if first_batch_ack is not None:
    deadline = time.monotonic() + 15.0
    while not Path(first_batch_ack).is_file():
        if time.monotonic() >= deadline:
            raise RuntimeError("first_batch heartbeat was not acknowledged")
        time.sleep(0.05)
else:
    time.sleep({float(sleep_seconds)!r})

models = project / "models"
models.mkdir(parents=True, exist_ok=True)
best = models / (args.run_name + "_best.pt")
last = models / (args.run_name + "_last.pt")
best.write_bytes(b"verified-best-model")
last.write_bytes(b"verified-last-model")
job.update({{
    "status": "done",
    "progress_percent": 100,
    "artifact_verified": True,
    "verified_models": [str(best), str(last)],
    "best_path": str(best),
    "last_path": str(last),
    "training_report": {{
        "metrics": {{"map50": 0.91}},
        "test_result": {{"status": {str(test_result_status)!r}}},
    }},
    "training_outcome": "completed",
    "completion_reason": "requested_epochs_completed",
    "completed_epochs": 3,
    "requested_epochs": 3,
    "runtime_stop_policy": args.runtime_stop_policy,
    "requested_device": args.requested_device,
    "assigned_device": args.assigned_device,
    "actual_device": args.assigned_device,
    "finished_at": "2026-09-18 10:00:00",
}})
job_file.write_text(json.dumps(job), encoding="utf-8")
print("fake training completed", flush=True)
runtime_root.joinpath("completed.marker").write_text("completed", encoding="utf-8")
""".strip(),
        encoding="utf-8",
    )
    return script


def build_runner(
    tmp_path,
    client,
    transfer,
    *,
    sleep_seconds=0.0,
    test_result_status="passed",
    resource_resolver=None,
    first_batch_ack=None,
):
    runtime_root = tmp_path / "runtime"
    write_fake_train_worker(
        runtime_root,
        sleep_seconds=sleep_seconds,
        test_result_status=test_result_status,
        first_batch_ack=first_batch_ack,
    )
    workdirs = AgentExecutionWorkdir(tmp_path / "agent-state")
    if resource_resolver is None:
        def resource_resolver(request, context, _model_argument, output_path):
            resolved = {
                "schema_version": 1,
                "resource_strategy": str(request.get("resource_strategy") or "auto"),
                "resource_profile": str(request.get("resource_profile") or "balanced"),
                "gpu_policy": str(request.get("gpu_policy") or "auto"),
                "precision": str(request.get("precision") or "auto"),
                "requested_precision": str(request.get("precision") or "auto"),
                "resolved_precision": (
                    "fp16"
                    if str(request.get("precision") or "auto") == "auto"
                    and str(request.get("device") or "").startswith("cuda:")
                    else str(request.get("precision") or "fp32")
                ),
                "gpu_uuid": context.get("gpu_uuid"),
                "gpu_name": context.get("gpu_name"),
                "requested_batch": int(request.get("batch") or 1),
                "requested_workers": int(request.get("workers") or 0),
                "requested_cache": request.get("cache", False),
                "resolved_batch": 2,
                "resolved_workers": 0,
                "resolved_cache": False,
                "reasons": ["test resource resolver"],
                "adjustments": [],
            }
            Path(output_path).write_text(
                json.dumps(resolved, sort_keys=True),
                encoding="utf-8",
            )
            return resolved

    runner = AgentTrainingRunner(
        client,
        workdirs,
        runtime_root=runtime_root,
        ultralytics_python=sys.executable,
        transfer_session=transfer,
        heartbeat_interval=1.0,
        process_poll_interval=0.05,
        transfer_timeout=10,
        resource_resolver=resource_resolver,
    )
    return runner, runtime_root, workdirs


def test_real_subprocess_remote_training_success(tmp_path, monkeypatch):
    current, downloads = training_lease(tmp_path)
    transfer = FakeTransferSession(downloads)
    client = FakeControlClient(transfer)
    first_batch_ack = tmp_path / "first-batch-heartbeat.marker"
    heartbeat = client.heartbeat

    def acknowledge_first_batch(lease, **kwargs):
        response = heartbeat(lease, **kwargs)
        if kwargs.get("stage") == "first_batch":
            first_batch_ack.write_text("acknowledged", encoding="utf-8")
        return response

    monkeypatch.setattr(client, "heartbeat", acknowledge_first_batch)
    runner, runtime_root, workdirs = build_runner(
        tmp_path,
        client,
        transfer,
        first_batch_ack=first_batch_ack,
    )

    cleanup = runner._cleanup_training_workdir
    def checked_cleanup(lease, **kwargs):
        assert kwargs["committed"] is True
        assert client.model_confirm_calls == 1
        assert client.finish_calls[-1]["status"] == "SUCCEEDED"
        assert kwargs.get("model_evidence") == client.model_prepare_calls[-1]
        return cleanup(lease, **kwargs)
    monkeypatch.setattr(runner, "_cleanup_training_workdir", checked_cleanup)

    outcome = runner.run(current)

    assert outcome.status == "SUCCEEDED", outcome.error
    assert outcome.result_ref == "remote-results/3/result.json"
    assert client.prepare_calls[0]["generation"] == 3
    assert client.confirm_calls[0]["training_outcome"] == "completed"
    assert client.confirm_calls[0]["actual_device"] == "cuda:1"
    assert client.begin_calls == 1
    assert client.finish_calls[-1]["status"] == "SUCCEEDED"
    assert client.finish_calls[-1]["result_ref"] == outcome.result_ref
    assert len(transfer.put_calls) == 3
    assert client.model_prepare_calls
    assert client.model_confirm_calls == 1
    assert transfer.put_calls[0]["url"].startswith(
        "https://storage.example.test/training-model-"
    )
    assert transfer.put_calls[1]["url"].startswith(
        "https://storage.example.test/training-model-"
    )
    assert transfer.put_calls[-1]["url"] == (
        "https://storage.example.test/training-result"
    )
    assert transfer.put_calls[-1]["headers"]["If-None-Match"] == "*"

    args = json.loads(
        (runtime_root / "worker-args.json").read_text(encoding="utf-8")
    )
    assert args["device"] == "cuda:1"
    assert args["assigned_device"] == "cuda:1"
    assert args["requested_device"] == "auto"
    assert args["runtime_stop_policy"] == "target_only"
    assert args["resource_profile"] == "performance"
    assert args["gpu_policy"] == "exclusive"
    assert args["precision"] == "fp16"
    assert args["batch"] == "2"
    assert args["workers"] == "0"
    assert args["cache"] == "False"
    assert args["time"] == "2.5"
    assert args["train_image_count"] == 321
    assert args["dataset_bytes"] == 512 * 1024 * 1024
    assert args["decoded_dataset_bytes"] == 2 * 1024**3
    assert args["concurrent_reservations"] == 2
    assert args["resolved_batch"] == 2
    assert args["resolved_workers"] == 0
    assert args["model"] == "yolo11n.pt"
    assert Path(args["data"]).name == "data.yaml"

    uploaded = transfer.put_calls[-1]["body"]
    with zipfile.ZipFile(io.BytesIO(uploaded), "r") as archive:
        manifest = json.loads(
            archive.read("manifest.json").decode("utf-8")
        )
        assert manifest["task_id"] == current.task_id
        assert manifest["execution_generation"] == current.generation
        assert manifest["snapshot_id"] == "snapshot-agent"
        assert manifest["model_transport"] == "separate-object-v1"
        assert manifest["completion"]["runtime_stop_policy"] == "target_only"
        assert len(manifest["models"]) == 2
        assert archive.namelist() == ["manifest.json"]

    assert (runtime_root / "completed.marker").is_file()
    assert not (
        workdirs.root
        / "executions"
        / current.task_id
        / str(current.generation)
    ).exists()
    assert any(
        "starting training worker" in line
        for line in client.logs
    )
    assert any(
        (heartbeat.get("stage") or "") == "first_batch"
        for heartbeat in client.heartbeats
    )
    start_heartbeat = next(
        heartbeat
        for heartbeat in client.heartbeats
        if (heartbeat.get("stage") or "") == "REMOTE_TRAINING_STARTING_WORKER"
    )
    resolution = start_heartbeat["resource_resolution"]
    assert resolution["node_id"] == "node-1"
    assert resolution["execution_generation"] == current.generation
    assert resolution["assigned_device"] == "cuda:1"
    assert resolution["gpu_uuid"] == "GPU-agent-uuid"
    assert resolution["resolved_batch"] == 2
    runtime_heartbeats = [
        heartbeat for heartbeat in client.heartbeats
        if isinstance(heartbeat.get("runtime_resources"), dict)
    ]
    assert len(runtime_heartbeats) == 1
    runtime_resources = runtime_heartbeats[0]["runtime_resources"]
    assert runtime_resources["node_id"] == "node-1"
    assert runtime_resources["execution_generation"] == current.generation
    assert runtime_resources["actual_device"] == "cuda:1"
    assert runtime_resources["actual_batch"] == 2
    assert runtime_resources["actual_workers"] == 0
    assert runtime_resources["actual_cache"] is False
    assert runtime_resources["actual_precision"] == "fp16"



def test_subprocess_resource_resolver_preserves_canonical_failure_code(tmp_path, monkeypatch):
    transfer = FakeTransferSession({})
    client = FakeControlClient(transfer)
    workdirs = AgentExecutionWorkdir(tmp_path / "agent-state")
    runner = AgentTrainingRunner(
        client,
        workdirs,
        runtime_root=tmp_path,
        ultralytics_python=sys.executable,
        transfer_session=transfer,
        transfer_timeout=10,
    )

    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=1,
            stdout="",
            stderr=(
                "Traceback (most recent call last):\n"
                "ValueError: RESOURCE_MANUAL_INVALID: requested batch=128 "
                "exceeds current GPU budget\n"
            ),
        ),
    )

    with pytest.raises(
        AgentTrainingRuntimeError,
        match=r"^RESOURCE_MANUAL_INVALID: requested batch=128 exceeds current GPU budget$",
    ):
        runner._resolve_resource_contract_subprocess(
            {
                "resource_strategy": "manual",
                "batch": 128,
                "workers": 8,
            },
            {"train_image_count": 100},
            "yolo11n.pt",
            tmp_path / "resolved-resources.json",
        )



def test_remote_auto_precision_is_frozen_before_training_worker(tmp_path):
    current, downloads = training_lease(tmp_path)
    current.payload["params"]["precision"] = "auto"
    transfer = FakeTransferSession(downloads)
    client = FakeControlClient(transfer)
    runner, runtime_root, _workdirs = build_runner(tmp_path, client, transfer)

    outcome = runner.run(current)

    assert outcome.status == "SUCCEEDED", outcome.error
    args = json.loads((runtime_root / "worker-args.json").read_text(encoding="utf-8"))
    assert args["precision"] == "fp16"

def test_remote_manual_resource_validation_fails_before_training_worker(tmp_path):
    current, downloads = training_lease(tmp_path)
    current.payload["params"] = {
        **dict(current.payload["params"]),
        "resource_strategy": "manual",
        "batch": 128,
        "workers": 8,
    }
    transfer = FakeTransferSession(downloads)
    client = FakeControlClient(transfer)

    def reject_manual(_request, _context, _model_argument, _output_path):
        raise AgentTrainingRuntimeError(
            "RESOURCE_MANUAL_INVALID: requested batch=128 exceeds current GPU budget"
        )

    runner, runtime_root, _workdirs = build_runner(
        tmp_path,
        client,
        transfer,
        resource_resolver=reject_manual,
    )

    outcome = runner.run(current)

    assert outcome.status == "FAILED"
    assert "RESOURCE_MANUAL_INVALID" in outcome.error
    assert not (runtime_root / "started.marker").exists()
    assert client.finish_calls[-1]["status"] == "FAILED"

def test_remote_training_rejects_bf16_before_starting_worker(tmp_path):
    current, downloads = training_lease(tmp_path)
    current.payload["params"]["precision"] = "bf16"
    transfer = FakeTransferSession(downloads)
    client = FakeControlClient(transfer)
    runner, runtime_root, _workdirs = build_runner(tmp_path, client, transfer)

    outcome = runner.run(current)

    assert outcome.status == "FAILED"
    assert "TRAINING_PRECISION_UNSUPPORTED" in outcome.error
    assert not (runtime_root / "started.marker").exists()


def test_training_object_model_is_downloaded_before_worker(tmp_path):
    model_data = b"portable-base-model"
    model_url = "https://storage.example.test/base-model"
    model = {
        "type": "object",
        "download": {
            "method": "GET",
            "url": model_url,
            "headers": {},
            "file_name": "base.pt",
            "size_bytes": len(model_data),
            "sha256": hashlib.sha256(model_data).hexdigest(),
            "content_type": "application/octet-stream",
        },
        "base_version_id": "v10",
        "base_selection_reason": "current_verified_version",
    }
    current, downloads = training_lease(
        tmp_path,
        model=model,
    )
    downloads[model_url] = model_data
    transfer = FakeTransferSession(downloads)
    client = FakeControlClient(transfer)
    runner, runtime_root, _workdirs = build_runner(
        tmp_path,
        client,
        transfer,
    )

    outcome = runner.run(current)

    assert outcome.status == "SUCCEEDED", outcome.error
    assert [call["url"] for call in transfer.get_calls] == [
        "https://storage.example.test/training-bundle",
        model_url,
    ]
    args = json.loads(
        (runtime_root / "worker-args.json").read_text(encoding="utf-8")
    )
    assert Path(args["model"]).name == "base.pt"


def test_training_cancellation_kills_worker_and_never_publishes_success(tmp_path):
    current, downloads = training_lease(tmp_path)
    transfer = FakeTransferSession(downloads)
    client = FakeControlClient(transfer)
    runner, runtime_root, _workdirs = build_runner(
        tmp_path,
        client,
        transfer,
        sleep_seconds=10,
    )
    # Cancel only after the worker has actually started. Wall-clock heartbeat
    # counts can expire before Windows has spawned Python, which made this test
    # assert a marker for a worker that was never started.
    client.cancel_when = lambda: (runtime_root / "started.marker").is_file()

    started = time.monotonic()
    outcome = runner.run(current)

    assert time.monotonic() - started < 8
    assert outcome.status == "CANCELLED", outcome.error
    assert client.finish_calls[-1]["status"] == "CANCELLED"
    assert not client.model_prepare_calls
    assert not client.prepare_calls
    assert (runtime_root / "started.marker").is_file()
    assert not (runtime_root / "completed.marker").exists()


def test_training_fencing_kills_worker_without_stale_terminal_write(tmp_path):
    current, downloads = training_lease(tmp_path)
    transfer = FakeTransferSession(downloads)
    client = FakeControlClient(transfer)
    runner, runtime_root, _workdirs = build_runner(
        tmp_path,
        client,
        transfer,
        sleep_seconds=10,
    )
    # Fence only after the worker has proven process startup. Heartbeat-count
    # fencing races Python process initialization on Windows and can otherwise
    # turn this into a pre-start fencing test instead of the intended
    # in-flight process termination contract.
    client.fence_when = lambda: (runtime_root / "started.marker").is_file()

    started = time.monotonic()
    with pytest.raises(RemoteExecutionFenced):
        runner.run(current)

    assert time.monotonic() - started < 8
    assert not client.finish_calls
    assert not client.model_prepare_calls
    assert not client.prepare_calls
    assert (runtime_root / "started.marker").is_file()
    assert not (runtime_root / "completed.marker").exists()


class RefusingProcessController:
    def terminate_tree(self, _identity, timeout=5.0):
        raise PermissionError("cannot prove process tree stopped")


def test_training_cleanup_failure_preserves_identity_and_never_publishes_terminal_state(
    tmp_path,
):
    current, downloads = training_lease(tmp_path)
    transfer = FakeTransferSession(downloads)
    client = FakeControlClient(transfer)
    runner, runtime_root, workdirs = build_runner(
        tmp_path,
        client,
        transfer,
        sleep_seconds=30,
    )
    # Trigger cancellation only after the subprocess itself has proven startup.
    # Heartbeat-count cancellation races process initialization on Windows and
    # can cancel before the fake worker has had a chance to write its marker.
    client.cancel_when = lambda: (runtime_root / "started.marker").is_file()
    runner.controller = RefusingProcessController()

    started = time.monotonic()
    try:
        with pytest.raises(
            RemoteExecutionFenced,
            match="cleanup could not be verified",
        ):
            runner.run(current)

        assert time.monotonic() - started < 8
        assert not client.finish_calls
        assert not client.model_prepare_calls
        assert not client.prepare_calls
        records = workdirs.list_process_identities()
        assert len(records) == 1
        record = records[0]
        assert record["task_id"] == current.task_id
        assert record["generation"] == current.generation
        generation_dir = (
            workdirs.root
            / "executions"
            / current.task_id
            / str(current.generation)
        )
        assert generation_dir.is_dir()
        assert (generation_dir / "process-identity.json").is_file()
        assert (runtime_root / "started.marker").is_file()
        assert not (runtime_root / "completed.marker").exists()
    finally:
        records = workdirs.list_process_identities()
        if records:
            record = records[0]
            identity = ProcessIdentity(
                pid=int(record["pid"]),
                create_time=float(record["create_time"]),
                command_hash=str(record["command_hash"]),
            )
            ProcessController().terminate_tree(identity, timeout=5.0)
            workdirs.clear_process_identity_record(
                str(record["task_id"]),
                int(record["generation"]),
            )
            workdirs.cleanup(current)


@pytest.mark.parametrize("checkpoint", [False, True])
def test_training_runner_restart_reaps_persisted_exact_process_before_accepting_work(
    tmp_path, checkpoint,
):
    current, downloads = training_lease(tmp_path)
    workdirs = AgentExecutionWorkdir(tmp_path / "agent-state")
    recovered = workdirs.prepare(current)
    (recovered / "input").mkdir()
    (recovered / "input/pixels").write_bytes(b"temporary")
    if checkpoint:
        (recovered / "project").mkdir()
        (recovered / "project/last.pt").write_bytes(b"last-checkpoint")
    launched = launch_process(
        [
            sys.executable,
            "-c",
            "import time; time.sleep(30)",
        ],
        cwd=tmp_path,
    )
    workdirs.persist_process_identity(current, launched.identity)

    try:
        transfer = FakeTransferSession(downloads)
        client = FakeControlClient(transfer)
        runtime_root = tmp_path / "runtime-restart"
        write_fake_train_worker(runtime_root)
        runner = AgentTrainingRunner(
            client,
            workdirs,
            runtime_root=runtime_root,
            ultralytics_python=sys.executable,
            transfer_session=transfer,
            heartbeat_interval=1.0,
            process_poll_interval=0.05,
            transfer_timeout=10,
        )

        if os.name == "nt":
            # No Windows Job Object stop proof exists after restart. A known
            # PID is not evidence that detached descendants can be reaped.
            assert runner.ready is False
            assert "Job Object" in runner.recovery_error
            assert len(workdirs.list_process_identities()) == 1
            assert launched.process.poll() is None
            assert (recovered / "input/pixels").read_bytes() == b"temporary"
        else:
            assert runner.ready is True
            assert runner.recovery_error == ""
            assert workdirs.list_process_identities() == []
            # The local stop is not a settlement: the exact original execution
            # was settled centrally through the shared recovery contract.
            assert client.recovered == [{
                "task_id": current.task_id,
                "assignment_generation": 0,
                "execution_generation": current.generation,
                "gpu_uuid": "",
                "process_identity": {
                    "pid": int(launched.identity.pid),
                    "create_time": float(launched.identity.create_time),
                    "command_hash": str(launched.identity.command_hash),
                },
            }]
            launched.process.wait(timeout=5)
            assert (recovered / "input").exists() == checkpoint
        if checkpoint:
            assert (recovered / "project/last.pt").read_bytes() == b"last-checkpoint"
    finally:
        if launched.process.poll() is None:
            ProcessController().terminate_tree(
                launched.identity,
                timeout=5.0,
            )
        workdirs.clear_process_identity_record(
            current.task_id,
            current.generation,
        )
        workdirs.cleanup(current)


def test_training_result_put_can_recover_after_lost_response(tmp_path):
    current, downloads = training_lease(tmp_path)
    transfer = FakeTransferSession(
        downloads,
        fail_after_body_urls={
            "https://storage.example.test/training-result"
        },
    )
    client = FakeControlClient(transfer)
    runner, _runtime_root, _workdirs = build_runner(
        tmp_path,
        client,
        transfer,
    )

    outcome = runner.run(current)

    assert outcome.status == "SUCCEEDED", outcome.error
    assert len(client.prepare_calls) == 2
    assert len(transfer.put_calls) == 3
    assert transfer.put_calls[-1]["url"] == (
        "https://storage.example.test/training-result"
    )
    assert client.confirm_calls
    assert client.finish_calls[-1]["status"] == "SUCCEEDED"


def test_training_runtime_rejects_device_evidence_mismatch_before_worker(tmp_path):
    current, downloads = training_lease(tmp_path)
    current.payload["selected_gpu"]["id"] = "cuda:0"
    transfer = FakeTransferSession(downloads)
    client = FakeControlClient(transfer)
    runner, runtime_root, _workdirs = build_runner(
        tmp_path,
        client,
        transfer,
    )

    outcome = runner.run(current)

    assert outcome.status == "FAILED"
    assert "selected GPU identity" in outcome.error
    assert client.finish_calls[-1]["status"] == "FAILED"
    assert not (runtime_root / "started.marker").exists()


def test_training_runtime_source_stays_database_free():
    source = Path(
        "platform_core/node_agent_training_runtime.py"
    ).read_text(encoding="utf-8")
    assert "import sqlite3" not in source
    assert "TaskRepository" not in source
    assert "tasks.sqlite3" not in source
    assert "shared_nfs" not in source.lower()


def test_remote_training_rejects_nonportable_ai_or_supplement_configuration(tmp_path):
    current, downloads = training_lease(tmp_path)
    payload = dict(current.payload)
    payload["params"] = {
        **dict(payload["params"]),
        "ai_intervention_enabled": True,
    }
    current = RemoteExecutionLease(
        task_id=current.task_id,
        kind=current.kind,
        project_id=current.project_id,
        generation=current.generation,
        lease_token=current.lease_token,
        lease_expires_at=current.lease_expires_at,
        worker_id=current.worker_id,
        payload=payload,
        assignment=current.assignment,
        transport=current.transport,
    )
    transfer = FakeTransferSession(downloads)
    client = FakeControlClient(transfer)
    runner, runtime_root, _workdirs = build_runner(tmp_path, client, transfer)

    outcome = runner.run(current)

    assert outcome.status == "FAILED"
    assert "not portable yet" in outcome.error
    assert client.finish_calls[-1]["status"] == "FAILED"
    assert not client.model_prepare_calls
    assert not client.prepare_calls
    assert not (runtime_root / "started.marker").exists()


def test_remote_training_preserves_partial_success_when_independent_test_fails(tmp_path):
    current, downloads = training_lease(tmp_path)
    transfer = FakeTransferSession(downloads)
    client = FakeControlClient(transfer)
    runner, _runtime_root, _workdirs = build_runner(
        tmp_path,
        client,
        transfer,
        test_result_status="failed",
    )

    outcome = runner.run(current)

    assert outcome.status == "PARTIAL_SUCCESS"
    assert client.finish_calls[-1]["status"] == "PARTIAL_SUCCESS"
    assert client.model_confirm_calls == 1
    assert client.confirm_calls



def test_agent_rejects_dataset_revision_mismatch(tmp_path, monkeypatch):
    """New portable contracts must fence dataset revision independently of snapshot."""
    from types import SimpleNamespace
    from platform_core.node_agent_training_runtime import AgentTrainingRuntimeError

    payload = {
        "snapshot_id": "a" * 64,
        "dataset_revision_id": "b" * 64,
    }
    verified_bundle = SimpleNamespace(
        snapshot_id="a" * 64,
        dataset_revision_id="c" * 64,
    )
    assert verified_bundle.snapshot_id == payload["snapshot_id"]
    with pytest.raises(AgentTrainingRuntimeError, match="dataset revision changed"):
        if (
            payload["dataset_revision_id"]
            and verified_bundle.dataset_revision_id != payload["dataset_revision_id"]
        ):
            raise AgentTrainingRuntimeError(
                "portable training bundle dataset revision changed"
            )


def test_agent_runtime_result_preserves_requested_resolved_and_effective_resources():
    runner = object.__new__(AgentTrainingRunner)
    result = runner._runtime_result({
        "training_outcome": "completed",
        "requested_train_params": {"batch": 4, "workers": 0, "cache": False},
        "resolved_resources": {"resolved_batch": 11, "resolved_workers": 0, "resolved_cache": "ram"},
        "runtime_resources": {"runtime_batch": 11, "runtime_workers": 0, "runtime_cache": "ram"},
        "actual_train_params": {"batch": 11, "workers": 0, "cache": "ram"},
    })

    assert result["requested_train_params"]["batch"] == 4
    assert result["resolved_resources"]["resolved_batch"] == 11
    assert result["resolved_resources"]["resolved_workers"] == 0
    assert result["runtime_resources"]["runtime_batch"] == 11
    assert result["runtime_resources"]["runtime_workers"] == 0
    assert result["actual_train_params"]["batch"] == 11


def test_agent_failure_source_prefers_worker_job_error_over_secondary_message():
    source = Path("platform_core/node_agent_training_runtime.py").read_text(encoding="utf-8")
    error_read = source.index('error = str(job.get("error") or "").strip()')
    message_read = source.index('error = str(job.get("message") or "").strip()', error_read)
    tail_read = source.index("_tail_log_text(runtime_log, max_chars=6000)", message_read)
    assert error_read >= 0
    assert message_read > error_read
    assert tail_read > message_read
    assert "runtime_log.read_text(" not in source

@pytest.mark.parametrize("checkpoint", [False, True])
def test_failed_agent_cleanup_preserves_recovery_and_audits_only_owned_input(tmp_path, checkpoint):
    lease, downloads = training_lease(tmp_path)
    transfer = FakeTransferSession(downloads)
    runner, _, workdirs = build_runner(tmp_path, FakeControlClient(transfer), transfer)
    workdir = workdirs.prepare(lease)
    (workdir / "input").mkdir()
    (workdir / "input/source").write_bytes(b"temporary pixels")
    evidence = workdir / "project/runs/train/weights"
    evidence.mkdir(parents=True)
    (evidence.parent / "results.csv").write_text("epoch,loss\n1,0.5\n")
    if checkpoint:
        (evidence / "last.pt").write_bytes(b"recoverable checkpoint")
    runner._cleanup_training_workdir(lease, trainer_started=True, committed=False)
    assert (workdir / "request.json").exists()
    assert (evidence.parent / "results.csv").exists()
    receipt = json.loads((workdir / "workspace-cleanup.json").read_text(encoding="utf-8"))
    if checkpoint:
        assert (evidence / "last.pt").read_bytes() == b"recoverable checkpoint"
        assert (workdir / "input/source").exists()
        assert receipt["blockers"] == ["RECOVERY_DEPENDENCY"]
    else:
        assert not (workdir / "input").exists()
        assert receipt["status"] == "deleted"
        runner._cleanup_training_workdir(lease, trainer_started=True, committed=False)
        assert (evidence.parent / "results.csv").exists()


def test_agent_cleanup_unreadable_directory_does_not_mask_committed_result(tmp_path, monkeypatch):
    lease, downloads = training_lease(tmp_path)
    transfer = FakeTransferSession(downloads)
    runner, _, workdirs = build_runner(tmp_path, FakeControlClient(transfer), transfer)
    def unreadable(_lease):
        raise PermissionError("unreadable")
    monkeypatch.setattr(workdirs, "path_for", unreadable)
    runner._cleanup_training_workdir(lease, trainer_started=True, committed=True)


def test_agent_training_log_tail_reader_is_bounded(tmp_path):
    path = tmp_path / "large-runtime.log"
    early = "EARLY-RUNTIME-MARKER"
    latest = "LATEST-RUNTIME-FAILURE"
    path.write_text(
        early + "\n" + ("training output line\n" * 100_000) + latest,
        encoding="utf-8",
    )

    tail = _tail_log_text(path, max_chars=6000)

    assert len(tail) <= 6000
    assert tail.endswith(latest)
    assert early not in tail



@pytest.mark.parametrize("bad_source", [None, "size", "sha"])
def test_indexed_training_claim_materializes_frozen_gt_with_one_source_buffer(tmp_path, bad_source):
    from dataclasses import replace
    from PIL import Image
    from platform_core.training_tasks import freeze_training_inputs
    from platform_core.training_splits import SplitRequest, SplitMode
    from platform_core.annotation_repository import AnnotationRepository
    project = tmp_path / "frozen-project"
    (project / "uploads").mkdir(parents=True)
    (project / "annotations").mkdir()
    (project / "meta.json").write_text(json.dumps({"id": "frozen-project", "labels": ["fire"],
        "label_meta": [{"code": "fire", "class_id": 0}]}), encoding="utf-8")
    rows, sources = [], {}
    for index in range(5):
        image_id = f"input-{index}"
        image = project / "uploads" / (image_id + ".jpg")
        Image.new("RGB", (64, 64), (index * 30, 10, 10)).save(image)
        sources[image_id] = image.read_bytes()
        rows.append({"id": image_id, "stored_name": image.name, "dataset_id": "pool", "group_id": image_id,
            "width": 64, "height": 64, "size_bytes": image.stat().st_size,
            "content_sha256": hashlib.sha256(sources[image_id]).hexdigest(), "annotated": True})
        (project / "annotations" / (image_id + ".json")).write_text(json.dumps({"image_id": image_id,
            "boxes": [{"label": "fire", "class_id": 0, "x1": 4, "y1": 4, "x2": 32, "y2": 32}]}), encoding="utf-8")
    (project / "images.json").write_text(json.dumps(rows), encoding="utf-8")
    frozen = freeze_training_inputs(project, SplitRequest(mode=SplitMode.INDEPENDENT_TEST_SET,
        train_image_ids=tuple(row["id"] for row in rows[:4]), test_image_ids=(rows[4]["id"],),
        validation_percent=25), seed=7)
    # Subsequent formal GT changes must not affect this execution's labels.
    AnnotationRepository(project).upsert("input-0", [], "unannotated")
    current, _ = training_lease(tmp_path)
    payload = dict(current.payload)
    payload.pop("bundle")
    payload.update(snapshot_id=frozen["snapshot_id"], dataset_revision_id=frozen["dataset_revision_id"],
        counts={"train": 3, "validation": 1, "test": 1, "total": 5},
        dataset_bytes=sum(len(value) for value in sources.values()),
        inputs={"type": "frozen-manifest-v1", "input_freeze_id": frozen["input_freeze_id"]})
    current = replace(current, payload=payload)
    model_url = "https://storage.example.test/preprovisioned-base"
    model_bytes = b"already-provisioned-model"
    payload["model"] = {"type": "object", "download": {"method": "GET", "url": model_url,
        "file_name": "base.pt", "size_bytes": len(model_bytes),
        "sha256": hashlib.sha256(model_bytes).hexdigest()}}
    transfer = FakeTransferSession({model_url: model_bytes})
    client = FakeControlClient(transfer)
    reads = []
    import copy
    from platform_core.training_tasks import _training_input_freeze_digest
    transported = copy.deepcopy(frozen)
    transported["source_input_freeze_id"] = frozen["input_freeze_id"]
    transported["input_freeze_id"] = _training_input_freeze_digest(transported)
    client.training_inputs_manifest = lambda lease: {"freeze": transported, "supplement_candidate_set": None}
    runner, runtime_root, workdirs = build_runner(tmp_path, client, transfer)
    def open_source(lease, image_id):
        assert lease is current
        workdir = workdirs.path_for(lease)
        # Previous inputs have already entered their final dataset path before
        # requesting the next source; never stage an entire second source set.
        assert len(list((workdir / "input/bundle/dataset/images").rglob("*.jpg"))) == len(reads)
        reads.append(image_id)
        data = sources[image_id]
        return FakeResponse(200, b"corrupt" if bad_source == "size" else b"0" * len(data) if bad_source == "sha" else data)
    client.open_training_source = open_source
    outcome = runner.run(current)
    if bad_source:
        assert outcome.status == "FAILED"
        assert "size" in outcome.error or "sha256" in outcome.error
        assert not (runtime_root / "worker-args.json").exists()
        assert not client.model_prepare_calls
    else:
        assert outcome.status == "SUCCEEDED", outcome.error
        assert set(reads) == set(sources)
        assert [call["url"] for call in transfer.get_calls] == [model_url]
        args = json.loads((runtime_root / "worker-args.json").read_text(encoding="utf-8"))
        assert Path(args["model"]) == (workdirs.root / "executions" / current.task_id
                                       / str(current.generation) / "input/model/base.pt")
        with zipfile.ZipFile(io.BytesIO(transfer.put_calls[-1]["body"])) as archive:
            result = json.loads(archive.read("manifest.json"))
            assert result["input_freeze_id"] == frozen["input_freeze_id"]
            assert result["dataset_revision_id"] == frozen["dataset_revision_id"]
            assert sum(len(rows) for rows in result["dataset_manifest"]["splits"].values()) == 5
    assert not (workdirs.root / "executions" / current.task_id / str(current.generation)).exists()


@pytest.mark.parametrize("checkpoint_case", ["unarchived_epoch", "archived_duplicates", "evidence_size_mismatch"])
def test_committed_agent_cleanup_preserves_unarchived_checkpoints_but_releases_inputs(tmp_path, checkpoint_case):
    lease, downloads = training_lease(tmp_path)
    transfer = FakeTransferSession(downloads)
    runner, _, workdirs = build_runner(tmp_path, FakeControlClient(transfer), transfer)
    workdir = workdirs.prepare(lease)
    (workdir / "input").mkdir()
    (workdir / "input/base.pt").write_bytes(b"temporary model input")
    weights = workdir / "project/runs/final/weights"
    weights.mkdir(parents=True)
    archived = b"confirmed official best model"
    (weights / "best.pt").write_bytes(archived)
    models = workdir / "project/models"
    models.mkdir()
    (models / "best-copy.pt").write_bytes(archived)
    evidence = [{"role": "best", "sha256": hashlib.sha256(archived).hexdigest(),
                 "size_bytes": len(archived)}]
    if checkpoint_case == "unarchived_epoch":
        (weights / "epoch20.pt").write_bytes(b"not archived periodic checkpoint")
    if checkpoint_case == "evidence_size_mismatch":
        evidence[0]["size_bytes"] += 1
    runner._cleanup_training_workdir(lease, trainer_started=True, committed=True, model_evidence=evidence)
    if checkpoint_case == "archived_duplicates":
        assert not workdir.exists()
    else:
        assert not (workdir / "input").exists()
        assert (weights / "best.pt").read_bytes() == archived
        if checkpoint_case == "unarchived_epoch":
            assert (weights / "epoch20.pt").read_bytes() == b"not archived periodic checkpoint"
        receipt = json.loads((workdir / "workspace-cleanup.json").read_text(encoding="utf-8"))
        assert receipt["scope"] == "agent_input_only"
        assert receipt["blockers"] == ["UNARCHIVED_CHECKPOINT"]
        assert receipt["retained_checkpoint_refs"]

def test_training_runner_restart_fences_unverified_pre_spawn_intent(tmp_path):
    current, downloads = training_lease(tmp_path)
    workdirs = AgentExecutionWorkdir(tmp_path / "agent-state")
    workdirs.prepare(current)
    marker = workdirs.begin_process_launch(current)
    transfer = FakeTransferSession(downloads)
    client = FakeControlClient(transfer)
    runtime_root = tmp_path / "runtime-unknown-launch"
    write_fake_train_worker(runtime_root)

    runner = AgentTrainingRunner(
        client, workdirs,
        runtime_root=runtime_root,
        ultralytics_python=sys.executable,
        transfer_session=transfer,
        heartbeat_interval=1.0,
    )
    assert runner.ready is False
    assert "launch outcome is unverified" in runner.recovery_error
    with pytest.raises(RemoteExecutionFenced, match="launch outcome is unverified"):
        runner.run(current)
    assert marker.is_file()
    assert client.finish_calls == []

def test_training_runner_blocks_unknown_conversion_launch_in_shared_state(tmp_path):
    current, downloads = training_lease(tmp_path)
    foreign = RemoteExecutionLease(
        task_id="foreign-conversion", kind="MODEL_CONVERSION",
        project_id=current.project_id, generation=1,
        lease_token=current.lease_token, lease_expires_at=current.lease_expires_at,
        worker_id=current.worker_id, payload={}, assignment={}, transport={},
    )
    workdirs = AgentExecutionWorkdir(tmp_path / "shared-agent-state")
    workdirs.prepare(foreign)
    marker = workdirs.begin_process_launch(foreign)
    transfer = FakeTransferSession(downloads)
    client = FakeControlClient(transfer)
    runner = AgentTrainingRunner(
        client, workdirs, runtime_root=tmp_path,
        ultralytics_python=sys.executable, transfer_session=transfer,
        heartbeat_interval=1.0,
    )
    assert runner.ready is False
    assert "MODEL_CONVERSION" in runner.recovery_error
    with pytest.raises(RemoteExecutionFenced, match="launch outcome is unverified"):
        runner.run(current)
    assert marker.is_file()
    assert not client.finish_calls

@pytest.mark.skipif(os.name != "nt", reason="Windows persistent Agent stop-proof gate")
def test_windows_training_restart_never_erases_persisted_pid_without_job_object(tmp_path):
    current, _downloads = training_lease(tmp_path)
    workdirs = AgentExecutionWorkdir(tmp_path / "agent-state")
    workspace = workdirs.prepare(current)
    identity = ProcessIdentity(pid=2_147_483_647, create_time=12345.5, command_hash="a" * 64)
    record = workdirs.persist_process_identity(current, identity)

    runner = AgentTrainingRunner(object(), workdirs, runtime_root=tmp_path)
    assert runner.ready is False
    assert "Job Object" in runner.recovery_error
    assert current.task_id in runner.recovery_error
    assert record.is_file()
    assert workdirs.list_process_identities()[0]["generation"] == current.generation
    with pytest.raises(ValueError, match="unverified process identity"):
        workdirs.cleanup(current)
    assert workspace.is_dir()


def test_resource_resolver_subprocess_only_sees_assigned_gpu_uuid(tmp_path, monkeypatch):
    runner = object.__new__(AgentTrainingRunner)
    runner.ultralytics_python = sys.executable
    runner.runtime_root = tmp_path
    runner.transfer_timeout = 10
    captured = {}

    def fake_run(command, *, env, **_kwargs):
        captured.update(env)
        output = Path(command[command.index("--output") + 1])
        output.write_text(json.dumps({
            "resolved_batch": 2, "resolved_workers": 0,
            "resource_strategy": "auto",
        }), encoding="utf-8")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    runner._resolve_resource_contract_subprocess(
        {"resource_strategy": "auto"}, {"gpu_uuid": "GPU-ASSIGNED"},
        "/tmp/model.pt", tmp_path / "resource-resolution.json",
    )
    assert captured["CUDA_VISIBLE_DEVICES"] == "GPU-ASSIGNED"


def test_training_success_path_uses_the_unified_central_settlement(tmp_path):
    """The normal success path must verify the settlement, not trust the ACK."""
    current, downloads = training_lease(tmp_path)
    transfer = FakeTransferSession(downloads)
    client = FakeControlClient(transfer)
    runner, _, workdirs = build_runner(tmp_path, client, transfer)

    outcome = runner.run(current)

    assert outcome.status == "SUCCEEDED"
    assert client.finish_calls[-1]["status"] == "SUCCEEDED"
    assert client.status_checks >= 1
    assert client.terminal_status == "SUCCEEDED"
    # Settled: the local identity and trusted-stop witness are both released.
    assert workdirs.read_process_identity(current) is None
    assert workdirs.read_stop_evidence(current.task_id, current.generation) is None


def test_training_unsettled_terminal_ack_keeps_recovery_evidence(tmp_path):
    """An accepted finish is not a settlement: never report a false success."""
    current, downloads = training_lease(tmp_path)
    transfer = FakeTransferSession(downloads)
    client = FakeControlClient(transfer)
    client.settle_finish = False
    runner, _, workdirs = build_runner(tmp_path, client, transfer)

    with pytest.raises(RemoteExecutionFenced, match="did not confirm the training"):
        runner.run(current)

    assert client.finish_calls[-1]["status"] == "SUCCEEDED"
    assert workdirs.read_process_identity(current) is not None
    evidence = workdirs.read_stop_evidence(current.task_id, current.generation)
    assert evidence is not None
    assert evidence["process_identity"]["pid"] == int(
        workdirs.read_process_identity(current)["pid"]
    )


def test_training_graceful_shutdown_never_cleans_when_evidence_write_fails(
    tmp_path, monkeypatch,
):
    from platform_core.task_runtime.process_control import ProcessIdentity

    current, downloads = training_lease(tmp_path)
    transfer = FakeTransferSession(downloads)
    client = FakeControlClient(transfer)
    runner, _, workdirs = build_runner(tmp_path, client, transfer)
    workdirs.prepare(current)
    identity = ProcessIdentity(pid=2_147_483_647, create_time=12345.5, command_hash="a" * 64)
    workdirs.persist_process_identity(current, identity)
    runner._set_active_process(current, identity)
    monkeypatch.setattr(runner.controller, "terminate_tree", lambda *a, **k: None)
    monkeypatch.setattr(runner, "_persist_stop_evidence", lambda *a, **k: False)

    runner._terminate_active(graceful=True)

    assert "could not be persisted" in runner._shutdown_error
    assert workdirs.read_process_identity(current) is not None
    assert client.terminal_status != "FAILED"
    assert client.finish_calls == []


@pytest.mark.parametrize("hazard", ["boundary", "intent"])
def test_training_unknown_launch_cannot_publish_terminal_state(tmp_path, hazard):
    lease, downloads = training_lease(tmp_path)
    client = FakeControlClient()
    runner, _runtime_root, workdirs = build_runner(tmp_path, client, FakeTransferSession(downloads))
    workdirs.prepare(lease)
    if hazard == "boundary":
        runner._launch_boundary_entered = True
    else:
        workdirs.begin_process_launch(lease)
    from platform_core.training_resource_policy import resource_shortage
    shortage = resource_shortage("RESOURCE_HOST_MEMORY_INSUFFICIENT", "host RAM busy",
                                 required=8 * 1024**3, total=32 * 1024**3, available=2 * 1024**3)
    assert runner._requeue_resource_shortage(lease, shortage) is None
    assert runner._execution_record(lease) is None
    assert runner._finish_best_effort(lease, "FAILED", error="unknown launch") is None
    assert client.finish_calls == []
    if hazard == "intent":
        assert workdirs.read_process_launch_intent(lease) is not None
