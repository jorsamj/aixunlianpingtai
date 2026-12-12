"""Standard-library-only proof that PT registration never runs untrusted code."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from platform_core.mother_model_assets import (
    asset_selection, get_asset, initial_asset, list_assets, put_asset,
    verify_checkpoint_in_sandbox, verify_registered_asset, verifier_environment_status,
    public_asset_status, _run_bounded_probe, verify_trusted_official_checkpoint,
    _sandbox_failure, _sandbox_mount_plan, _sandbox_command,
)


class MotherModelRegistryTests(unittest.TestCase):
    def test_official_approval_requires_exact_pinned_bytes_and_safe_zip(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "yolo11n.pt"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("archive/data.pkl", b"D" * 2048)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            official = {"yolo11n.pt": (path.stat().st_size, digest)}
            with patch("platform_core.mother_model_assets._OFFICIAL_YOLO11_DETECT", official), \
                 patch("platform_core.mother_model_assets.shutil.which", return_value=None):
                passed = verify_trusted_official_checkpoint(path)
                self.assertEqual(passed["validation_status"], "VERIFIED")
                self.assertEqual(passed["verification_method"], "official_release_sha256")
                self.assertEqual(passed["nc"], 80)
                self.assertEqual(passed["names"][0], "person")
                path.write_bytes(path.read_bytes() + b"tamper")
                self.assertIsNone(verify_trusted_official_checkpoint(path))
                path.write_bytes(b"not a torch checkpoint" * 200)
                self.assertIsNone(verify_trusted_official_checkpoint(path))

    def test_fake_pt_is_recorded_but_never_selectable(self):
        with tempfile.TemporaryDirectory() as root:
            home = Path(root)
            path = home / "models" / "bad.pt"
            path.parent.mkdir()
            path.write_bytes(b"untrusted pickle-shaped bytes" * 100)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            asset = initial_asset(home, path, digest)
            self.assertEqual(asset["validation_status"], "UNVERIFIED")
            self.assertFalse(asset["trainable"])
            self.assertIsNone(asset_selection(home, asset["asset_id"]))
            self.assertEqual(verify_checkpoint_in_sandbox(path)["validation_status"], "INVALID")

    def test_index_is_idempotent_and_rejects_modified_hash_even_if_marked_verified(self):
        with tempfile.TemporaryDirectory() as root:
            home = Path(root)
            path = home / "models" / "valid.pt"
            path.parent.mkdir()
            path.write_bytes(b"w" * 2048)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            first = initial_asset(home, path, digest)
            self.assertEqual(initial_asset(home, path, digest)["asset_id"], first["asset_id"])
            self.assertEqual(len(list_assets(home)), 1)
            put_asset(home, {"asset_id": first["asset_id"], "validation_status": "VERIFIED", "trainable": True})
            self.assertIsNotNone(asset_selection(home, first["asset_id"]))
            path.write_bytes(b"x" * 2048)
            self.assertIsNone(asset_selection(home, first["asset_id"]))

    def test_torch_zip_with_nonempty_pickle_requires_sandbox(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "weights.pt"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("archive/data.pkl", b"Y" * 2048)
            with patch("platform_core.mother_model_assets.shutil.which", return_value=None):
                inspected = verify_checkpoint_in_sandbox(path)
            self.assertEqual(inspected["validation_status"], "SANDBOX_UNAVAILABLE")
            self.assertFalse(inspected["trainable"])

    @unittest.skipUnless(sys.platform == "linux", "Linux bwrap paths only")
    def test_verifier_environment_reports_missing_tool_and_hidden_runtime(self):
        with patch("platform_core.mother_model_assets.shutil.which", return_value=None):
            self.assertEqual(verifier_environment_status()["code"], "PT_SANDBOX_NOT_CONFIGURED")
        with patch("platform_core.mother_model_assets.shutil.which", return_value="/usr/bin/bwrap"):
            with patch.dict("os.environ", {"MC_MOTHER_MODEL_VERIFY_PYTHON": sys.executable}):
                result = verifier_environment_status()
                self.assertIn(result["status"], {"CONFIGURED", "UNAVAILABLE"})
            with tempfile.TemporaryDirectory() as tmp:
                python = Path(tmp) / "python"
                python.write_bytes(b"executable")
                python.chmod(0o755)
                self.assertEqual(verifier_environment_status(python_executable=str(python))["code"],
                                 "PT_PYTHON_RUNTIME_NOT_ISOLATABLE")

    def test_checking_state_recovers_to_retry_without_mutating_asset(self):
        original = {"validation_status": "CHECKING", "validation_started_at": 10, "trainable": False}
        self.assertEqual(public_asset_status(original, now=190)["validation_status"], "CHECKING")
        projected = public_asset_status(original, now=200)
        self.assertEqual(projected["validation_status"], "INTERRUPTED")
        self.assertEqual(projected["validation_error"], "PT_VERIFY_INTERRUPTED")
        self.assertEqual(original["validation_status"], "CHECKING")

    @unittest.skipUnless(sys.platform == "linux", "POSIX selectors/process groups only")
    def test_harmless_probe_output_is_bounded_and_timeout_kills_child(self):
        returncode, stdout, stderr = _run_bounded_probe([sys.executable, "-I", "-c", "print('OK')"], timeout=5)
        self.assertEqual((returncode, stdout.strip(), stderr), (0, "OK", ""))
        with self.assertRaises(OverflowError):
            _run_bounded_probe([sys.executable, "-I", "-c", "print('a'*200000)"], timeout=5)
        with self.assertRaises(subprocess.TimeoutExpired):
            _run_bounded_probe([sys.executable, "-I", "-c", "import time; time.sleep(5)"], timeout=1)

    def test_verifier_classifies_missing_dependency_and_namespace_separately(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "weights.pt"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("archive/data.pkl", b"Y" * 2048)
            ready = {"status": "CONFIGURED", "code": ""}
            with patch("platform_core.mother_model_assets.verifier_environment_status", return_value=ready), \
                 patch("platform_core.mother_model_assets.shutil.which", return_value="/usr/bin/bwrap"), \
                 patch("platform_core.mother_model_assets._run_bounded_probe", return_value=(44, "MODEL_PROBE_ENV:PT_VERIFY_DEPENDENCY_MISSING", "")):
                result = verify_checkpoint_in_sandbox(path)
            self.assertEqual(result["validation_error"], "PT_VERIFY_DEPENDENCY_MISSING")
            self.assertEqual(result["validation_status"], "SANDBOX_UNAVAILABLE")
            with patch("platform_core.mother_model_assets.verifier_environment_status", return_value=ready), \
                 patch("platform_core.mother_model_assets.shutil.which", return_value="/usr/bin/bwrap"), \
                 patch("platform_core.mother_model_assets._run_bounded_probe", return_value=(1, "", "bwrap: namespace operation not permitted")):
                result = verify_checkpoint_in_sandbox(path)
            self.assertEqual(result["validation_error"], "PT_SANDBOX_NOT_EXECUTABLE")
            self.assertFalse(result["trainable"])

    def test_synthetic_detector_requires_real_sandbox_success_and_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "weights.pt"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("archive/data.pkl", b"Y" * 2048)
            output='MODEL_PROBE_JSON:{"names":["person","tangzhe"],"nc":2,"task":"detect","architecture":"DetectionModel","framework":"ultralytics"}'
            with patch.dict("os.environ", {"MC_MOTHER_MODEL_VERIFY_PYTHON": "/opt/changlian-model-verifier-v1/bin/python"}), \
                 patch("platform_core.mother_model_assets.verifier_environment_status", return_value={"status":"CONFIGURED"}), \
                 patch("platform_core.mother_model_assets.shutil.which", return_value="/usr/bin/bwrap"), \
                 patch("platform_core.mother_model_assets._run_bounded_probe", return_value=(0, output, "")) as runner:
                result=verify_checkpoint_in_sandbox(path)
            self.assertEqual(result["validation_status"], "VERIFIED")
            self.assertEqual(result["names"], ["person", "tangzhe"])
            command=runner.call_args.args[0]
            self.assertIn("--unshare-all", command)
            self.assertIn("--clearenv", command)
            self.assertIn("-I", command)
            self.assertIn(os.path.abspath("/opt/changlian-model-verifier-v1/bin/python"), command)  # Preserve venv prefix.


class SandboxMountCompatibilityTests(unittest.TestCase):
    """Missing optional roots are skipped; everything else still fails closed."""

    @staticmethod
    def _make_roots(root: Path, names):
        for name in names:
            (root / name).mkdir()

    @staticmethod
    def _torch_zip(root: Path) -> Path:
        path = root / "weights.pt"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("archive/data.pkl", b"Y" * 2048)
        return path

    def test_absent_optional_roots_are_skipped_and_existing_roots_keep_masking(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._make_roots(root, ("root", "home", "var", "mnt", "run", "tmp"))
            plan = _sandbox_mount_plan(root, platform_name="linux")
            self.assertTrue(plan["ok"], plan)
            masks = {Path(item) for item in plan["masks"]}
            for name in ("root", "home", "var", "mnt", "run", "tmp"):
                self.assertIn(root / name, masks)
            self.assertNotIn(root / "data", masks)
            self.assertNotIn(root / "workspace", masks)
            self.assertEqual({Path(item) for item in plan["absent"]},
                             {root / "data", root / "workspace"})
            model = root / "model.pt"
            model.write_bytes(b"probe")
            command = _sandbox_command(
                wrapper="/usr/bin/bwrap", python=Path("/opt/verifier/bin/python"),
                model_path=model, probe="print('ok')", plan=plan)
            self.assertIn("--unshare-all", command)
            self.assertIn("--clearenv", command)
            self.assertIn(str(Path("/opt/verifier/bin/python")), command)
            self.assertNotIn(str(root / "workspace"), command)
            self.assertNotIn(str(root / "data"), command)
            self.assertIn(str(root / "home"), command)

    def test_existing_workspace_is_still_masked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._make_roots(root, ("root", "home", "data", "workspace", "var", "mnt", "run", "tmp"))
            plan = _sandbox_mount_plan(root, platform_name="linux")
            self.assertTrue(plan["ok"], plan)
            masks = {Path(item) for item in plan["masks"]}
            for name in ("root", "home", "data", "workspace", "var", "mnt", "run", "tmp"):
                self.assertIn(root / name, masks)
            self.assertEqual(plan["absent"], [])

    def test_symlinked_root_in_a_simulated_root_is_masked_with_its_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._make_roots(root, ("root", "home", "var", "mnt", "run", "tmp", "srv_data"))
            try:
                os.symlink(root / "srv_data", root / "data", target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("symlink creation is not permitted here")
            plan = _sandbox_mount_plan(root, platform_name="linux")
            self.assertTrue(plan["ok"], plan)
            masks = {Path(item) for item in plan["masks"]}
            # The simulated root must not be judged against host /tmp: the
            # target lives outside every planned mask and must be masked.
            self.assertIn(root / "data", masks)
            self.assertIn(root / "srv_data", masks)
            self.assertEqual(plan["absent"], [str(root / "workspace")])

    def test_symlink_target_covered_by_another_mask_is_not_remounted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._make_roots(root, ("root", "home", "var", "mnt", "run", "tmp", "data"))
            (root / "data" / "inner").mkdir()
            try:
                os.symlink(root / "data" / "inner", root / "workspace", target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("symlink creation is not permitted here")
            plan = _sandbox_mount_plan(root, platform_name="linux")
            self.assertTrue(plan["ok"], plan)
            masks = {Path(item) for item in plan["masks"]}
            # /data is masked later, so the alias is already hidden; adding a
            # tmpfs under the masked parent would fail after that mount.
            self.assertIn(root / "data", masks)
            self.assertNotIn(root / "workspace", masks)
            self.assertNotIn(root / "data" / "inner", masks)

    def test_mount_plan_signature_tracks_identity_target_and_mount_set(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._make_roots(root, ("root", "home", "var", "mnt", "run", "tmp"))
            absent = _sandbox_mount_plan(root, platform_name="linux")
            self.assertTrue(absent["ok"], absent)
            (root / "workspace").mkdir()
            appeared = _sandbox_mount_plan(root, platform_name="linux")
            self.assertNotEqual(appeared["signature"], absent["signature"])
            try:
                (root / "srv_one").mkdir()
                (root / "srv_two").mkdir()
                (root / "workspace").rmdir()
                os.symlink(root / "srv_one", root / "workspace", target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("symlink creation is not permitted here")
            linked = _sandbox_mount_plan(root, platform_name="linux")
            self.assertTrue(linked["ok"], linked)
            self.assertNotEqual(linked["signature"], appeared["signature"])
            os.unlink(root / "workspace")
            os.symlink(root / "srv_two", root / "workspace", target_is_directory=True)
            retargeted = _sandbox_mount_plan(root, platform_name="linux")
            self.assertNotEqual(retargeted["signature"], linked["signature"])
            self.assertIn(str(root / "srv_two"), retargeted["masks"])
            self.assertNotIn(str(root / "srv_one"), retargeted["masks"])

    @staticmethod
    def _fake_symlink(link: Path, target: Path, *, dangling: bool = False):
        """Patch lstat/resolve so a simulated root can be tested everywhere."""
        real_lstat = os.lstat
        real_resolve = Path.resolve
        link_info = os.stat_result((stat.S_IFLNK | 0o777, 9001, 1, 1, 0, 0, 0, 0, 0, 0))

        def fake_lstat(path):
            if Path(path) == link:
                return link_info
            return real_lstat(path)

        def fake_resolve(path_self, strict=False):
            if Path(path_self) == link:
                if dangling:
                    raise FileNotFoundError(str(link))
                return target
            return real_resolve(path_self, strict=strict)

        return fake_lstat, fake_resolve

    def test_simulated_symlink_plan_uses_the_same_coordinate_system(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._make_roots(root, ("root", "home", "var", "mnt", "run", "tmp", "srv_data"))
            link, target = root / "data", root / "srv_data"
            fake_lstat, fake_resolve = self._fake_symlink(link, target)
            with patch("platform_core.mother_model_assets._lstat_path", side_effect=fake_lstat), \
                 patch.object(Path, "resolve", fake_resolve):
                plan = _sandbox_mount_plan(root, platform_name="linux")
            self.assertTrue(plan["ok"], plan)
            masks = {Path(item) for item in plan["masks"]}
            self.assertIn(link, masks)
            self.assertIn(target, masks)

    def test_simulated_symlink_target_covered_by_a_masked_root_is_not_remounted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._make_roots(root, ("root", "home", "var", "mnt", "run", "tmp", "data"))
            (root / "data" / "inner").mkdir()
            link, target = root / "workspace", root / "data" / "inner"
            fake_lstat, fake_resolve = self._fake_symlink(link, target)
            with patch("platform_core.mother_model_assets._lstat_path", side_effect=fake_lstat), \
                 patch.object(Path, "resolve", fake_resolve):
                plan = _sandbox_mount_plan(root, platform_name="linux")
            self.assertTrue(plan["ok"], plan)
            masks = {Path(item) for item in plan["masks"]}
            self.assertIn(root / "data", masks)
            self.assertNotIn(link, masks)
            self.assertNotIn(target, masks)

    def test_simulated_dangling_symlink_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._make_roots(root, ("root", "home", "var", "mnt", "run", "tmp"))
            link = root / "data"
            fake_lstat, fake_resolve = self._fake_symlink(link, root / "missing", dangling=True)
            with patch("platform_core.mother_model_assets._lstat_path", side_effect=fake_lstat), \
                 patch.object(Path, "resolve", fake_resolve):
                plan = _sandbox_mount_plan(root, platform_name="linux")
            self.assertFalse(plan["ok"])
            self.assertEqual(plan["code"], "PT_SANDBOX_MOUNT_TARGET_MISSING")

    def test_dangling_symlink_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._make_roots(root, ("root", "home", "var", "mnt", "run", "tmp"))
            try:
                os.symlink(root / "missing", root / "data", target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("symlink creation is not permitted here")
            plan = _sandbox_mount_plan(root, platform_name="linux")
            self.assertFalse(plan["ok"])
            self.assertEqual(plan["code"], "PT_SANDBOX_MOUNT_TARGET_MISSING")

    def test_non_directory_sensitive_root_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._make_roots(root, ("root", "home", "var", "mnt", "run", "tmp"))
            (root / "workspace").write_bytes(b"not a directory")
            plan = _sandbox_mount_plan(root, platform_name="linux")
            self.assertFalse(plan["ok"])
            self.assertEqual(plan["code"], "PT_SANDBOX_MOUNT_TARGET_UNSAFE")

    def test_missing_required_tmp_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._make_roots(root, ("root", "home", "var", "mnt", "run"))
            plan = _sandbox_mount_plan(root, platform_name="linux")
            self.assertFalse(plan["ok"])
            self.assertEqual(plan["code"], "PT_SANDBOX_MOUNT_TARGET_MISSING")

    def test_unreadable_mount_state_fails_closed(self):
        with patch("platform_core.mother_model_assets._lstat_path",
                   side_effect=PermissionError("denied")):
            plan = _sandbox_mount_plan(Path("/"), platform_name="linux")
        self.assertFalse(plan["ok"])
        self.assertEqual(plan["code"], "PT_SANDBOX_MOUNT_INSPECT_FAILED")

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux mount preflight only")
    def test_light_environment_status_reports_mount_preflight_without_sandbox(self):
        ok_plan = {"ok": True, "masks": ["/tmp"], "absent": ["/workspace"],
                   "symlinks": [], "signature": (), "code": ""}
        failed_plan = {"ok": False, "code": "PT_SANDBOX_MOUNT_TARGET_MISSING",
                       "masks": [], "absent": [], "symlinks": [], "signature": ()}
        with patch("platform_core.mother_model_assets.shutil.which", return_value="/usr/bin/bwrap"), \
             patch("platform_core.mother_model_assets._VERIFY_HIDDEN_ROOTS", ()), \
             patch("platform_core.mother_model_assets._sandbox_mount_plan", return_value=ok_plan), \
             patch("platform_core.mother_model_assets._run_bounded_probe") as runner:
            result = verifier_environment_status(python_executable=sys.executable)
        self.assertEqual(result["status"], "CONFIGURED")
        self.assertEqual(result["mount_targets"], {"masked": 1, "absent": 1})
        runner.assert_not_called()
        with patch("platform_core.mother_model_assets.shutil.which", return_value="/usr/bin/bwrap"), \
             patch("platform_core.mother_model_assets._VERIFY_HIDDEN_ROOTS", ()), \
             patch("platform_core.mother_model_assets._sandbox_mount_plan", return_value=failed_plan):
            failed = verifier_environment_status(python_executable=sys.executable)
        self.assertEqual(failed["status"], "UNAVAILABLE")
        self.assertEqual(failed["code"], "PT_SANDBOX_MOUNT_TARGET_MISSING")

    def test_real_error_is_classified_as_mount_target_not_namespace(self):
        cases = {
            "bwrap: Can't mkdir /workspace: Read-only file system":
                ("SANDBOX_UNAVAILABLE", "PT_SANDBOX_MOUNT_TARGET_UNAVAILABLE"),
            # A concrete mount failure that also says "operation not permitted"
            # must not be reported as a user-namespace permission problem.
            "bwrap: Can't mkdir /workspace: Operation not permitted":
                ("SANDBOX_UNAVAILABLE", "PT_SANDBOX_MOUNT_TARGET_UNAVAILABLE"),
            "bwrap: Can't bind mount /x on /tmp/model.pt: Operation not permitted":
                ("SANDBOX_UNAVAILABLE", "PT_SANDBOX_MOUNT_FAILED"),
            "bwrap: Can't mount proc on /proc: Permission denied":
                ("SANDBOX_UNAVAILABLE", "PT_SANDBOX_MOUNT_FAILED"),
            "bwrap: Can't bind mount /x on /tmp/model.pt: No such file or directory":
                ("SANDBOX_UNAVAILABLE", "PT_SANDBOX_MOUNT_TARGET_MISSING"),
            "bwrap: Can't mount proc on /proc: Invalid argument":
                ("SANDBOX_UNAVAILABLE", "PT_SANDBOX_MOUNT_FAILED"),
            "bwrap: Creating new namespace failed: Operation not permitted":
                ("SANDBOX_UNAVAILABLE", "PT_SANDBOX_NOT_EXECUTABLE"),
            "bwrap: No permissions to creating new namespace, likely because the kernel does not allow setting up user namespaces":
                ("SANDBOX_UNAVAILABLE", "PT_SANDBOX_NOT_EXECUTABLE"),
            "bwrap: setting up uid map: Permission denied":
                ("SANDBOX_UNAVAILABLE", "PT_SANDBOX_NOT_EXECUTABLE"),
            "bwrap: execvp /opt/venv/bin/python: No such file or directory":
                ("SANDBOX_UNAVAILABLE", "PT_SANDBOX_PYTHON_NOT_EXECUTABLE"),
            "Traceback (most recent call last):\nRuntimeError: bad checkpoint":
                ("INVALID", "PT_MODEL_LOAD_FAILED"),
        }
        for stderr, expected in cases.items():
            self.assertEqual(_sandbox_failure(1, "", stderr), expected, stderr)
        self.assertEqual(
            _sandbox_failure(44, "MODEL_PROBE_ENV:PT_VERIFY_DEPENDENCY_MISSING", ""),
            ("SANDBOX_UNAVAILABLE", "PT_VERIFY_DEPENDENCY_MISSING"))

    def test_read_only_mount_failure_is_never_trainable(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._torch_zip(Path(tmp))
            ready = {"status": "CONFIGURED", "code": ""}
            with patch("platform_core.mother_model_assets.verifier_environment_status", return_value=ready), \
                 patch("platform_core.mother_model_assets.shutil.which", return_value="/usr/bin/bwrap"), \
                 patch("platform_core.mother_model_assets._run_bounded_probe",
                       return_value=(1, "", "bwrap: Can't mkdir /workspace: Read-only file system")):
                result = verify_checkpoint_in_sandbox(path)
            self.assertEqual(result["validation_status"], "SANDBOX_UNAVAILABLE")
            self.assertEqual(result["validation_error"], "PT_SANDBOX_MOUNT_TARGET_UNAVAILABLE")
            self.assertFalse(result["trainable"])

    def test_mount_plan_change_before_launch_fails_closed(self):
        base = {"ok": True, "masks": ["/tmp"], "absent": [], "symlinks": [], "code": ""}
        first_signature = (("/tmp", "directory"), ("masks", ("/tmp",)))
        cases = {
            "absent root became a directory": (
                ("/tmp", "directory"), ("/workspace", "directory"),
                ("masks", ("/tmp", "/workspace"))),
            "directory became a symlink": (
                ("/tmp", "directory"), ("/workspace", "symlink"),
                ("/workspace", "/srv/data"), ("masks", ("/tmp",))),
            "symlink target changed": (
                ("/tmp", "directory"), ("/workspace", "symlink"),
                ("/workspace", "/srv/two"), ("masks", ("/tmp",))),
            "mount set changed": (
                ("/tmp", "directory"), ("masks", ("/tmp", "/workspace"))),
        }
        for name, changed_signature in cases.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                path = self._torch_zip(Path(tmp))
                ready = {"status": "CONFIGURED", "code": ""}
                first = {**base, "signature": first_signature}
                second = {**base, "signature": changed_signature}
                with patch("platform_core.mother_model_assets.verifier_environment_status", return_value=ready), \
                     patch("platform_core.mother_model_assets.shutil.which", return_value="/usr/bin/bwrap"), \
                     patch("platform_core.mother_model_assets._sandbox_mount_plan",
                           side_effect=[first, second]), \
                     patch("platform_core.mother_model_assets._run_bounded_probe") as runner:
                    result = verify_checkpoint_in_sandbox(path)
                self.assertEqual(result["validation_error"], "PT_SANDBOX_MOUNT_STATE_CHANGED")
                self.assertFalse(result["trainable"])
                runner.assert_not_called()

    def test_external_pt_uses_the_same_sandbox_classification(self):
        from platform_core.external_algorithm_platform import ExternalAlgorithmPlatformService
        with tempfile.TemporaryDirectory() as tmp:
            path = self._torch_zip(Path(tmp))
            unavailable = {
                "validation_status": "SANDBOX_UNAVAILABLE",
                "validation_error": "PT_SANDBOX_MOUNT_TARGET_UNAVAILABLE",
                "trainable": False,
            }
            with patch("platform_core.mother_model_assets.verify_checkpoint_in_sandbox",
                       return_value=unavailable):
                evidence = ExternalAlgorithmPlatformService._pt_security_evidence(path)
            self.assertEqual(evidence["status"], "SANDBOX_UNAVAILABLE")
            self.assertEqual(evidence["detail"], "PT_SANDBOX_MOUNT_TARGET_UNAVAILABLE")
            self.assertFalse(evidence["trainable"])

    def test_same_asset_can_be_reverified_after_environment_recovers(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / "models").mkdir()
            path = home / "models" / "valid.pt"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("archive/data.pkl", b"Y" * 2048)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            registered = initial_asset(home, path, digest)
            unavailable = {
                "validation_status": "SANDBOX_UNAVAILABLE",
                "validation_error": "PT_SANDBOX_MOUNT_TARGET_UNAVAILABLE",
                "trainable": False,
            }
            verified = {
                "validation_status": "VERIFIED", "validation_error": "",
                "trainable": True, "names": ["fire"], "nc": 1, "task": "detect",
                "architecture": "DetectionModel", "framework": "ultralytics",
            }
            with patch("platform_core.mother_model_assets.verify_trusted_official_checkpoint",
                       return_value=None), \
                 patch("platform_core.mother_model_assets.verify_checkpoint_in_sandbox",
                       return_value=unavailable):
                verify_registered_asset(home, registered["asset_id"])
            failed = get_asset(home, registered["asset_id"])
            self.assertEqual(failed["validation_status"], "SANDBOX_UNAVAILABLE")
            self.assertFalse(failed["trainable"])
            self.assertIsNone(asset_selection(home, registered["asset_id"]))
            with patch("platform_core.mother_model_assets.verify_trusted_official_checkpoint",
                       return_value=None), \
                 patch("platform_core.mother_model_assets.verify_checkpoint_in_sandbox",
                       return_value=verified):
                verify_registered_asset(home, registered["asset_id"])
            recovered = get_asset(home, registered["asset_id"])
            self.assertEqual(recovered["validation_status"], "VERIFIED")
            self.assertTrue(recovered["trainable"])
            self.assertIsNotNone(asset_selection(home, registered["asset_id"]))


def _real_bwrap_reason() -> tuple[bool, str]:
    if sys.platform != "linux":
        return False, "not Linux"
    wrapper = shutil.which("bwrap")
    if not wrapper:
        return False, "bwrap not installed"
    try:
        probe = subprocess.run(
            [wrapper, "--die-with-parent", "--unshare-all", "--ro-bind", "/", "/", "/bin/true"],
            capture_output=True, timeout=15)
    except (OSError, subprocess.SubprocessError) as error:
        return False, f"bwrap probe failed: {error}"
    if probe.returncode:
        return False, probe.stderr.decode("utf-8", "replace")[:200]
    return True, wrapper


class RealBubblewrapLaunchTests(unittest.TestCase):
    """Runs only where a real unprivileged bubblewrap namespace works."""

    def test_real_sandbox_starts_with_missing_workspace_and_masks_existing_roots(self):
        ready, wrapper = _real_bwrap_reason()
        if not ready:
            self.skipTest(f"real bubblewrap unavailable: {wrapper}")
        plan = _sandbox_mount_plan(Path("/"))
        if not plan["ok"]:
            self.skipTest(f"host mount plan unavailable: {plan['code']}")
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / "probe.pt"
            model.write_bytes(b"probe-bytes")
            masked = json.dumps(plan["masks"])
            probe = (
                "import json,os,socket,sys\n"
                f"masked={masked}\n"
                "def entries(path):\n"
                "    try:\n"
                "        return sorted(os.listdir(path))\n"
                "    except OSError as error:\n"
                "        return ['DENIED:'+type(error).__name__]\n"
                "listing={path: entries(path) for path in masked}\n"
                "net='connected'\n"
                "try:\n"
                "    sock=socket.socket(); sock.settimeout(1); sock.connect(('1.1.1.1',80)); sock.close()\n"
                "except OSError as error:\n"
                "    net=type(error).__name__\n"
                "print('PROBE:'+json.dumps({'uid':os.getuid(),'listing':listing,'net':net,"
                "'model':open('/tmp/model.pt','rb').read().decode()}))\n"
            )
            command = _sandbox_command(
                wrapper=wrapper, python=Path(sys.executable), model_path=model,
                probe=probe, plan=plan)
            returncode, stdout, stderr = _run_bounded_probe(command)
            self.assertEqual(returncode, 0, stderr[-400:])
            payload = json.loads(next(
                line.removeprefix("PROBE:") for line in stdout.splitlines()
                if line.startswith("PROBE:")))
            self.assertEqual(payload["model"], "probe-bytes")
            self.assertNotEqual(payload["uid"], 0)
            for path, entries in payload["listing"].items():
                if path == "/tmp":
                    self.assertEqual(entries, ["model.pt"])
                else:
                    # An empty tmpfs may be unreadable (fine) but must never
                    # expose host entries.
                    self.assertTrue(
                        entries == [] or (len(entries) == 1 and str(entries[0]).startswith("DENIED:")),
                        (path, entries))
            self.assertNotEqual(payload["net"], "connected")


if __name__ == "__main__":
    unittest.main()
