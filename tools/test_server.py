import os
import subprocess
import sys
import tempfile
from pathlib import Path

import uvicorn
from cryptography.fernet import Fernet


project_root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(project_root))
test_data_dir = Path(tempfile.mkdtemp(prefix="xjalgo-browser-")).resolve()
os.environ["MC_TRAIN_DATA_DIR"] = str(test_data_dir)
os.environ["MC_PLATFORM_VERSION"] = "browser-test"
os.environ["MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS"] = "1"
# Exercise the same encrypted file backend on desktop and isolated headless CI.
# Keep both its random key and its encrypted records away from the host keyring.
os.environ["PYTHON_KEYRING_BACKEND"] = "keyring.backends.fail.Keyring"
os.environ["MC_SECRET_MASTER_KEY"] = Fernet.generate_key().decode("ascii")
os.environ["MC_SECRET_FILE"] = str(test_data_dir / "secure" / "secrets.enc.json")
# Runtime detection imports Ultralytics in a child process. Keep its settings
# inside the isolated test repository as well, instead of depending on (or
# modifying) the signed-in user's AppData configuration.
test_ultralytics_dir = test_data_dir / "ultralytics"
test_ultralytics_dir.mkdir()
os.environ["YOLO_CONFIG_DIR"] = str(test_ultralytics_dir)


def _lifecycle(message: str) -> None:
    # Bounded, one-line lifecycle markers: a run that loses the server or resets
    # a connection can be diagnosed from CI logs without guessing.
    print(f"[test-server] {message} pid={os.getpid()} data={test_data_dir}", flush=True)


_lifecycle("starting")
import atexit

_storage_worker = subprocess.Popen(
    [
        sys.executable, str(project_root / "task_worker.py"),
        "--data-dir", str(test_data_dir), "--roles", "storage",
        "--worker-id", f"browser-test-storage-worker-{os.getpid()}",
    ],
    cwd=str(project_root),
    env=dict(os.environ),
    stdin=subprocess.DEVNULL,
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
)

def _stop_storage_worker() -> None:
    try:
        _storage_worker.terminate()
        _storage_worker.wait(timeout=10)
    except Exception:
        try:
            _storage_worker.kill()
        except Exception:
            pass
    _lifecycle("stopped")


atexit.register(_stop_storage_worker)
uvicorn.run(
    "app:app", host="127.0.0.1", port=int(os.environ.get("MC_BROWSER_TEST_PORT", "8011")),
    log_level="info", access_log=True,
)
