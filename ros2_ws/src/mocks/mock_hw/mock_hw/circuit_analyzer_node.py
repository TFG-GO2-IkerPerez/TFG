from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass

try:  # pragma: no cover - ROS integration only
    import cv2
    import numpy as np
    import rclpy
    from cv_bridge import CvBridge
    from rclpy.node import Node
    from sensor_msgs.msg import Image
except ImportError:  # pragma: no cover - local unit tests without ROS/OpenCV
    cv2 = None
    np = None
    rclpy = None
    CvBridge = object  # type: ignore[assignment]
    Node = object  # type: ignore[assignment]
    Image = object  # type: ignore[assignment]


@dataclass(frozen=True)
class SemanticDetection:
    name: str
    x_m: float
    y_m: float
    confidence: float
    kind: str = "visual_target"


def detect_yellow_target_bgr(frame: object) -> SemanticDetection | None:
    """Detect the simulated yellow target in a BGR image.

    The function intentionally returns map-frame mock coordinates for now. Real
    ArUco pose projection will replace this when calibrated camera TFs exist.
    """

    if cv2 is None or np is None:
        return None
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (20, 90, 90), (38, 255, 255))
    yellow_ratio = float(mask.mean() / 255.0)
    if yellow_ratio < 0.015:
        return None
    return SemanticDetection(
        name="yellow_target_visual",
        x_m=1.55,
        y_m=0.95,
        confidence=min(1.0, yellow_ratio * 8.0),
    )


def post_environment_update(
    detection: SemanticDetection,
    *,
    endpoint: str = "http://127.0.0.1:8000/api/update-environment",
) -> dict[str, object]:
    payload = json.dumps(
        {
            "name": detection.name,
            "x_m": detection.x_m,
            "y_m": detection.y_m,
            "source": "circuit_analyzer_node",
            "kind": detection.kind,
            "confidence": detection.confidence,
            "validated": True,
        }
    ).encode()
    request = urllib.request.Request(
        endpoint,
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=3) as response:
        return json.loads(response.read().decode())


class CircuitAnalyzerNode(Node):  # pragma: no cover - exercised in ROS only
    def __init__(self) -> None:
        super().__init__("circuit_analyzer_node")
        self.bridge = CvBridge()
        self.endpoint = str(
            self.declare_parameter(
                "environment_endpoint", "http://127.0.0.1:8000/api/update-environment"
            ).value
        )
        self.subscriber = self.create_subscription(
            Image,
            "/tfg/sim_demo/front_camera/image_raw",
            self._on_image,
            10,
        )
        self._last_detection_name: str | None = None

    def _on_image(self, msg: Image) -> None:
        frame = self.bridge.imgmsg_to_cv2(msg, desired_encoding="bgr8")
        detection = detect_yellow_target_bgr(frame)
        if detection is None or detection.name == self._last_detection_name:
            return
        try:
            post_environment_update(detection, endpoint=self.endpoint)
        except Exception as exc:  # noqa: BLE001 - ROS node must keep spinning
            self.get_logger().warn(f"No se pudo actualizar entorno HRI: {exc}")
            return
        self._last_detection_name = detection.name
        self.get_logger().info(
            f"Zona visual registrada: {detection.name} ({detection.x_m:.2f}, {detection.y_m:.2f})"
        )


def main() -> None:  # pragma: no cover - ROS integration only
    if rclpy is None:
        raise RuntimeError(
            "rclpy/cv_bridge no estan disponibles; ejecuta dentro de ROS2."
        )
    rclpy.init()
    node = CircuitAnalyzerNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
