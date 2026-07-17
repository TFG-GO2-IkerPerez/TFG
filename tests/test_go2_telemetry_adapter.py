from __future__ import annotations

import importlib
import json
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from go2_bridge.authority import (
    AuthorityKey,
    TelemetryAuthoritySigner,
    TelemetryAuthorityVerifier,
)
from go2_bridge.telemetry_adapter import (
    NANOSECONDS_PER_SECOND,
    UnitreeTelemetryAdapter,
    extract_normalized_odometry_sample,
    extract_source_stamp_ns,
)
from task_manager.live_motion_safety import LiveMotionSafetyState


NOW_NS = 100 * NANOSECONDS_PER_SECOND
FRESH_STAMP_NS = NOW_NS - 100_000_000


def _telemetry_verifier(key: AuthorityKey) -> TelemetryAuthorityVerifier:
    now = datetime.fromtimestamp(NOW_NS / NANOSECONDS_PER_SECOND, tz=timezone.utc)
    return TelemetryAuthorityVerifier(key, utc_clock=lambda: now)


def _stamp(value_ns: int = FRESH_STAMP_NS) -> SimpleNamespace:
    return SimpleNamespace(
        sec=value_ns // NANOSECONDS_PER_SECOND,
        nanosec=value_ns % NANOSECONDS_PER_SECOND,
    )


def _low_state(
    *,
    soc: object = 87,
    bms_status: object = 0,
    temperatures: list[object] | None = None,
    lost_by_motor: dict[int, object] | None = None,
    tick: object = 1234,
) -> SimpleNamespace:
    values = temperatures or [35 + index for index in range(12)]
    lost = lost_by_motor or {}
    return SimpleNamespace(
        bms_state=SimpleNamespace(soc=soc, status=bms_status),
        motor_state=[
            SimpleNamespace(temperature=value, lost=lost.get(index, 0))
            for index, value in enumerate(values)
        ],
        tick=tick,
    )


def _sport_state(
    *,
    mode: object = 1,
    error_code: object = 0,
    gait_type: object = 0,
    stamp_ns: int = FRESH_STAMP_NS,
) -> SimpleNamespace:
    return SimpleNamespace(
        stamp=_stamp(stamp_ns),
        mode=mode,
        error_code=error_code,
        gait_type=gait_type,
    )


def _vector(x: object = 0.0, y: object = 0.0, z: object = 0.0) -> SimpleNamespace:
    return SimpleNamespace(x=x, y=y, z=z)


def _odometry(
    x_m: object,
    y_m: object,
    *,
    stamp_ns: int = FRESH_STAMP_NS,
    frame_id: str = "odom",
    child_frame_id: str = "base_link",
    quaternion: tuple[object, object, object, object] = (0.0, 0.0, 0.0, 1.0),
    linear: tuple[object, object, object] = (0.0, 0.0, 0.0),
    angular: tuple[object, object, object] = (0.0, 0.0, 0.0),
    pose_covariance: list[object] | None = None,
    twist_covariance: list[object] | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        header=SimpleNamespace(stamp=_stamp(stamp_ns), frame_id=frame_id),
        child_frame_id=child_frame_id,
        pose=SimpleNamespace(
            pose=SimpleNamespace(
                position=_vector(x_m, y_m, 0.0),
                orientation=SimpleNamespace(
                    x=quaternion[0],
                    y=quaternion[1],
                    z=quaternion[2],
                    w=quaternion[3],
                ),
            ),
            covariance=[0.0] * 36 if pose_covariance is None else list(pose_covariance),
        ),
        twist=SimpleNamespace(
            twist=SimpleNamespace(
                linear=_vector(*linear),
                angular=_vector(*angular),
            ),
            covariance=(
                [0.0] * 36 if twist_covariance is None else list(twist_covariance)
            ),
        ),
    )


def _point_cloud(
    *,
    stamp_ns: int = FRESH_STAMP_NS,
    frame_id: str = "utlidar_lidar",
    fields: tuple[str, ...] = ("x", "y", "z", "intensity"),
    width: int = 2,
    point_step: int = 16,
) -> SimpleNamespace:
    row_step = width * point_step
    return SimpleNamespace(
        header=SimpleNamespace(stamp=_stamp(stamp_ns), frame_id=frame_id),
        height=1,
        width=width,
        fields=[
            SimpleNamespace(name=name, offset=index * 4, datatype=7, count=1)
            for index, name in enumerate(fields)
        ],
        point_step=point_step,
        row_step=row_step,
        data=bytes(row_step),
    )


def test_adapter_modules_import_without_ros_or_unitree_message_packages() -> None:
    node_module = importlib.import_module("go2_bridge.telemetry_adapter_node")

    assert callable(node_module.build_node_type)
    assert callable(node_module.main)


def test_extract_source_stamp_supports_ros_and_native_timespec_variants() -> None:
    ros_message = SimpleNamespace(header=SimpleNamespace(stamp=_stamp()))
    native_message = SimpleNamespace(stamp=SimpleNamespace(tv_sec=12, tv_nsec=345))

    assert extract_source_stamp_ns(ros_message) == (FRESH_STAMP_NS, "present")
    assert extract_source_stamp_ns(native_message) == (
        12 * NANOSECONDS_PER_SECOND + 345,
        "present",
    )
    assert extract_source_stamp_ns(SimpleNamespace()) == (None, "missing")
    assert extract_source_stamp_ns(
        SimpleNamespace(stamp=SimpleNamespace(sec=1, nanosec=NANOSECONDS_PER_SECOND))
    ) == (None, "invalid")


def test_low_state_maps_only_valid_health_fields_with_explicit_units() -> None:
    telemetry = UnitreeTelemetryAdapter().adapt_low_state(
        _low_state(), received_stamp_ns=NOW_NS
    )
    payload = telemetry.to_payload()

    assert telemetry.battery_soc == pytest.approx(0.87)
    assert telemetry.motor_temp_c == 46.0
    assert len(telemetry.motor_temperatures_c) == 12
    assert telemetry.source_tick == 1234
    assert telemetry.fault is False
    assert payload["source"] == "unitree_go/msg/LowState"
    assert payload["units"]["battery_soc"] == "ratio_0_to_1"
    assert payload["timing"]["source_stamp_ns"] is None
    assert payload["timing"]["received_stamp_ns"] == NOW_NS


def test_low_state_missing_or_invalid_fields_fail_closed_without_fabrication() -> None:
    telemetry = UnitreeTelemetryAdapter().adapt_low_state(SimpleNamespace())

    assert telemetry.battery_soc is None
    assert telemetry.motor_temp_c is None
    assert telemetry.motor_temperatures_c == ()
    assert telemetry.source_tick is None
    assert telemetry.fault is True
    assert set(telemetry.fault_reasons) == {
        "bms_state_missing",
        "motor_state_incomplete",
        "source_tick_invalid",
    }

    invalid = UnitreeTelemetryAdapter().adapt_low_state(
        _low_state(soc=255, temperatures=[math.nan] + [35] * 11)
    )
    assert invalid.battery_soc is None
    assert invalid.fault is True
    assert "battery_soc_invalid" in invalid.fault_reasons
    assert "motor_0_temperature_invalid" in invalid.fault_reasons


def test_low_state_bms_or_motor_loss_is_an_explicit_fault() -> None:
    telemetry = UnitreeTelemetryAdapter().adapt_low_state(
        _low_state(bms_status=2, lost_by_motor={4: 1})
    )

    assert telemetry.fault is True
    assert "bms_status_nonzero" in telemetry.fault_reasons
    assert "motor_4_communication_lost" in telemetry.fault_reasons


@pytest.mark.parametrize("sport_mode", [0, 1, 3])
def test_documented_motion_ready_sport_states_normalize_to_existing_gate(
    sport_mode: int,
) -> None:
    telemetry = UnitreeTelemetryAdapter().adapt_sport_mode_state(
        _sport_state(mode=sport_mode), received_stamp_ns=NOW_NS
    )

    assert telemetry.mode == "ai"
    assert telemetry.sport_mode == sport_mode
    assert telemetry.timing.source_freshness == "present"
    assert telemetry.timing.source_clock == "unitree_timespec_unknown_epoch"
    assert telemetry.fault is False


@pytest.mark.parametrize(
    ("message", "reason"),
    [
        (_sport_state(mode=5), "sport_mode_not_motion_ready"),
        (_sport_state(mode=99), "sport_mode_invalid"),
        (_sport_state(mode=1, error_code=7), "sport_error_code_nonzero"),
        (SimpleNamespace(), "source_stamp_missing"),
    ],
)
def test_unsafe_or_malformed_sport_state_never_claims_ai_mode(
    message: object, reason: str
) -> None:
    telemetry = UnitreeTelemetryAdapter().adapt_sport_mode_state(
        message, received_stamp_ns=NOW_NS
    )

    assert telemetry.mode is None
    assert telemetry.fault is True
    assert reason in telemetry.fault_reasons


def test_sport_source_timestamp_is_required_but_epoch_is_not_assumed() -> None:
    telemetry = UnitreeTelemetryAdapter().adapt_sport_mode_state(
        _sport_state(stamp_ns=12 * NANOSECONDS_PER_SECOND),
        received_stamp_ns=NOW_NS,
    )

    assert telemetry.mode == "ai"
    assert telemetry.fault is False
    assert telemetry.timing.source_age_s_at_receive is None
    assert telemetry.timing.source_freshness == "present"


def test_odometry_requires_complete_finite_spatial_contract() -> None:
    adapter = UnitreeTelemetryAdapter()
    valid = adapter.validate_odometry(_odometry(1.0, -2.0), received_stamp_ns=NOW_NS)

    assert valid.valid is True
    assert valid.frame_id == "odom"
    assert valid.child_frame_id == "base_link"
    assert valid.units["position"] == "meter"
    assert (
        adapter.validate_odometry(
            _odometry(math.nan, 0.0), received_stamp_ns=NOW_NS
        ).valid
        is False
    )
    assert (
        adapter.validate_odometry(
            _odometry(0.0, 0.0, quaternion=(0.0, 0.0, 0.0, 0.0)),
            received_stamp_ns=NOW_NS,
        ).valid
        is False
    )
    assert adapter.validate_odometry(SimpleNamespace()).valid is False


def test_extract_normalized_odometry_sample_is_closed_finite_and_yaw_normalized() -> (
    None
):
    yaw_rad = 0.6
    pose_covariance = [0.0] * 36
    twist_covariance = [0.0] * 36
    for index, value in zip((0, 7, 14, 21, 28, 35), (0.1, 0.2, 0.3, 0.4, 0.5, 0.6)):
        pose_covariance[index] = value
    for index, value in zip((0, 7, 14, 21, 28, 35), (1.1, 1.2, 1.3, 1.4, 1.5, 1.6)):
        twist_covariance[index] = value

    sample = extract_normalized_odometry_sample(
        _odometry(
            1.25,
            -0.75,
            quaternion=(0.0, 0.0, math.sin(yaw_rad / 2.0), math.cos(yaw_rad / 2.0)),
            linear=(0.8, -0.1, 4.2),
            angular=(9.0, 3.0, 0.25),
            pose_covariance=pose_covariance,
            twist_covariance=twist_covariance,
        )
    ).to_payload()

    assert sample == {
        "source_stamp_ns": FRESH_STAMP_NS,
        "frame_id": "odom",
        "child_frame_id": "base_link",
        "x_m": 1.25,
        "y_m": -0.75,
        "quaternion_xyzw": [
            0.0,
            0.0,
            pytest.approx(math.sin(yaw_rad / 2.0)),
            pytest.approx(math.cos(yaw_rad / 2.0)),
        ],
        "yaw_rad": pytest.approx(yaw_rad),
        "linear_x_m_s": 0.8,
        "linear_y_m_s": -0.1,
        "angular_z_rad_s": 0.25,
        "pose_covariance_diagonal": [0.1, 0.2, 0.3, 0.4, 0.5, 0.6],
        "twist_covariance_diagonal": [1.1, 1.2, 1.3, 1.4, 1.5, 1.6],
    }


def test_extract_normalized_odometry_sample_rejects_invalid_sample_fields() -> None:
    with pytest.raises(ValueError, match="linear_y_m_s_invalid"):
        extract_normalized_odometry_sample(
            _odometry(0.0, 0.0, linear=(0.1, math.nan, 0.0))
        )

    with pytest.raises(ValueError, match="pose_covariance_invalid"):
        extract_normalized_odometry_sample(
            _odometry(0.0, 0.0, pose_covariance=[0.0] * 35)
        )


def test_point_cloud_requires_xyz_layout_frame_data_and_fresh_stamp() -> None:
    adapter = UnitreeTelemetryAdapter()
    valid = adapter.validate_point_cloud(_point_cloud(), received_stamp_ns=NOW_NS)

    assert valid.valid is True
    assert valid.frame_id == "utlidar_lidar"
    assert valid.units["coordinates"] == "meter"
    assert (
        adapter.validate_point_cloud(
            _point_cloud(fields=("x", "y")), received_stamp_ns=NOW_NS
        ).valid
        is False
    )
    stale = adapter.validate_point_cloud(
        _point_cloud(stamp_ns=NOW_NS - 2 * NANOSECONDS_PER_SECOND),
        received_stamp_ns=NOW_NS,
    )
    assert stale.valid is False
    assert "source_stamp_stale" in stale.reasons


@dataclass
class _FakeString:
    data: str


class _FakePublisher:
    def __init__(self, qos: object) -> None:
        self.qos = qos
        self.messages: list[object] = []

    def publish(self, message: object) -> None:
        self.messages.append(message)


class _FakeLogger:
    def __init__(self) -> None:
        self.warnings: list[str] = []

    def info(self, _message: str) -> None:
        return None

    def warning(self, message: str) -> None:
        self.warnings.append(message)


def _fake_bindings(
    *,
    now_ns: list[int],
    low_state_type: type | None = SimpleNamespace,
    sport_mode_state_type: type | None = SimpleNamespace,
) -> tuple[object, type]:
    node_module = importlib.import_module("go2_bridge.telemetry_adapter_node")
    sensor_qos = object()
    state_qos = object()

    class FakeNode:
        def __init__(self, _name: str) -> None:
            self.parameters: dict[str, object] = {}
            self.publishers: dict[str, _FakePublisher] = {}
            self.subscriptions: dict[str, object] = {}
            self.subscription_qos: dict[str, object] = {}
            self._subscriptions: list[object] = []
            self.timers: list[tuple[float, object]] = []
            self.logger = _FakeLogger()

        def declare_parameter(self, name: str, default: object) -> None:
            self.parameters[name] = default

        def get_parameter(self, name: str) -> SimpleNamespace:
            return SimpleNamespace(value=self.parameters[name])

        def create_publisher(
            self, _message_type: type, topic: str, qos: object
        ) -> _FakePublisher:
            publisher = _FakePublisher(qos)
            self.publishers[topic] = publisher
            return publisher

        def create_subscription(
            self,
            _message_type: type,
            topic: str,
            callback: object,
            qos: object,
        ) -> object:
            self.subscriptions[topic] = callback
            self.subscription_qos[topic] = qos
            self._subscriptions.append(callback)
            return callback

        def destroy_node(self) -> bool:
            destroyed: set[int] = set()
            while self._subscriptions:
                subscription = self._subscriptions.pop(0)
                identity = id(subscription)
                if identity in destroyed:
                    raise ValueError("subscription destroyed twice")
                destroyed.add(identity)
            return True

        def create_timer(self, period: float, callback: object) -> object:
            timer = (period, callback)
            self.timers.append(timer)
            return timer

        def get_clock(self) -> SimpleNamespace:
            return SimpleNamespace(now=lambda: SimpleNamespace(nanoseconds=now_ns[0]))

        def get_logger(self) -> _FakeLogger:
            return self.logger

    bindings = node_module._RosBindings(
        rclpy=SimpleNamespace(),
        node_type=FakeNode,
        sensor_qos=sensor_qos,
        state_qos=state_qos,
        string_type=_FakeString,
        odometry_type=SimpleNamespace,
        point_cloud_type=SimpleNamespace,
        low_state_type=low_state_type,
        sport_mode_state_type=sport_mode_state_type,
    )
    return bindings, node_module.build_node_type


def test_ros_node_wiring_is_read_only_fail_closed_and_uses_realistic_qos() -> None:
    now_ns = [NOW_NS]
    monotonic = [10 * NANOSECONDS_PER_SECOND]
    bindings, build_node_type = _fake_bindings(now_ns=now_ns)
    node = build_node_type(bindings, monotonic_ns=lambda: monotonic[0])()

    assert set(node.subscriptions) == {
        "/lowstate",
        "/sportmodestate",
        "/utlidar/robot_odom",
        "/utlidar/cloud",
    }
    assert set(node.publishers) == {
        "/tfg/go2/health",
        "/tfg/go2/motion_mode",
        "/tfg/go2/odom",
        "/tfg/go2/cloud",
        "/tfg/go2/telemetry_status",
    }
    assert all(
        "cmd" not in topic and "request" not in topic for topic in node.publishers
    )
    assert all(qos is bindings.sensor_qos for qos in node.subscription_qos.values())
    assert node.publishers["/tfg/go2/odom"].qos is bindings.sensor_qos
    assert node.publishers["/tfg/go2/cloud"].qos is bindings.sensor_qos
    assert node.publishers["/tfg/go2/health"].qos is bindings.state_qos
    assert len(node._subscriptions) == 4
    assert len({id(subscription) for subscription in node._subscriptions}) == 4
    assert len(node._source_subscriptions) == 4

    node.subscriptions["/lowstate"](SimpleNamespace())
    health_message = node.publishers["/tfg/go2/health"].messages[-1]
    assert json.loads(health_message.data)["fault"] is True

    node.subscriptions["/lowstate"](_low_state())
    node.subscriptions["/sportmodestate"](_sport_state())
    stale_odom = _odometry(0.0, 0.0, stamp_ns=NOW_NS - 2 * NANOSECONDS_PER_SECOND)
    node.subscriptions["/utlidar/robot_odom"](stale_odom)
    assert node.publishers["/tfg/go2/odom"].messages == []
    valid_odom = _odometry(0.0, 0.0)
    node.subscriptions["/utlidar/robot_odom"](valid_odom)
    assert node.publishers["/tfg/go2/odom"].messages == [valid_odom]

    invalid_cloud = _point_cloud(fields=("x", "y"))
    node.subscriptions["/utlidar/cloud"](invalid_cloud)
    assert node.publishers["/tfg/go2/cloud"].messages == []
    valid_cloud = _point_cloud()
    node.subscriptions["/utlidar/cloud"](valid_cloud)
    assert node.publishers["/tfg/go2/cloud"].messages == [valid_cloud]

    node.timers[0][1]()
    status = json.loads(node.publishers["/tfg/go2/telemetry_status"].messages[-1].data)
    assert status["motion_safety_inputs_ready"] is True
    assert status["read_only"] is True
    assert status["control_capable"] is False
    assert status["sources"]["odometry"]["frame_id"] == "odom"
    assert status["sources"]["point_cloud"]["units"]["coordinates"] == "meter"
    assert status["safety_snapshot"] == {
        "health": {
            "battery_soc": 0.87,
            "motor_temp_c": 46.0,
            "fault": False,
        },
        "motion_mode": {"mode": "ai", "fault": False},
    }
    assert status["source_manifest"]["low_state"] == {
        "topic": "/lowstate",
        "message_type": "unitree_go/msg/LowState",
        "ready": True,
        "receive_freshness": "fresh",
        "source_freshness": "fresh",
    }
    assert node.destroy_node() is True


def test_telemetry_status_can_be_authenticated_without_granting_control() -> None:
    now_ns = [NOW_NS]
    bindings, build_node_type = _fake_bindings(now_ns=now_ns)
    key = AuthorityKey("telemetry-test", "1", b"T" * 32)
    signer = TelemetryAuthoritySigner(
        key,
        nonce_factory=lambda: "telemetry-test-nonce",
    )
    node = build_node_type(
        bindings,
        monotonic_ns=lambda: 10 * NANOSECONDS_PER_SECOND,
        telemetry_signer=signer,
    )()

    status = json.loads(node.publishers["/tfg/go2/telemetry_status"].messages[-1].data)
    identity = _telemetry_verifier(key).verify(status)

    assert identity["producer_id"] == "go2-telemetry-adapter"
    assert status["authority_ready"] is True
    assert status["read_only"] is True
    assert status["control_capable"] is False


def test_signed_telemetry_status_attests_odometry_sample_and_clears_after_invalid() -> (
    None
):
    now_ns = [NOW_NS]
    monotonic = [10 * NANOSECONDS_PER_SECOND]
    bindings, build_node_type = _fake_bindings(now_ns=now_ns)
    key = AuthorityKey("telemetry-test", "1", b"T" * 32)
    signer = TelemetryAuthoritySigner(
        key,
        nonce_factory=lambda: "telemetry-sample-nonce",
    )
    node = build_node_type(
        bindings,
        monotonic_ns=lambda: monotonic[0],
        telemetry_signer=signer,
    )()

    node.subscriptions["/lowstate"](_low_state())
    node.subscriptions["/sportmodestate"](_sport_state())
    node.subscriptions["/utlidar/cloud"](_point_cloud())
    node.subscriptions["/utlidar/robot_odom"](
        _odometry(
            1.0,
            -2.0,
            quaternion=(0.0, 0.0, math.sin(0.3), math.cos(0.3)),
            linear=(0.4, -0.2, 0.0),
            angular=(0.0, 0.0, 0.15),
        )
    )

    node.timers[0][1]()
    signed_status = json.loads(
        node.publishers["/tfg/go2/telemetry_status"].messages[-1].data
    )
    _telemetry_verifier(key).verify(signed_status)

    assert signed_status["odometry_sample"] == {
        "source_stamp_ns": FRESH_STAMP_NS,
        "frame_id": "odom",
        "child_frame_id": "base_link",
        "x_m": 1.0,
        "y_m": -2.0,
        "quaternion_xyzw": [
            0.0,
            0.0,
            pytest.approx(math.sin(0.3)),
            pytest.approx(math.cos(0.3)),
        ],
        "yaw_rad": pytest.approx(0.6),
        "linear_x_m_s": 0.4,
        "linear_y_m_s": -0.2,
        "angular_z_rad_s": 0.15,
        "pose_covariance_diagonal": [0.0] * 6,
        "twist_covariance_diagonal": [0.0] * 6,
    }

    node.subscriptions["/utlidar/robot_odom"](_odometry(math.nan, 0.0))
    now_ns[0] += 1
    monotonic[0] += 1
    node.timers[0][1]()
    cleared_status = json.loads(
        node.publishers["/tfg/go2/telemetry_status"].messages[-1].data
    )
    _telemetry_verifier(key).verify(cleared_status)

    assert "odometry_sample" not in cleared_status


def test_receive_and_vendor_tick_freshness_are_tracked_independently() -> None:
    now_ns = [NOW_NS]
    monotonic = [10 * NANOSECONDS_PER_SECOND]
    bindings, build_node_type = _fake_bindings(now_ns=now_ns)
    node = build_node_type(bindings, monotonic_ns=lambda: monotonic[0])()

    node.subscriptions["/lowstate"](_low_state(tick=42))
    monotonic[0] += int(1.5 * NANOSECONDS_PER_SECOND)
    now_ns[0] += int(1.5 * NANOSECONDS_PER_SECOND)
    node.subscriptions["/lowstate"](_low_state(tick=42))
    node.timers[0][1]()
    status = json.loads(node.publishers["/tfg/go2/telemetry_status"].messages[-1].data)
    low_state = status["sources"]["low_state"]
    health = json.loads(node.publishers["/tfg/go2/health"].messages[-1].data)

    assert low_state["receive"]["freshness"] == "fresh"
    assert low_state["source"]["freshness"] == "stale"
    assert low_state["ready"] is False
    assert health["fault"] is True
    assert "source_tick_stale" in health["fault_reasons"]


def test_repeated_unitree_timespec_fails_closed_without_assuming_clock_epoch() -> None:
    now_ns = [NOW_NS]
    monotonic = [10 * NANOSECONDS_PER_SECOND]
    bindings, build_node_type = _fake_bindings(now_ns=now_ns)
    node = build_node_type(bindings, monotonic_ns=lambda: monotonic[0])()
    vendor_stamp_ns = 12 * NANOSECONDS_PER_SECOND

    node.subscriptions["/sportmodestate"](_sport_state(stamp_ns=vendor_stamp_ns))
    monotonic[0] += int(2.5 * NANOSECONDS_PER_SECOND)
    now_ns[0] += int(2.5 * NANOSECONDS_PER_SECOND)
    node.subscriptions["/sportmodestate"](_sport_state(stamp_ns=vendor_stamp_ns))
    node.timers[0][1]()
    status = json.loads(node.publishers["/tfg/go2/telemetry_status"].messages[-1].data)
    motion = json.loads(node.publishers["/tfg/go2/motion_mode"].messages[-1].data)

    assert status["sources"]["sport_mode"]["receive"]["freshness"] == "fresh"
    assert status["sources"]["sport_mode"]["source"]["freshness"] == "stale"
    assert motion["mode"] is None
    assert motion["fault"] is True
    assert "source_stamp_not_advancing" in motion["fault_reasons"]


def test_missing_unitree_message_classes_degrade_without_losing_spatial_inputs() -> (
    None
):
    now_ns = [NOW_NS]
    bindings, build_node_type = _fake_bindings(
        now_ns=now_ns,
        low_state_type=None,
        sport_mode_state_type=None,
    )
    node = build_node_type(bindings, monotonic_ns=lambda: 1)()

    assert set(node.subscriptions) == {"/utlidar/robot_odom", "/utlidar/cloud"}
    status = json.loads(node.publishers["/tfg/go2/telemetry_status"].messages[-1].data)
    assert status["sources"]["low_state"]["supported"] is False
    assert status["sources"]["sport_mode"]["supported"] is False
    assert status["motion_safety_inputs_ready"] is False
    assert len(node.logger.warnings) == 2


def test_normalized_payloads_feed_live_motion_safety_and_faults_block() -> None:
    adapter = UnitreeTelemetryAdapter()
    state = LiveMotionSafetyState(clock=lambda: 10.0)
    health = adapter.adapt_low_state(_low_state()).to_payload()
    motion_mode = adapter.adapt_sport_mode_state(_sport_state()).to_payload()

    state.update_scan(
        [2.0] * 181,
        angle_min=-math.pi / 2,
        angle_increment=math.pi / 180,
        range_min=0.2,
        range_max=8.0,
    )
    state.update_odom(x_m=0.0, y_m=0.0)
    state.update_health(
        battery_soc=health["battery_soc"],
        motor_temp_c=health["motor_temp_c"],
        fault=bool(health["fault"]),
    )
    state.update_motion_mode(motion_mode["mode"])
    assert state.readiness(target_mode="HARDWARE_MICRO_LAB")["movement_allowed"]

    failed = adapter.adapt_low_state(_low_state(lost_by_motor={0: 1})).to_payload()
    state.update_health(
        battery_soc=failed["battery_soc"],
        motor_temp_c=failed["motor_temp_c"],
        fault=bool(failed["fault"]),
    )
    blocked = state.readiness(target_mode="HARDWARE_MICRO_LAB")
    assert blocked["movement_allowed"] is False
    assert "robot_health" in blocked["blocking_reasons"]


def test_launch_projects_only_the_validated_canonical_cloud() -> None:
    launch_path = (
        Path(__file__).parents[1]
        / "ros2_ws/src/bridges/go2_bridge/launch/go2_telemetry_adapter.launch.py"
    )
    source = launch_path.read_text(encoding="utf-8")

    assert (
        'DeclareLaunchArgument("cloud_source_topic", default_value="/utlidar/cloud")'
        in source
    )
    assert (
        'DeclareLaunchArgument("cloud_topic", default_value="/tfg/go2/cloud")' in source
    )
    assert '("cloud_in", LaunchConfiguration("cloud_topic"))' in source
    assert "command" not in source.lower()
