from pathlib import Path

from platform_core.task_runtime import TaskKind
from platform_core.worker_registry import resolve_worker_registration


def test_external_weight_download_worker_registration(tmp_path: Path):
    registration = resolve_worker_registration(tmp_path, {"external-weights"})
    assert TaskKind.EXTERNAL_WEIGHT_DOWNLOAD in registration.handlers
    assert "external.weight.download" in registration.capabilities
    assert registration.handlers[TaskKind.EXTERNAL_WEIGHT_DOWNLOAD].data_dir == tmp_path.resolve()


def test_handler_continues_until_no_remaining(tmp_path: Path, monkeypatch):
    from platform_core import external_weight_tasks
    calls = []
    def fake(self, **kwargs):
        calls.append(kwargs)
        remaining = 2 if len(calls) == 1 else 0
        return {"attempted": 1, "downloaded": 1, "failed": 0, "skipped": 0, "remaining": remaining, "checkpoint": "x"}
    monkeypatch.setattr(external_weight_tasks.ExternalAlgorithmPlatformService, "download_pending_weights", fake)
    class Artifacts:
        def read_json(self, *_args, **_kwargs): return {"project_id": "p", "limit": 1}
        def atomic_write_json(self, *_args, **_kwargs): pass
    class Repo:
        def heartbeat(self, *_args, **_kwargs): pass
    class Context:
        task = type("T", (), {"task_id": "t", "payload_ref": "request.json"})()
        lease = type("L", (), {"lease_token": "lease"})()
        artifacts = Artifacts()
        repository = Repo()
        def cancel_requested(self): return False
        def save_checkpoint(self, _payload): pass
    result = external_weight_tasks.ExternalWeightDownloadHandler(tmp_path).run(Context())
    assert len(calls) == 2
    assert result["downloaded"] == 2 and result["remaining"] == 0
