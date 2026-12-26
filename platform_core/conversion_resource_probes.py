"""Resource capability probes used by the existing conversion detection flow."""
from collections.abc import Callable
from typing import Any


def probe_remote_conversion_resource(
    item: dict[str, Any],
    *,
    http_get: Callable[..., Any],
    now_iso: Callable[[], str],
) -> dict[str, Any]:
    item = dict(item)
    base = str(item.get("base_url") or "").rstrip("/")
    if str(item.get("kind") or "").lower() == "sophon":
        item.update(targets=[], supported_chips=[], supported_precisions=[])
    item.pop("remote_health", None)
    if not base:
        item.update(status="missing", targets=[], supported_chips=[], supported_precisions=[], version="",
                    message="未填写远程服务地址", last_checked_at=now_iso())
        return item
    try:
        r = http_get(base + "/api/deploy/health", headers={"X-API-Key": str(item.get("api_key") or "")}, timeout=12)
        if not r.ok:
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:500]}")
        data = r.json()
        item.update(status="ready", targets=data.get("targets", []), version=data.get("version", ""), message="远程部署转换服务可用", remote_health=data, last_checked_at=now_iso())
        if str(item.get("kind") or "").lower() == "sophon":
            probe = (data.get("tools") or {}).get("sophon") or {}
            from platform_core.sophon_runtime import sophon_chip_capabilities
            capabilities=sophon_chip_capabilities(probe)
            item["sophon_probe"]={**probe,"chip_capabilities":capabilities}
            item["supported_chips"] = sorted(capabilities)
            item["supported_precisions"] = sorted({p for c in capabilities.values() for p in c["precisions"]})
            item["version"] = str(probe.get("version") or "")
            if not probe.get("available") or "sophon" not in item["targets"] or not item["supported_chips"] or not item["supported_precisions"]:
                item.update(status="missing", targets=[], supported_chips=[], supported_precisions=[], message=probe.get("error") or "TPU-MLIR remote probe unavailable")
            else:
                item["message"] = "远程算能资源可用：" + " / ".join(chip.upper() for chip in item["supported_chips"]) + " · " + "/".join(item["supported_precisions"])
        if str(item.get("kind") or "").lower() == "rockchip":
            tools = data.get("tools") or {}
            reported = next((entry for entry in (
                data.get("supported_chips"), tools.get("supported_chips"),
                (tools.get("rknn_probe") or {}).get("supported_chips"),
                (tools.get("rknn") or {}).get("supported_chips"),
            ) if isinstance(entry, list)), [])
            precisions = next((entry for entry in (
                data.get("supported_precisions"), tools.get("supported_precisions"),
                (tools.get("rknn_probe") or {}).get("supported_precisions"),
                (tools.get("rknn") or {}).get("supported_precisions"),
            ) if isinstance(entry, list)), [])
            item["supported_chips"] = [str(chip) for chip in reported if str(chip).strip()]
            item["supported_precisions"] = [str(precision) for precision in precisions if str(precision).strip()]
            # Remote health reports the service software version separately.
            # The SDK version is only the value reported by the tool probe.
            from platform_core.compute_platform_catalog import reported_sdk_version
            sdk_version = tools.get("rknn_version") or (tools.get("versions") or {}).get("rknn_toolkit2")
            item["version"] = reported_sdk_version(sdk_version)
            if ("rockchip" not in (item.get("targets") or []) or not item["supported_chips"]
                    or not item["supported_precisions"]):
                item.update(status="missing", targets=[], supported_chips=[], supported_precisions=[],
                            message="远程服务可达，但未上报 RKNN 支持目标、芯片或精度，不能确认可转换",
                            last_checked_at=now_iso())
            else:
                item["message"] = "远程 RKNN 资源可用：" + " / ".join(chip.upper() for chip in item["supported_chips"]) + " · " + "/".join(item["supported_precisions"])
    except Exception as e:
        item.update(status="missing", targets=[], supported_chips=[], supported_precisions=[], version="",
                    message=f"远程资源不可用：{e}", last_checked_at=now_iso())
    return item
