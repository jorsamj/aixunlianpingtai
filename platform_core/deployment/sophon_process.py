"""Bound an SDK stage while retaining the Worker-owned Linux process group."""

import ctypes
import json
import os
import subprocess
import tempfile
import time
import sys
from pathlib import Path

import psutil


class StageProcessLeak(RuntimeError):
    """A stage left child processes after its leader exited."""


class StageCleanupUnverified(RuntimeError):
    """The stage cannot prove its processes stopped writing."""


class StageTimeout(subprocess.TimeoutExpired):
    """The stage deadline expired and its process scope was drained."""


def _drain_scope(process):
    scope = psutil.Process()
    had_members = False
    deadline = time.monotonic() + 5
    while True:
        process.poll()
        members = scope.children(recursive=True)
        if not members and process.returncode is not None:
            return had_members
        for member in members:
            try:
                if member.status() == psutil.STATUS_ZOMBIE:
                    if member.pid != process.pid and member.ppid() == scope.pid:
                        os.waitpid(member.pid, os.WNOHANG)
                    continue
                had_members |= member.pid != process.pid
                member.kill()
            except (psutil.NoSuchProcess, ChildProcessError):
                continue
            except psutil.AccessDenied as error:
                raise StageCleanupUnverified("无法终止 SDK 阶段进程") from error
        if time.monotonic() >= deadline:
            raise StageCleanupUnverified("SDK 阶段进程退出尚未核验")
        time.sleep(0.05)


def _execute_scope(receipt, timeout, worker_pid, command):
    # Linux adopts descendants whose immediate parent exits into this helper.
    # No other task is launched here, and the helper never changes PGID/SID.
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(36, 1, 0, 0, 0):  # PR_SET_CHILD_SUBREAPER
        raise OSError(ctypes.get_errno(), "cannot establish Sophon child scope")
    process = subprocess.Popen(command)
    expired = False
    stopped = False
    deadline = time.monotonic() + timeout if timeout is not None else None
    stop_file = Path(receipt).with_suffix(".stop")
    try:
        while process.poll() is None:
            if stop_file.exists() or os.getppid() != worker_pid:
                stopped = True
                break
            if deadline is not None and time.monotonic() >= deadline:
                expired = True
                break
            time.sleep(0.05)
    finally:
        leaked = _drain_scope(process)
    with open(receipt, "w", encoding="utf-8") as stream:
        json.dump({"returncode": process.returncode, "timeout": expired, "leaked": leaked,
                   "stopped": stopped}, stream)


def run_stage(command, *, cwd, env, timeout=None, on_line):
    """Stream complete lines and verify cleanup, including a leaderless stage."""
    child_env = dict(os.environ if env is None else env)
    # Preserve the task runtime group token for cancellation/recovery.
    if os.environ.get("DSH_PROCESS_GROUP_TOKEN"):
        child_env["DSH_PROCESS_GROUP_TOKEN"] = os.environ["DSH_PROCESS_GROUP_TOKEN"]
    output = bytearray()
    pending = b""
    with tempfile.TemporaryDirectory(prefix="sophon-stage-") as temp:
        log_path = os.path.join(temp, "output.log")
        receipt = os.path.join(temp, "receipt.json")
        stop_file = Path(receipt).with_suffix(".stop")
        deadline = time.monotonic() + timeout + 8 if timeout is not None else None
        with open(log_path, "wb") as sink, open(log_path, "rb") as reader:
            process = subprocess.Popen([sys.executable, os.path.abspath(__file__), receipt, str(timeout),
                                        str(os.getpid()), *command],
                                       cwd=cwd, env=child_env, stdout=sink, stderr=subprocess.STDOUT)

            def consume(final=False):
                nonlocal pending
                chunk = reader.read()
                output.extend(chunk)
                lines = (pending + chunk).split(b"\n")
                pending = lines.pop()
                for line in lines:
                    on_line(line.rstrip(b"\r").decode("utf-8", "replace"))
                if final and pending:
                    on_line(pending.decode("utf-8", "replace"))

            try:
                while process.poll() is None:
                    consume()
                    if deadline is not None and time.monotonic() >= deadline:
                        raise StageCleanupUnverified("SDK 辅助进程超过外层执行期限")
                    time.sleep(0.1)
                consume(final=True)
            except BaseException:
                stop_file.touch()
                try:
                    process.wait(timeout=6)
                except subprocess.TimeoutExpired as error:
                    raise StageCleanupUnverified("SDK 辅助进程未在清理期限内退出") from error
                raise
            if process.returncode != 0 or not os.path.isfile(receipt):
                raise StageCleanupUnverified("SDK 阶段子进程清理未取得有效回执")
            with open(receipt, encoding="utf-8") as stream:
                outcome = json.load(stream)
            if outcome["stopped"]:
                raise StageCleanupUnverified("SDK 阶段已中断")
            if outcome["timeout"]:
                raise StageTimeout(command, timeout, output=bytes(output))
            if outcome["leaked"]:
                raise StageProcessLeak("SDK 阶段进程退出后仍有子进程，已清理并拒绝认定该阶段通过")
            return subprocess.CompletedProcess(command, outcome["returncode"], output.decode("utf-8", "replace"))


if __name__ == "__main__":
    _, receipt, timeout, worker_pid, *command = sys.argv
    _execute_scope(receipt, None if timeout == "None" else float(timeout), int(worker_pid), command)
