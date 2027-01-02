"""Real OpenCV/Pillow cleaning evidence; no mocked blur score."""
from __future__ import annotations

import sys

import pytest
from PIL import Image, ImageFilter

pytest.importorskip("cv2", reason="real OpenCV cleaning contract")
pytest.importorskip("numpy")


def _pattern(path, *, blur=0.0):
    image = Image.new("RGB", (320, 240))
    pixels = image.load()
    for y in range(240):
        for x in range(320):
            value = 255 if (x // 8 + y // 8) % 2 else 0
            pixels[x, y] = (value, value, value)
    if blur:
        image = image.filter(ImageFilter.GaussianBlur(blur))
    image.save(path, format="PNG")
    return path


def test_real_opencv_blur_score_separates_sharp_from_blurred(tmp_path):
    from platform_core.cleaning import image_metrics

    sharp = image_metrics(_pattern(tmp_path / "sharp.png"), require_blur=True)
    blurred = image_metrics(_pattern(tmp_path / "blurred.png", blur=6), require_blur=True)
    assert sharp["blur_score"] is not None and blurred["blur_score"] is not None
    assert sharp["blur_score"] > blurred["blur_score"] * 5
    assert sharp["entropy"] is not None and sharp["entropy"] > 0
    assert isinstance(sharp["dhash"], int) and isinstance(blurred["dhash"], int)
    assert sharp["sha256"] != blurred["sha256"]


def test_blur_rules_fail_closed_and_use_the_real_score(tmp_path):
    from platform_core.cleaning import MemoryHashIndex, image_metrics, metric_issues

    metrics = image_metrics(_pattern(tmp_path / "blurred.png", blur=6), require_blur=True)
    issues, _ = metric_issues(metrics, {"blur_check": True, "blur_min_laplacian": 2000},
                              "blurred", MemoryHashIndex())
    assert [issue["code"] for issue in issues] == ["blur"]
    sharp = image_metrics(_pattern(tmp_path / "sharp.png"), require_blur=True)
    issues, _ = metric_issues(sharp, {"blur_check": True, "blur_min_laplacian": 45},
                              "sharp", MemoryHashIndex())
    assert "blur" not in [issue["code"] for issue in issues]


def test_exact_and_near_duplicate_candidates_keep_real_related_identity(tmp_path):
    from platform_core.cleaning import MemoryHashIndex, image_metrics, metric_issues

    index = MemoryHashIndex()
    first = image_metrics(_pattern(tmp_path / "a.png"), require_blur=True)
    issues, near_indexed = metric_issues(first, {"exact_duplicate": True}, "a", index)
    assert issues == [] and near_indexed is False
    index.remember("a", first, True)
    duplicate = dict(first)
    issues, _ = metric_issues(duplicate, {"exact_duplicate": True}, "b", index)
    assert issues[0]["code"] == "exact_duplicate"
    assert issues[0]["related_image_id"] == "a"
    # A hash within the configured Hamming distance becomes a candidate, never
    # an automatic deletion or group merge.
    near = {**first, "sha256": "b" * 64, "dhash": int(first["dhash"]) ^ 0b1}
    issues, near_indexed = metric_issues(near, {"near_duplicate": True,
                                                "near_duplicate_hamming": 5}, "c", index)
    assert near_indexed is True
    assert [issue["code"] for issue in issues] == ["near_duplicate"]
    assert issues[0]["related_image_id"] == "a"


def test_missing_opencv_never_fabricates_blur_or_entropy(tmp_path, monkeypatch):
    from platform_core.cleaning import image_metrics

    path = _pattern(tmp_path / "image.png")
    monkeypatch.setitem(sys.modules, "cv2", None)
    metrics = image_metrics(path, require_blur=False)
    assert metrics["blur_score"] is None and metrics["entropy"] is None
    assert metrics["brightness"] is not None and isinstance(metrics["dhash"], int)
    with pytest.raises(RuntimeError, match="CLEAN_BLUR_ENGINE_UNAVAILABLE"):
        image_metrics(path, require_blur=True)
