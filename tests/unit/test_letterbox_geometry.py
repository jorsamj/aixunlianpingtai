import pytest

from platform_core.letterbox_geometry import (
    boxes_from_letterbox,
    boxes_to_letterbox,
    letterbox_transform,
)


def test_letterbox_roundtrip_returns_original_boxes():
    transform = letterbox_transform(100, 50, 64, 64)
    assert (transform.scale, transform.resized_width, transform.resized_height) == (0.64, 64, 32)
    assert (transform.pad_x, transform.pad_y) == (0, 16)
    original = [{"label": "fire", "x1": 10, "y1": 5, "x2": 90, "y2": 45}]
    mapped = boxes_to_letterbox(original, transform)
    assert mapped[0]["y1"] == pytest.approx(19.2)
    restored = boxes_from_letterbox(mapped, transform)
    for key in ("x1", "y1", "x2", "y2"):
        assert restored[0][key] == pytest.approx(original[0][key])


def test_letterbox_back_mapping_clamps_padding_outside_the_image():
    transform = letterbox_transform(100, 50, 64, 64)
    restored = boxes_from_letterbox(
        [{"label": "fire", "x1": -10, "y1": -10, "x2": 80, "y2": 80}],
        transform,
    )
    assert restored[0] == {"label": "fire", "x1": 0.0, "y1": 0.0, "x2": 100.0, "y2": 50.0}


def test_invalid_geometry_and_boxes_fail_closed():
    with pytest.raises(ValueError):
        letterbox_transform(0, 50, 64, 64)
    with pytest.raises(ValueError):
        boxes_to_letterbox(
            [{"x1": 10, "y1": 0, "x2": 0, "y2": 10}],
            letterbox_transform(100, 50, 64, 64),
        )
