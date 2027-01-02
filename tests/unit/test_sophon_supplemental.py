import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest

import deployment_worker as worker
from platform_core.deployment import sophon_numeric
from platform_core.deployment.sophon_checkpoint import CHECKPOINT, freeze_onnx_checkpoint, restore_onnx_checkpoint
from platform_core.conversion import sha256_file


@pytest.mark.parametrize("mode", ["ordinary", "promotion", "rejected"])
def test_worker_resumes_bmodel_without_export_or_compilation(tmp_path, monkeypatch, mode):
    from platform_core.conversion import file_record, validate_target
    from platform_core.deployment.sophon_checkpoint import BMODEL_CHECKPOINT, checkpoint_identity
    from tests.unit.test_sophon_conversion import _onnx_identity

    origin = tmp_path / "old" / "work"
    new_job = tmp_path / "projects" / "p1" / "deployment" / "jobs" / "new" if mode == "promotion" else tmp_path / "new"
    origin.mkdir(parents=True)
    new_job.mkdir(parents=True)
    onnx = origin / "model.onnx"
    _onnx_identity(onnx, [1, 3, 32, 32])
    params = {"chip": "bm1688", "input_height": 32, "input_width": 32, "precision": "fp16"}
    source_sha = sha256_file(onnx)
    job = {"id": "new", "project_id": "p", "target": "sophon", "source_id": "source",
           "source_trace": {"sha256": source_sha}, "source_path": str(onnx), "params": params,
           "resource_id": "sdk", "resource": {"id": "sdk"}}
    if mode == "promotion":
        job.update(project_id="p1", source_id="version::a1::v1",
                   source_trace={"algorithm_id": "a1", "version_id": "v1", "sha256": source_sha})
    (new_job / "job.json").write_text(json.dumps(job), encoding="utf-8")
    tools = {role: str(tmp_path / f"{role}.py") for role in ("model_tool", "model_runner", "npz_tool")}
    for path in tools.values():
        Path(path).write_text("fixture", encoding="utf-8")
    sdk = {"tools": tools, "python_path": sys.executable, "version": "1.30.2"}
    identity = checkpoint_identity(job, validate_target("sophon", params), sdk, source_sha)
    checkpoint = origin / CHECKPOINT
    checkpoint.write_text(json.dumps(freeze_onnx_checkpoint(
        origin, onnx, identity=identity, job_id="old", attempt=2, params={},
    )), encoding="utf-8")
    paths = {key: origin / name for key, name in {
        "artifact": "model.bmodel", "mlir": "model.mlir", "mlir_weights": "weights.npz",
        "input": "input.npz", "tpu_reference": "tpu.npz", "top_reference": "top.npz",
    }.items()}
    for path in paths.values():
        path.write_bytes(b"fixture")
    import onnx as onnx_model
    output_name = onnx_model.load(str(onnx)).graph.output[0].name
    output = np.ones((1, 3, 32, 32), dtype=np.float32)
    np.savez(paths["tpu_reference"], **{output_name: output})
    np.savez(paths["top_reference"], **{output_name: output})
    candidate = origin / BMODEL_CHECKPOINT
    candidate_data = {
        "source_identity": {"job_id": "old"}, "attempt": 2, "checkpoint_identity": identity,
        "compiler_numeric_status": "SIMULATION_TIMEOUT", "tpu_ir_official_status": "PASSED",
        "official_transform_status": "PASSED", "onnx": file_record(onnx),
        **{key: file_record(path) for key, path in paths.items()},
    }
    diagnostics = []
    if mode != "ordinary":
        supplemental = origin / "sophon_top_supplemental.json"
        samples = []
        for sample in sophon_numeric.SYNTHETIC_SAMPLE_IDS:
            filename = ("sophon_synthetic_input_v1.npz" if sample == "rgb-gradient"
                        else f"sophon_top_{sample}_input.npz")
            input_path = origin / filename
            input_path.write_text(sample, encoding="utf-8")
            samples.append({"id": sample, "input": file_record(input_path), "top_output": file_record(paths["top_reference"])})
        supplemental.write_text(json.dumps({
            "policy": sophon_numeric.POLICY, "official_transform_status": "FAILED", "samples": samples,
            "identity": {"onnx": file_record(onnx), "mlir": file_record(paths["mlir"]),
                         "weights": file_record(paths["mlir_weights"]),
                         **{key: file_record(paths["top_reference"]) for key in
                            ("report", "sdk_input", "sdk_onnx_reference", "top_output")}},
        }), encoding="utf-8")
        candidate_data.update(supplemental=file_record(supplemental), official_transform_status="FAILED")
        diagnostics = [{"name": "fixture.png", "sha256": "fixture"}]
        monkeypatch.setattr(worker, "verify_sophon_fp16_candidate", lambda *_args, **_kwargs: {"status": "PASSED"})

        def verify_images(*args, **kwargs):
            assert args[-1] == diagnostics
            if mode == "rejected":
                raise ValueError("diagnostic comparison failed")
            return {"policy": sophon_numeric.REAL_IMAGE_POLICY, "status": "PASSED"}

        monkeypatch.setattr(sophon_numeric, "verify_candidate_images", verify_images)
    candidate.write_text(json.dumps(candidate_data), encoding="utf-8")
    commands = []

    def run(argv, *args, **kwargs):
        role = Path(argv[1]).stem
        commands.append(role)
        if role == "model_tool":
            return "bm1688"
        if role == "model_runner":
            np.savez(argv[argv.index("--output") + 1], **{output_name: output})
        elif role == "npz_tool":
            Path(argv[argv.index("--save") + 1]).write_text(
                "name, op, quant, pass, sim_cos, sim_euc, sqnr\n" + output_name + ", -, -, True, 1, 1, 100\n",
                encoding="utf-8",
            )
        else:
            pytest.fail(f"unexpected conversion command {role}")
        return ""

    def forbidden(*args, **kwargs):
        pytest.fail("direct BMODEL resume must not export or compile")

    monkeypatch.setattr(worker, "prepare_onnx", forbidden)
    monkeypatch.setattr(worker, "build_sophon", forbidden)
    monkeypatch.setattr(worker, "preflight_vendor_tool", lambda *_: sdk)
    monkeypatch.setattr(worker, "run_cmd", run)
    monkeypatch.setattr(sys, "argv", ["worker", "--job-dir", str(new_job), "--conversion-attempt", "1",
                                      "--sophon-onnx-resume", json.dumps({
                                          "path": str(checkpoint), "sha256": sha256_file(checkpoint),
                                          "job_id": "old", "attempt": 2, "bmodel": sha256_file(candidate),
                                          "diagnostic_images": diagnostics,
                                      })])
    if mode == "rejected":
        with pytest.raises(worker.ConversionError) as error:
            worker.main()
        assert error.value.code == "SOPHON_REAL_IMAGE_VALIDATION_FAILED"
        assert not (new_job / "artifacts" / "manifest.json").exists()
        return
    worker.main()
    assert commands == ["model_tool", "npz_tool", "model_runner", "npz_tool"]
    assert json.loads((new_job / "job.json").read_text(encoding="utf-8"))["status"] == "done"
    manifest = json.loads((new_job / "artifacts" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["sophon_resume_identity"]["checkpoint_sha256"] == sha256_file(candidate)
    if mode == "promotion":
        assert manifest["sophon_promotion"]["original_official_transform"] == "FAILED"
        assert manifest["sophon_promotion"]["real_image_status"] == "PASSED"
        assert manifest["hardware_verified"] is False
        evidence = new_job / "artifacts" / "sophon_real_image_evidence.json"
        assert file_record(evidence) == manifest["sophon_promotion"]["real_image_evidence"]
        from types import SimpleNamespace
        from platform_core.deployment.conversion_tasks import _finalize_conversion_job
        from tests.unit.test_external_algorithm_publish import (
            ExternalPublishConfigPayload, FakePublishingClient, MemorySecretStore, ModelArtifactConfigPayload,
            _configure_external, _seed_external_algorithm, _service,
        )

        FakePublishingClient.reset()
        vault = MemorySecretStore()
        _configure_external(tmp_path, vault)
        _seed_external_algorithm(tmp_path).write_bytes(onnx.read_bytes())
        (tmp_path / "projects.json").write_text('[{"id":"p1"}]', encoding="utf-8")
        service = _service(tmp_path, vault)
        storage = service.storage_sources_factory()
        local = storage.get("default_local")
        storage.update("default_local", {"config": {**local.config, "root": str(tmp_path / "s")}})
        service.model_assets.save_config(ModelArtifactConfigPayload(
            storage_source_id="default_local", root_prefix="a", auto_upload_enabled=True))
        cache = service.external_repository.cache()
        cache["compute_platforms"].extend([
            {"computePlatformId": "cp-sophon", "computePlatformName": "算能"},
            {"computePlatformId": "cp-bm1688", "computePlatformName": "BM1688", "parentId": "cp-sophon"},
        ])
        service.external_repository.save_cache(cache)
        config = service.repository.config()
        config["target_mappings"]["sophon"] = {"compute_platform_id": "cp-sophon",
            "chip_mappings": {"BM1688": "cp-bm1688"}, "enabled": True}
        service.save_config(ExternalPublishConfigPayload(**config))
        persisted = json.loads((new_job / "job.json").read_text(encoding="utf-8"))
        receipts = {}
        context = SimpleNamespace(
            task=SimpleNamespace(task_id="new", project_id="p1"),
            assert_current_execution=lambda: None, heartbeat=lambda **_: None,
            artifacts=SimpleNamespace(atomic_write_json=lambda _, ref, value: receipts.update({ref: value})),
        )
        _finalize_conversion_job(context, new_job / "job.json", persisted,
                                 recovered_from_completed_work=False, data_dir=tmp_path)
        chain = receipts["conversion/result.json"]["delivery_chain"]
        assert chain["artifact_registration"]["status"] == "registered", chain
        assert chain["publish_request"]["status"] == "requested", chain
        assert service.run_auto_publish_once()["published"] == 1
        assert service.repository.publication("p1", "a1", "v1")["status"] == "PUBLISHED"
        bmodel = next(row for row in FakePublishingClient.weights if row["fileName"].endswith(".bmodel"))
        assert bmodel["chipCode"] == "BM1688"
        registered = service.model_assets.repository.version_artifacts("p1", "a1", "v1")
        delivered = next(row for row in registered if row["target"] == "sophon")
        assert delivered["sha256"] == manifest["sophon_promotion"]["artifact"]["sha256"]
        assert delivered["storage_status"] == "UPLOADED"
        weight_receipt = service.repository.artifact_publication(delivered["artifact_id"])
        assert weight_receipt["sync_status"] == "SYNCED"
        assert weight_receipt["external_weight_id"]


@pytest.mark.parametrize("change", ["none", "model", "attempt", "contract", "receipt"])
def test_resume_rechecks_original_checkpoint_and_copies_into_new_work(tmp_path, change):
    origin, work = tmp_path / "old", tmp_path / "new"
    origin.mkdir()
    work.mkdir()
    onnx = origin / "model.onnx"
    onnx.write_bytes(b"frozen ONNX")
    identity = {"project_id": "p1", "source_sha256": "source", "sdk_version": "1.30.2"}
    receipt = origin / CHECKPOINT
    evidence = freeze_onnx_checkpoint(origin, onnx, identity=identity, job_id="old", attempt=2, params={})
    receipt.write_text(json.dumps(evidence), encoding="utf-8")
    digest = sha256_file(receipt)
    if change == "model":
        onnx.write_bytes(b"changed ONNX")
    if change == "receipt":
        receipt.write_text(json.dumps({**evidence, "metadata": ["changed"]}), encoding="utf-8")
    kwargs = {"job_id": "old", "attempt": 1 if change == "attempt" else 2, "digest": digest,
              "identity": {"project_id": "p2"} if change == "contract" else identity}
    if change == "none":
        restored, _ = restore_onnx_checkpoint(receipt, work, **kwargs)
        assert restored == work / onnx.name
        assert restored.read_bytes() == onnx.read_bytes()
    else:
        with pytest.raises(ValueError):
            restore_onnx_checkpoint(receipt, work, **kwargs)
        assert not (work / onnx.name).exists()


@pytest.mark.parametrize("samples", [[], [{"id": "dark"}] * 5, [{"id": "rgb-gradient"}]])
def test_final_comparison_rejects_incomplete_synthetic_sample_receipt(samples):
    with pytest.raises(ValueError):
        sophon_numeric.require_synthetic_sample_set({"samples": samples})


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux SDK child scopes")
def test_stage_keeps_outer_group_and_ignores_sibling(tmp_path, monkeypatch):
    from platform_core.deployment.sophon_process import run_stage

    monkeypatch.setenv("DSH_PROCESS_GROUP_TOKEN", "outer-task")
    command = [sys.executable, "-c", "import os; print(os.getpgrp(), os.environ['DSH_PROCESS_GROUP_TOKEN'])"]
    sibling = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        lines = []
        result = run_stage(command, cwd=tmp_path, env={}, timeout=5, on_line=lines.append)
        assert result.returncode == 0
        assert lines == [f"{os.getpgrp()} outer-task"]
        assert sibling.poll() is None
    finally:
        sibling.terminate()
        sibling.wait(timeout=5)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="stage ownership uses Linux /proc")
def test_stage_kills_writer_even_after_parent_has_exited(tmp_path):
    from platform_core.deployment.sophon_process import StageProcessLeak, run_stage

    marker = tmp_path / "child.pid"
    writes = tmp_path / "writes"
    child = ("import os, time, sys; from pathlib import Path\n"
             "Path(sys.argv[1]).write_text(str(os.getpid()))\n"
             "while True:\n"
             " with open(sys.argv[2], 'a') as out: out.write('x')\n"
             " time.sleep(0.03)")
    parent = ("import subprocess, sys, time; from pathlib import Path\n"
              "subprocess.Popen([sys.executable, '-c', *sys.argv[1:]])\n"
              "while not Path(sys.argv[2]).exists(): time.sleep(0.02)")
    lines = []
    with pytest.raises(StageProcessLeak):
        run_stage([sys.executable, "-c", parent, child, str(marker), str(writes)], cwd=tmp_path, env=None,
                  timeout=5, on_line=lines.append)
    import psutil
    assert marker.is_file()
    pid = int(marker.read_text())
    try:
        assert psutil.Process(pid).status() == psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        pass
    size = writes.stat().st_size if writes.exists() else 0
    time.sleep(0.1)
    assert (writes.stat().st_size if writes.exists() else 0) == size


def _production_low_probability_outputs():
    """Production YOLO11m [1,8,8400] features for the failing Sigmoid tensor."""
    reference = np.zeros((1, 8, 8400), dtype=np.float32)
    reference[:, :4, :] = np.array([320.0, 240.0, 120.0, 80.0], dtype=np.float32).reshape(1, 4, 1)
    reference[:, 4:, :] = np.float32(1e-7)
    reference[0, 4, 0] = np.float32(1.958012580871582e-05)
    converted = reference.copy()
    converted[0, 0, 0] = np.float32(320.0 + 0.00079345703125)
    converted[0, 4, 0] = np.float32(1.9577646526158787e-05)
    max_error = 1.2712932750957862e-07
    converted[0, 5, 1] = np.float32(float(reference[0, 5, 1]) + max_error)
    d0 = abs(float(converted[0, 4, 0]) - float(reference[0, 4, 0]))
    mean_error = 1.8688007124190492e-9
    remaining = (mean_error * 4 * 8400 - d0 - max_error) / (4 * 8400 - 2)
    scores = converted[:, 4:, :].copy()
    score_mask = np.ones((1, 4, 8400), dtype=bool)
    score_mask[0, 0, 0] = False
    score_mask[0, 1, 1] = False
    scores[score_mask] = np.float32(float(reference[0, 5, 1]) + remaining)
    converted[:, 4:, :] = scores
    return reference, converted


def test_near_zero_scores_reproduce_production_features_and_keep_coordinates_separate():
    expected, actual = _production_low_probability_outputs()
    for fp16 in (False, True):
        result = sophon_numeric.compare_detector_outputs(
            expected, actual, class_count=4, input_extent=640, fp16=fp16,
        )
        scores = result["scores"]
        assert result["coordinates"]["within_tolerance"] is True
        assert abs(result["coordinates"]["max_abs_error"] - 0.00079345703125) < 1e-12
        assert scores["within_tolerance"] is True
        assert scores["near_zero"] is True and scores["near_zero_range"] is True
        assert abs(scores["reference_max_probability"] - 1.958012580871582e-05) < 1e-15
        assert abs(scores["converted_max_probability"] - 1.9577646526158787e-05) < 1e-15
        assert abs(scores["max_abs_error"] - 1.2712932750957862e-07) < 1e-12
        assert abs(scores["mean_abs_error"] - 1.8688007124190492e-09) < 1e-12
        assert abs(scores["normalized_mae"] - 0.0018688007124190492) < 1e-7
        assert scores["normalized_mae_limit"] == 0.005
        assert scores["near_zero_range_limit"] == 2 ** -14
        assert scores["max_abs_error_budget"] == 2 ** -22
        assert scores["mean_abs_error_budget"] == 2 ** -23
        assert result["score_budget"] == 2 ** -22
        assert all(
            row["added_candidates"] == row["lost_candidates"] == row["class_changes"] == 0
            for row in result["thresholds"]
        )


@pytest.mark.parametrize("variant", ["nan", "inf", "dtype", "shape", "score_range", "class_swap", "threshold"])
def test_detector_comparison_rejects_unsafe_outputs(variant):
    expected = np.array([[[100, 200], [120, 180], [10, 20], [11, 19],
                          [0.8, 0.24999], [0.1, 0.1]]], dtype=np.float32)
    actual = expected.copy()
    if variant == "nan":
        actual[0, 4, 0] = np.nan
    elif variant == "inf":
        actual[0, 0, 0] = np.inf
    elif variant == "dtype":
        actual = actual.astype(np.float16)
    elif variant == "shape":
        actual = actual.transpose(0, 2, 1)
    elif variant == "score_range":
        actual[0, 4, 0] = 1.1
    elif variant == "class_swap":
        actual[:, 4:, :] = actual[:, 4:, :][:, ::-1, :]
    else:
        actual[0, 4, 1] = 0.25001
    with pytest.raises(ValueError):
        sophon_numeric.compare_detector_outputs(expected, actual, class_count=2, input_extent=640)


def test_official_replay_rejects_omitted_tensor(tmp_path):
    report = tmp_path / "compare.csv"
    report.write_text("name, op, quant, pass, sim_cos, sim_euc, sqnr\n"
                      "score, -, -, False, 0.99, 0.89, 19\n", encoding="utf-8")
    assert sophon_numeric.read_official_comparison(report, {"score"}) == {"score"}
    with pytest.raises(ValueError):
        sophon_numeric.read_official_comparison(report, {"score", "other"})


def test_simulator_cannot_pass_with_only_one_of_two_final_outputs():
    with pytest.raises(ValueError, match="aux"):
        sophon_numeric.bind_final_outputs(["detection", "aux"], ["detection_Concat_f32"])


@pytest.mark.parametrize("mode", ["passed", "drift", "missing_coverage", "duplicate_pixels", "duplicate_file_record"])
def test_real_images_run_the_same_input_through_ort_and_sophon_protocol(tmp_path, mode):
    import onnx
    import onnxruntime as ort
    from onnx import TensorProto as T, helper as h
    from PIL import Image
    from platform_core.conversion import file_record, validate_target

    model = tmp_path / "model.bmodel"
    model.write_bytes(b"isolated model fixture")
    source = tmp_path / "model.onnx"
    graph = h.make_graph([
        h.make_node("ReduceMean", ["images"], ["mean"], axes=[1, 2, 3], keepdims=0),
        h.make_node("Mul", ["mean", "scale"], ["scaled"]),
        h.make_node("Sub", ["scaled", "bias"], ["logits"]),
        h.make_node("Reshape", ["logits", "shape"], ["scores_in"]),
        h.make_node("Sigmoid", ["scores_in"], ["scores"]),
        h.make_node("Concat", ["boxes", "scores"], ["output"], axis=1),
    ], "detect", [h.make_tensor_value_info("images", T.FLOAT, [1, 3, 32, 32])],
        [h.make_tensor_value_info("output", T.FLOAT, [1, 5, 1])], [
            h.make_tensor("boxes", T.FLOAT, [1, 4, 1], [16, 16, 8, 8]),
            h.make_tensor("scale", T.FLOAT, [], [4]), h.make_tensor("bias", T.FLOAT, [], [3.1]),
            h.make_tensor("shape", T.INT64, [3], [1, 1, 1]),
        ])
    onnx.save(h.make_model(graph, opset_imports=[h.make_opsetid("", 12)], ir_version=7), source)
    _, contract = sophon_numeric.detector_contract(
        source, labels=["example"], shape=[1, 3, 32, 32],
        preprocessing=validate_target("sophon", {"chip": "bm1688"})["preprocessing"],
    )
    images = []
    levels = (0, 64, 255) if mode == "missing_coverage" else (0, 128, 255) if mode != "duplicate_pixels" else (128, 128, 255)
    for index, level in enumerate(levels, 1):
        image = tmp_path / f"image_{index:02}.png"
        if mode == "duplicate_pixels":
            from PIL.PngImagePlugin import PngInfo
            info = PngInfo()
            info.add_text("Comment", f"distinct-file-wrapper-{index}")
            Image.new("RGB", (32, 32), (level,) * 3).save(image, pnginfo=info)
        else:
            Image.new("RGB", (32, 32), (level,) * 3).save(image)
        images.append(file_record(image))
    if mode == "duplicate_file_record":
        images = [images[0]] * 3
    session = ort.InferenceSession(str(source), providers=["CPUExecutionProvider"])

    def simulate(sample_id, inputs):
        with np.load(inputs, allow_pickle=False) as data:
            result = session.run(["output"], {"images": data["images"]})[0]
        if mode == "drift" and sample_id.endswith("02"):
            result[0, 4, 0] = 0.1
        output = tmp_path / f"{sample_id}.npz"
        np.savez(output, output_Concat_f32=result)
        return output

    args = (source, model, {"contract": contract, "identity": {"onnx": file_record(source)}}, tmp_path, images)
    if mode != "passed":
        with pytest.raises(ValueError):
            sophon_numeric.verify_candidate_images(*args, simulate=simulate)
        return
    result = sophon_numeric.verify_candidate_images(*args, simulate=simulate)
    assert result["status"] == "PASSED"
    assert [row["image"] for row in result["samples"]] == images
    assert len({row["tensor_sha256"] for row in result["samples"]}) == 3


@pytest.mark.parametrize("mode", ["candidate", "numeric_warning", "numeric_warning_compile_failed",
                                  "unexpected_failure", "unrelated_exit", "changed_onnx",
                                  "unsupported_layout", "simulation_timeout", "simulation_unverified",
                                  "simulation_pass", "simulation_bad_tensor", "ordinary_split",
                                  "probe_candidate", "probe_ordinary_split", "probe_simulation_bad_tensor"])
def test_transform_failure_replay_and_candidate_boundary(tmp_path, monkeypatch, mode):
    from onnx import TensorProto, helper, save
    from platform_core import sophon_runtime

    dated_probe = mode.startswith("probe_")
    if dated_probe:
        mode = mode[len("probe_"):]
    h = helper
    source = tmp_path / "detector.onnx"
    output_name = "boxes_and_scores" if mode == "unsupported_layout" else "output"
    nodes = [
        h.make_node("Sigmoid", ["logits"], ["score"]),
        h.make_node("Concat", ["boxes", "score"], [output_name], axis=1),
    ]
    if mode == "unsupported_layout":
        nodes.append(h.make_node("Identity", [output_name], ["output"]))
    graph = h.make_graph(nodes, "detect", [h.make_tensor_value_info("images", TensorProto.FLOAT, [1, 3, 32, 32])],
        [h.make_tensor_value_info("output", TensorProto.FLOAT, [1, 5, 2])], [
            h.make_tensor("boxes", TensorProto.FLOAT, [1, 4, 2], [16, 20, 17, 22, 4, 5, 6, 7]),
            h.make_tensor("logits", TensorProto.FLOAT, [1, 1, 2], [-18, -12.25]),
        ])
    save(h.make_model(graph, opset_imports=[h.make_opsetid("", 12)], ir_version=7), source)
    tools = {role: str(tmp_path / f"{role}.py") for role in
             ("model_transform", "model_deploy", "model_runner", "npz_tool", "model_tool")}
    for path in tools.values():
        Path(path).write_text("test SDK", encoding="utf-8")
    probe_facts = None
    if dated_probe:
        from tests.unit.test_sophon_conversion import _dated_sophon_probe_fixture
        monkeypatch.setattr(sophon_runtime, "sophon_retention_proof",
                            lambda *args, **kwargs: dict(sophon_runtime.SOPHON_RETENTION_1302))
        probe_facts = sophon_runtime.probe_sophon_toolchain(
            _dated_sophon_probe_fixture(tmp_path / "dated-sdk", retention=True),
        )
        assert probe_facts["available"], probe_facts["error"]
        assert probe_facts["version"] == "v1.30.2-20260831"
        assert probe_facts["reference_supported"] is True
        assert probe_facts["offline_reference_available"] is True
        assert probe_facts["numeric_compare_verified"] is True
        assert probe_facts["npz_tool_probe"] == "passed"
        assert probe_facts["separate_bmodel_simulation"] is True
        assert sophon_runtime.sophon_artifact_retention_verified(probe_facts) is True
    expected = np.array([[[16, 20], [17, 22], [4, 5], [6, 7],
                          [1 / (1 + np.exp(18)), 1 / (1 + np.exp(12.25))]]], dtype=np.float32)
    observed = expected.copy()
    observed[:, 4:] += 1.1e-7
    if mode.startswith("numeric_warning"):
        observed[0, :4, 0] += np.float32(0.00016)
    failed = "unrelated" if mode == "unexpected_failure" else "score_Sigmoid"
    official = (f"[{failed}] NOT_SIMLIAR [FAILED]\n"
                "2 compared\n1 passed\n1 failed\nnpz compare FAILED.\n")
    actions = []
    split = mode.startswith("simulation_") or mode == "ordinary_split" or dated_probe

    def run(argv, *args, **kwargs):
        def arg(flag):
            return Path(argv[argv.index(flag) + 1])

        if "--model_def" in argv:
            arg("--mlir").write_text('module.weight_file = "weights.npz"', encoding="utf-8")
            np.savez(tmp_path / "weights.npz", weights=np.ones(1))
            (tmp_path / "detector_in_f32.npz").write_bytes(arg("--test_input").read_bytes())
            np.savez(tmp_path / "detector_ref_outputs.npz", output_Concat=expected, **{failed: expected[:, 4:]})
            np.savez(arg("--test_result"), output_Concat=observed, **{failed: observed[:, 4:]})
            if mode == "ordinary_split":
                return ""
            if mode == "changed_onnx":
                source.write_bytes(b"changed")
            raise worker.ConversionCommandFailed("failed", 2 if mode == "unrelated_exit" else 1,
                                                 official + "--tolerance 0.99,0.99")
        if "--help" in argv:
            return "--input --model --output"
        if "--save" in argv:
            if "0.99,0.90" in argv:
                arg("--save").write_text("name, op, quant, pass, sim_cos, sim_euc, sqnr\n"
                                         "output_Concat, -, -, True, 1, 1, 133\n", encoding="utf-8")
                return ""
            arg("--save").write_text("name, op, quant, pass, sim_cos, sim_euc, sqnr\n"
                                     f"{failed}, -, -, False, 0.99, 0.89, 19\n"
                                     "output_Concat, -, -, True, 1, 1, 133\n", encoding="utf-8")
            raise worker.ConversionCommandFailed("failed", 255, official)
        if "--output" in argv:
            if str(arg("--model")).endswith(".bmodel"):
                actions.append("simulate")
                if mode in {"simulation_timeout", "simulation_unverified"}:
                    raise worker.ConversionCommandTimeout("simulator timed out",
                        scope_stopped=mode == "simulation_timeout")
                output = observed.copy()
                if mode == "simulation_bad_tensor":
                    output[0, 4, 0] = np.inf
                np.savez(arg("--output"), output_Concat=output)
                return ""
            actions.append("top")
            np.savez(arg("--output"), output_Concat=observed)
        if "--quantize" in argv:
            actions.append("deploy")
            assert "--test_reference" in argv
            assert ("--skip_validation" in argv) == split
            assert ("--gen_test_input" in argv) == split
            if mode == "numeric_warning_compile_failed":
                raise worker.ConversionCommandFailed("compile failed", 1, "unsupported op")
            arg("--model").write_bytes(b"candidate")
            if split:
                np.savez(tmp_path / "detector_bm1688_f16_tpu_outputs.npz", output_Concat=observed)
        if "--info" in argv:
            return "bm1688"
        return ""

    monkeypatch.setattr(worker, "run_cmd", run)
    def build():
        verified = probe_facts if dated_probe else {
            "version": "1.30.2", "tools": tools, "python_path": "python",
            "reference_supported": True, "offline_reference_available": True,
            "numeric_compare_verified": True, "separate_bmodel_simulation": split,
            "artifact_retention": {"supported": True, **sophon_runtime.SOPHON_RETENTION_1302},
        }
        kwargs = {"verified_detect_labels": ["example"], "verified_toolchain": verified}
        if mode.startswith("numeric_warning"):
            kwargs.update(
                source_identity={"job_id": "job-1", "project_id": "p1", "source_sha256": "a" * 64},
                attempt=1, checkpoint_identity={"project_id": "p1", "source_sha256": "a" * 64},
            )
        return worker.build_sophon(
            source, tmp_path, {}, {"chip": "bm1688", "input_height": 32, "input_width": 32},
            None, tmp_path / "convert.log", **kwargs,
        )
    if mode == "ordinary_split":
        assert build().is_file()
        assert actions == ["deploy", "simulate"]
        receipt = json.loads((tmp_path / "sophon_validation.json").read_text(encoding="utf-8"))
        assert receipt["compiler_numeric_status"] == "passed_synthetic_reference"
        assert receipt["split_simulation"]["comparison_report"]["sha256"]
        assert receipt["hardware_verified"] is False
        if dated_probe:
            assert receipt["toolchain"]["version"] == "v1.30.2-20260831"
        assert not (tmp_path / "sophon_candidate.json").exists()
        return
    if mode == "numeric_warning":
        model = build()
        assert model.is_file()
        assert actions == ["top"] * 4 + ["deploy"]
        assert not (tmp_path / "sophon_validation.json").exists()
        evidence = json.loads((tmp_path / "sophon_top_supplemental.json").read_text(encoding="utf-8"))
        assert evidence["official_transform_status"] == "FAILED"
        assert len(evidence["samples"]) == 5
        candidate = json.loads((tmp_path / "sophon_candidate.json").read_text(encoding="utf-8"))
        assert candidate["schema"] == "sophon-candidate-result-v1"
        assert candidate["terminal_status"] == "candidate_ready"
        assert candidate["compiler_numeric_status"] == "NUMERIC_DIFFERENCES_RECORDED"
        assert candidate["official_transform_status"] == "FAILED"
        assert candidate["formal_activation_eligible"] is False
        assert candidate["hardware_verified"] is False
        assert candidate["attempt"] == 1
        assert len(candidate["checkpoint_identity_sha256"]) == 64
        warning = candidate["quality_warning"]
        assert warning["schema"] == "sophon-numeric-quality-warning-v1"
        assert warning["status"] == "failed"
        assert warning["summary"] == "数值对照有差异，转换继续"
        assert warning["conversion_continues"] is True
        assert warning["numeric_verification"] == "failed"
        assert warning["hardware_verified"] is False
        assert warning["formal_activation_eligible"] is False
        assert candidate["sophon_quality_warning"] == warning
        assert evidence["quality_warning"] == warning
        bright = next(item for item in warning["differences"]
                      if item["sample_id"] == "bright")
        assert bright["metric"] == "coordinate_max_abs_error"
        assert bright["status"] == "failed"
        assert bright["details"]["thresholds_checked"] is True
        assert bright["details"]["nms_checked"] is True
        assert bright["checks"]["thresholds"] == "passed"
        assert bright["checks"]["nms"] == "passed"
        assert warning["unexecuted_checks"] == []
        assert warning["unfinished_verifications"]
        assert not list(tmp_path.glob("quality-continuations/*"))
        return

    with pytest.raises(worker.ConversionError) as raised:
        build()
    assert not (tmp_path / "sophon_validation.json").exists()
    if mode in {"candidate", "simulation_pass", "numeric_warning"}:
        assert raised.value.code == "SOPHON_SUPPLEMENTAL_CANDIDATE"
        assert actions == ["top"] * 4 + ["deploy"] + (["simulate"] * 5 if split else [])
        evidence = json.loads((tmp_path / "sophon_top_supplemental.json").read_text(encoding="utf-8"))
        assert evidence["official_transform_status"] == "FAILED"
        assert len(evidence["samples"]) == 5
        if dated_probe:
            assert evidence["sdk_version"] == "v1.30.2-20260831"
        assert (tmp_path / "sophon_candidate.json").is_file()
        if mode == "numeric_warning":
            warning = raised.value.evidence["sophon_quality_warning"]
            assert warning["schema"] == "sophon-numeric-quality-warning-v1"
            assert warning["status"] == "failed"
            assert warning["summary"] == "数值对照有差异，转换继续"
            assert warning["conversion_continues"] is True
            assert warning["numeric_verification"] == "failed"
            assert warning["hardware_verified"] is False
            assert warning["formal_activation_eligible"] is False
            assert evidence["quality_warning"] == warning
            bright = next(item for item in warning["differences"]
                          if item["sample_id"] == "bright")
            assert bright["metric"] == "coordinate_max_abs_error"
            assert bright["status"] == "failed"
            assert bright["details"]["thresholds_checked"] is True
            assert bright["details"]["nms_checked"] is True
            assert bright["checks"]["thresholds"] == "passed"
            assert bright["checks"]["nms"] == "passed"
            assert warning["unexecuted_checks"] == []
            candidate = json.loads((tmp_path / "sophon_candidate.json").read_text(encoding="utf-8"))
            assert candidate["official_transform_status"] == "FAILED"
            assert candidate["compiler_numeric_status"] == "NUMERIC_DIFFERENCES_RECORDED"
            assert candidate["sophon_quality_warning"] == warning
            assert "quality_exception" not in raised.value.evidence
            assert not list(tmp_path.glob("quality-continuations/*"))
        if split:
            fp16 = json.loads((tmp_path / "sophon_fp16_source_comparison.json").read_text(encoding="utf-8"))
            assert fp16["policy"] == sophon_numeric.FP16_POLICY
            assert len(fp16["samples"]) == 5
    elif mode == "numeric_warning_compile_failed":
        assert raised.value.code == "SOPHON_DEPLOY_FAILED"
        assert actions == ["top"] * 4 + ["deploy"]
        assert not list(tmp_path.glob("*.bmodel"))
        assert not (tmp_path / "sophon_candidate.json").exists()
        assert not (tmp_path / "sophon_validation.json").exists()
    elif mode in {"simulation_timeout", "simulation_unverified"}:
        assert raised.value.code == "SOPHON_BMODEL_SIMULATION_TIMEOUT"
        assert actions == ["top"] * 4 + ["deploy", "simulate"]
        assert (tmp_path / "sophon_candidate.json").is_file() == (mode == "simulation_timeout")
    elif mode == "simulation_bad_tensor":
        assert raised.value.code == "SOPHON_OUTPUT_STRUCTURE_FAILED"
        assert not (tmp_path / "sophon_candidate.json").exists()
    else:
        assert raised.value.code == "SOPHON_TRANSFORM_NUMERIC_FAILED"
        assert "deploy" not in actions
        assert not list(tmp_path.glob("*.bmodel"))


def test_top_passes_bmodel_numeric_difference_is_candidate_warning_not_promotion(tmp_path, monkeypatch):
    from onnx import TensorProto, helper, save
    from platform_core import sophon_runtime

    source = tmp_path / "detector.onnx"
    graph = helper.make_graph([
        helper.make_node("Sigmoid", ["logits"], ["score"]),
        helper.make_node("Concat", ["boxes", "score"], ["output"], axis=1),
    ], "detect", [helper.make_tensor_value_info("images", TensorProto.FLOAT, [1, 3, 32, 32])],
        [helper.make_tensor_value_info("output", TensorProto.FLOAT, [1, 5, 2])], [
            helper.make_tensor("boxes", TensorProto.FLOAT, [1, 4, 2],
                               [16, 20, 17, 22, 4, 5, 6, 7]),
            helper.make_tensor("logits", TensorProto.FLOAT, [1, 1, 2], [-18, -12.25]),
        ])
    save(helper.make_model(graph, opset_imports=[helper.make_opsetid("", 12)], ir_version=7), source)
    tools = {role: str(tmp_path / f"{role}.py") for role in
             ("model_transform", "model_deploy", "model_runner", "npz_tool", "model_tool")}
    for path in tools.values():
        Path(path).write_text("test SDK", encoding="utf-8")
    expected = np.array([[[16, 20], [17, 22], [4, 5], [6, 7],
                          [1 / (1 + np.exp(18)), 1 / (1 + np.exp(12.25))]]], dtype=np.float32)
    observed = expected.copy()
    observed[0, 0, 0] = np.float32(float(observed[0, 0, 0]) + 0.00016)
    actions = []

    def run(argv, *args, **kwargs):
        def arg(flag):
            return Path(argv[argv.index(flag) + 1])
        if "--help" in argv:
            return "--input --model --output"
        if "--model_def" in argv:
            actions.append("transform")
            arg("--mlir").write_text('module.weight_file = "weights.npz"', encoding="utf-8")
            np.savez(tmp_path / "weights.npz", weights=np.ones(1, dtype=np.float32))
            np.savez(arg("--test_result"), output_Concat=expected)
            return ""
        if "--save" in argv:
            target = arg("--save")
            if "bmodel_simulated" in " ".join(argv) or "sophon_bmodel_simulated" in " ".join(argv):
                actions.append("bmodel_compare")
                target.write_text("name, op, quant, pass, sim_cos, sim_euc, sqnr\n"
                                  "output_Concat, -, -, False, 0.98, 0.89, 18\n", encoding="utf-8")
                return ""
            actions.append("tpu_compare")
            target.write_text("name, op, quant, pass, sim_cos, sim_euc, sqnr\n"
                              "output_Concat, -, -, True, 1, 1, 133\n", encoding="utf-8")
            return ""
        if "--output" in argv:
            if str(arg("--model")).endswith(".bmodel"):
                actions.append("simulate")
                np.savez(arg("--output"), output_Concat=observed)
            else:
                actions.append("top")
                np.savez(arg("--output"), output_Concat=observed)
            return ""
        if "--quantize" in argv:
            actions.append("deploy")
            arg("--model").write_bytes(b"candidate-bmodel")
            np.savez(tmp_path / "detector_bm1688_f16_tpu_outputs.npz", output_Concat=expected)
            return ""
        if "--info" in argv:
            return "bm1688"
        return ""

    monkeypatch.setattr(worker, "run_cmd", run)
    environment = {
        "version": "1.30.2", "tools": tools, "python_path": "python",
        "reference_supported": True, "offline_reference_available": True,
        "numeric_compare_verified": True, "separate_bmodel_simulation": True,
        "artifact_retention": {"supported": True, **sophon_runtime.SOPHON_RETENTION_1302},
    }
    checkpoint_identity = {"project_id": "p1", "source_sha256": "a" * 64}
    model = worker.build_sophon(
        source, tmp_path, {}, {"chip": "bm1688", "precision": "fp16",
                               "input_height": 32, "input_width": 32},
        None, tmp_path / "convert.log", verified_toolchain=environment,
        verified_detect_labels=["example"], source_identity={"job_id": "job-1", "project_id": "p1",
                                                             "source_sha256": "a" * 64},
        attempt=1, checkpoint_identity=checkpoint_identity,
    )
    assert model.is_file()
    assert actions == ["transform", "deploy", "tpu_compare", "simulate", "bmodel_compare"]
    candidate = json.loads((tmp_path / "sophon_candidate.json").read_text(encoding="utf-8"))
    assert candidate["schema"] == "sophon-candidate-result-v1"
    assert candidate["terminal_status"] == "candidate_ready"
    assert candidate["compiler_numeric_status"] == "NUMERIC_DIFFERENCES_RECORDED"
    assert candidate["formal_activation_eligible"] is False
    assert candidate["hardware_verified"] is False
    warning = candidate["quality_warning"]
    assert warning["status"] == "failed"
    assert warning["numeric_verification"] == "failed"
    assert warning["conversion_continues"] is True
    assert warning["official"]["transform_status"] == "PASSED"
    assert warning["differences"]
    assert {item["metric"] for item in warning["differences"]} == {"official_output_comparison"}
    assert all(item["stage"] == "Sophon BMODEL 官方数值比较" for item in warning["differences"])
    assert all(details["details"]["thresholds_checked"] is True and details["details"]["nms_checked"] is False
               for details in warning["differences"])
    assert not (tmp_path / "sophon_promotion.json").exists()
    assert not (tmp_path / "sophon_validation.json").exists()
    assert not list(tmp_path.glob("quality-continuations/*"))


@pytest.mark.parametrize("capability", [
    "reference_transform", "reference_deploy", "skip_validation", "runner", "runner_cli",
    "npz_missing", "npz_fails",
])
def test_sophon_dated_probe_worker_requires_each_split_capability_and_never_splits_when_missing(
    tmp_path, monkeypatch, capability,
):
    from platform_core.sophon_runtime import probe_sophon_toolchain
    from tests.unit.test_sophon_conversion import _dated_sophon_probe_fixture, _onnx_identity

    options = {
        "npz_missing": {"npz": False},
        "npz_fails": {"npz_fails": True},
    }.get(capability, {capability: False})
    facts = probe_sophon_toolchain(_dated_sophon_probe_fixture(tmp_path / "sdk", **options))
    assert facts["version"] == "v1.30.2-20260831"
    source = tmp_path / "detector.onnx"
    _onnx_identity(source, [1, 3, 32, 32])
    commands = []
    actions = []
    help_calls = []

    def arg(argv, flag):
        return Path(argv[argv.index(flag) + 1])

    def run(argv, *args, **kwargs):
        commands.append(argv)
        if "--help" in argv:
            help_calls.append(argv)
            return "--input --model" if capability == "runner_cli" else "--input --model --output"
        if "--model_def" in argv:
            arg(argv, "--mlir").write_text("module fixture", encoding="utf-8")
            if "--test_result" in argv:
                np.savez(arg(argv, "--test_result"), output=np.ones((1, 3, 32, 32), dtype=np.float32))
            return ""
        if "--quantize" in argv:
            actions.append("deploy")
            assert "--skip_validation" not in argv
            arg(argv, "--model").write_bytes(b"isolated-bmodel")
            return ""
        if "--info" in argv:
            return "bm1688"
        if "--output" in argv:
            actions.append("simulate")
            raise AssertionError("missing capability must not enter split simulation")
        return ""

    monkeypatch.setattr(worker, "run_cmd", run)

    def build():
        return worker.build_sophon(
            source, tmp_path, {}, {"chip": "bm1688", "input_height": 32, "input_width": 32},
            None, tmp_path / "convert.log", verified_toolchain=facts,
        )

    if capability in {"npz_missing", "npz_fails"}:
        with pytest.raises(worker.ConversionError) as raised:
            build()
        assert raised.value.code == "SOPHON_NUMERIC_PROBE_FAILED"
        assert commands == []
        assert not list(tmp_path.glob("*.bmodel"))
        assert not (tmp_path / "sophon_validation.json").exists()
        return

    model = build()
    assert model.is_file()
    assert actions == ["deploy"]
    assert not any("--skip_validation" in argv for argv in commands)
    if capability == "runner_cli":
        assert len(help_calls) == 1
    else:
        assert help_calls == []
    receipt = json.loads((tmp_path / "sophon_validation.json").read_text(encoding="utf-8"))
    assert receipt["toolchain"]["version"] == "v1.30.2-20260831"
    assert receipt["split_simulation"] is None
    assert receipt["compiler_numeric_status"] == (
        "passed_synthetic_reference" if capability in {"skip_validation", "runner", "runner_cli"} else "unavailable"
    )
