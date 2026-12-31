"""Resolve a conversion contract for one source without write or SDK side effects."""

from functools import lru_cache
from pathlib import Path


def _onnx_input_shapes(path, *, magicmind, expected_shape=None):
    import onnx

    model = onnx.load(str(path), load_external_data=False)
    if magicmind:
        from ..cambricon_runtime import validate_onnx_profile

        validate_onnx_profile(model, imported=True, input_shape=expected_shape)
    initializers = {value.name for value in model.graph.initializer}
    return tuple(tuple(d.dim_value for d in item.type.tensor_type.shape.dim)
        for item in model.graph.input if item.name not in initializers)


@lru_cache(maxsize=64)
def _conversion_onnx_shape_preview(path, file_signature, magicmind, expected_shape=None):
    # Preview only: admission passes preview=False and always reopens the source.
    return _onnx_input_shapes(path, magicmind=magicmind, expected_shape=expected_shape)


def resolve_source_contract(
    source, resource, params, target, *, catalog, data_dir, load_algorithms, load_training_job,
    preview=False,
):
    from platform_core.compute_platform_catalog import (resolve_conversion_contract,
        resolve_chip_capability, conversion_templates, conversion_chip_status_label, local_chip_key)
    vendor_id=str(params.get("local_vendor_id") or "")
    chip_id=str(params.get("local_chip_id") or "")
    resolution_error=""
    # Existing API clients may use SDK code only, but still require one enabled local identity.
    if not vendor_id and not chip_id:
        template_ids={t["id"] for t in conversion_templates() if t.get("adapter")==target}
        vendors={v["id"] for v in catalog["vendors"] if v.get("enabled",True) and v.get("template_id") in template_ids}
        requested=str(params.get("chip") or params.get("soc_version") or "").lower()
        if target == "cambricon":
            from platform_core.cambricon_runtime import ARCH, TARGET_CHIP, normalize_mlu370_chip
            requested_raw=str(params.get("chip") or params.get("soc_version") or "").strip()
            requested_family=normalize_mlu370_chip(requested_raw)
            if requested_family:
                enabled=[c for c in catalog["chips"] if c.get("vendor_id") in vendors and c.get("enabled",True)]
                requested_key=local_chip_key(requested_raw)
                exact=[c for c in enabled
                       if requested_key in {local_chip_key(c.get("code")), local_chip_key(c.get("sdk_code"))}]
                def _chip_family(row):
                    return (normalize_mlu370_chip(row.get("sdk_code") or row.get("code"))
                            or (TARGET_CHIP if str(row.get("sdk_code") or "").lower() == ARCH else ""))
                if exact:
                    candidates=exact
                else:
                    candidates=[c for c in enabled if _chip_family(c) == requested_family]
                if len(candidates)==1:
                    vendor_id,chip_id=candidates[0]["vendor_id"],candidates[0]["id"]
                elif len(candidates)>1:
                    resolution_error=(
                        "本地 MLU370 芯片候选不唯一，请提供明确的 local_vendor_id 和 local_chip_id"
                        f"（请求芯片：{requested_raw}）"
                    )
        else:
            candidates=[c for c in catalog["chips"] if c["vendor_id"] in vendors and c.get("enabled",True)
                        and c["sdk_code"].lower()==requested]
            if len(candidates)==1: vendor_id,chip_id=candidates[0]["vendor_id"],candidates[0]["id"]
    if resolution_error:
        return {"ready":False,"status":"not_convertible","errors":[resolution_error],
                "params":{},"parameter_sources":{},"vendor_id":"","chip_id":"",
                "allowed_precisions":[],"chip_options":[]}
    version=source.get("_resolved_version") or {}
    if not version and source.get("algorithm_id") and source.get("version_id"):
        # Legacy in-process callers can supply an unfrozen source projection.
        # The real resolve endpoint uses _resolved_version from the indexed
        # lookup above and does not enter this compatibility path.
        algorithm=next((a for a in load_algorithms()
                        if str(a.get("id"))==str(source["algorithm_id"])),{})
        version=next((v for v in algorithm.get("versions",[])
                      if str(v.get("id"))==str(source["version_id"])),{})
    onnx_shapes=None
    shape_from_onnx=False
    path=Path(str(source.get("path") or ""))
    if path.suffix.lower()==".onnx" and path.is_file():
        try:
            magicmind = target == "cambricon"
            expected_shape = None
            if magicmind:
                def _intent(key):
                    raw = params.get(key)
                    return raw if type(raw) is int and raw in (640, 800) else None
                height = _intent("input_height")
                width = _intent("input_width")
                size = _intent("input_size")
                if height is None and width is None and size is not None:
                    height = width = size
                if height is not None and width is not None:
                    expected_shape = (1, 3, height, width)
            if preview:
                stat=path.stat()
                shapes = _conversion_onnx_shape_preview(
                    str(path.resolve()), (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino),
                    magicmind, expected_shape,
                )
            else:
                shapes = _onnx_input_shapes(path, magicmind=magicmind, expected_shape=expected_shape)
            onnx_shapes = [list(shape) for shape in shapes]
            if not any(k in params for k in ("input_height","input_width","input_size")) and len(onnx_shapes)==1 and len(onnx_shapes[0])==4:
                params={**params,"input_height":onnx_shapes[0][2],"input_width":onnx_shapes[0][3]}
                shape_from_onnx=True
        except Exception as error:
            return {"ready":False,"status":"not_convertible","errors":["无法核验ONNX输入合同："+str(error)],"params":{},"allowed_precisions":[],"chip_options":[]}
    training_job=load_training_job(version)
    if str(target or "").strip().lower() == "onnx" and not vendor_id and not chip_id:
        # ONNX is a direct export target, not a vendor/chip adapter. It must not
        # be blocked by an unconfigured local silicon dictionary.
        from platform_core.conversion import derive_version_conversion_defaults, validate_target
        defaults = derive_version_conversion_defaults(version, training_job)
        values = dict(params or {})
        if not any(key in values for key in ("input_height", "input_width", "input_size")):
            values.update(input_height=defaults["input_height"], input_width=defaults["input_width"])
        values.setdefault("precision", str(defaults.get("training_precision") or "fp16"))
        values = validate_target("onnx", values, require_calibration=False)
        return {
            "ready": True,
            "status": "convertible",
            "errors": [],
            "params": values,
            "parameter_sources": {
                "precision": "用户自定义" if params.get("precision") else "训练成果继承",
                "input_shape": "用户自定义" if any(k in params for k in ("input_size", "input_width", "input_height")) else defaults["input_size_source"],
            },
            "vendor_id": "",
            "chip_id": "",
            "template": {"id": "onnx", "adapter": "onnx", "version": 1, "implemented": True},
            "allowed_precisions": ["fp16", "fp32"],
            "chip_options": [],
            "constraint_id": "",
        }
    result=resolve_conversion_contract(catalog,vendor_id=vendor_id,chip_id=chip_id,resource=resource,version=version,params=params,training_job=training_job)
    result["chip_options"]=[]
    for entry in catalog["chips"]:
        if entry["vendor_id"]!=vendor_id:
            continue
        capability=resolve_chip_capability(catalog,vendor_id=vendor_id,chip_id=entry["id"],resource=resource)
        result["chip_options"].append({"id":entry["id"],"name":entry["name"],"enabled":entry.get("enabled",True),
            "status":capability["status"],"status_label":conversion_chip_status_label(capability["status"]),
            "reason":"；".join(capability["errors"])})
    if result["ready"] and result["template"].get("adapter")!=target:
        result.update(ready=False,status="not_convertible",errors=["厂商模板与请求target不一致"])
    if result["ready"]:
        from platform_core.model_metadata import model_metadata
        result["source_metadata"]=model_metadata(data_dir,version)
        if onnx_shapes is not None:
            from platform_core.conversion import conversion_input_shape
            height,width=conversion_input_shape(result["params"])
            result["source_input_shapes"]=onnx_shapes
            if onnx_shapes!=[[int(result["params"].get("batch") or 1),3,height,width]]:
                result.update(ready=False,status="not_convertible",errors=["现有ONNX真实输入Shape与所选参数不一致，需重新导出"])
            elif shape_from_onnx:
                result["parameter_sources"]["input_shape"]="真实ONNX输入Shape"
    return result
