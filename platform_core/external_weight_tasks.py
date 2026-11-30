from __future__ import annotations

from pathlib import Path
from typing import Any

from .external_algorithm_platform import ExternalAlgorithmPlatformService
from .secrets import KeyringSecretStore
from .task_runtime import TaskKind

PROGRESS_REF = "progress.json"


class ExternalWeightDownloadHandler:
    def __init__(self, data_dir: str | Path) -> None:
        self.data_dir = Path(data_dir).expanduser().resolve()

    def run(self, context):
        request = context.artifacts.read_json(
            context.task.task_id, context.task.payload_ref, default=None,
        )
        if not isinstance(request, dict):
            raise ValueError("external weight download request is missing")
        project_id = str(request.get("project_id") or "").strip()
        if not project_id:
            raise ValueError("project_id is required")
        limit = max(1, min(int(request.get("limit") or 20), 100))
        if context.cancel_requested():
            raise InterruptedError("external weight download cancelled")
        service = ExternalAlgorithmPlatformService(
            data_dir=self.data_dir,
            secret_store_factory=lambda: KeyringSecretStore(),
        )
        def progress(state: dict[str, Any]) -> None:
            payload = {**state, "stage": "downloading"}
            context.artifacts.atomic_write_json(
                context.task.task_id, PROGRESS_REF, payload,
            )
            context.save_checkpoint(payload)
            context.repository.heartbeat(
                context.task.task_id,
                context.lease.lease_token,
                stage="downloading",
                current_item=str(state.get("current_item") or ""),
            )

        totals = {"attempted": 0, "downloaded": 0, "failed": 0, "skipped": 0, "remaining": 0}
        for _batch in range(5):
            result = service.download_pending_weights(
                project_id=project_id, limit=limit,
                on_progress=progress, should_cancel=context.cancel_requested,
            )
            for key in ("attempted", "downloaded", "failed", "skipped"):
                totals[key] += int(result.get(key) or 0)
            totals["remaining"] = int(result.get("remaining") or 0)
            if totals["remaining"] <= 0:
                break
        result = {**totals, "checkpoint": result.get("checkpoint", "")}
        context.artifacts.atomic_write_json(
            context.task.task_id, PROGRESS_REF,
            {**result, "stage": "completed"},
        )
        context.save_checkpoint(result)
        context.repository.heartbeat(
            context.task.task_id,
            context.lease.lease_token,
            stage="completed",
            current_item=project_id,
        )
        return result


def worker_registration(data_dir: Path):
    return {
        "handlers": {TaskKind.EXTERNAL_WEIGHT_DOWNLOAD: ExternalWeightDownloadHandler(data_dir)},
        "capabilities": {"external.weight.download"},
    }


__all__ = ["ExternalWeightDownloadHandler", "PROGRESS_REF", "worker_registration"]
