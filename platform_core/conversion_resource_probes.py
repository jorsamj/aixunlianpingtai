"""Resource capability I/O for conversion detection and read-only discovery."""
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime
import json
import os
from pathlib import Path
import re
import sys
from typing import Any


def read_remote_conversion_discovery_metadata(
    row: Mapping[str, Any],
    *,
    http_get: Callable[..., Any],
    read_secret: Callable[[str], str | None],
) -> dict[str, Any]:
    base = str(row.get("base_url") or "").strip().rstrip("/")
    reference = str(row.get("secret_ref") or "")
    if not base or not reference:
        raise ValueError("远程资源缺少已登记的地址或密钥引用，未发起只读请求")
    response = http_get(
        base + "/api/deploy/discovery",
        headers={"X-API-Key": str(read_secret(reference) or "")},
        timeout=(3, 8), allow_redirects=False, stream=True,
    )
    try:
        if response.status_code != 200:
            raise ValueError(f"HTTP {response.status_code}")
        chunks = []
        total = 0
        for chunk in response.iter_content(chunk_size=8192):
            if not chunk:
                continue
            if not isinstance(chunk, (bytes, bytearray)):
                raise ValueError("远程只读发现响应体类型无效")
            total += len(chunk)
            if total > 65536:
                raise ValueError("远程只读发现响应体过大")
            chunks.append(bytes(chunk))
        data = json.loads(b"".join(chunks).decode("utf-8"))
    finally:
        close = getattr(response, "close", None)
        if callable(close):
            close()
    if not isinstance(data, dict) or data.get("ok") is not True or data.get("read_only") is not True or data.get("server") != "mc-deploy-server":
        raise ValueError("远程只读发现响应身份或格式无效")
    return data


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


def probe_agent_conversion_resource(
    item: dict[str, Any],
    *,
    list_nodes: Callable[[], Iterable[Mapping[str, Any]]],
    now_iso: Callable[[], str],
    now_utc: Callable[[], datetime],
) -> dict[str, Any]:
    item = dict(item)
    from platform_core.compute_platform_catalog import reported_sdk_version
    from platform_core.conversion_environment_discovery import _age_seconds
    from platform_core.rknn_runtime import rknn_chip_precisions, rknn_supported_chips
    kind = str(item.get("kind") or "").strip().lower()
    if kind not in {"rockchip", "onnx", "ultralytics", "paddle"}:
        item.update(
            status="missing",
            targets=[],
            message="服务节点 Agent 当前只开放 ONNX 与瑞芯微 RKNN 转换",
            agent_nodes=[],
            supported_chips=[],
            supported_precisions=[],
            chip_capabilities={},
            last_checked_at=now_iso(),
        )
        return item

    required_capability = "conversion.rknn" if kind == "rockchip" else "conversion"
    target = "rockchip" if kind == "rockchip" else "onnx"
    nodes = list_nodes()
    eligible = []
    supported_chips = set()
    supported_precisions = set()
    reported_versions: set = set()
    chip_capabilities: dict[str, set] = {}
    evidence_gaps: list[str] = []
    from platform_core.conversion_resource_detection import TTL_SECONDS as _resource_ttl_seconds
    checked_now = now_utc()
    for node in nodes:
        if (
            str(node.get("connection_mode") or "") != "agent"
            or not bool(node.get("online"))
            or required_capability not in set(node.get("effective_capabilities") or [])
        ):
            continue
        node_runtime = node.get("runtime")
        node_runtime = dict(node_runtime) if isinstance(node_runtime, Mapping) else {}
        node_chips = []
        node_precisions = ["fp32"] if kind != "rockchip" else []
        node_chip_precisions: dict[str, list] = {}
        if kind == "rockchip":
            rknn = node_runtime.get("rknn_toolkit2")
            rknn = dict(rknn) if isinstance(rknn, Mapping) else {}
            node_chips,chip_report_malformed=(rknn_supported_chips(rknn.get("supported_chips"))
                                               if "supported_chips" in rknn else ([],False))
            if chip_report_malformed:
                evidence_gaps.append("节点上报 supported_chips 类型或成员无效")
            if not bool(rknn.get("available")) or not node_chips:
                continue
            node_chip_precisions = rknn_chip_precisions(rknn, agent_report=True)
            reported_at = rknn.get("checked_at") or node_runtime.get("checked_at") or node.get("last_heartbeat_at")
            report_age = _age_seconds(reported_at, checked_now)
            if report_age is None:
                evidence_gaps.append("节点上报时间缺失或无效")
                continue
            if report_age >= _resource_ttl_seconds:
                evidence_gaps.append("节点能力上报已过期")
                continue
            if not any(node_chip_precisions.values()):
                evidence_gaps.append("节点缺少逐芯片精度证据")
                continue
            sdk_version = reported_sdk_version(rknn.get("version"))
            if not sdk_version:
                evidence_gaps.append("节点未上报 SDK 版本")
                continue
            reported_versions.add(sdk_version)
            node_chips = [chip for chip in node_chips if node_chip_precisions.get(chip)]
            node_precisions = sorted({precision for chip in node_chips for precision in node_chip_precisions[chip]})
            precision_source = "agent_report"
            supported_chips.update(node_chips)
            for chip in node_chips:
                chip_capabilities.setdefault(chip, set()).update(node_chip_precisions[chip])
        else:
            # ONNX Agent capability has its own runtime report time. An old
            # RKNN probe timestamp must not expire it, and a fresh heartbeat
            # must not renew stale runtime evidence.
            reported_at = node_runtime.get("checked_at") or node.get("last_heartbeat_at")
            report_age = _age_seconds(reported_at, checked_now)
            if report_age is None:
                evidence_gaps.append("节点上报时间缺失或无效")
                continue
            if report_age >= _resource_ttl_seconds:
                evidence_gaps.append("节点能力上报已过期")
                continue
        supported_precisions.update(node_precisions)
        node_row = {
            "node_id": str(node.get("node_id") or ""),
            "display_name": str(node.get("display_name") or ""),
            "build_id": str(node.get("build_id") or ""),
            "capability": required_capability,
            "supported_chips": sorted(set(node_chips)),
        }
        if kind == "rockchip":
            node_row["supported_precisions"] = sorted(set(node_precisions))
            node_row["supported_precisions_evidence"] = precision_source
            node_row["chip_capabilities"] = {chip: {"precisions": node_chip_precisions[chip]} for chip in node_chips}
            node_row["sdk_version"] = sdk_version
        eligible.append(node_row)

    if eligible:
        detail = (
            f"检测到 {len(eligible)} 个在线 Agent 可执行 RKNN 转换"
            if kind == "rockchip"
            else f"检测到 {len(eligible)} 个在线 Agent 可执行 ONNX 转换"
        )
        item.update(
            status="ready",
            targets=[target],
            message=detail,
            agent_nodes=eligible,
            supported_chips=sorted(supported_chips),
            chip_capabilities={chip: {"precisions": sorted(precisions)} for chip, precisions in chip_capabilities.items()} if kind == "rockchip" else {},
            last_checked_at=now_iso(),
        )
        if kind == "rockchip":
            item["supported_precisions"] = sorted(supported_precisions)
            if len(reported_versions) == 1:
                item["version"] = next(iter(reported_versions))
            else:
                item.pop("version", None)
        else:
            item.pop("supported_precisions", None)
    else:
        detail = (
            (("在线授权 Agent 的证据不足：" + "；".join(dict.fromkeys(evidence_gaps)))
             if evidence_gaps else "没有在线且已授权 conversion.rknn、并通过 RKNN-Toolkit2 探测的 Agent 节点")
            if kind == "rockchip"
            else (("在线授权 Agent 的证据不足：" + "；".join(dict.fromkeys(evidence_gaps)))
                  if evidence_gaps else "没有在线且已授权 conversion 能力的 Agent 节点")
        )
        item["chip_capabilities"] = {}
        item.update(
            status="missing",
            targets=[],
            message=detail,
            agent_nodes=[],
            supported_chips=[],
            last_checked_at=now_iso(),
        )
        if kind == "rockchip":
            item["supported_precisions"] = []
            item.pop("version", None)
        else:
            item.pop("supported_precisions", None)
    return item


def probe_local_conversion_resource(
    item: dict[str, Any],
    *,
    now_iso: Callable[[], str],
    find_binary: Callable[..., str],
    command_version: Callable[[str], str],
    probe_ultralytics: Callable[[str], dict[str, Any]],
    probe_paddle: Callable[[str], dict[str, Any]],
    probe_rknn: Callable[[str], dict[str, Any]],
    run_command: Callable[..., Any],
) -> dict[str, Any]:
    kind = str(item.get("kind") or "").lower()
    if kind == "cambricon":
        from .cambricon_runtime import probe_local_resource
        return probe_local_resource(item, now_iso)
    if kind == "rockchip":
        row = dict(item)
        row['last_checked_at'] = now_iso()
        row['targets'] = []
        # The local RKNN probe reports tool-level chips/version only; it never
        # produces per-chip precision evidence. Do not carry an older matrix.
        for field in ('chip_capabilities','precision_capabilities','supported_precisions_evidence'):
            row.pop(field,None)
        py=str(row.get('python_path') or sys.executable)
        info=probe_rknn(py)
        row['rknn_python']=py
        row['rknn_version']=str(info.get('version') or '')
        row['supported_chips']=list(info.get('supported_chips') or [])
        if info.get('ok'):
            row.update(status='ready',targets=['rockchip'],supported_precisions=['fp16','int8'],version=row['rknn_version'],message='RKNN-Toolkit2 可用；无需开发板即可把 ONNX 转为 RKNN')
        else:
            row.update(status='missing',message='未检测到 RKNN-Toolkit2：'+str(info.get('error') or ''))
        return row

    item = dict(item)
    item["last_checked_at"] = now_iso()
    item["targets"] = []
    item["status"] = "missing"
    if kind == "tensorrt":
        root = Path(str(item.get("tool_root") or "")) if item.get("tool_root") else None
        trt = find_binary(str(item.get("trtexec_path") or ""), str(root / "bin" / "trtexec") if root else "", "trtexec")
        item["trtexec_path"] = trt
        if trt:
            item.update(status="ready", targets=["tensorrt"], version=command_version(trt), message="TensorRT trtexec 可用；FP32/FP16 可直接编译")
        else:
            item["message"] = "未检测到 trtexec"
    elif kind == "sophon":
        from platform_core.sophon_runtime import probe_sophon_toolchain
        probe = probe_sophon_toolchain(item)
        tools = probe.get("tools") or {}
        item.update(
            model_transform_path=tools.get("model_transform", ""),
            model_deploy_path=tools.get("model_deploy", ""),
            run_calibration_path=tools.get("run_calibration", ""),
            model_tool_path=tools.get("model_tool", ""),
            supported_chips=list(probe.get("supported_chips") or []),
            supported_precisions=list(probe.get("supported_precisions") or []),
            version=probe.get("version", ""), sophon_probe=probe,
            error_code=probe.get("error_code", ""),
        )
        if probe.get("available"):
            item.update(status="ready", targets=["sophon"], message="TPU-MLIR CLI probe passed")
        else:
            item["message"] = probe.get("error") or "TPU-MLIR unavailable"
    elif kind == "ascend":
        root = Path(str(item.get("tool_root") or "")) if item.get("tool_root") else None
        ascend_home = str(os.environ.get("ASCEND_HOME_PATH") or os.environ.get("ASCEND_TOOLKIT_HOME") or "").strip()
        home = Path(ascend_home) if ascend_home else None
        candidates = [str(item.get("atc_path") or "")]
        if root:
            candidates += [str(root / "bin" / "atc"), str(root / "bin" / "atc.bin")]
        if home:
            candidates += [str(home / "bin" / "atc"), str(home / "bin" / "atc.bin")]
        candidates += ["atc", "atc.bin"]
        atc = find_binary(*candidates)
        item["atc_path"] = atc
        env_candidates = [str(item.get("env_script") or "")]
        if root:
            env_candidates += [str(root / "set_env.sh"), str(root.parent / "set_env.sh")]
        if home:
            env_candidates += [str(home / "set_env.sh"), str(home.parent / "set_env.sh")]
        env_script = next((x for x in env_candidates if x and Path(x).exists()), str(item.get("env_script") or ""))
        item["env_script"] = env_script
        nsmi = find_binary("npu-smi")
        item["npu_smi_path"] = nsmi
        item["cann_home"] = ascend_home or (str(root) if root else "")
        socs=[]
        device_text=""
        if nsmi:
            try:
                cp = run_command([nsmi, "info"], capture_output=True, text=True, encoding="utf-8", errors="ignore", timeout=10)
                device_text = (cp.stdout or cp.stderr or "")[-5000:]
                # Different npu-smi releases show names in slightly different forms. Keep only concrete processor names.
                for m in re.findall(r"(?:Chip\s*Name\s*[:：]?\s*|Name\s*[:：]\s*)(?:Ascend\s*)?([0-9A-Za-z_-]+)", device_text, re.I):
                    v = "Ascend" + m.replace(" ", "")
                    if re.search(r"310|910", v, re.I) and v not in socs:
                        socs.append(v)
                for m in re.findall(r"Ascend\s*([0-9]{3,4}[A-Za-z0-9_-]*)", device_text, re.I):
                    v="Ascend"+m.replace(" ","")
                    if v not in socs:socs.append(v)
            except Exception:
                pass
        item["device_info"] = device_text
        item["detected_soc_versions"] = socs
        item["atlas_products"] = ["Atlas 300I Pro", "Atlas 300V", "Atlas 300V Pro", "Atlas 300I Duo", "Atlas 200I SoC A1", "Atlas A2 / 其他"]
        if atc:
            ver=command_version(atc)
            msg="CANN ATC 可用，可真实编译 Atlas/Ascend OM"
            if socs: msg += "；检测到 " + "、".join(socs[:3])
            elif not nsmi: msg += "；转换机无 NPU 也可转换，部署 SoC 需手工指定"
            item.update(status="ready", targets=["ascend"], version=ver, message=msg, conversion_ready=True, hardware_detected=bool(nsmi and device_text))
        else:
            item.update(message="未检测到 CANN ATC；请安装 CANN Toolkit 或配置 ATC 路径", conversion_ready=False, hardware_detected=bool(nsmi and device_text))
    elif kind == "ultralytics":
        py = str(item.get("python_path") or sys.executable)
        info = probe_ultralytics(py)
        item.update(status="ready" if info.get("ok") else "missing", targets=["onnx"] if info.get("ok") else [], version=info.get("version", ""), message="Ultralytics 导出可用" if info.get("ok") else info.get("error", "Ultralytics 不可用"))
    elif kind == "paddle":
        py = str(item.get("python_path") or sys.executable)
        info = probe_paddle(py)
        pd_raw = str(item.get("paddledet_dir") or "").strip()
        pd = Path(pd_raw) if pd_raw else None
        p2o = find_binary(str(item.get("paddle2onnx_path") or ""), "paddle2onnx")
        ok = bool(info.get("ok") and pd and pd.exists() and (pd / "tools" / "export_model.py").exists())
        item.update(status="ready" if ok else "missing", targets=(['paddle_inference'] + (['onnx'] if p2o else [])) if ok else [], version=info.get("version", ""), paddle2onnx_path=p2o, message="PaddleDetection 导出可用" if ok else "PaddleDetection 导出环境不完整")
    else:
        item["message"] = "未知部署资源类型"
    return item
