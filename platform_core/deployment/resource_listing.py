"""Builtin conversion resource observations and process-local cache access."""

from pathlib import Path
from typing import Any

from ..cambricon_runtime import has_compatible_evidence
from ..compute_platform_catalog import conversion_templates, rknn_versioned_capabilities
from ..rknn_runtime import rknn_supported_chips


def scan_builtin_resources(
    *, active_ultralytics, active_paddle, probe_ultralytics, probe_paddle, find_command, now_iso,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    ultra = active_ultralytics() or {}
    upy = str(ultra.get("python_path") or "")
    ui = probe_ultralytics(upy) if upy else {"ok": False}
    rows.append({
        "id": "builtin_ultralytics", "name": "Ultralytics 导出环境", "kind": "ultralytics", "mode": "local", "builtin": True,
        "python_path": upy, "status": "ready" if ui.get("ok") else "missing", "version": ui.get("version", ""),
        "targets": ["onnx"] if ui.get("ok") else [], "message": "可将 .pt 真实导出为 ONNX" if ui.get("ok") else "请先在训练资源启用 Ultralytics 环境",
        "last_checked_at": now_iso(),
    })
    penv = active_paddle() or {}
    ppy = str(penv.get("python_path") or "")
    pd_dir = str(penv.get("paddledet_dir") or "")
    pi = probe_paddle(ppy) if ppy else {"ok": False}
    pd_ok = bool(pi.get("ok") and pd_dir and (Path(pd_dir) / "tools" / "export_model.py").exists())
    p2o = find_command(str(Path(ppy).parent / "paddle2onnx.exe") if ppy else "", "paddle2onnx")
    rows.append({
        "id": "builtin_paddle", "name": "PaddleDetection 导出环境", "kind": "paddle", "mode": "local", "builtin": True,
        "python_path": ppy, "paddledet_dir": pd_dir, "paddle2onnx_path": p2o,
        "status": "ready" if pd_ok else "missing", "version": pi.get("version", ""),
        "targets": (["paddle_inference"] + (["onnx"] if p2o else [])) if pd_ok else [],
        "message": "可将 .pdparams 导出为 Paddle Inference" + ("，并可转 ONNX" if p2o else "") if pd_ok else "请先在训练资源配置 PaddleDetection",
        "last_checked_at": now_iso(),
    })
    return rows


def summarize_builtin_resources(ultra, paddle, *, default_python) -> list[dict[str, Any]]:
    """Return a cheap status snapshot while optional SDK imports run in background."""
    ultra = ultra if isinstance(ultra, dict) else {}
    upy = str(ultra.get("python_path") or default_python)
    ultra_path_ok = bool(upy and Path(upy).exists())
    ultra_verified = bool(ultra.get("version") and (ultra.get("package_path") or ultra.get("updated_at")))
    rows: list[dict[str, Any]] = [{
        "id": "builtin_ultralytics",
        "name": "Ultralytics 导出环境",
        "kind": "ultralytics",
        "mode": "local",
        "builtin": True,
        "python_path": upy,
        "status": "ready" if ultra_verified else ("unchecked" if ultra_path_ok else "missing"),
        "version": str(ultra.get("version") or ""),
        "targets": ["onnx"] if ultra_verified else [],
        "message": "可将 .pt 真实导出为 ONNX" if ultra_verified else ("正在后台检测 Ultralytics 导出环境" if ultra_path_ok else "请先配置可用的 Ultralytics Python"),
    }]
    paddle = paddle if isinstance(paddle, dict) else {}
    ppy = str(paddle.get("python_path") or "")
    pd_dir = str(paddle.get("paddledet_dir") or "")
    paddle_configured = bool(ppy and Path(ppy).exists() and pd_dir and Path(pd_dir).exists())
    rows.append({
        "id": "builtin_paddle",
        "name": "PaddleDetection 导出环境",
        "kind": "paddle",
        "mode": "local",
        "builtin": True,
        "python_path": ppy,
        "paddledet_dir": pd_dir,
        "paddle2onnx_path": str(paddle.get("paddle2onnx_path") or ""),
        "status": "unchecked" if paddle_configured else "missing",
        "version": "",
        "targets": [],
        "message": "正在后台检测 PaddleDetection 导出环境" if paddle_configured else "请先在训练资源配置 PaddleDetection",
    })
    return rows


def known_builtin_resources(cache, summarize) -> list[dict[str, Any]]:
    return cache.snapshot()["items"] or summarize()


def list_builtin_resources(cache, scan, summarize, *, force=False) -> list[dict[str, Any]]:
    """Return resource status without blocking the request on SDK imports."""
    if force:
        return cache.get_or_refresh(scan)["items"]
    snapshot = cache.snapshot()
    if snapshot["items"] and not snapshot["stale"]:
        return snapshot["items"]
    cache.refresh_in_background(scan)
    return snapshot["items"] or summarize()


def builtin_cache_metadata(cache) -> dict[str, Any]:
    snapshot = cache.snapshot()
    return {
        "stale": bool(snapshot.get("stale")),
        "refreshing": bool(snapshot.get("refreshing")),
        "updated_at": snapshot.get("updated_at") or "",
        "age_seconds": snapshot.get("age_seconds"),
        "error": snapshot.get("error") or "",
    }


def project_plugin_catalog(plugins, catalog, resources) -> list[dict[str, Any]]:
    """Project already observed toolchains. This view never starts a detector."""
    templates = {row["id"]: row.get("adapter") for row in conversion_templates()}
    rows = []
    for plugin in plugins:
        target = plugin["id"]
        builtin_onnx = {"ultralytics", "paddle"} if target == "onnx" else set()
        vendor_ids = {row["id"] for row in catalog["vendors"]
                      if row.get("enabled", True) and templates.get(row.get("template_id")) == target}
        matches = [row for row in resources if row.get("kind") == target or str(row.get("kind")) in builtin_onnx]
        ready = []
        pending = False
        for row in matches:
            detection = (row.get("detection") or {}).get("state")
            if detection in {"checking", "not_checked", "expired"}:
                pending = True
            if detection != "available" or row.get("status") != "ready" or target not in (row.get("targets") or []):
                continue
            if target == "cambricon" and not has_compatible_evidence(row):
                pending = True
                continue
            if target == "rockchip":
                supported, _ = rknn_supported_chips(row.get("supported_chips"))
                if not any(matrix.get(chip) for _, matrix in rknn_versioned_capabilities(row) for chip in supported):
                    pending = True
                    continue
            ready.append(row)
        rows.append({
            **plugin,
            "chips": [chip["name"] for chip in catalog["chips"] if chip["vendor_id"] in vendor_ids],
            "status": "ready" if ready else "unchecked" if pending else "missing",
            "resources": ready,
            "configured_count": len(matches),
        })
    return rows
