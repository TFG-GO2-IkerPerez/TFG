"""Tests for the single-frame diagnostic ROS evidence capture utility."""

from __future__ import annotations

import ast
import hashlib
import json
import os
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")

import capture_ros_image_evidence as capture_tool  # noqa: E402
from capture_ros_image_evidence import (  # noqa: E402
    DIAGNOSTIC_PURPOSE,
    EVIDENCE_SCHEMA,
    CaptureError,
    InjectedCapture,
    build_request,
    capture_ros_image,
    image_message_to_bgr8,
    run_self_test,
    store_evidence,
    validate_topic,
)


ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "capture_ros_image_evidence.py"
_DEFAULT_IMAGE_DATA = bytes((10, 20, 30, 40, 50, 60))


def _image(
    *,
    encoding: str = "bgr8",
    data: bytes = _DEFAULT_IMAGE_DATA,
    step: int = 6,
    frame_id: str = "go2_front_camera",
    stamp: object | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        width=2,
        height=1,
        step=step,
        encoding=encoding,
        data=data,
        header=SimpleNamespace(
            frame_id=frame_id,
            stamp=stamp or SimpleNamespace(sec=0, nanosec=0),
        ),
    )


def test_normalizes_bgr_rgb_mono_and_rejects_empty_payload() -> None:
    bgr = image_message_to_bgr8(_image())
    assert bgr.bgr8.tolist() == [[[10, 20, 30], [40, 50, 60]]]

    rgb = image_message_to_bgr8(
        _image(encoding="rgb8", data=bytes((30, 20, 10, 60, 50, 40)))
    )
    assert rgb.bgr8.tolist() == bgr.bgr8.tolist()

    mono = image_message_to_bgr8(_image(encoding="mono8", data=bytes((17, 31)), step=2))
    assert mono.bgr8.tolist() == [[[17, 17, 17], [31, 31, 31]]]

    with pytest.raises(CaptureError, match="empty"):
        image_message_to_bgr8(_image(data=b""))
    with pytest.raises(CaptureError, match="frame_id"):
        image_message_to_bgr8(_image(frame_id=""))
    with pytest.raises(CaptureError, match="unsupported"):
        image_message_to_bgr8(_image(encoding="16UC1"))


def test_stores_png_and_atomic_manifest_with_diagnostic_only_contract(
    tmp_path: Path,
) -> None:
    request = build_request(
        topic="/go2/front_camera/image_raw",
        output=tmp_path / "front-camera.png",
    )
    image = image_message_to_bgr8(_image())
    report = store_evidence(request=request, image=image)

    assert report["schema"] == EVIDENCE_SCHEMA
    assert report["purpose"] == DIAGNOSTIC_PURPOSE
    assert report["movement_authority"] == "none"
    assert report["privacy"] == {
        "privacy_classification": "private_evidence",
        "contains_potentially_identifiable_imagery": True,
        "person_review_status": "required_before_external_sharing",
        "bystander_review_status": "required_before_external_sharing",
        "external_sharing_allowed": False,
    }
    assert report["source"]["access"] == "subscribe_only"
    assert report["safety"] == {
        "publishes": False,
        "services_called": False,
        "actions_called": False,
        "rpc_opened": False,
        "network_configuration_modified": False,
        "movement_authority": "none",
    }
    assert request.output.is_file()
    assert request.manifest.is_file()
    encoded = request.output.read_bytes()
    assert report["image"]["sha256"] == hashlib.sha256(encoded).hexdigest()
    decoded = cv2.imdecode(np.frombuffer(encoded, dtype=np.uint8), cv2.IMREAD_COLOR)
    assert decoded.tolist() == image.bgr8.tolist()
    assert json.loads(request.manifest.read_text(encoding="utf-8")) == report
    assert report["image"]["acquisition_stamp"]["valid"] is False


def test_pure_self_test_writes_evidence_without_ros_modules(tmp_path: Path) -> None:
    report = run_self_test(tmp_path / "self-test.png")
    assert report["purpose"] == "diagnostic_photo_only"
    assert report["image"]["frame_id"] == "self_test_camera"
    assert report["image"]["acquisition_stamp"]["valid"] is True
    assert report["image"]["freshness_basis"] == "self_test"


def test_topic_and_output_validation_fail_closed(tmp_path: Path) -> None:
    assert (
        validate_topic("/go2/front_camera/image_raw") == "/go2/front_camera/image_raw"
    )
    with pytest.raises(CaptureError, match="control"):
        validate_topic("/cmd_vel")
    with pytest.raises(CaptureError, match="absolute"):
        validate_topic("relative/topic")
    occupied = tmp_path / "occupied.png"
    occupied.write_bytes(b"old")
    with pytest.raises(CaptureError, match="must not overwrite"):
        build_request(topic="/camera/image_raw", output=occupied)
    with pytest.raises(CaptureError, match="qos_reliability"):
        build_request(
            topic="/camera/image_raw",
            output=tmp_path / "invalid-qos.png",
            qos_reliability="sometimes",
        )
    with pytest.raises(CaptureError, match="different paths"):
        build_request(
            topic="/camera/image_raw",
            output=tmp_path / "same.png",
            manifest=tmp_path / "same.png",
        )
    with pytest.raises(CaptureError, match=".png extension"):
        build_request(topic="/camera/image_raw", output=tmp_path / "wrong.jpg")
    with pytest.raises(CaptureError, match=".json extension"):
        build_request(
            topic="/camera/image_raw",
            output=tmp_path / "right.png",
            manifest=tmp_path / "wrong.txt",
        )


@pytest.mark.parametrize("competing_destination", ("png", "manifest"))
def test_commit_does_not_clobber_a_concurrent_destination_or_leave_partial_pair(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    competing_destination: str,
) -> None:
    request = build_request(topic="/camera/image_raw", output=tmp_path / "frame.png")
    image = image_message_to_bgr8(_image())
    original_link = os.link
    calls = 0

    def competing_link(
        source: os.PathLike[str],
        destination: os.PathLike[str],
        *args: object,
        **kwargs: object,
    ) -> None:
        nonlocal calls
        calls += 1
        should_compete = (competing_destination == "png" and calls == 1) or (
            competing_destination == "manifest" and calls == 2
        )
        if should_compete:
            Path(destination).write_text('{"concurrent": true}\n', encoding="utf-8")
        original_link(source, destination, *args, **kwargs)

    monkeypatch.setattr(os, "link", competing_link)
    with pytest.raises(CaptureError, match="concurrently created evidence"):
        store_evidence(request=request, image=image)

    competing_path = (
        request.output if competing_destination == "png" else request.manifest
    )
    other_path = request.manifest if competing_destination == "png" else request.output
    assert json.loads(competing_path.read_text(encoding="utf-8")) == {
        "concurrent": True
    }
    assert not other_path.exists()
    assert not list(tmp_path.glob("*.partial"))


def test_second_staging_failure_cleans_first_temporary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    request = build_request(topic="/camera/image_raw", output=tmp_path / "frame.png")
    image = image_message_to_bgr8(_image())
    original_stage = capture_tool._write_temporary_bytes
    stage_calls = 0

    def fail_second_stage(path: Path, content: bytes) -> Path:
        nonlocal stage_calls
        stage_calls += 1
        if stage_calls == 2:
            raise OSError("injected second staging failure")
        return original_stage(path, content)

    monkeypatch.setattr(capture_tool, "_write_temporary_bytes", fail_second_stage)
    with pytest.raises(OSError, match="second staging failure"):
        store_evidence(request=request, image=image)

    assert stage_calls == 2
    assert not request.output.exists()
    assert not request.manifest.exists()
    assert not list(tmp_path.glob("*.partial"))


def test_injected_capture_keeps_requested_and_resolved_qos_in_manifest(
    tmp_path: Path,
) -> None:
    request = build_request(
        topic="/camera/image_raw",
        output=tmp_path / "injected.png",
        qos_reliability="auto",
    )
    image = image_message_to_bgr8(_image())
    report = capture_ros_image(
        request,
        capturer=lambda received_request: InjectedCapture(
            image=image,
            resolved_qos_reliability="reliable",
        ),
    )
    assert report["source"]["qos_reliability_requested"] == "auto"
    assert report["source"]["qos_reliability_resolved"] == "reliable"


def test_injected_capture_rejects_unresolved_or_invalid_qos(tmp_path: Path) -> None:
    request = build_request(topic="/camera/image_raw", output=tmp_path / "invalid.png")
    image = image_message_to_bgr8(_image())
    with pytest.raises(CaptureError, match="resolved QoS"):
        capture_ros_image(
            request,
            capturer=lambda received_request: InjectedCapture(
                image=image,
                resolved_qos_reliability="auto",
            ),
        )


def test_ros_capture_uses_sensor_subscription_only_and_requires_fresh_stamp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = {"initialized": False, "shutdown": False, "callback": None}
    stamp = SimpleNamespace(sec=10, nanosec=0)
    message = _image(stamp=stamp)

    class FakeClock:
        class _Now:
            nanoseconds = 10_250_000_000

        def now(self) -> object:
            return self._Now()

    class FakeNode:
        def get_publishers_info_by_topic(self, topic: str) -> list[object]:
            assert topic == "/go2/front_camera/image_raw"
            return [
                SimpleNamespace(
                    qos_profile=SimpleNamespace(reliability=ReliabilityPolicy.RELIABLE)
                )
            ]

        def create_subscription(
            self, message_type: object, topic: str, callback: object, qos: object
        ) -> object:
            assert topic == "/go2/front_camera/image_raw"
            assert message_type is FakeImage
            assert qos.reliability == ReliabilityPolicy.RELIABLE
            assert qos.depth == 1
            state["callback"] = callback
            return object()

        def destroy_subscription(self, _subscription: object) -> None:
            return None

        def destroy_node(self) -> None:
            return None

        def get_clock(self) -> FakeClock:
            return FakeClock()

    class FakeImage:
        pass

    rclpy = ModuleType("rclpy")
    rclpy.ok = lambda: state["initialized"] and not state["shutdown"]  # type: ignore[attr-defined]
    rclpy.init = lambda *, args=None: state.update(initialized=True)  # type: ignore[attr-defined]
    rclpy.shutdown = lambda: state.update(shutdown=True)  # type: ignore[attr-defined]
    rclpy.create_node = lambda _name: FakeNode()  # type: ignore[attr-defined]
    rclpy.spin_once = lambda _node, *, timeout_sec: state["callback"](message)  # type: ignore[attr-defined]
    sensor_qos = object()

    class ReliabilityPolicy:
        RELIABLE = "reliable"
        BEST_EFFORT = "best_effort"

    class HistoryPolicy:
        KEEP_LAST = "keep_last"

    class DurabilityPolicy:
        VOLATILE = "volatile"

    qos = ModuleType("rclpy.qos")
    qos.qos_profile_sensor_data = sensor_qos  # type: ignore[attr-defined]
    qos.ReliabilityPolicy = ReliabilityPolicy  # type: ignore[attr-defined]
    qos.HistoryPolicy = HistoryPolicy  # type: ignore[attr-defined]
    qos.DurabilityPolicy = DurabilityPolicy  # type: ignore[attr-defined]
    qos.QoSProfile = lambda **kwargs: SimpleNamespace(**kwargs)  # type: ignore[attr-defined]
    sensor_msgs = ModuleType("sensor_msgs")
    sensor_msgs_msg = ModuleType("sensor_msgs.msg")
    sensor_msgs_msg.Image = FakeImage  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "rclpy", rclpy)
    monkeypatch.setitem(sys.modules, "rclpy.qos", qos)
    monkeypatch.setitem(sys.modules, "sensor_msgs", sensor_msgs)
    monkeypatch.setitem(sys.modules, "sensor_msgs.msg", sensor_msgs_msg)

    request = build_request(
        topic="/go2/front_camera/image_raw",
        output=tmp_path / "front.png",
        require_acquisition_stamp=True,
    )
    report = capture_ros_image(request)
    assert report["image"]["acquisition_stamp"]["ros_time_ns"] == 10_000_000_000
    assert (
        report["image"]["freshness_basis"]
        == "ros_header_and_received_after_subscription"
    )
    assert report["source"]["qos_reliability_requested"] == "auto"
    assert report["source"]["qos_reliability_resolved"] == "reliable"
    assert state["shutdown"] is True


def test_source_has_no_control_or_network_mutation_capability() -> None:
    tree = ast.parse(TOOL.read_text(encoding="utf-8"))
    called_attributes = {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    imported_modules = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
    }
    source = TOOL.read_text(encoding="utf-8")

    assert "create_subscription" in called_attributes
    assert (
        not {
            "create_publisher",
            "create_client",
            "create_service",
            "send_goal_async",
            "call_async",
        }
        & called_attributes
    )
    assert not any(
        module.startswith(
            ("geometry_msgs", "nav2_msgs", "trajectory_msgs", "unitree_sdk2py")
        )
        for module in imported_modules
    )
    assert "requests" not in imported_modules
    assert "urlopen" not in source
    assert "subprocess" not in imported_modules
