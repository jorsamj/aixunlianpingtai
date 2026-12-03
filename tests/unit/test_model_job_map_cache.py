"""The pending-model job map is cached but invalidated by any job.json change."""
from __future__ import annotations

import json
import time
from pathlib import Path

import app as app_module


def _job(project: Path, name: str, model: str) -> Path:
    folder = project / "jobs" / name
    folder.mkdir(parents=True)
    path = folder / "job.json"
    path.write_text(json.dumps({"id": name, "algorithm_name": name, "models": [model]}), encoding="utf-8")
    return path


def _bump(path: Path) -> None:
    stamp = time.time() + 5
    path.touch()
    import os
    os.utime(path, (stamp, stamp))


def test_the_map_is_reused_only_while_the_jobs_directory_is_unchanged(tmp_path):
    project = tmp_path / "project"
    (project / "models").mkdir(parents=True)
    first = _job(project, "job-a", "models/a.pt")

    initial = app_module._model_job_map(project)
    assert initial["a.pt"]["id"] == "job-a"
    assert app_module._model_job_map(project) is initial  # unchanged signature -> cached object

    _job(project, "job-b", "models/b.pt")
    added = app_module._model_job_map(project)
    assert added is not initial and added["b.pt"]["id"] == "job-b"

    first.write_text(json.dumps({"id": "job-a", "algorithm_name": "renamed", "models": ["models/a.pt"]}),
                     encoding="utf-8")
    _bump(first)
    renamed = app_module._model_job_map(project)
    assert renamed is not added and renamed["a.pt"]["algorithm_name"] == "renamed"
