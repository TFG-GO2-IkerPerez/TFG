from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pytest

pytest.importorskip("cv2")

from perception_bridge.contracts import BoundingBox2D, Detection2D  # noqa: E402
from perception_bridge.visualization import (  # noqa: E402
    annotate_detections_bgr,
    bgr_to_ros_image,
    detection_label,
)


@dataclass
class _FakeImage:
    header: object | None = None
    height: int = 0
    width: int = 0
    encoding: str = ""
    is_bigendian: int = 0
    step: int = 0
    data: bytes = field(default_factory=bytes)


def _detection() -> Detection2D:
    return Detection2D(
        object_class="ball",
        color="orange",
        confidence=0.876,
        bbox=BoundingBox2D(5.0, 8.0, 40.0, 45.0),
        track_id=3,
    )


def test_annotation_is_a_defensive_copy_with_visible_pixels() -> None:
    source = np.zeros((60, 80, 3), dtype=np.uint8)

    annotated = annotate_detections_bgr(source, [_detection()])

    assert annotated.shape == source.shape
    assert annotated.dtype == np.uint8
    assert annotated is not source
    assert np.count_nonzero(annotated) > 0
    assert np.count_nonzero(source) == 0
    assert detection_label(_detection()) == "orange ball #3 0.88"


def test_annotation_clips_boxes_and_rejects_invalid_images() -> None:
    source = np.zeros((30, 40, 3), dtype=np.uint8)
    detection = Detection2D(
        object_class="bottle",
        confidence=0.7,
        bbox=BoundingBox2D(-10.0, -5.0, 100.0, 80.0),
    )
    assert np.count_nonzero(annotate_detections_bgr(source, [detection])) > 0
    with pytest.raises(ValueError, match="BGR uint8"):
        annotate_detections_bgr(np.zeros((20, 20), dtype=np.uint8), [])


def test_bgr_to_ros_image_preserves_header_and_layout() -> None:
    source = np.arange(4 * 6 * 3, dtype=np.uint8).reshape(4, 6, 3)
    header = object()

    message = bgr_to_ros_image(source, message_type=_FakeImage, header=header)

    assert message.header is header
    assert (message.height, message.width) == (4, 6)
    assert message.encoding == "bgr8"
    assert message.step == 18
    assert message.data == source.tobytes()
