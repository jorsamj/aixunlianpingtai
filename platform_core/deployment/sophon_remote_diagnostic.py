"""Inbound validation/sanitization for remote Sophon failure diagnostics.

Shared by the new and legacy remote synchronization paths.  A diagnostic is
accepted only when it is strictly schema-valid, fully sanitized (no path or
secret-like values), bound to the confirmed remote job id and consistent with
the verified attempt (remote receipt attempt and/or current local attempt).
Invalid or stale diagnostics are dropped; callers keep the original failure
status, error code and log handling unchanged.
"""
from __future__ import annotations

import re

DIAGNOSTIC_SCHEMA = "sophon-failure-diagnostic-v1"
_MAX_TEXT = 400
_MAX_LIST = 32
_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_DTYPE = re.compile(r"^[<>|=]?[A-Za-z0-9_]{1,24}$")
_SECRET = re.compile(r"(?i)(secret|password|passwd|api[_-]?key|credential|authorization|bearer)")


class _Invalid(ValueError):
    pass


def _positive_int(value):
    return type(value) is int and value >= 1


def _bool(value, field):
    if type(value) is not bool:
        raise _Invalid(field)
    return value


def _int(value, field):
    if type(value) is not int:
        raise _Invalid(field)
    return value


def _text(value, field, *, allow_empty=False, limit=_MAX_TEXT):
    if not isinstance(value, str):
        raise _Invalid(field)
    if len(value) > limit or any(ord(ch) < 32 for ch in value):
        raise _Invalid(field)
    if not allow_empty and not value.strip():
        raise _Invalid(field)
    if "/" in value or "\\" in value or ".." in value or re.match(r"^[A-Za-z]:", value):
        raise _Invalid(f"unsanitized_path:{field}")
    if _SECRET.search(value):
        raise _Invalid(f"secret_like:{field}")
    return value


def _string_list(value, field, *, limit=_MAX_LIST, item_limit=_MAX_TEXT):
    if not isinstance(value, list) or len(value) > limit:
        raise _Invalid(field)
    return [_text(item, field, limit=item_limit) for item in value]


def _file_record(value, field):
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"name", "sha256", "size_bytes"}:
        raise _Invalid(field)
    _text(value["name"], f"{field}.name")
    if not isinstance(value["sha256"], str) or not _HEX64.fullmatch(value["sha256"]):
        raise _Invalid(f"{field}.sha256")
    if _int(value["size_bytes"], f"{field}.size_bytes") <= 0:
        raise _Invalid(f"{field}.size_bytes")
    return dict(value)


def _safe_tree(value, field, *, depth=0, budget=None):
    """Bounded recursive check: only JSON primitives/dicts/lists, no paths/secrets."""
    budget = [512] if budget is None else budget
    if depth > 6 or budget[0] <= 0:
        raise _Invalid(f"oversized:{field}")
    budget[0] -= 1
    if value is None or type(value) in {bool, int, float}:
        return value
    if isinstance(value, str):
        return _text(value, field, allow_empty=True, limit=600)
    if isinstance(value, (list, tuple)):
        if len(value) > 64:
            raise _Invalid(field)
        return [_safe_tree(item, field, depth=depth + 1, budget=budget) for item in value]
    if isinstance(value, dict):
        if len(value) > 32:
            raise _Invalid(field)
        result = {}
        for key, item in value.items():
            if not isinstance(key, str) or len(key) > 80 or _SECRET.search(key):
                raise _Invalid(f"{field}.key")
            if "/" in key or "\\" in key or ".." in key:
                raise _Invalid(f"{field}.key")
            result[key] = _safe_tree(item, f"{field}.{key}", depth=depth + 1, budget=budget)
        return result
    raise _Invalid(field)


def _orientation(value):
    if not isinstance(value, list) or len(value) > 8:
        raise _Invalid("shape")
    return [(_int(item, "shape") if 0 < _int(item, "shape") <= 1_000_000_000 else (_ for _ in ()).throw(_Invalid("shape")))
            for item in value]


def _not_executed(value):
    if not isinstance(value, list) or len(value) > _MAX_LIST:
        raise _Invalid("not_executed")
    result = []
    for item in value:
        if (not isinstance(item, dict)
                or not {"stage", "check", "reason", "executed"} <= set(item)
                or set(item) - {"stage", "check", "reason", "executed"}):
            raise _Invalid("not_executed.item")
        if item["executed"] is not False:
            raise _Invalid("not_executed.executed")
        result.append({
            "stage": _text(item["stage"], "not_executed.stage"),
            "check": _text(item["check"], "not_executed.check"),
            "reason": _text(item["reason"], "not_executed.reason"),
            "executed": False,
        })
    return result


def _candidates(value):
    if not isinstance(value, list) or len(value) > 16:
        raise _Invalid("candidates")
    result = []
    for item in value:
        if not isinstance(item, dict) or set(item) != {"name", "shape", "dtype"}:
            raise _Invalid("candidates.item")
        name = _text(item["name"], "candidate.name", limit=160)
        shape = _orientation(item["shape"])
        dtype = item["dtype"]
        if not isinstance(dtype, str) or not _DTYPE.fullmatch(dtype):
            raise _Invalid("candidate.dtype")
        result.append({"name": name, "shape": shape, "dtype": dtype})
    return result


def _model_deploy(value):
    if not isinstance(value, dict):
        raise _Invalid("compile.model_deploy")
    allowed = {"argv", "split_simulation", "skip_validation", "gen_test_input",
               "compare_all", "exit_code", "stdout_recorded"}
    if set(value) - allowed or "exit_code" not in value:
        raise _Invalid("compile.model_deploy.fields")
    result = {}
    if "argv" in value:
        result["argv"] = _string_list(value["argv"], "model_deploy.argv", limit=64, item_limit=160)
    for key in ("split_simulation", "skip_validation", "gen_test_input", "compare_all",
                "stdout_recorded"):
        if key in value:
            result[key] = _bool(value[key], f"model_deploy.{key}")
    result["exit_code"] = _int(value["exit_code"], "model_deploy.exit_code")
    return result


def _tpu_mapping(value):
    if not isinstance(value, dict):
        raise _Invalid("tpu_ir_mapping")
    allowed = {"schema", "status", "category", "stage", "cause", "expected",
               "expected_shape", "expected_dtype", "candidates", "candidate_names",
               "file_state", "mapping_source", "mapping_evidence", "selection",
               "selection_basis", "evidence_identity", "not_executed"}
    required = {"status", "cause", "candidates", "candidate_names", "selection",
                "mapping_source", "mapping_evidence", "not_executed"}
    if not required <= set(value) or set(value) - allowed:
        raise _Invalid("tpu_ir_mapping.fields")
    if value["status"] != "UNCONFIRMED" or value["selection"] is not None:
        raise _Invalid("tpu_ir_mapping.selection")
    if value["mapping_source"] != "none":
        raise _Invalid("tpu_ir_mapping.mapping_source")
    candidates = _candidates(value["candidates"])
    names = _string_list(value["candidate_names"], "candidate_names", limit=16, item_limit=160)
    if sorted(names) != sorted(row["name"] for row in candidates):
        raise _Invalid("tpu_ir_mapping.candidate_names")
    result = {key: _safe_tree(value[key], f"tpu_ir_mapping.{key}")
              for key in allowed & set(value) if key not in {
                  "candidates", "candidate_names", "not_executed", "evidence_identity"}}
    result.update(candidates=candidates, candidate_names=names,
                  not_executed=_not_executed(value["not_executed"]))
    if "evidence_identity" in value:
        identity = value["evidence_identity"]
        if not isinstance(identity, dict):
            raise _Invalid("tpu_ir_mapping.evidence_identity")
        result["evidence_identity"] = _safe_tree(identity, "tpu_ir_mapping.evidence_identity")
    return result


def _validate_diagnostic(diagnostic, *, expected_job_id, expected_attempt):
    if not isinstance(diagnostic, dict):
        raise _Invalid("diagnostic")
    allowed = {"schema", "job_id", "attempt", "sdk", "compile", "bmodel_structure",
               "compiler_output_mapping", "tpu_ir_mapping",
               "independent_source_comparison", "not_executed"}
    if set(diagnostic) != allowed:
        raise _Invalid("diagnostic.fields")
    if diagnostic["schema"] != DIAGNOSTIC_SCHEMA:
        raise _Invalid("schema")
    job_id = diagnostic["job_id"]
    if not isinstance(job_id, str) or job_id != expected_job_id or not _ID.fullmatch(job_id):
        raise _Invalid("job_id")
    attempt = diagnostic["attempt"]
    if not _positive_int(attempt) or attempt != expected_attempt:
        raise _Invalid("attempt")
    sdk = diagnostic["sdk"]
    if not isinstance(sdk, dict) or set(sdk) != {"version", "chip", "precision"}:
        raise _Invalid("sdk")
    sdk_clean = {
        "version": _text(sdk["version"], "sdk.version", limit=120),
        "chip": _text(sdk["chip"], "sdk.chip", limit=32),
        "precision": _text(sdk["precision"], "sdk.precision", limit=16),
    }
    compile_value = diagnostic["compile"]
    if not isinstance(compile_value, dict) or set(compile_value) != {"status", "model_deploy"}:
        raise _Invalid("compile")
    compile_clean = {
        "status": _text(compile_value["status"], "compile.status", limit=40),
        "model_deploy": _model_deploy(compile_value["model_deploy"]),
    }
    structure = diagnostic["bmodel_structure"]
    if not isinstance(structure, dict) or set(structure) != {"status"}:
        raise _Invalid("bmodel_structure")
    mapping_evidence = diagnostic["compiler_output_mapping"]
    if not isinstance(mapping_evidence, dict) or set(mapping_evidence) != {"status", "source", "evidence"}:
        raise _Invalid("compiler_output_mapping")
    if mapping_evidence["status"] not in {"MISSING", "PROVIDED"}:
        raise _Invalid("compiler_output_mapping.status")
    compiler_mapping = {
        "status": mapping_evidence["status"],
        "source": _text(mapping_evidence["source"], "compiler_output_mapping.source", allow_empty=True, limit=160),
        "evidence": _text(mapping_evidence["evidence"], "compiler_output_mapping.evidence",
                          allow_empty=True, limit=160),
    }
    if compiler_mapping["status"] == "MISSING" and compiler_mapping["source"] not in {"", "none"}:
        raise _Invalid("compiler_output_mapping.source")
    independent = diagnostic["independent_source_comparison"]
    if (not isinstance(independent, dict)
            or set(independent) != {"status", "evidence", "differences_recorded"}):
        raise _Invalid("independent_source_comparison")
    if independent["status"] not in {"EXECUTED", "NOT_EXECUTED", "FAILED"}:
        raise _Invalid("independent_source_comparison.status")
    independent_clean = {
        "status": independent["status"],
        "evidence": _file_record(independent["evidence"], "independent_source_comparison.evidence"),
        "differences_recorded": _bool(independent["differences_recorded"],
                                      "independent_source_comparison.differences_recorded"),
    }
    return {
        "schema": DIAGNOSTIC_SCHEMA,
        "job_id": job_id,
        "attempt": attempt,
        "sdk": sdk_clean,
        "compile": compile_clean,
        "bmodel_structure": {"status": _text(structure["status"], "bmodel_structure.status", limit=40)},
        "compiler_output_mapping": compiler_mapping,
        "tpu_ir_mapping": _tpu_mapping(diagnostic["tpu_ir_mapping"]),
        "independent_source_comparison": independent_clean,
        "not_executed": _not_executed(diagnostic["not_executed"]),
    }


def validate_remote_failure_diagnostic(remote, *, expected_job_id, expected_attempt=None):
    """Return sanitized ``{"diagnostic", "quality_warning"}`` or None.

    ``remote`` is the remote job receipt payload.  The remote job id must be
    present and equal ``expected_job_id`` and the remote receipt must carry its
    authoritative ``attempt`` recorded by the remote task Owner; the diagnostic
    attempt must equal that remote attempt.  Local scheduling attempts are
    execution fencing only and are deliberately not used as the remote
    compilation attempt (``expected_attempt`` is ignored for compatibility).
    Any missing/invalid/unsanitized/stale field rejects the whole diagnostic so
    callers keep only the original failure status/error/log.
    """
    del expected_attempt  # local scheduling attempt is never the remote compile attempt
    if not isinstance(remote, dict) or not isinstance(expected_job_id, str) or not expected_job_id:
        return None
    remote_id = remote.get("id") if remote.get("id") is not None else remote.get("job_id")
    if not isinstance(remote_id, str) or remote_id != expected_job_id:
        return None
    receipt_attempt = remote.get("attempt")
    if not _positive_int(receipt_attempt):
        # Old remotes without an authoritative receipt attempt cannot verify
        # diagnostic identity; keep only the original failure/error/log.
        return None
    verified_attempt = receipt_attempt
    diagnostic = remote.get("sophon_failure_diagnostic")
    if diagnostic is None:
        return None
    try:
        clean = _validate_diagnostic(diagnostic, expected_job_id=expected_job_id,
                                     expected_attempt=verified_attempt)
    except (_Invalid, TypeError, ValueError):
        return None
    warning = None
    raw_warning = remote.get("sophon_quality_warning")
    if raw_warning is not None:
        from platform_core.deployment.sophon_warning import public_warning

        public = public_warning(raw_warning)
        if public is None:
            return None
        try:
            _safe_tree(public, "sophon_quality_warning")
        except (_Invalid, TypeError, ValueError):
            return None
        warning = public
    return {"diagnostic": clean, "quality_warning": warning}
