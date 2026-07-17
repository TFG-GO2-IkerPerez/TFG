#!/usr/bin/env python3
"""Bounded, host-only health probe for the orbital D455 ROS camera stream."""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import time
from typing import Any, Callable, Sequence


SCHEMA = "tfg.orbital-realsense-probe.v1"
CAMERA_NAMESPACE = "tfg"
CAMERA_NAME = "orbital"
TOPIC_PREFIX = f"/{CAMERA_NAMESPACE}/{CAMERA_NAME}"
RECOMMENDED_PROFILE = {
    "model": "D455",
    "resolution": {"width": 1280, "height": 720},
    "fps": 15,
    "color_topic": f"{TOPIC_PREFIX}/color/image_raw",
    "aligned_depth_topic": f"{TOPIC_PREFIX}/aligned_depth_to_color/image_raw",
    "camera_info_topic": f"{TOPIC_PREFIX}/color/camera_info",
    "aligned_depth": True,
}
MAX_DURATION_SECONDS = 30.0
MAX_SAMPLES_PER_TOPIC = 300
MAX_DEPTH_PIXELS_PER_FRAME = 4096
_RCLPY_LIFETIME_GUARD: list[object] = []


def _debug(message: str) -> None:
    if os.environ.get("TFG_ORBITAL_PROBE_DEBUG") == "1":
        print(f"[orbital-probe] {message}", file=sys.stderr, flush=True)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Sonda host-only y acotada para la camara orbital RealSense."
    )
    parser.add_argument("--duration", type=float, default=5.0)
    parser.add_argument("--max-samples", type=int, default=75)
    # La sonda Python copia RGB y depth 720p; 10 FPS valida el presupuesto del
    # detector (limitado a 10 FPS) sin confundir overhead del probe con fallo USB.
    parser.add_argument("--min-fps", type=float, default=10.0)
    parser.add_argument("--min-depth-valid-ratio", type=float, default=0.60)
    parser.add_argument("--max-p95-lag-ms", type=float, default=500.0)
    parser.add_argument(
        "--detect-only",
        action="store_true",
        help="Solo detecta realsense2_camera oficial para ROS Humble.",
    )
    parser.add_argument(
        "--require-driver",
        action="store_true",
        help="Devuelve error si no existe el driver oficial ROS Humble.",
    )
    return parser.parse_args(argv)


def _run_ros_command(command: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, capture_output=True, text=True, check=False)


def detect_official_realsense2_camera(
    *,
    environ: dict[str, str] | None = None,
    run: Callable[[Sequence[str]], subprocess.CompletedProcess[str]] = _run_ros_command,
) -> dict[str, object]:
    """Detect the package and its official launch entrypoint without starting it."""

    environment = os.environ if environ is None else environ
    ros_distro = environment.get("ROS_DISTRO", "")
    result: dict[str, object] = {
        "ros_distro": ros_distro or None,
        "required_ros_distro": "humble",
        "package": "realsense2_camera",
        "node_executable": "realsense2_camera_node",
        "package_prefix": None,
        "package_detected": False,
        "node_executable_detected": False,
        "rs_launch_detected": False,
        "available": False,
        "detail": "",
    }
    if ros_distro != "humble":
        result["detail"] = "ROS_DISTRO must be humble"
        return result

    try:
        prefix_command = run(("ros2", "pkg", "prefix", "realsense2_camera"))
    except OSError as exc:
        result["detail"] = f"ros2 unavailable: {exc}"
        return result
    if prefix_command.returncode != 0 or not prefix_command.stdout.strip():
        result["detail"] = "realsense2_camera package was not found"
        return result

    prefix = prefix_command.stdout.strip()
    result["package_prefix"] = prefix
    result["package_detected"] = True
    launch_file = (
        Path(prefix) / "share" / "realsense2_camera" / "launch" / "rs_launch.py"
    )
    result["rs_launch_detected"] = launch_file.is_file()
    try:
        executables_command = run(("ros2", "pkg", "executables", "realsense2_camera"))
    except OSError as exc:
        result["detail"] = f"cannot inspect package executables: {exc}"
        return result
    executable_lines = executables_command.stdout.splitlines()
    result["node_executable_detected"] = any(
        line.split()[-1:] == ["realsense2_camera_node"] for line in executable_lines
    )
    result["available"] = bool(
        result["package_detected"]
        and result["node_executable_detected"]
        and result["rs_launch_detected"]
    )
    result["detail"] = (
        "official ROS Humble realsense2_camera is available"
        if result["available"]
        else "realsense2_camera installation is incomplete"
    )
    return result


def timestamp_seconds(message: Any) -> float | None:
    header = getattr(message, "header", None)
    stamp = getattr(header, "stamp", None)
    seconds = getattr(stamp, "sec", None)
    nanoseconds = getattr(stamp, "nanosec", None)
    if not isinstance(seconds, int) or not isinstance(nanoseconds, int) or seconds <= 0:
        return None
    return float(seconds) + float(nanoseconds) / 1_000_000_000.0


def depth_validity_from_image(
    message: Any, *, max_pixels: int = MAX_DEPTH_PIXELS_PER_FRAME
) -> dict[str, object]:
    """Sample a depth image without optional image conversion dependencies."""

    encoding = str(getattr(message, "encoding", "")).lower()
    if encoding in {"16uc1", "mono16"}:
        value_format = "H"
        bytes_per_pixel = 2
    elif encoding == "32fc1":
        value_format = "f"
        bytes_per_pixel = 4
    else:
        return {
            "encoding": encoding,
            "sampled_pixels": 0,
            "valid_pixels": 0,
            "ratio": None,
        }

    width = int(getattr(message, "width", 0))
    height = int(getattr(message, "height", 0))
    step = int(getattr(message, "step", 0))
    data = bytes(getattr(message, "data", b""))
    if width <= 0 or height <= 0 or step < width * bytes_per_pixel:
        return {
            "encoding": encoding,
            "sampled_pixels": 0,
            "valid_pixels": 0,
            "ratio": None,
        }

    total_pixels = width * height
    stride = max(1, math.ceil(total_pixels / max(1, max_pixels)))
    endian = ">" if bool(getattr(message, "is_bigendian", False)) else "<"
    sampled = 0
    valid = 0
    for pixel_index in range(0, total_pixels, stride):
        row, column = divmod(pixel_index, width)
        offset = row * step + column * bytes_per_pixel
        if offset + bytes_per_pixel > len(data):
            break
        value = struct.unpack_from(endian + value_format, data, offset)[0]
        sampled += 1
        if math.isfinite(value) and value > 0:
            valid += 1
    return {
        "encoding": encoding,
        "sampled_pixels": sampled,
        "valid_pixels": valid,
        "ratio": valid / sampled if sampled else None,
    }


def _summary(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {"samples": 0, "mean": None, "p95": None, "max": None}
    ordered = sorted(values)
    return {
        "samples": len(values),
        "mean": sum(values) / len(values),
        "p95": ordered[math.ceil(len(ordered) * 0.95) - 1],
        "max": ordered[-1],
    }


class ProbeCollector:
    def __init__(self, max_samples: int) -> None:
        self.max_samples = max_samples
        self.color_messages = 0
        self.depth_messages = 0
        self.camera_info_messages = 0
        self.color_lag_ms: list[float] = []
        self.depth_lag_ms: list[float] = []
        self.depth_sampled_pixels = 0
        self.depth_valid_pixels = 0
        self.depth_encodings: set[str] = set()
        self.camera_info: dict[str, object] | None = None

    def _lag(self, message: Any, now: float, destination: list[float]) -> None:
        stamp = timestamp_seconds(message)
        if stamp is not None:
            destination.append((now - stamp) * 1000.0)

    def on_color(self, message: Any) -> None:
        if self.color_messages >= self.max_samples:
            return
        self.color_messages += 1
        self._lag(message, time.time(), self.color_lag_ms)

    def on_depth(self, message: Any) -> None:
        if self.depth_messages >= self.max_samples:
            return
        self.depth_messages += 1
        self._lag(message, time.time(), self.depth_lag_ms)
        validity = depth_validity_from_image(message)
        self.depth_encodings.add(str(validity["encoding"]))
        self.depth_sampled_pixels += int(validity["sampled_pixels"])
        self.depth_valid_pixels += int(validity["valid_pixels"])

    def on_camera_info(self, message: Any) -> None:
        if self.camera_info_messages >= self.max_samples:
            return
        self.camera_info_messages += 1
        header = getattr(message, "header", None)
        self.camera_info = {
            "width": int(getattr(message, "width", 0)),
            "height": int(getattr(message, "height", 0)),
            "frame_id": str(getattr(header, "frame_id", "")),
            "distortion_model": str(getattr(message, "distortion_model", "")),
        }

    def report(self, duration_seconds: float) -> dict[str, object]:
        depth_ratio = (
            self.depth_valid_pixels / self.depth_sampled_pixels
            if self.depth_sampled_pixels
            else None
        )
        return {
            "topics": {
                "color": {
                    "topic": RECOMMENDED_PROFILE["color_topic"],
                    "messages": self.color_messages,
                    "fps": self.color_messages / duration_seconds,
                },
                "aligned_depth": {
                    "topic": RECOMMENDED_PROFILE["aligned_depth_topic"],
                    "messages": self.depth_messages,
                    "fps": self.depth_messages / duration_seconds,
                },
                "camera_info": {
                    "topic": RECOMMENDED_PROFILE["camera_info_topic"],
                    "messages": self.camera_info_messages,
                },
            },
            "timestamp_lag_ms": {
                "color": _summary(self.color_lag_ms),
                "aligned_depth": _summary(self.depth_lag_ms),
            },
            "depth_valid_ratio": {
                "sampled_pixels": self.depth_sampled_pixels,
                "valid_pixels": self.depth_valid_pixels,
                "ratio": depth_ratio,
                "encodings": sorted(self.depth_encodings),
            },
            "camera_info": self.camera_info,
        }


def assess_probe(
    report: dict[str, object],
    *,
    min_fps: float,
    min_depth_valid_ratio: float,
    max_p95_lag_ms: float,
) -> dict[str, object]:
    """Apply explicit readiness gates instead of treating any frame as success."""

    topics = report.get("topics") if isinstance(report, dict) else None
    lag = report.get("timestamp_lag_ms") if isinstance(report, dict) else None
    depth = report.get("depth_valid_ratio") if isinstance(report, dict) else None
    camera_info = report.get("camera_info") if isinstance(report, dict) else None
    reasons: list[str] = []
    if not isinstance(topics, dict):
        reasons.append("topic metrics unavailable")
    else:
        for name in ("color", "aligned_depth"):
            metric = topics.get(name)
            fps = metric.get("fps") if isinstance(metric, dict) else None
            if (
                not isinstance(fps, (int, float))
                or not math.isfinite(float(fps))
                or float(fps) < min_fps
            ):
                reasons.append(f"{name} FPS below threshold")
    ratio = depth.get("ratio") if isinstance(depth, dict) else None
    if (
        not isinstance(ratio, (int, float))
        or not math.isfinite(float(ratio))
        or float(ratio) < min_depth_valid_ratio
    ):
        reasons.append("aligned depth valid ratio below threshold")
    if not isinstance(camera_info, dict) or not camera_info.get("frame_id"):
        reasons.append("CameraInfo unavailable")
    for name in ("color", "aligned_depth"):
        metric = lag.get(name) if isinstance(lag, dict) else None
        p95 = metric.get("p95") if isinstance(metric, dict) else None
        if (
            not isinstance(p95, (int, float))
            or not math.isfinite(float(p95))
            or abs(float(p95)) > max_p95_lag_ms
        ):
            reasons.append(f"{name} timestamp lag outside threshold")
    return {
        "ready": not reasons,
        "reasons": reasons,
        "thresholds": {
            "min_fps": min_fps,
            "min_depth_valid_ratio": min_depth_valid_ratio,
            "max_p95_lag_ms": max_p95_lag_ms,
        },
    }


def probe_ros(duration_seconds: float, max_samples: int) -> dict[str, object]:
    try:
        import rclpy
        from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
        from rclpy.node import Node
        from sensor_msgs.msg import CameraInfo, Image
    except ImportError as exc:
        raise RuntimeError(f"ROS Python dependencies are unavailable: {exc}") from exc

    collector = ProbeCollector(max_samples)
    _debug("rclpy.init")
    rclpy.init(args=None)
    _debug("create node")
    node = Node("orbital_realsense_probe")
    qos = QoSProfile(depth=1)
    # Match the official RealSense publisher exactly. With CycloneDDS pinned to
    # the robot Ethernet interface, a BEST_EFFORT-only reader was discovered
    # but did not receive this RELIABLE image stream on the validated host.
    qos.reliability = ReliabilityPolicy.RELIABLE
    qos.durability = DurabilityPolicy.VOLATILE
    _debug("create subscriptions")
    subscriptions = [
        node.create_subscription(
            Image, RECOMMENDED_PROFILE["color_topic"], collector.on_color, qos
        ),
        node.create_subscription(
            Image, RECOMMENDED_PROFILE["aligned_depth_topic"], collector.on_depth, qos
        ),
        node.create_subscription(
            CameraInfo,
            RECOMMENDED_PROFILE["camera_info_topic"],
            collector.on_camera_info,
            qos,
        ),
    ]
    started = time.monotonic()
    _debug("spin start")
    try:
        while rclpy.ok() and time.monotonic() - started < duration_seconds:
            rclpy.spin_once(node, timeout_sec=min(0.2, duration_seconds))
    finally:
        _debug("spin complete; destroy subscriptions")
        elapsed = max(time.monotonic() - started, 0.001)
        for subscription in subscriptions:
            node.destroy_subscription(subscription)
        _debug("subscriptions destroyed")
        # Con CycloneDDS enlazado a la interfaz del Go2, Humble puede bloquear
        # indefinidamente tanto en destroy_node() como en shutdown() tras dos
        # streams 720p. Las suscripciones ya estan destruidas; el CLI acotado
        # termina con os._exit despues de volcar y sincronizar el informe.
    # Retener el Node hasta os._exit evita que __del__ vuelva a invocar el
    # teardown bloqueante antes de que main pueda serializar el informe.
    _RCLPY_LIFETIME_GUARD.append(node)
    return collector.report(elapsed)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if not 0.1 <= args.duration <= MAX_DURATION_SECONDS:
        raise SystemExit(f"--duration must be between 0.1 and {MAX_DURATION_SECONDS}")
    if not 1 <= args.max_samples <= MAX_SAMPLES_PER_TOPIC:
        raise SystemExit(f"--max-samples must be between 1 and {MAX_SAMPLES_PER_TOPIC}")
    if (
        args.min_fps <= 0.0
        or not 0.0 < args.min_depth_valid_ratio <= 1.0
        or args.max_p95_lag_ms <= 0.0
    ):
        raise SystemExit("probe readiness thresholds must be positive and finite")

    driver = detect_official_realsense2_camera()
    report: dict[str, object] = {
        "schema": SCHEMA,
        "host_only": True,
        "recommended_profile": RECOMMENDED_PROFILE,
        "driver": driver,
    }
    if args.detect_only:
        print(json.dumps(report, ensure_ascii=True, sort_keys=True))
        return 0 if bool(driver["available"]) or not args.require_driver else 2
    if args.require_driver and not driver["available"]:
        print(json.dumps(report, ensure_ascii=True, sort_keys=True))
        return 2
    try:
        report["probe"] = probe_ros(args.duration, args.max_samples)
        report["assessment"] = assess_probe(
            report["probe"],
            min_fps=args.min_fps,
            min_depth_valid_ratio=args.min_depth_valid_ratio,
            max_p95_lag_ms=args.max_p95_lag_ms,
        )
        report["status"] = "ready" if report["assessment"]["ready"] else "degraded"
    except RuntimeError as exc:
        report["status"] = "unavailable"
        report["error"] = str(exc)
    print(json.dumps(report, ensure_ascii=True, sort_keys=True))
    return 0 if report.get("status") == "ready" else 2


if __name__ == "__main__":
    exit_code = main()
    # Evita el teardown bloqueante de rclpy/CycloneDDS en este probe efimero.
    # No se usa en importaciones ni en el runtime de percepcion.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(exit_code)
