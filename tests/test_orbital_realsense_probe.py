from __future__ import annotations

import importlib.util
from pathlib import Path
import struct
from types import SimpleNamespace

import pytest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "orbital_realsense_probe", ROOT / "tools/orbital_realsense_probe.py"
)
assert SPEC and SPEC.loader
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)


def _completed(returncode: int, stdout: str = "") -> SimpleNamespace:
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr="")


def test_official_humble_detection_requires_package_node_and_launch(
    tmp_path: Path,
) -> None:
    prefix = tmp_path / "prefix"
    launch = prefix / "share/realsense2_camera/launch/rs_launch.py"
    launch.parent.mkdir(parents=True)
    launch.write_text("# official launch\n", encoding="ascii")

    def run(command: tuple[str, ...]) -> SimpleNamespace:
        if command[2] == "prefix":
            return _completed(0, f"{prefix}\n")
        return _completed(0, "realsense2_camera realsense2_camera_node\n")

    result = probe.detect_official_realsense2_camera(
        environ={"ROS_DISTRO": "humble"}, run=run
    )

    assert result["available"] is True
    assert result["package_detected"] is True
    assert result["node_executable_detected"] is True
    assert result["rs_launch_detected"] is True


def test_detection_rejects_other_ros_distributions_without_calling_ros() -> None:
    def fail_run(_command: tuple[str, ...]) -> SimpleNamespace:
        raise AssertionError("ros2 must not be called for another ROS distribution")

    result = probe.detect_official_realsense2_camera(
        environ={"ROS_DISTRO": "jazzy"}, run=fail_run
    )

    assert result["available"] is False
    assert result["detail"] == "ROS_DISTRO must be humble"


def test_depth_validity_samples_16uc1_without_image_bridge() -> None:
    message = SimpleNamespace(
        encoding="16UC1",
        width=2,
        height=2,
        step=4,
        is_bigendian=False,
        data=struct.pack("<4H", 0, 300, 1000, 0),
    )

    validity = probe.depth_validity_from_image(message, max_pixels=4)

    assert validity == {
        "encoding": "16uc1",
        "sampled_pixels": 4,
        "valid_pixels": 2,
        "ratio": 0.5,
    }


def test_collector_reports_bounded_fps_lag_and_depth_ratio(monkeypatch) -> None:
    collector = probe.ProbeCollector(max_samples=1)
    monkeypatch.setattr(probe.time, "time", lambda: 10.2)
    header = SimpleNamespace(
        stamp=SimpleNamespace(sec=10, nanosec=0), frame_id="camera_color_optical_frame"
    )
    color = SimpleNamespace(header=header)
    depth = SimpleNamespace(
        header=header,
        encoding="32FC1",
        width=2,
        height=1,
        step=8,
        is_bigendian=False,
        data=struct.pack("<2f", 1.0, float("nan")),
    )
    info = SimpleNamespace(
        header=header, width=1280, height=720, distortion_model="plumb_bob"
    )

    collector.on_color(color)
    collector.on_color(color)
    collector.on_depth(depth)
    collector.on_camera_info(info)
    report = collector.report(2.0)

    assert report["topics"]["color"]["messages"] == 1
    assert report["topics"]["color"]["fps"] == 0.5
    assert report["timestamp_lag_ms"]["color"]["mean"] == pytest.approx(200.0)
    assert report["depth_valid_ratio"]["ratio"] == 0.5
    assert report["camera_info"]["width"] == 1280


def test_recommended_profile_is_fixed_d455_aligned_depth_contract() -> None:
    profile = probe.RECOMMENDED_PROFILE

    assert profile["model"] == "D455"
    assert profile["resolution"] == {"width": 1280, "height": 720}
    assert profile["fps"] == 15
    assert profile["aligned_depth"] is True
    assert profile["camera_info_topic"] == "/tfg/orbital/color/camera_info"


def test_live_probe_matches_official_realsense_reliability() -> None:
    source = (ROOT / "tools/orbital_realsense_probe.py").read_text(encoding="utf-8")

    assert "qos.reliability = ReliabilityPolicy.RELIABLE" in source


def test_assessment_requires_both_streams_depth_quality_and_camera_info() -> None:
    report = {
        "topics": {
            "color": {"fps": 14.8},
            "aligned_depth": {"fps": 14.7},
        },
        "timestamp_lag_ms": {
            "color": {"p95": 30.0},
            "aligned_depth": {"p95": 35.0},
        },
        "depth_valid_ratio": {"ratio": 0.89},
        "camera_info": {"frame_id": "orbital_color_optical_frame"},
    }
    assessment = probe.assess_probe(
        report,
        min_fps=12.0,
        min_depth_valid_ratio=0.6,
        max_p95_lag_ms=500.0,
    )
    assert assessment == {
        "ready": True,
        "reasons": [],
        "thresholds": {
            "min_fps": 12.0,
            "min_depth_valid_ratio": 0.6,
            "max_p95_lag_ms": 500.0,
        },
    }
