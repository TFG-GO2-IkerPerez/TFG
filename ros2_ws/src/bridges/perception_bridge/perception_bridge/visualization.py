"""Diagnostic rendering for perception observations.

The annotated image is observability only. It never carries coordinates in
meters and is not an input to navigation or safety decisions.
"""

from __future__ import annotations

from typing import Any, Iterable

from .contracts import Detection2D

_CLASS_COLORS_BGR = {
    "person": (80, 180, 255),
    "bottle": (80, 210, 80),
    "cup": (210, 170, 70),
    "backpack": (180, 90, 220),
    "chair": (220, 150, 60),
    "ball": (50, 180, 255),
    "box": (220, 120, 70),
    "button": (70, 70, 240),
    "cone": (40, 140, 255),
}
_DEFAULT_COLOR_BGR = (230, 230, 230)


def detection_label(detection: Detection2D) -> str:
    """Build a compact deterministic label for an annotated frame."""

    parts = []
    if detection.color:
        parts.append(detection.color)
    parts.append(detection.object_class)
    label = " ".join(parts)
    if detection.track_id is not None:
        label += f" #{detection.track_id}"
    return f"{label} {detection.confidence:.2f}"


def annotate_detections_bgr(image: Any, detections: Iterable[Detection2D]) -> Any:
    """Draw detections on a defensive BGR copy."""

    import cv2
    import numpy as np

    source = np.asarray(image)
    if source.ndim != 3 or source.shape[2] != 3 or source.dtype != np.uint8:
        raise ValueError("La visualizacion requiere una imagen BGR uint8 HxWx3.")
    annotated = np.ascontiguousarray(source.copy())
    height, width = annotated.shape[:2]
    for detection in detections:
        x1 = max(0, min(width - 1, int(round(detection.bbox.x_min))))
        y1 = max(0, min(height - 1, int(round(detection.bbox.y_min))))
        x2 = max(0, min(width - 1, int(round(detection.bbox.x_max))))
        y2 = max(0, min(height - 1, int(round(detection.bbox.y_max))))
        if x2 <= x1 or y2 <= y1:
            continue
        color = _CLASS_COLORS_BGR.get(detection.object_class, _DEFAULT_COLOR_BGR)
        cv2.rectangle(annotated, (x1, y1), (x2, y2), color, 2)
        label = detection_label(detection)
        (text_width, text_height), baseline = cv2.getTextSize(
            label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1
        )
        label_top = max(0, y1 - text_height - baseline - 5)
        label_right = min(width - 1, x1 + text_width + 7)
        cv2.rectangle(
            annotated,
            (x1, label_top),
            (label_right, y1),
            color,
            thickness=-1,
        )
        cv2.putText(
            annotated,
            label,
            (x1 + 3, max(text_height + 1, y1 - baseline - 3)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (20, 20, 20),
            1,
            cv2.LINE_AA,
        )
    return annotated


def bgr_to_ros_image(image: Any, *, message_type: Any, header: Any) -> Any:
    """Create a ``sensor_msgs/Image``-compatible message without cv_bridge."""

    import numpy as np

    source = np.asarray(image)
    if source.ndim != 3 or source.shape[2] != 3 or source.dtype != np.uint8:
        raise ValueError("La salida ROS requiere una imagen BGR uint8 HxWx3.")
    contiguous = np.ascontiguousarray(source)
    height, width = contiguous.shape[:2]
    message = message_type()
    message.header = header
    message.height = int(height)
    message.width = int(width)
    message.encoding = "bgr8"
    message.is_bigendian = 0
    message.step = int(width * 3)
    message.data = contiguous.tobytes()
    return message
