"""Contract tests for the offline/read-only YOLO26 capture utility."""

from __future__ import annotations

import ast
import json
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
import yaml
from capture_yolo26_lab_dataset import (
    CAPTURE_SCHEMA,
    CONSENT_SCHEMA,
    CaptureError,
    build_request,
    capture_dataset,
    capture_ros_topic,
    ros_image_to_portable_bytes,
    validate_limits,
    validate_qos_reliability,
    validate_ros_topic,
)

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "capture_yolo26_lab_dataset.py"
WRAPPER = ROOT / "scripts" / "capture_yolo26_lab_dataset.sh"
TEMPLATES = ROOT / "config" / "perception" / "templates"


def _write_images(root: Path, count: int = 6) -> dict[str, bytes]:
    root.mkdir(parents=True)
    original: dict[str, bytes] = {}
    for index in range(count):
        relative = f"camera/frame-{index:02d}.jpg"
        content = f"local-image-{index}".encode("ascii")
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        original[relative] = content
    (root / "ignore.txt").write_text("not an image", encoding="utf-8")
    return original


def _write_consent(root: Path, session_id: str, **overrides: object) -> Path:
    payload: dict[str, object] = {
        "schema": CONSENT_SCHEMA,
        "session_id": session_id,
        "participant_reference": "participant-001",
        "explicit_consent": True,
        "withdrawn": False,
        "signed_at_utc": "2026-06-20T10:00:00Z",
        "authorized_purpose": ["train_and_validate_person_detection_for_tfg"],
    }
    payload.update(overrides)
    path = root / "person-consent.yaml"
    path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    return path


def test_directory_capture_is_bounded_hashed_and_source_read_only(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    original = _write_images(source)
    output = tmp_path / "capture"
    request = build_request(
        output=output,
        input_dir=source,
        classes="bottle,cup,ball",
        fps=2.0,
        duration_seconds=2.0,
        session_id="capture-local-01",
    )

    report = capture_dataset(request)

    assert report["schema"] == CAPTURE_SCHEMA
    assert report["captured_frames"] == 4
    assert report["limits"]["frame_limit"] == 4
    assert len(report["hashes"]["frames_sha256"]) == 64
    assert len(report["hashes"]["manifest_core_sha256"]) == 64
    assert report["safety"] == {
        "ros_motion_access": "none",
        "ros_access": "none",
        "models_downloaded": False,
        "source_modified": False,
    }
    manifest = json.loads(
        (output / "capture_manifest.json").read_text(encoding="utf-8")
    )
    assert manifest == report
    assert len(list((output / "images").iterdir())) == 4
    assert report["frames"][0]["source_name"] == "camera/frame-00.jpg"
    assert report["frames"][-1]["source_name"] == "camera/frame-05.jpg"
    for relative, content in original.items():
        assert (source / relative).read_bytes() == content


def test_capture_rejects_existing_or_nested_output(tmp_path: Path) -> None:
    source = tmp_path / "source"
    _write_images(source, count=1)
    existing = tmp_path / "existing"
    existing.mkdir()

    with pytest.raises(CaptureError, match="must not already exist"):
        build_request(
            output=existing,
            input_dir=source,
            classes="ball",
            session_id="existing-output",
        )
    with pytest.raises(CaptureError, match="cannot be inside"):
        build_request(
            output=source / "capture",
            input_dir=source,
            classes="ball",
            session_id="nested-output",
        )


def test_person_capture_requires_explicit_matching_consent(tmp_path: Path) -> None:
    source = tmp_path / "source"
    _write_images(source, count=1)

    with pytest.raises(CaptureError, match="explicit consent"):
        build_request(
            output=tmp_path / "no-consent",
            input_dir=source,
            classes="person",
            session_id="person-session",
        )

    refused = _write_consent(tmp_path, "person-session", explicit_consent=False)
    with pytest.raises(CaptureError, match="explicit_consent"):
        build_request(
            output=tmp_path / "refused",
            input_dir=source,
            classes="person",
            session_id="person-session",
            person_consent=refused,
        )

    mismatch = _write_consent(tmp_path, "different-session")
    with pytest.raises(CaptureError, match="does not match"):
        build_request(
            output=tmp_path / "mismatch",
            input_dir=source,
            classes="person",
            session_id="person-session",
            person_consent=mismatch,
        )


def test_every_rgb_capture_is_private_pending_person_bystander_review(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    _write_images(source, count=1)
    request = build_request(
        output=tmp_path / "capture",
        input_dir=source,
        classes="ball,bottle",
        fps=1.0,
        duration_seconds=1.0,
        session_id="private-rgb-evidence",
    )

    report = capture_dataset(request)

    assert report["privacy"] == {
        "classification": "private_evidence",
        "external_use_authorized": False,
        "sharing": {
            "status": "blocked_pending_visual_review",
            "requires_person_bystander_review": True,
            "reason": (
                "RGB evidence may contain people or bystanders even when person is "
                "not a target class"
            ),
        },
        "person_target": {
            "requested": False,
            "explicit_consent_verified": False,
        },
    }
    assert report["person_consent"] == {
        "verified": False,
        "not_required_for_private_capture": True,
        "required_for_person_target_or_external_use": True,
    }


def test_consented_person_manifest_contains_only_consent_provenance(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    _write_images(source, count=1)
    consent = _write_consent(tmp_path, "person-session")
    output = tmp_path / "capture"
    request = build_request(
        output=output,
        input_dir=source,
        classes="person,cup",
        fps=1.0,
        duration_seconds=1.0,
        session_id="person-session",
        person_consent=consent,
    )

    report = capture_dataset(request)

    assert report["person_consent"]["verified"] is True
    assert len(report["person_consent"]["consent_sha256"]) == 64
    assert report["person_consent"]["consent_file_name"] == consent.name
    assert not (output / consent.name).exists()
    assert "participant_reference" not in report["person_consent"]
    assert report["privacy"]["classification"] == "private_evidence"
    assert report["privacy"]["external_use_authorized"] is False
    assert report["privacy"]["person_target"] == {
        "requested": True,
        "explicit_consent_verified": True,
    }


@pytest.mark.parametrize(
    ("fps", "duration"),
    [(0.0, 1.0), (31.0, 1.0), (1.0, 0.0), (1.0, 3601.0), (30.0, 3600.0)],
)
def test_capture_limits_fail_closed(fps: float, duration: float) -> None:
    with pytest.raises(CaptureError):
        validate_limits(fps, duration)


def test_session_template_can_supply_source_limits_and_classes(tmp_path: Path) -> None:
    source = tmp_path / "source"
    _write_images(source, count=2)
    session = tmp_path / "session.yaml"
    session.write_text(
        yaml.safe_dump(
            {
                "schema": "tfg.yolo26.capture-session.v1",
                "session_id": "template-session",
                "source": {"kind": "directory", "value": "source"},
                "capture": {"fps": 1.0, "duration_seconds": 2.0},
                "target_classes": ["cup", "bottle"],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    request = build_request(output=tmp_path / "out", session_config=session)

    assert request.input_dir == source.resolve()
    assert request.classes == ("cup", "bottle")
    assert request.frame_limit == 2


def test_ros_topic_contract_and_portable_image_encoding() -> None:
    assert validate_ros_topic("/tfg/orbital/color/image_raw") == (
        "/tfg/orbital/color/image_raw"
    )
    with pytest.raises(CaptureError, match="control topic"):
        validate_ros_topic("/cmd_vel")
    assert validate_qos_reliability("AUTO") == "auto"
    with pytest.raises(CaptureError, match="qos_reliability"):
        validate_qos_reliability("transient_local")

    rgb = SimpleNamespace(
        width=2,
        height=1,
        step=6,
        encoding="rgb8",
        data=bytes((255, 0, 0, 0, 255, 0)),
    )
    content, suffix = ros_image_to_portable_bytes(rgb)
    assert suffix == ".ppm"
    assert content == b"P6\n2 1\n255\n" + bytes((255, 0, 0, 0, 255, 0))


def test_ros_capture_subscribes_and_respects_frame_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = {"now": 0.0, "initialized": False, "shutdown": False}
    subscriptions: list[tuple[object, str, Callable[[object], None], object]] = []
    message = SimpleNamespace(
        width=1, height=1, step=3, encoding="bgr8", data=bytes((0, 0, 255))
    )

    class FakeNode:
        def __init__(self, publisher_reliability: object | None = None) -> None:
            self.publisher_reliability = publisher_reliability

        def get_publishers_info_by_topic(self, _topic: str) -> list[object]:
            if self.publisher_reliability is None:
                return []
            return [
                SimpleNamespace(
                    qos_profile=SimpleNamespace(reliability=self.publisher_reliability)
                )
            ]

        def create_subscription(
            self,
            message_type: object,
            topic: str,
            callback: Callable[[object], None],
            qos: object,
        ) -> object:
            subscription = (message_type, topic, callback, qos)
            subscriptions.append(subscription)
            return subscription

        def destroy_subscription(self, _subscription: object) -> None:
            return None

        def destroy_node(self) -> None:
            return None

    rclpy = ModuleType("rclpy")
    rclpy.ok = lambda: state["initialized"] and not state["shutdown"]  # type: ignore[attr-defined]

    def init(*, args: object = None) -> None:
        del args
        state["initialized"] = True

    def shutdown() -> None:
        state["shutdown"] = True

    def spin_once(_node: object, *, timeout_sec: float) -> None:
        state["now"] += max(timeout_sec, 0.5)
        if subscriptions:
            subscriptions[0][2](message)

    rclpy.init = init  # type: ignore[attr-defined]
    rclpy.shutdown = shutdown  # type: ignore[attr-defined]
    rclpy.create_node = lambda _name: FakeNode()  # type: ignore[attr-defined]
    rclpy.spin_once = spin_once  # type: ignore[attr-defined]
    qos = ModuleType("rclpy.qos")

    class ReliabilityPolicy:
        RELIABLE = "reliable"

    class HistoryPolicy:
        KEEP_LAST = "keep_last"

    class DurabilityPolicy:
        VOLATILE = "volatile"

    class QoSProfile:
        def __init__(self, **kwargs: object) -> None:
            self.kwargs = kwargs

    qos.ReliabilityPolicy = ReliabilityPolicy  # type: ignore[attr-defined]
    qos.HistoryPolicy = HistoryPolicy  # type: ignore[attr-defined]
    qos.DurabilityPolicy = DurabilityPolicy  # type: ignore[attr-defined]
    qos.QoSProfile = QoSProfile  # type: ignore[attr-defined]
    qos.qos_profile_sensor_data = object()  # type: ignore[attr-defined]
    sensor_msgs = ModuleType("sensor_msgs")
    sensor_msgs_msg = ModuleType("sensor_msgs.msg")
    sensor_msgs_msg.Image = type("Image", (), {})  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "rclpy", rclpy)
    monkeypatch.setitem(sys.modules, "rclpy.qos", qos)
    monkeypatch.setitem(sys.modules, "sensor_msgs", sensor_msgs)
    monkeypatch.setitem(sys.modules, "sensor_msgs.msg", sensor_msgs_msg)

    request = build_request(
        output=tmp_path / "capture",
        ros_topic="/camera/image_raw",
        classes="ball",
        fps=2.0,
        duration_seconds=1.0,
        session_id="ros-capture",
    )
    image_root = tmp_path / "staging" / "images"
    image_root.mkdir(parents=True)

    frames = capture_ros_topic(request, image_root, clock=lambda: float(state["now"]))

    assert len(frames) == 2
    assert subscriptions[0][1] == "/camera/image_raw"
    assert frames.qos_reliability == "best_effort"
    assert subscriptions[0][3] is qos.qos_profile_sensor_data
    assert state["shutdown"] is True
    assert all(
        (image_root / Path(frame.relative_path).name).is_file() for frame in frames
    )


def test_ros_capture_auto_mirrors_reliable_publisher_and_records_provenance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = {"now": 0.0, "initialized": False, "shutdown": False}
    subscriptions: list[tuple[object, str, Callable[[object], None], object]] = []
    message = SimpleNamespace(
        width=1, height=1, step=3, encoding="rgb8", data=bytes((255, 0, 0))
    )

    class ReliabilityPolicy:
        RELIABLE = "reliable"

    class HistoryPolicy:
        KEEP_LAST = "keep_last"

    class DurabilityPolicy:
        VOLATILE = "volatile"

    class QoSProfile:
        def __init__(self, **kwargs: object) -> None:
            self.kwargs = kwargs

    class FakeNode:
        def get_publishers_info_by_topic(self, _topic: str) -> list[object]:
            return [
                SimpleNamespace(
                    qos_profile=SimpleNamespace(reliability=ReliabilityPolicy.RELIABLE)
                )
            ]

        def create_subscription(
            self,
            message_type: object,
            topic: str,
            callback: Callable[[object], None],
            subscription_qos: object,
        ) -> object:
            subscription = (message_type, topic, callback, subscription_qos)
            subscriptions.append(subscription)
            return subscription

        def destroy_subscription(self, _subscription: object) -> None:
            return None

        def destroy_node(self) -> None:
            return None

    rclpy = ModuleType("rclpy")
    rclpy.ok = lambda: state["initialized"] and not state["shutdown"]  # type: ignore[attr-defined]
    rclpy.init = lambda *, args=None: state.__setitem__("initialized", True)  # type: ignore[attr-defined]
    rclpy.shutdown = lambda: state.__setitem__("shutdown", True)  # type: ignore[attr-defined]
    rclpy.create_node = lambda _name: FakeNode()  # type: ignore[attr-defined]

    def spin_once(_node: object, *, timeout_sec: float) -> None:
        state["now"] += max(timeout_sec, 1.0)
        if subscriptions:
            subscriptions[0][2](message)

    rclpy.spin_once = spin_once  # type: ignore[attr-defined]
    qos = ModuleType("rclpy.qos")
    qos.ReliabilityPolicy = ReliabilityPolicy  # type: ignore[attr-defined]
    qos.HistoryPolicy = HistoryPolicy  # type: ignore[attr-defined]
    qos.DurabilityPolicy = DurabilityPolicy  # type: ignore[attr-defined]
    qos.QoSProfile = QoSProfile  # type: ignore[attr-defined]
    qos.qos_profile_sensor_data = object()  # type: ignore[attr-defined]
    sensor_msgs = ModuleType("sensor_msgs")
    sensor_msgs_msg = ModuleType("sensor_msgs.msg")
    sensor_msgs_msg.Image = type("Image", (), {})  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "rclpy", rclpy)
    monkeypatch.setitem(sys.modules, "rclpy.qos", qos)
    monkeypatch.setitem(sys.modules, "sensor_msgs", sensor_msgs)
    monkeypatch.setitem(sys.modules, "sensor_msgs.msg", sensor_msgs_msg)

    request = build_request(
        output=tmp_path / "capture",
        ros_topic="/tfg/orbital/color/image_raw",
        classes="ball",
        fps=1.0,
        duration_seconds=1.0,
        session_id="reliable-ros-capture",
    )
    report = capture_dataset(request)

    assert report["source"]["access"] == "subscribe_only"
    assert report["source"]["qos_reliability_requested"] == "auto"
    assert report["source"]["qos_reliability_resolved"] == "reliable"
    assert subscriptions[0][3].kwargs["reliability"] == ReliabilityPolicy.RELIABLE


def test_source_contains_no_ros_motion_or_download_capability() -> None:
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
    wrapper = WRAPPER.read_text(encoding="utf-8")

    assert "create_subscription" in called_attributes
    assert (
        not {"create_publisher", "create_client", "create_service"} & called_attributes
    )
    assert not any(
        module.startswith(("geometry_msgs", "nav2_msgs", "trajectory_msgs"))
        for module in imported_modules
    )
    assert "urlopen" not in source
    assert "requests" not in imported_modules
    assert "ros2 topic pub" not in wrapper
    assert "curl " not in wrapper
    assert "wget " not in wrapper


def test_operational_templates_are_safe_by_default() -> None:
    session = yaml.safe_load(
        (TEMPLATES / "capture_session.yaml").read_text(encoding="utf-8")
    )
    consent = yaml.safe_load(
        (TEMPLATES / "person_consent.yaml").read_text(encoding="utf-8")
    )
    coverage = (TEMPLATES / "coverage_by_class.csv").read_text(encoding="utf-8")

    assert session["governance"]["source_is_read_only"] is True
    assert session["governance"]["images_are_not_versioned"] is True
    assert "person" not in session["target_classes"]
    assert consent["explicit_consent"] is False
    assert consent["withdrawn"] is False
    assert "person" in coverage and "consent_required" in coverage
