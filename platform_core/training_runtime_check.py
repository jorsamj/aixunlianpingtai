"""Canonical local training-runtime verification owner.

The authoritative answer to "can this interpreter actually run Ultralytics
training" is a real import probe: Torch, TorchVision, Ultralytics and ``YOLO``
in the interpreter that will run the training. That import is a heavyweight
cold start (seconds to tens of seconds), so it must not run on the HTTP
admission thread of a durable background creation.

Two callers, one owner:

* ``platform_core.remote_training_tasks`` runs :func:`verify_training_runtime`
  inside the formal ``TRAINING_PREPARE`` phase, before the expensive input
  work. The parent ``TRAINING`` task keeps ``training.input.ready`` and therefore
  cannot be claimed for GPU execution until preparation succeeds.
* the legacy/synchronous creation path keeps its original immediate answer and
  is the only place that still verifies on the request thread.

There is deliberately no cross-request cache here: an interpreter path plus file
identity is not evidence that the installed Torch/Ultralytics dependency tree is
intact, so the import is re-run whenever the answer is actually needed.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

# The exact packages a local Ultralytics training needs.
TRAINING_RUNTIME_IMPORT_PROBE = (
    "import torch, torchvision, ultralytics; from ultralytics import YOLO; "
    "print(torch.__version__, torchvision.__version__, ultralytics.__version__)"
)

DEFAULT_RUNTIME_PROBE_TIMEOUT_SECONDS = 30


class TrainingRuntimeUnavailable(RuntimeError):
    """The configured training interpreter cannot run Ultralytics training."""

    def __init__(self, message: str, *, detail: str = "") -> None:
        super().__init__(str(message))
        self.message = str(message)
        self.detail = str(detail or "")


def require_training_interpreter(python_path: str | os.PathLike[str]) -> str:
    """Cheap identity check: the configured training interpreter is usable.

    This is deliberately *not* an environment verification. A durable background
    creation uses it to fail fast on an obvious configuration error (missing or
    non-executable interpreter) while leaving the real import to TRAINING_PREPARE.
    """
    text = str(python_path or "").strip()
    if not text:
        raise TrainingRuntimeUnavailable("本机训练解释器未配置")
    path = Path(text)
    try:
        exists = path.exists()
    except OSError as error:
        raise TrainingRuntimeUnavailable("训练环境检查失败：" + str(error)) from error
    if not exists:
        raise TrainingRuntimeUnavailable("本机训练解释器不存在：" + text)
    try:
        is_file = path.is_file()
    except OSError as error:
        raise TrainingRuntimeUnavailable("训练环境检查失败：" + str(error)) from error
    if not is_file:
        raise TrainingRuntimeUnavailable("本机训练解释器不是可执行文件：" + text)
    if not os.access(path, os.X_OK):
        raise TrainingRuntimeUnavailable("本机训练解释器不可执行：" + text)
    return text


def verify_training_runtime(
    python_path: str | os.PathLike[str],
    *,
    timeout: float = DEFAULT_RUNTIME_PROBE_TIMEOUT_SECONDS,
    cwd: str | os.PathLike[str] | None = None,
    runner=None,
) -> str:
    """Run the authoritative import probe in the training interpreter.

    Returns the probe's version line. Raises :class:`TrainingRuntimeUnavailable`
    with the existing user-facing wording on any failure; nothing is cached.
    """
    interpreter = require_training_interpreter(python_path)
    if runner is not None:
        return runner(interpreter)
    try:
        completed = subprocess.run(
            [interpreter, "-c", TRAINING_RUNTIME_IMPORT_PROBE],
            **({"cwd": str(cwd)} if cwd is not None else {}),
            capture_output=True, text=True, errors="replace", timeout=timeout,
            env={**os.environ.copy(), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        )
    except Exception as error:
        raise TrainingRuntimeUnavailable("训练环境检查失败：" + str(error)) from error
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "未知错误").strip().splitlines()
        raise TrainingRuntimeUnavailable("训练环境不可用：" + " | ".join(detail[-5:]))
    return (completed.stdout or "").strip()


__all__ = [
    "DEFAULT_RUNTIME_PROBE_TIMEOUT_SECONDS",
    "TRAINING_RUNTIME_IMPORT_PROBE",
    "TrainingRuntimeUnavailable",
    "require_training_interpreter",
    "verify_training_runtime",
]
