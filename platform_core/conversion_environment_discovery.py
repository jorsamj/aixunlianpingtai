"""Read-only three-location conversion environment discovery.

This module never saves resources, observations, cache entries, secrets or
tasks. It deliberately reads the raw resource JSON instead of the legacy
loader, because that loader may migrate inline API keys.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import sys
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from .compute_platform_catalog import CONVERSION_TEMPLATES, reported_sdk_version
from .conversion_resource_detection import (
    DETECTION_LEASE_SECONDS, TTL_SECONDS, detection_owner_alive,
    environment_fingerprint, resource_configuration_key,
)


class ConversionEnvironmentDiscoveryReq(BaseModel):
    mode: Literal["local", "remote", "agent"] | None = None
    kind: str = Field(default="", max_length=80)
    sdk_version: str = Field(default="", max_length=80)
    chip: str = Field(default="", max_length=120)
    precision: str = Field(default="", max_length=40)
    resource_id: str = Field(default="", max_length=120)
    node_id: str = Field(default="", max_length=160)
    environment_id: str = Field(default="", max_length=500)
    live_remote: bool = False
    limit: int = Field(default=100, ge=1, le=200)
    offset: int = Field(default=0, ge=0, le=1000000)
    source: str = Field(default="", max_length=40)

    @field_validator("source")
    @classmethod
    def validate_source(cls, value: str) -> str:
        if value and value not in {"resources", "resource_file", "remote_runtime", "agent", "agent_registry", "local_runtime"}:
            raise ValueError("不支持的发现来源")
        return value

    @model_validator(mode="after")
    def validate_source_mode(self):
        compatible={"resources":{None,"local","remote"},"resource_file":{None,"local","remote"},
                    "remote_runtime":{None,"remote"},"agent":{None,"agent"},"agent_registry":{None,"agent"},
                    "local_runtime":{None,"local"}}
        if self.source and self.mode not in compatible.get(self.source,set()):
            raise ValueError("发现来源与运行位置筛选不兼容")
        return self


def _iso(value: Any) -> str:
    return str(value or "")


def _age_seconds(value: Any, now: datetime) -> float | None:
    try:
        stamp = datetime.fromisoformat(str(value or "").replace("Z", "+00:00"))
        # Server-local naive timestamps (now_iso) and explicit offsets are all
        # normalized to UTC. A future timestamp is not fresh evidence and has
        # no approved clock grace window.
        stamp = stamp.astimezone(timezone.utc)
        seconds = (now - stamp).total_seconds()
        return seconds if seconds >= 0 else None
    except (ValueError, TypeError):
        return None


def _candidate_id(source: str, identity: dict[str, Any]) -> str:
    raw = json.dumps([source, identity], sort_keys=True, ensure_ascii=False, default=str)
    return "ce_" + hashlib.sha256(raw.encode()).hexdigest()[:24]


def _capability(chip: str, precisions: list[str], evidence_source: str) -> dict[str, Any]:
    return {"chip": str(chip), "precisions": sorted({str(p).lower() for p in precisions if str(p).strip()}),
            "evidence_source": evidence_source}


def _rknn_precision_values(raw: Any) -> list[str]:
    """Explicit RKNN precision list only; malformed/null entries are unknown."""
    if not isinstance(raw, (list, tuple, set)):
        return []
    return sorted({str(value).lower() for value in raw
                   if isinstance(value, str) and str(value).lower() in {"fp16", "int8"}})


def _rknn_chip_matrix(raw: Any) -> dict[str, list[str]]:
    """Normalized explicit per-chip matrix; malformed shape is empty evidence, not absence."""
    if not isinstance(raw, dict):
        return {}
    normalized: dict[str, frozenset[str]] = {}
    conflicts: set[str] = set()
    for key, entry in raw.items():
        name = str(key).strip().lower()
        if not name:
            continue
        precision_raw = entry.get("precisions") if isinstance(entry, dict) else entry
        values = frozenset(_rknn_precision_values(precision_raw))
        if name in normalized and normalized[name] != values:
            conflicts.add(name)
        normalized[name] = values
    for name in conflicts:
        normalized[name] = frozenset()
    return {name: sorted(values) for name, values in normalized.items()}


def _rknn_supported_chips(raw: Any) -> tuple[list[str], bool]:
    """Canonical unique supported RKNN chips plus a malformed-report flag."""
    if not isinstance(raw, (list, tuple)):
        return [], True
    malformed = False
    chips: set[str] = set()
    for value in raw:
        if not isinstance(value, str):
            malformed = True
            continue
        name = value.strip().lower()
        if name in {"rk3566", "rk3568", "rk3576", "rk3588", "rk3588s"}:
            chips.add(name)
    return sorted(chips), malformed


def _environment_ref(prefix: str, *parts: Any) -> str:
    raw = "\0".join(str(part or "") for part in parts)
    return prefix + hashlib.sha256(raw.encode()).hexdigest()[:16]


def _resource_state(row: dict[str, Any], now: datetime) -> tuple[str, str, str]:
    checked = _iso(row.get("last_checked_at") or (row.get("detection") or {}).get("checked_at"))
    age = _age_seconds(checked, now)
    run = row.get("detection_run") if isinstance(row.get("detection_run"), dict) else {}
    run_age = _age_seconds(run.get("started_at"), now)
    active = (run.get("state") == "checking"
              and run.get("config_key") == resource_configuration_key(row)
              and run_age is not None and run_age < DETECTION_LEASE_SECONDS
              and detection_owner_alive(run))
    expected = str(row.get("detection_config_key") or "")
    if expected and expected != resource_configuration_key(row):
        return "not_checked", "configuration_changed", "资源配置已变更，旧检测证据无效"
    if active:
        return "checking", "detection_in_progress", "检测进行中，尚未形成可用证据"
    if str(row.get("detection_error") or "").strip():
        return "failed", "detection_failed", str(row.get("detection_error") or "")[:500]
    saved_fingerprint = str(row.get("detection_environment_fingerprint") or "")
    if saved_fingerprint and saved_fingerprint != environment_fingerprint(row):
        return "expired", "environment_changed", "本机执行环境已变更，旧检测证据已过期"
    if age is not None and age >= TTL_SECONDS:
        return "expired", "review_due", "检测证据已过期，请重新检测"
    if run.get("state") == "checking":
        return "expired", "interrupted_detection", "上次检测未正常完成，旧证据只能待核验"
    if age is None:
        return "not_checked", ("checked_time_invalid" if checked else "not_checked"), (
            "检测时间缺失或无效，不能确认证据有效" if checked else "尚未完成环境检测")
    if str(row.get("status") or "") == "ready":
        return "available", "", _iso(row.get("message") or "已读取到可用环境证据")
    return "unavailable", "not_available", _iso(row.get("message") or "当前检测未确认可运行环境")


def _from_resource(row: dict[str, Any], now: datetime) -> dict[str, Any]:
    mode = str(row.get("mode") or "local").lower()
    kind = str(row.get("kind") or "").lower()
    resource_id = str(row.get("id") or "")
    if mode not in {"local", "remote"} or not resource_id:
        raise ValueError("资源身份或模式不支持只读候选映射")
    thresholds = [str(p).lower() for p in (row.get("supported_precisions") or []) if str(p).strip()]
    capabilities: list[dict[str, Any]] = []
    if kind == "sophon":
        remote = row.get("remote_health") if isinstance(row.get("remote_health"), dict) else {}
        remote_tools = remote.get("tools") if isinstance(remote.get("tools"), dict) else {}
        probe = row.get("sophon_probe") or remote_tools.get("sophon") or {}
        if not isinstance(probe, dict):
            probe = {}
        from .sophon_runtime import sophon_chip_capabilities
        matrix = sophon_chip_capabilities(probe)
        explicit = probe.get("chip_capabilities") if isinstance(probe.get("chip_capabilities"), dict) else None
        if explicit is not None:
            matrix = {
                code: {**cap, "precisions": [
                    precision for precision in cap.get("precisions", [])
                    if precision in ((explicit.get(code) or {}).get("precisions") or [])
                ]}
                for code, cap in matrix.items()
                if ((explicit.get(code) or {}).get("precisions"))
            }
        for chip, item in matrix.items():
            capabilities.append(_capability(chip, list(item.get("precisions") or []), "sdk_probe"))
    elif kind == "ascend":
        remote = row.get("remote_health") if isinstance(row.get("remote_health"), dict) else {}
        remote_tools = remote.get("tools") if isinstance(remote.get("tools"), dict) else {}
        chips = (row.get("detected_soc_versions") or remote_tools.get("soc_versions")
                 or remote.get("soc_versions") or [])
        policy = sorted(set(thresholds) & {"fp16", "fp32"}) if thresholds else ["fp16", "fp32"]
        for chip in chips:
            capabilities.append(_capability(chip, policy, "detected_soc_or_remote_health"))
    else:
        if kind == "rockchip":
            thresholds = sorted(set(thresholds) & {"fp16", "int8"})
        chips = list(row.get("supported_chips") or [])
        matrix = row.get("chip_capabilities") if isinstance(row.get("chip_capabilities"), dict) else (
            row.get("precision_capabilities") if isinstance(row.get("precision_capabilities"), dict) else None)
        for chip in chips:
            if matrix is not None:
                entry = matrix.get(chip) or matrix.get(str(chip).lower()) or {}
                raw = entry.get("precisions") if isinstance(entry, dict) else entry if isinstance(entry, list) else []
                precisions = sorted(set(str(p).lower() for p in raw if str(p).strip()) & set(thresholds))
                capabilities.append(_capability(chip, precisions, "per_chip_evidence"))
            elif len(chips) == 1:
                capabilities.append(_capability(chip, thresholds, "sdk_probe" if mode == "local" else "remote_health"))
            else:
                capabilities.append(_capability(chip, [], "tool_level_precision_needs_chip_evidence"))
    state, code, message = _resource_state(row, now)
    if state == "available":
        version = reported_sdk_version(row.get("version"))
        if kind == "rockchip":
            complete = bool(capabilities) and any(cap["precisions"] for cap in capabilities) and bool(version)
        elif kind == "sophon":
            complete = bool(capabilities) and any(cap["precisions"] for cap in capabilities) and bool(version)
        elif kind == "ascend":
            complete = bool(capabilities)
        else:
            complete = True
        if not complete:
            state, code, message = "not_checked", "capability_evidence_incomplete", "检测标记就绪但缺少 SDK 版本、目标芯片或精度证据，待核验"
    observed_at = _iso(row.get("last_checked_at"))
    checked = observed_at or ""
    expires_at = ""
    if checked:
        try:
            from datetime import timedelta
            stamp = datetime.fromisoformat(checked.replace("Z", "+00:00"))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            expires_at = (stamp + timedelta(seconds=TTL_SECONDS)).isoformat()
        except (ValueError, TypeError):
            pass
    identity = {"mode": mode, "resource_id": resource_id, "kind": kind,
                "configured_python": str(row.get("python_path") or ""),
                "tool_root": str(row.get("tool_root") or ""),
                "observation": {"config_revision": _iso(row.get("config_revision")),
                    "config_key": _iso(row.get("detection_config_key")),
                    "environment_fingerprint": _iso(row.get("detection_environment_fingerprint")),
                    "sdk_version": _iso(row.get("version")), "state": state, "reason_code": code,
                    "targets": list(row.get("targets") or []), "chip_capabilities": capabilities,
                    "observed_at": observed_at, "expires_at": expires_at}}
    return {
        "candidate_id": _candidate_id("resource", identity),
        "source": mode,
        "mode": mode,
        "kind": kind,
        "resource_id": resource_id,
        "node_id": "",
        "environment_id": _environment_ref("resource_env_", mode, kind, resource_id,
                                           row.get("python_path"), row.get("ultralytics_python"),
                                           row.get("paddledet_dir"), row.get("tool_root"), row.get("atc_path"), row.get("env_script")),
        "display_name": str(row.get("name") or resource_id),
        "sdk_version": _iso(row.get("version")),
        "targets": list(row.get("targets") or []),
        "chip_capabilities": capabilities,
        "state": state,
        "reason_code": code,
        "reason": message,
        "observed_at": observed_at,
        "expires_at": expires_at,
        "evidence_source": "registered_remote_response" if mode == "remote" else "local_cached_observation",
        "selectable": state == "available" and bool(identity),
    }


def _agent_candidates(nodes: list[dict[str, Any]], now: datetime) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    items: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    for node in nodes:
        if not isinstance(node, dict):
            failures.append({"source": "agent", "code": "invalid_node_report", "message": "节点上报格式无效"})
            continue
        node_id = str(node.get("node_id") or "")
        if not node_id:
            continue
        if str(node.get("connection_mode") or "agent").strip().lower() != "agent":
            continue
        try:
            online = bool(node.get("online") or node.get("status") == "ONLINE")
            effective = set(node.get("effective_capabilities") or [])
            runtime = node.get("runtime") if isinstance(node.get("runtime"), dict) else {}
            rknn = runtime.get("rknn_toolkit2") if isinstance(runtime.get("rknn_toolkit2"), dict) else {}
            chip_names, chip_report_malformed = (
                _rknn_supported_chips(rknn.get("supported_chips")) if "supported_chips" in rknn else ([], False)
            )
            if chip_report_malformed:
                failures.append({"source": "agent", "node_id": node_id, "code": "node_report_invalid",
                                 "message": "节点上报 supported_chips 类型或成员无效，已隔离到该节点工具链"})
            supported = bool(rknn.get("available")) and bool(chip_names)
            reported_at = _iso(rknn.get("checked_at") or runtime.get("checked_at") or node.get("last_heartbeat_at"))
            report_age = _age_seconds(reported_at, now)
            state, code, reason = "available", "", "节点已上报可用工具链"
            if not online:
                state, code, reason = "unavailable", "agent_offline", "节点离线，不能使用旧上报作为实时能力"
            elif "conversion.rknn" not in effective:
                state, code, reason = "unavailable", "not_authorized", "节点未获授权 conversion.rknn，未适配寒武纪执行"
            elif not rknn:
                state, code, reason = "not_checked", "not_reported", "节点尚未上报 RKNN 工具链能力"
            elif not supported:
                state, code, reason = "unavailable", "toolchain_unavailable", _iso(rknn.get("error") or ("节点上报 supported_chips 类型或成员无效" if chip_report_malformed else "节点上报 RKNN-Toolkit2 不可用"))
            chips = []
            if supported:
                policy_precisions = {"fp16", "int8"}
                reported_precisions = rknn.get("supported_precisions") if isinstance(rknn.get("supported_precisions"), list) else None
                matrix_declared = "chip_capabilities" in rknn
                chip_matrix = _rknn_chip_matrix(rknn.get("chip_capabilities")) if matrix_declared else None
                normalized_reported = (set(_rknn_precision_values(reported_precisions))
                                       if reported_precisions is not None else set())
                ambiguous_tool_level = (not matrix_declared and len(chip_names) > 1
                                        and len(normalized_reported) > 1)
                for name in chip_names:
                    if name in {"rk3566", "rk3568", "rk3576", "rk3588", "rk3588s"}:
                        if chip_matrix is not None:
                            raw = chip_matrix.get(name, [])
                        elif ambiguous_tool_level or chip_report_malformed:
                            raw = []
                        else:
                            raw = reported_precisions
                        values = _rknn_precision_values(raw)
                        chips.append(_capability(name, sorted(set(values) & policy_precisions), "agent_report"))
                if state == "available" and not any(cap["precisions"] for cap in chips):
                    state, code, reason = "not_checked", "precision_not_reported", "节点上报的工具链未给出有效精度证据，不能确认可执行组合"
            if state == "available":
                if report_age is None:
                    state, code, reason = "not_checked", "agent_report_time_missing", "节点上报时间缺失或无效，不能确认证据仍然有效"
                elif report_age >= TTL_SECONDS:
                    state, code, reason = "expired", "agent_report_expired", "节点能力上报已过期，请重新上报后再选择"
                elif not reported_sdk_version(rknn.get("version")):
                    state, code, reason = "not_checked", "sdk_version_missing", "节点未上报 SDK 版本，不能确认可执行工具链"
            rknn_python = _iso(rknn.get("python_executable") or runtime.get("python_path"))
            rockchip_environment_id = _environment_ref(
                "agent_env_", node_id, runtime.get("environment_id"), rknn_python, "rockchip")
            rknn_observation_at = _iso(rknn.get("checked_at") or runtime.get("checked_at"))
            identity = {"node_id": node_id, "kind": "rockchip", "python": rknn_python,
                        "environment_id": rockchip_environment_id}
            identity["observation"] = {"state": state, "reason_code": code,
                "sdk_version": _iso(rknn.get("version")), "chip_capabilities": chips,
                "observed_at": rknn_observation_at, "targets": ["rockchip"] if supported else [],
                "authorization": sorted(str(value) for value in effective),
                "environment_id": rockchip_environment_id}
            items.append({
                "candidate_id": _candidate_id("agent", identity), "source": "agent", "mode": "agent",
                "kind": "rockchip", "resource_id": "", "node_id": node_id,
                "environment_id": rockchip_environment_id,
                "display_name": str(node.get("display_name") or node_id),
                "sdk_version": _iso(rknn.get("version")), "targets": ["rockchip"] if supported else [],
                "chip_capabilities": chips, "state": state, "reason_code": code, "reason": reason,
                "observed_at": reported_at,
                "expires_at": "", "evidence_source": "agent_report", "selectable": state == "available",
            })
            if online and "conversion" in effective:
                onnx_explicit_at = _iso(runtime.get("checked_at"))
                onnx_reported_at = _iso(onnx_explicit_at or node.get("last_heartbeat_at"))
                onnx_report_age = _age_seconds(onnx_reported_at, now)
                onnx_state, onnx_code, onnx_reason = "available", "", "节点已获授权 conversion，可按既有 ONNX 能力执行"
                if onnx_report_age is None:
                    onnx_state, onnx_code, onnx_reason = "not_checked", "agent_report_time_missing", "节点上报时间缺失或无效，不能确认证据仍然有效"
                elif onnx_report_age >= TTL_SECONDS:
                    onnx_state, onnx_code, onnx_reason = "expired", "agent_report_expired", "节点能力上报已过期，请重新上报后再选择"
                onnx_python = _iso(runtime.get("python_executable") or runtime.get("python_path"))
                onnx_environment_id = _environment_ref(
                    "agent_env_", node_id, runtime.get("environment_id"), onnx_python, "onnx")
                identity_onnx = {**identity, "kind": "onnx", "capability": "conversion",
                                 "python": onnx_python, "environment_id": onnx_environment_id}
                identity_onnx["observation"] = {"state": onnx_state, "reason_code": onnx_code,
                    "observed_at": onnx_explicit_at, "targets": ["onnx"],
                    "authorization": sorted(str(value) for value in effective),
                    "environment_id": onnx_environment_id}
                items.append({
                    "candidate_id": _candidate_id("agent", identity_onnx), "source": "agent", "mode": "agent",
                    "kind": "onnx", "resource_id": "", "node_id": node_id,
                    "environment_id": onnx_environment_id,
                    "display_name": str(node.get("display_name") or node_id), "sdk_version": "",
                    "targets": ["onnx"], "chip_capabilities": [], "state": onnx_state,
                    "reason_code": onnx_code, "reason": onnx_reason,
                    "observed_at": onnx_reported_at, "expires_at": "", "evidence_source": "agent_report", "selectable": onnx_state == "available",
                })
        except Exception as error:  # Keep successful nodes when one report is malformed.
            failures.append({"source": "agent", "node_id": node_id, "code": "node_report_invalid",
                             "message": str(error)[:200]})
    return items, failures


def _current_host_candidate(now: datetime) -> dict[str, Any]:
    interpreter = str(Path(sys.executable).resolve())
    version = platform.python_version()
    packages: dict[str, str] = {}
    for distribution in ("rknn-toolkit2", "ultralytics", "paddlepaddle", "tensorrt"):
        try:
            packages[distribution] = str(importlib.metadata.version(distribution))
        except importlib.metadata.PackageNotFoundError:
            continue
    identity = {"host_python": interpreter, "version": version, "machine": platform.machine()}
    return {
        "candidate_id": _candidate_id("local_runtime", identity),
        "source": "local", "mode": "local", "kind": "python", "resource_id": "", "node_id": "",
        "environment_id": _environment_ref("local_python_", interpreter, version, platform.machine()),
        "display_name": f"当前平台 Python {version} · {platform.machine()}",
        "sdk_version": "", "targets": [], "chip_capabilities": [], "state": "not_checked",
        "reason_code": "explicit_detection_required",
        "reason": "仅读取当前执行主机解释器与环境元数据；未运行 SDK 检测，尚未确认工具链能力"
                  + (f"；已安装包元数据：{', '.join(f'{name} {ver}' for name, ver in packages.items())}" if packages else ""),
        "observed_at": now.isoformat(), "expires_at": "", "evidence_source": "host_runtime_metadata", "selectable": False,
    }


def _configured_python_candidates(now: datetime) -> list[dict[str, Any]]:
    """Read only the explicitly authorized interpreter allowlist; never execute it."""
    configured = str(os.environ.get("MC_CONVERSION_PYTHON_EXECUTABLES") or "")
    if not configured.strip():
        return []
    current = str(Path(sys.executable).resolve()).casefold()
    seen: set[str] = {current}
    items: list[dict[str, Any]] = []
    for raw in configured.split(os.pathsep):
        raw = raw.strip()
        if not raw or len(items) >= 16:
            continue
        candidate = Path(raw)
        if not candidate.is_absolute() or not candidate.is_file():
            continue
        try:
            resolved = str(candidate.resolve())
        except OSError:
            continue
        if resolved.casefold() in seen:
            continue
        seen.add(resolved.casefold())
        version = ""
        try:
            config_file = candidate.parent.parent / "pyvenv.cfg"
            for line in config_file.read_text(encoding="utf-8").splitlines():
                key, separator, value = line.partition("=")
                if separator and key.strip().lower() in {"version", "version_info"}:
                    version = value.strip()[:40]
                    break
        except (OSError, UnicodeError):
            version = ""
        machine = platform.machine()
        environment_id = _environment_ref("local_python_", resolved, version, machine)
        items.append({
            "candidate_id": _candidate_id("configured_python", {"interpreter": resolved, "version": version}),
            "source": "local", "mode": "local", "kind": "python", "resource_id": "", "node_id": "",
            "environment_id": environment_id,
            "display_name": f"已配置 Python {version or '版本未记录'} · {machine} · 环境 {environment_id[-8:]}",
            "sdk_version": "", "targets": [], "chip_capabilities": [], "state": "not_checked",
            "reason_code": "configured_python_static_metadata_only",
            "reason": "来自显式授权解释器清单的静态元数据；未执行该解释器或 SDK 检测，尚未确认工具链能力",
            "observed_at": now.isoformat(), "expires_at": "", "evidence_source": "configured_python_metadata",
            "selectable": False,
        })
    return items


def _configured_container_candidates(now: datetime) -> list[dict[str, Any]]:
    """Read an explicitly configured lightweight inventory; never contact Docker."""
    configured = str(os.environ.get("MC_CONVERSION_CONTAINER_MANIFEST") or "").strip()
    if not configured:
        return []
    manifest = Path(configured)
    if not manifest.is_absolute():
        raise ValueError("容器清单配置不是绝对路径")
    if manifest.stat().st_size > 1048576:
        raise ValueError("容器清单过大")
    rows = json.loads(manifest.read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError("容器清单必须为数组")
    machine = platform.machine()
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in rows:
        if len(items) >= 32:
            break
        if not isinstance(entry, dict):
            continue
        identity = str(entry.get("id") or "").strip()[:128]
        name = str(entry.get("name") or "").strip()[:120]
        image = str(entry.get("image") or "").strip()[:500]
        version = str(entry.get("python_version") or "").strip()[:40]
        if not identity or identity in seen or not name or not image:
            continue
        seen.add(identity)
        environment_id = _environment_ref("container_env_", identity, image, version, machine)
        items.append({
            "candidate_id": _candidate_id("configured_container", {"id": identity, "image": image, "version": version}),
            "source": "local", "mode": "local", "kind": "container", "resource_id": "", "node_id": "",
            "environment_id": environment_id,
            "display_name": f"已配置容器 {name} · Python {version or '版本未记录'} · 环境 {environment_id[-8:]}",
            "sdk_version": "", "targets": [], "chip_capabilities": [], "state": "not_checked",
            "reason_code": "configured_container_static_metadata_only",
            "reason": "来自运维显式配置的轻量容器清单；未连接 Docker、未启动容器、未执行 SDK 检测，尚未确认工具链能力",
            "observed_at": now.isoformat(), "expires_at": "", "evidence_source": "configured_container_manifest",
            "selectable": False,
        })
    return items


def _matches(item: dict[str, Any], query: ConversionEnvironmentDiscoveryReq) -> bool:
    if query.mode and item["mode"] != query.mode:
        return False
    if query.kind and item["kind"] != query.kind.lower():
        return False
    if query.sdk_version and item["sdk_version"].lower() != query.sdk_version.lower():
        return False
    if query.resource_id and item["resource_id"] != query.resource_id:
        return False
    if query.node_id and item["node_id"] != query.node_id:
        return False
    if query.environment_id and item["environment_id"] != query.environment_id:
        return False
    if query.chip:
        caps = [cap for cap in item["chip_capabilities"] if cap["chip"].lower() == query.chip.lower()]
        if not caps:
            return False
        if query.precision and not any(query.precision.lower() in cap["precisions"] for cap in caps):
            return False
    elif query.precision:
        return any(query.precision.lower() in cap["precisions"] for cap in item["chip_capabilities"])
    return True


def _may_probe_remote_live(row: dict[str, Any], query: ConversionEnvironmentDiscoveryReq) -> bool:
    """Approve the minimum scope before any outbound read is allowed."""
    return (
        bool(query.live_remote)
        and (not query.source or query.source == "remote_runtime")
        and str(row.get("mode") or "local").lower() == "remote"
        and query.mode in (None, "remote")
        and (not query.resource_id or str(row.get("id") or "") == query.resource_id)
        and not query.node_id and not query.environment_id
        and not query.chip and not query.precision
        and (not query.kind or query.kind.lower() == "python")
    )


def _redact_discovery(value: Any, secrets: list[str]) -> Any:
    """Never echo legacy inline credentials copied into old messages or errors."""
    structural = {
        "ok", "project_id", "read_only", "observed_at", "query", "total", "matched", "counts",
        "candidate_id", "source", "mode", "kind", "resource_id", "node_id", "state",
        "reason_code", "evidence_source", "selectable", "expires_at", "code",
    }
    if isinstance(value, str):
        for secret in secrets:
            value = value.replace(secret, "[redacted]")
        return value
    if isinstance(value, list):
        return [_redact_discovery(item, secrets) for item in value]
    if isinstance(value, dict):
        return {key: (item if key in structural else _redact_discovery(item, secrets))
                for key, item in value.items()}
    return value


def _remote_runtime_candidate(row: dict[str, Any], metadata: dict[str, Any], now: datetime) -> dict[str, Any]:
    if metadata.get("ok") is not True or metadata.get("read_only") is not True or metadata.get("server") != "mc-deploy-server":
        raise ValueError("远程只读发现响应身份无效")
    env = metadata.get("environment") if isinstance(metadata.get("environment"), dict) else {}
    interpreter = str(env.get("python_executable") or "")
    version = str(env.get("python_version") or "")
    machine = str(env.get("machine") or "")
    if not interpreter.strip() or not version.strip() or not machine.strip():
        raise ValueError("远程只读发现元数据不完整：缺少运行环境身份")
    resource_id = str(row.get("id") or "")
    allowed_packages = {"rknn-toolkit2", "ultralytics", "paddlepaddle", "tensorrt"}
    raw_packages = env.get("packages") if isinstance(env.get("packages"), dict) else {}
    packages = {
        name: str(value)[:80] for name, value in raw_packages.items()
        if name in allowed_packages and isinstance(value, str) and value
    }
    identity = {"remote_runtime": resource_id, "python": interpreter, "version": version, "machine": machine}
    return {
        "candidate_id": _candidate_id("remote_runtime", identity), "source": "remote", "mode": "remote",
        "kind": "python", "resource_id": resource_id, "node_id": "",
        "environment_id": _environment_ref("remote_python_", resource_id, interpreter, version, machine),
        "display_name": f"远程服务 Python {version} · {machine}",
        "sdk_version": "", "targets": [], "chip_capabilities": [], "state": "not_checked",
        "reason_code": "explicit_detection_required",
        "reason": "仅读取远程服务运行进程元数据与包版本，未导入 SDK、未执行能力探测；工具链仍待明确检测"
                  + (f"；包元数据：{', '.join(str(k)+' '+str(v) for k,v in packages.items())}" if packages else ""),
        "observed_at": _iso(metadata.get("observed_at")) or now.isoformat(), "expires_at": "",
        "evidence_source": "remote_runtime_metadata", "selectable": False,
    }


def discover_conversion_environments(
    project_id: str,
    query: ConversionEnvironmentDiscoveryReq,
    *,
    resources_file: Path,
    node_rows: list[dict[str, Any]],
    remote_metadata_provider: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    current = now or datetime.now(timezone.utc)
    failures: list[dict[str, Any]] = []
    candidates: list[dict[str, Any]] = []
    snapshot_state = "read"
    live_attempted = False
    live_failed = False
    containers_failed = False
    host_failed = False
    configured_python_failed = False
    mode_allows_resources = query.mode != "agent"
    mode_allows_local = query.mode in (None, "local")
    mode_allows_agents = query.mode in (None, "agent")
    snapshot_requested = mode_allows_resources and (
        not query.source or query.source in {"resources", "resource_file", "remote_runtime"})
    if snapshot_requested:
        try:
            raw = json.loads(resources_file.read_text(encoding="utf-8")) if resources_file.exists() else []
        except (OSError, ValueError) as error:
            snapshot_state = "unavailable"
            failures.append({"source": "resources", "code": "resource_snapshot_unreadable",
                             "message": f"资源快照不可读或格式损坏，未尝试修复：{type(error).__name__}"})
            raw = []
    else:
        raw = []
    if not isinstance(raw, list):
        snapshot_state = "unavailable"
        failures.append({"source": "resource_file", "code": "invalid_snapshot", "message": "资源快照格式无效"})
        raw = []
    resource_scope_allowed = mode_allows_resources and (not query.source or query.source in {"resources", "resource_file"})
    for row in raw:
        resource_scope = resource_scope_allowed
        try:
            if not isinstance(row, dict):
                raise ValueError("资源记录不是对象")
            mode = str(row.get("mode") or "local").lower()
            if mode == "agent":
                continue  # Agent candidates come from current node registry, never unioned saved rows.
            if resource_scope:
                candidate = _from_resource(row, current)
                candidates.append(candidate)
            if remote_metadata_provider is not None and _may_probe_remote_live(row, query):
                try:
                    live_attempted = True
                    metadata = remote_metadata_provider(row)
                    live = _remote_runtime_candidate(row, metadata, current)
                    if _matches(live, query):
                        candidates.append(live)
                except Exception as error:
                    live_failed = True
                    failures.append({"source": "remote_runtime", "resource_id": str(row.get("id") or ""),
                                     "code": "remote_runtime_unreadable", "message": str(error)[:200]})
        except Exception as error:
            if resource_scope:
                failures.append({"source": "resources", "resource_id": str(row.get("id") or "") if isinstance(row, dict) else "",
                                 "code": "resource_candidate_invalid", "message": str(error)[:200]})
    if mode_allows_agents and (not query.source or query.source in {"agent", "agent_registry"}):
        agents, agent_failures = _agent_candidates(node_rows, current)
        candidates.extend(agents)
        failures.extend(agent_failures)
    if mode_allows_local and (not query.source or query.source == "local_runtime"):
        try:
            candidates.append(_current_host_candidate(current))
        except Exception as error:
            host_failed = True
            failures.append({"source": "local_runtime", "code": "host_runtime_unreadable",
                             "message": f"当前宿主环境元数据读取失败，其他来源候选保留：{type(error).__name__}"})
        try:
            candidates.extend(_configured_python_candidates(current))
        except Exception as error:
            configured_python_failed = True
            failures.append({"source": "local_runtime", "code": "configured_python_metadata_unreadable",
                             "message": f"授权解释器静态元数据读取失败，其他来源候选保留：{type(error).__name__}"})
        try:
            candidates.extend(_configured_container_candidates(current))
        except Exception as error:
            containers_failed = True
            failures.append({"source": "local_runtime", "code": "configured_container_manifest_unreadable",
                             "message": f"容器轻量清单不可读或格式无效，其他来源候选保留：{type(error).__name__}"})
    matched = [item for item in candidates if _matches(item, query)]
    page_items = matched[query.offset:query.offset + query.limit]
    resource_requested = mode_allows_resources and (not query.source or query.source in {"resources", "resource_file"})
    agent_requested = mode_allows_agents and (not query.source or query.source in {"agent", "agent_registry"})
    local_requested = mode_allows_local and (not query.source or query.source == "local_runtime")
    configured = bool(str(os.environ.get("MC_CONVERSION_PYTHON_EXECUTABLES") or "").strip())
    configured_containers = bool(str(os.environ.get("MC_CONVERSION_CONTAINER_MANIFEST") or "").strip())
    result = {
        "ok": True, "project_id": project_id, "read_only": True, "observed_at": current.isoformat(),
        "query": query.model_dump(), "total": len(candidates), "matched": len(matched),
        "items": page_items, "failures": failures,
        "page": {"limit": query.limit, "offset": query.offset, "returned": len(page_items),
                 "has_more": query.offset + len(page_items) < len(matched)},
        "target_notices": [
            {"template_id": str(template.get("id") or ""), "name": str(template.get("name") or ""),
             "state": "unavailable", "reason_code": "not_adapted",
             "reason": "该平台模板尚未适配转换执行；当前没有由其生成可执行候选，未进行真实探测或转换"}
            for template in CONVERSION_TEMPLATES if not template.get("implemented")
        ],
        "scope": {
            "resources_snapshot": snapshot_state if snapshot_requested else "not_requested",
            "agent_registry": "read" if agent_requested else "not_requested",
            "local_runtime": (("unavailable" if host_failed else "read") if local_requested else "not_requested"),
            "configured_python": (("unavailable" if configured_python_failed else "read") if configured else "not_configured") if local_requested else "not_requested",
            "configured_containers": (("unavailable" if containers_failed else "read") if configured_containers else "not_configured") if local_requested else "not_requested",
            "live_remote": (("unavailable" if live_failed else "read") if live_attempted else "no_target") if query.live_remote and (not query.source or query.source == "remote_runtime") else "not_requested",
        },
        "counts": {state: sum(1 for item in page_items if item["state"] == state)
                   for state in ("available", "checking", "not_checked", "expired", "unavailable")},
    }
    legacy_secrets = [
        str(row.get("api_key")) for row in raw
        if isinstance(row, dict) and isinstance(row.get("api_key"), str) and row.get("api_key")
    ]
    return _redact_discovery(result, legacy_secrets)
