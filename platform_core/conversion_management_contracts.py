from __future__ import annotations
from typing import Any, Dict, Literal, Optional
from pydantic import BaseModel, model_validator

class ModelExportReq(BaseModel):
    model_name: str
    model_source: str = "project"
    local_path: Optional[str] = ""
    algorithm_id: Optional[str] = ""
    version_id: Optional[str] = ""
    deployment_target: str = "platform_package"  # platform_package / paddledet_weight / paddledet_infer / ultralytics_onnx / sophon_prepare
    export_config: Optional[Dict[str, Any]] = None
    include_report: bool = True
    include_dataset_labels: bool = True
    try_convert: bool = False


class DeployResourceReq(BaseModel):
    name: str
    kind: str  # ultralytics / paddle / tensorrt / sophon / ascend / rockchip
    mode: Literal["local", "remote", "agent"] = "local"
    base_url: str = ""
    api_key: str = ""
    python_path: str = ""
    ultralytics_python: str = ""
    paddledet_dir: str = ""
    paddle2onnx_path: str = ""
    tool_root: str = ""
    trtexec_path: str = ""
    atc_path: str = ""
    env_script: str = ""
    remark: str = ""

    @model_validator(mode="after")
    def validate_mode_fields(self):
        item = self.model_dump()
        validate_deploy_resource_fields(item)
        return self


DEPLOY_RESOURCE_LOCATION_FIELDS = (
    "base_url", "api_key", "python_path", "ultralytics_python", "paddledet_dir",
    "paddle2onnx_path", "tool_root", "trtexec_path", "atc_path", "env_script",
)
_LOCAL_COMMON_FIELDS = {"python_path", "tool_root"}
_LOCAL_KIND_FIELDS = {
    "ultralytics": {"ultralytics_python"},
    "paddle": {"paddledet_dir", "paddle2onnx_path"},
    "tensorrt": {"trtexec_path"},
    "ascend": {"atc_path", "env_script"},
}


def validate_deploy_resource_fields(item: Dict[str, Any]) -> None:
    """Reject meaningful fields that the chosen location/toolchain cannot own.

    Empty legacy form defaults stay compatible; a location switch must not carry
    a remote URL/credential into local or Agent records.
    """
    mode = str(item.get("mode") or "local").lower()
    kind = str(item.get("kind") or "").strip().lower()
    allowed = {"name", "kind", "mode", "remark"}
    if kind == "cambricon":
        if mode != "local":
            raise ValueError("寒武纪 MLU370-S4 首版仅支持本机受控 MagicMind 环境")
    elif mode == "remote":
        allowed.update({"base_url", "api_key"})
    elif mode == "local":
        allowed.update(_LOCAL_COMMON_FIELDS)
        allowed.update(_LOCAL_KIND_FIELDS.get(kind, set()))
    elif mode != "agent":
        raise ValueError("部署资源运行位置无效")
    invalid = [
        field for field in DEPLOY_RESOURCE_LOCATION_FIELDS
        if field not in allowed and str(item.get(field) or "").strip()
    ]
    if invalid:
        raise ValueError("当前运行位置或工具链不接受字段：" + "、".join(invalid))


class DeployJobReq(BaseModel):
    source_id: str
    target: str  # onnx / paddle_inference / tensorrt / sophon / ascend / rockchip
    resource_id: str
    params: Dict[str, Any] = {}
    dataset_id: str = "default"
    calibration_split: str = "train"
    calibration_count: int = 100
    request_id: str = ""  # Optional client idempotency identity; legacy callers unchanged.
    sophon_quality_confirmation: Optional[Dict[str, Any]] = None
