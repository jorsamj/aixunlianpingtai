"""Pure external Weight classification and visible PT identity."""
from pathlib import Path
from typing import Any, Dict, Iterable, Mapping

WEIGHT_ROLE_PT = "pt"
WEIGHT_ROLE_CONVERSION = "conversion"
WEIGHT_ROLE_UNPROVEN = "unproven"

# Formats whose delivery target already exists in this platform's conversion /
# ModelArtifact contract. rockchip additionally requires a proven chip identity.
WEIGHT_TARGET_BY_SUFFIX: dict[str, tuple[str, str]] = {
    ".onnx": (WEIGHT_ROLE_CONVERSION, "onnx"),
    ".rknn": (WEIGHT_ROLE_CONVERSION, "rockchip"),
    ".bmodel": (WEIGHT_ROLE_CONVERSION, "sophon"),
    ".om": (WEIGHT_ROLE_CONVERSION, "ascend"),
}


def weight_file_suffix(weight: Mapping[str, Any]) -> str:
    return Path(str(weight.get("file_name") or "")).suffix.lower()


def classify_external_weight(weight: Mapping[str, Any]) -> Dict[str, Any]:
    """Return the delivery role/target of one remote Weight, or an explicit gap.

    ``registrable`` means a ModelArtifact can be created with an existing
    canonical target. A missing chip for an RKNN file, or a format without a
    canonical target, stays unregistered with an explicit reason instead of a
    guessed classification.
    """
    suffix = weight_file_suffix(weight)
    chip_code = str(weight.get("chip_code") or "").strip().lower()
    if suffix == ".pt":
        return {
            "role": WEIGHT_ROLE_PT, "suffix": suffix, "artifact_kind": "original",
            "target": "original", "chip_code": chip_code, "registrable": True,
            "auto_download": True, "reason": "",
        }
    if suffix in WEIGHT_TARGET_BY_SUFFIX:
        role, target = WEIGHT_TARGET_BY_SUFFIX[suffix]
        needs_chip = target == "rockchip"
        registrable = bool(chip_code) or not needs_chip
        return {
            "role": role, "suffix": suffix, "artifact_kind": "conversion",
            "target": target, "chip_code": chip_code, "registrable": registrable,
            "auto_download": True,
            "reason": "" if registrable else "CHIP_UNKNOWN",
        }
    if suffix == ".engine":
        # Engine is in the approved download scope but this platform has no
        # canonical Engine delivery target; keep the bytes and the metadata,
        # never invent a target or a chip.
        return {
            "role": WEIGHT_ROLE_CONVERSION, "suffix": suffix, "artifact_kind": "conversion",
            "target": "", "chip_code": chip_code, "registrable": False,
            "auto_download": True, "reason": "TARGET_NOT_IN_CANONICAL_CATALOG",
        }
    return {
        "role": WEIGHT_ROLE_UNPROVEN, "suffix": suffix, "artifact_kind": "",
        "target": "", "chip_code": chip_code, "registrable": False,
        "auto_download": False, "reason": "ROLE_NOT_PROVEN",
    }


def visible_pt_weight_ids(weights: Iterable[Mapping[str, Any]]) -> list[str]:
    return sorted({str(row["weight_id"]) for row in weights if isinstance(row, Mapping) and row.get("weight_id")
                   and str(row.get("remote_visibility") or "").upper() != "UNOBSERVED"
                   and classify_external_weight(row)["role"] == WEIGHT_ROLE_PT})
