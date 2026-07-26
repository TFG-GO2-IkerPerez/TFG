from __future__ import annotations

import json
import math
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
import sim_world_generator as swg
from mock_hw import turtlebot_sim_adapter as sim_adapter


REPO_ROOT = Path(__file__).resolve().parents[1]
WORLD = REPO_ROOT / "config/gazebo/tfg_semantic_lab.world"
RUNNER = REPO_ROOT / "scripts/run_voice_nav2_demo.sh"


def test_world_exposes_gazebo_state_under_simulation_namespace() -> None:
    root = ET.parse(WORLD)
    plugin = root.find("./world/plugin[@name='gazebo_ros_state']")

    assert plugin is not None
    assert plugin.attrib["filename"] == "libgazebo_ros_state.so"
    assert plugin.findtext("ros/namespace") == "/tfg/sim"


def test_world_exposes_fixed_orbital_camera_as_primary_simulation_view() -> None:
    root = ET.parse(WORLD)
    model = root.find("./world/model[@name='tfg_orbital_camera']")

    assert model is not None
    assert model.findtext("static") == "true"
    sensor = model.find("link/sensor[@name='orbital']")
    assert sensor is not None
    assert sensor.attrib["type"] == "camera"
    assert sensor.findtext("update_rate") == "10"
    plugin = sensor.find("plugin[@name='tfg_orbital_camera_driver']")
    assert plugin is not None
    assert plugin.attrib["filename"] == "libgazebo_ros_camera.so"
    assert plugin.findtext("ros/namespace") == "/tfg/sim"
    assert plugin.findtext("camera_name") == "orbital"
    assert plugin.findtext("frame_name") == "tfg_orbital_camera_optical_frame"


def test_generator_writes_stable_kinematic_object_sdfs_and_removes_stale_files(
    tmp_path: Path,
) -> None:
    objects_dir = tmp_path / "objects"
    stale = objects_dir / "tfg_object_stale.sdf"
    objects_dir.mkdir()
    stale.write_text("stale\n", encoding="utf-8")

    paths = swg.write_interactable_sdfs(objects_dir, scenario="lab_interaction")

    assert not stale.exists()
    manifest = json.loads((objects_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema"] == "tfg.simulation.object-manifest.v1"
    assert manifest["scenario"] == "lab_interaction"
    assert {item["object_class"] for item in manifest["assets"]} == {
        "ball",
        "bottle",
        "box",
        "button",
    }
    assert all(item["mesh"] is False for item in manifest["assets"])
    assert [path.name for path in paths] == sorted(path.name for path in paths)
    assert all(path.name.startswith("tfg_object_") for path in paths)
    for path in paths:
        model = ET.parse(path).getroot().find("model")
        assert model is not None
        assert model.attrib["name"] == path.stem
        assert model.findtext("static") == "false"
        assert model.findtext("link/kinematic") == "true"
        assert model.findtext("link/gravity") == "false"


def test_runner_generates_and_fails_closed_for_every_required_object_spawn() -> None:
    content = RUNNER.read_text(encoding="utf-8")

    assert 'semantic_objects_dir="$scenario_dir/objects"' in content
    assert '--objects-dir "$semantic_objects_dir"' in content
    assert 'find "$semantic_objects_dir"' in content
    assert "spawn_semantic_scene" in content
    assert 'spawn_semantic_props "tfg_demo_stations" "$semantic_props"' in content
    assert (
        'spawn_semantic_props "$entity_name" "$semantic_objects_dir/$object_sdf"'
        in content
    )
    assert 'wait_for_ros_service "/tfg/sim/set_entity_state" 40' in content
    assert 'wait_for_ros_service "/tfg/sim/get_entity_state" 40' in content
    assert "Gazebo no pudo insertar entidad requerida: $entity_name" in content
    assert "RViz seguira mostrando la escena" not in content


def test_button_press_moves_the_independent_gazebo_plunger(monkeypatch) -> None:
    class FakePose:
        def __init__(self) -> None:
            self.position = type("Position", (), {"x": 0.0, "y": 0.0, "z": 0.0})()
            self.orientation = type(
                "Orientation", (), {"x": 0.0, "y": 0.0, "z": 0.0, "w": 0.0}
            )()

    class FakeState:
        def __init__(self) -> None:
            self.name = ""
            self.reference_frame = ""
            self.pose = FakePose()

    class FakeSetEntityState:
        class Request:
            def __init__(self) -> None:
                self.state = FakeState()

    monkeypatch.setattr(
        sim_adapter, "SetEntityState", FakeSetEntityState, raising=False
    )

    class PendingCall:
        def add_done_callback(self, callback) -> None:  # noqa: ANN001
            self.callback = callback

    class GazeboClient:
        def __init__(self) -> None:
            self.requests = []

        @staticmethod
        def service_is_ready() -> bool:
            return True

        def call_async(self, request):  # noqa: ANN001, ANN201
            self.requests.append(request)
            return PendingCall()

    adapter = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    adapter.gazebo_state_client = GazeboClient()
    button = dict(swg.INTERACTABLE_OBJECTS["button_red"])
    adapter.visible_interactable_objects = {"button_red": button}
    adapter.object_runtime = {
        "button_red": {
            "x_m": button["x_m"],
            "y_m": button["y_m"],
            "yaw_deg": button["yaw_deg"],
            "z_offset_m": 0.0,
        }
    }
    adapter.button_depression_m = 0.031

    adapter._sync_gazebo_button_plunger("button_red")

    request = adapter.gazebo_state_client.requests[0]
    assert request.state.name == "tfg_object_button_red_plunger"
    assert request.state.reference_frame == "world"
    # The plunger model already embeds the button's world pose in its SDF.
    # SetEntityState therefore receives only the local press displacement.
    # Sending the button world pose here makes the independent plunger jump
    # away from the panel or disappear entirely.
    offset_x = request.state.pose.position.x
    offset_y = request.state.pose.position.y
    yaw = math.radians(float(button["yaw_deg"]))
    tangent_x, tangent_y = math.cos(yaw), math.sin(yaw)
    assert math.hypot(offset_x, offset_y) == pytest.approx(0.031)
    assert offset_x * tangent_x + offset_y * tangent_y == pytest.approx(0.0)
    assert request.state.pose.position.z == pytest.approx(0.0)
    assert request.state.pose.orientation.x == pytest.approx(0.0)
    assert request.state.pose.orientation.y == pytest.approx(0.0)
    assert request.state.pose.orientation.z == pytest.approx(0.0)
    assert request.state.pose.orientation.w == pytest.approx(1.0)


def test_set_entity_success_alone_never_confirms_interaction_effect() -> None:
    class Future:
        def __init__(self, success: bool) -> None:
            self.response = type(
                "Response",
                (),
                # Exact Humble SetEntityState response shape: no status_message.
                {"success": success},
            )()

        def result(self):  # noqa: ANN201
            return self.response

    adapter = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    adapter.gazebo_entity_updates = {}
    adapter.gazebo_readback_client = type(
        "ReadbackUnavailable",
        (),
        {"service_is_ready": staticmethod(lambda: False)},
    )()
    adapter.interaction_animation = {
        "action": "press_button",
        "object_key": "button_red",
        "generation": 3,
        "requires_gazebo_effect": True,
        "gazebo_effect_target": "button_red_plunger",
        "gazebo_effect_min_m": 0.02,
        "gazebo_effect_confirmations": 0,
        "gazebo_effect_confirmed": False,
    }

    for sequence, success in enumerate((False, True, True), start=1):
        adapter._record_gazebo_update(
            "button_red_plunger",
            Future(success),
            effect_context={
                "generation": 3,
                "sequence": sequence,
                "expected_pose": (0.03, 0.0, 0.0),
                "origin_pose": (0.0, 0.0, 0.0),
            },
        )

    assert adapter.interaction_animation["gazebo_effect_confirmations"] == 0
    assert adapter.interaction_animation["gazebo_effect_confirmed"] is False
    assert adapter.gazebo_entity_updates["last_success"] is True
    assert adapter.gazebo_entity_updates["last_message"] == (
        "Estado solicitado; falta la lectura autoritativa de Gazebo."
    )
