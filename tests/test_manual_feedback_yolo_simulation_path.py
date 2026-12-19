from __future__ import annotations

import ast
import hashlib
import json
import os
import signal
import subprocess
import time
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "scripts" / "run_voice_nav2_demo.sh"
STOPPER = ROOT / "scripts" / "stop_voice_nav2_demo.sh"
WORLD = ROOT / "config" / "gazebo" / "tfg_semantic_lab.world"
CONFIG = ROOT / "config" / "perception" / "yolo26_sim_observer.yaml"
CONTRACT = ROOT / "config" / "perception" / "yolo26_sim_observer_contract.json"
LAUNCH = (
    ROOT
    / "ros2_ws"
    / "src"
    / "bridges"
    / "perception_bridge"
    / "launch"
    / "perception_bridge.launch.py"
)


def _load_ros_string(raw: str) -> dict[str, Any]:
    normalized = "\n".join(
        line for line in raw.splitlines() if line.strip() != "---"
    ).strip()
    try:
        payload: Any = json.loads(normalized)
    except json.JSONDecodeError:
        payload = ast.literal_eval(normalized)
        if isinstance(payload, str):
            payload = json.loads(payload)
    assert isinstance(payload, dict)
    return payload


def _ros_command(
    command: str,
    *,
    env: dict[str, str],
    timeout: float,
    check: bool = False,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "bash",
            "-lc",
            f"source {ROOT / 'scripts/source_ros_env.sh'} >/dev/null 2>&1; {command}",
        ],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=timeout,
        check=check,
    )


def _wait_for_topic_sample(
    topic: str,
    *,
    env: dict[str, str],
    timeout: float,
) -> str:
    deadline = time.monotonic() + timeout
    last_error = ""
    while time.monotonic() < deadline:
        result = _ros_command(
            "timeout --kill-after=1s 5s ros2 topic echo --once "
            f"--full-length --field data {topic} std_msgs/msg/String",
            env=env,
            timeout=8,
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout
        last_error = result.stderr
        time.sleep(0.5)
    raise AssertionError(f"No sample on {topic}: {last_error}")


def _terminate_group(process: subprocess.Popen[str] | None) -> None:
    if process is None or process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        process.wait(timeout=8)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=5)


def test_world_camera_contract_matches_the_observer_topics() -> None:
    root = ET.parse(WORLD)
    sensor = root.find(
        "./world/model[@name='tfg_orbital_camera']/link/" "sensor[@name='orbital']"
    )
    assert sensor is not None
    plugin = sensor.find("plugin[@name='tfg_orbital_camera_driver']")
    assert plugin is not None
    assert plugin.findtext("ros/namespace") == "/tfg/sim"
    assert plugin.findtext("camera_name") == "orbital"
    assert plugin.findtext("frame_name") == "tfg_orbital_camera_optical_frame"
    assert sensor.findtext("camera/image/width") == "960"
    assert sensor.findtext("camera/image/height") == "720"
    assert float(sensor.findtext("camera/horizontal_fov", "0")) == pytest.approx(1.40)


def test_simulation_observer_is_explicitly_2d_and_non_authoritative() -> None:
    params = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))["/**"][
        "ros__parameters"
    ]
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))

    assert params["deployment_profile"] == "SIMULATION"
    assert params["backend"] == "yolo26"
    assert params["topics"]["image"] == "/tfg/sim/orbital/image_raw"
    assert params["topics"]["camera_info"] == "/tfg/sim/orbital/camera_info"
    assert params["topics"]["depth"].endswith("/depth_unavailable")
    assert params["depth_aligned_to_color"] is False
    assert params["lidar"]["enabled"] is False
    assert params["lidar"]["calibration_validated"] is False
    assert params["camera"]["calibration_manifest"] == ""
    assert params["camera"]["alias"] == "yolo_inference_sim_orbital"
    assert params["yolo26"]["model"] == "yoloe26s_lab"
    assert params["visualization"]["annotated_enabled"] is True

    assert contract["identity"] == "yolo_inference"
    assert contract["mode"] == "real_gazebo_frames_2d_diagnostic"
    assert contract["authority"]["geometry"] == (
        "simulated_orbital_camera_ground_truth"
    )
    assert contract["authority"]["movement_authorization"] == "none"
    assert contract["outputs"]["annotated_image_topic"].endswith("/annotated")
    assert contract["fallback"]["label"] == "catalog_geometry_fallback"
    assert "approach_goal" in contract["reconciliation"]["forbidden_fields"]


def test_launch_can_isolate_yolo_outputs_from_the_catalog() -> None:
    content = LAUNCH.read_text(encoding="utf-8")

    assert 'LaunchConfiguration("node_name")' in content
    assert 'LaunchConfiguration("inventory_output_topic")' in content
    assert 'LaunchConfiguration("health_output_topic")' in content
    assert 'LaunchConfiguration("annotated_output_topic")' in content
    assert "name=node_name" in content
    assert '("/tfg/perception/detections", inventory_output_topic)' in content
    assert '("/tfg/perception/health", health_output_topic)' in content
    assert '("/tfg/perception/annotated", annotated_output_topic)' in content


def test_stack_starts_and_stops_the_real_yolo_observer_without_downloads() -> None:
    runner = RUNNER.read_text(encoding="utf-8")
    stopper = STOPPER.read_text(encoding="utf-8")

    assert 'yolo_observer_mode="${TFG_SIM_YOLO_OBSERVER:-auto}"' in runner
    assert 'start_background YOLO_SIM_PID "$log_dir/yolo_inference.log"' in runner
    assert 'image_topic:="$yolo_observer_image_topic"' in runner
    assert "node_name:=yolo_inference" in runner
    assert 'inventory_output_topic:="$yolo_observer_inventory_topic"' in runner
    assert 'health_output_topic:="$yolo_observer_health_topic"' in runner
    assert 'annotated_output_topic:="$yolo_observer_annotated_topic"' in runner
    assert 'LIBGL_ALWAYS_SOFTWARE="${TFG_GAZEBO_SERVER_SOFTWARE_RENDERING:-1}"' in (
        runner
    )
    assert "wait_for_yolo_inference_health" in runner
    assert "write_yolo_observer_evidence" in runner
    assert "catalog_geometry_fallback" in runner
    assert runner.index("start_yolo_observer") < runner.index(
        'echo "[PASS] Demo lista"'
    )
    assert "prepare_yolo26_perception.sh" not in runner
    assert "pip install" not in runner
    observer_function = runner[
        runner.index("start_yolo_observer()") : runner.index("build_gateway_image()")
    ]
    assert "curl " not in observer_function

    assert "YOLO_SIM_PID)" in stopper
    assert "yolo26_perception_node.*__node:=yolo_inference" in stopper


def test_observer_fallback_is_explicit_and_never_claims_inference_ready() -> None:
    runner = RUNNER.read_text(encoding="utf-8")
    fallback = runner[
        runner.index("write_yolo_fallback_evidence()") : runner.index(
            "wait_for_yolo_inference_health()"
        )
    ]
    failure_handler = runner[
        runner.index("handle_yolo_observer_failure()") : runner.index(
            "start_yolo_observer()"
        )
    ]

    assert '"observer_ready": False' in fallback
    assert '"ok": False' in fallback
    assert '"active": True' in fallback
    assert '"label": "catalog_geometry_fallback"' in fallback
    assert "ready_2d" not in fallback
    assert 'yolo_observer_status="catalog_fallback"' in failure_handler
    assert "stop_yolo_observer_process" in failure_handler


@pytest.mark.skipif(
    os.environ.get("TFG_RUN_GAZEBO_YOLO_SMOKE") != "1",
    reason="Smoke real opt-in: requiere Gazebo, CUDA/CPU YOLO y pesos preparados.",
)
def test_real_gazebo_frame_reaches_real_yolo_as_2d_only(tmp_path: Path) -> None:
    venv = ROOT / ".deps" / "perception-venv"
    prompted = ROOT / ".deps" / "perception" / "yoloe-26s-seg-lab-prompts.pt"
    weights = (
        prompted if prompted.is_file() else ROOT / ".deps" / "perception" / "yolo26n.pt"
    )
    model_profile = "yoloe26s_lab" if weights == prompted else "yolo26n"
    assert (venv / "bin" / "python").is_file()
    assert weights.is_file()
    site_result = subprocess.run(
        [
            str(venv / "bin" / "python"),
            "-c",
            "import site; print(site.getsitepackages()[0])",
        ],
        text=True,
        capture_output=True,
        check=True,
        timeout=10,
    )
    site_dir = site_result.stdout.strip()
    domain = str(170 + (os.getpid() % 40))
    env = os.environ.copy()
    env.update(
        {
            "ROS_LOCALHOST_ONLY": "1",
            "ROS_DOMAIN_ID": domain,
            "TFG_REPO_ROOT": str(ROOT),
            "GAZEBO_MODEL_DATABASE_URI": "",
        }
    )
    gazebo_log = (tmp_path / "gazebo.log").open("w", encoding="utf-8")
    observer_log = (tmp_path / "observer.log").open("w", encoding="utf-8")
    gazebo: subprocess.Popen[str] | None = None
    observer: subprocess.Popen[str] | None = None
    try:
        gazebo = subprocess.Popen(
            [
                "bash",
                "-lc",
                "source scripts/source_ros_env.sh >/dev/null 2>&1; "
                "export LIBGL_ALWAYS_SOFTWARE=1; "
                "exec gzserver --verbose -s libgazebo_ros_init.so "
                "-s libgazebo_ros_factory.so "
                "config/gazebo/tfg_semantic_lab.world",
            ],
            cwd=ROOT,
            env=env,
            text=True,
            stdout=gazebo_log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        unpause = _ros_command(
            "timeout --kill-after=1s 20s ros2 service call "
            "/unpause_physics std_srvs/srv/Empty '{}'",
            env=env,
            timeout=25,
        )
        assert unpause.returncode == 0, unpause.stderr
        for entity, model_path in (
            (
                "smoke_ball_orange",
                ROOT / "config/gazebo/tfg_objects/tfg_object_ball_orange.sdf",
            ),
            (
                "smoke_bottle_green",
                ROOT / "config/gazebo/tfg_objects/tfg_object_bottle_green.sdf",
            ),
        ):
            spawned = _ros_command(
                "timeout --kill-after=1s 20s ros2 run gazebo_ros spawn_entity.py "
                f"-entity {entity} -file {model_path}",
                env=env,
                timeout=25,
            )
            assert spawned.returncode == 0, spawned.stderr
        image = _ros_command(
            "timeout --kill-after=1s 40s ros2 topic echo --once "
            "/tfg/sim/orbital/image_raw sensor_msgs/msg/Image "
            "--field header.frame_id",
            env=env,
            timeout=45,
        )
        assert image.returncode == 0, image.stderr
        assert "tfg_orbital_camera_optical_frame" in image.stdout

        observer_env = env.copy()
        observer_env["PYTHONPATH"] = f"{site_dir}:{env.get('PYTHONPATH', '')}"
        observer = subprocess.Popen(
            [
                "bash",
                "-lc",
                "source scripts/source_ros_env.sh >/dev/null 2>&1; "
                f"export PYTHONPATH={site_dir}:$PYTHONPATH; "
                "exec ros2 launch perception_bridge perception_bridge.launch.py "
                f"config:={CONFIG} deployment_profile:=SIMULATION backend:=yolo26 "
                f"model:={model_profile} "
                f"weights_path:={weights} device:=0 "
                "image_topic:=/tfg/sim/orbital/image_raw "
                "depth_topic:=/tfg/perception/yolo_inference/depth_unavailable "
                "camera_info_topic:=/tfg/sim/orbital/camera_info "
                "camera_frame:=tfg_orbital_camera_optical_frame "
                "camera_source_mode:=external_rgbd_map "
                "camera_alias:=yolo_inference_sim_orbital "
                "camera_map_revision:=smoke "
                "depth_aligned_to_color:=false "
                "lidar_enabled:=false lidar_calibration_validated:=false "
                "node_name:=yolo_inference "
                "inventory_output_topic:=/tfg/perception/yolo_inference/detections "
                "health_output_topic:=/tfg/perception/yolo_inference/health "
                "annotated_output_topic:=/tfg/perception/yolo_inference/annotated "
                "annotated_enabled:=true",
            ],
            cwd=ROOT,
            env=observer_env,
            text=True,
            stdout=observer_log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

        deadline = time.monotonic() + 120
        health: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            assert observer.poll() is None, (tmp_path / "observer.log").read_text(
                encoding="utf-8"
            )
            try:
                health = _load_ros_string(
                    _wait_for_topic_sample(
                        "/tfg/perception/yolo_inference/health",
                        env=env,
                        timeout=8,
                    )
                )
            except AssertionError:
                time.sleep(0.5)
                continue
            signals = health.get("signals", {})
            if (
                signals.get("model_loaded") is True
                and signals.get("detector_alive") is True
                and signals.get("last_frame_age_s") is not None
                and float(signals.get("fps") or 0.0) > 0.0
            ):
                break
            time.sleep(0.5)
        assert health is not None
        signals = health["signals"]
        assert health["backend"] == model_profile
        assert health["profile"] == "SIMULATION"
        assert signals["model_loaded"] is True
        assert signals["detector_alive"] is True
        assert float(signals["fps"]) > 0.0
        assert health["motion_target_ready"] is False
        assert signals["calibration_valid"] is False
        assert signals["depth_valid"] is False
        identity = health["model_identity"]
        assert identity["model_profile"] == model_profile
        assert identity["weights_filename"] == weights.name
        assert (
            identity["weights_sha256"]
            == hashlib.sha256(weights.read_bytes()).hexdigest()
        )
        assert health["visualization"]["annotated_enabled"] is True
        assert health["visualization"]["last_error"] is None

        annotated = _ros_command(
            "timeout --kill-after=1s 20s ros2 topic echo --once "
            "/tfg/perception/yolo_inference/annotated sensor_msgs/msg/Image "
            "--field encoding",
            env=env,
            timeout=25,
        )
        assert annotated.returncode == 0, annotated.stderr
        assert "bgr8" in annotated.stdout

        inventory = _load_ros_string(
            _wait_for_topic_sample(
                "/tfg/perception/yolo_inference/detections",
                env=env,
                timeout=30,
            )
        )
        assert inventory["mode"] == "detecting_2d"
        assert str(inventory["source"]).startswith("yolo")
        assert isinstance(inventory["detections"], list)
        assert inventory[
            "detections"
        ], "YOLO did not detect any object in the Gazebo frame"
        forbidden = {
            "x_m",
            "y_m",
            "z_m",
            "distance_m",
            "bearing_deg",
            "approach_goal",
        }
        for detection in inventory["detections"]:
            assert forbidden.isdisjoint(detection)
    finally:
        _terminate_group(observer)
        _terminate_group(gazebo)
        observer_log.close()
        gazebo_log.close()
