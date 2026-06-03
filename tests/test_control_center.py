from __future__ import annotations

import subprocess
import time
import json
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from control_center.app import create_app  # noqa: E402
from control_center.supervisor import ControlCenterSupervisor  # noqa: E402


class InstantPopen:
    pid = 43210

    def __init__(self, command: list[str], **_: Any) -> None:
        self.command = command

    def wait(self) -> int:
        return 0


def build_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / "ros2_ws").mkdir(parents=True)
    return repo


def fake_runner(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(command, 0, "", "")


def build_supervisor(tmp_path: Path) -> ControlCenterSupervisor:
    return ControlCenterSupervisor(
        repo_root=build_repo(tmp_path),
        runner=fake_runner,
        popen_factory=InstantPopen,
    )


def wait_for_status(supervisor: ControlCenterSupervisor, status: str) -> dict[str, Any]:
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        state = supervisor.state()
        if state["status"] == status and not (
            status == "ready" and state["mode"] == "IDLE" and state["operation"] == "idle"
        ):
            return state
        time.sleep(0.02)
    return supervisor.state()


def test_simulation_command_is_allowlisted(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)

    command = supervisor.build_simulation_command("lab_semantic", "mock", visualizers=False)

    assert command == [
        "bash",
        "scripts/run_voice_nav2_demo.sh",
        "--backend",
        "mock",
        "--scenario",
        "lab_semantic",
        "--no-browser",
        "--headless",
    ]


def test_simulation_command_rejects_unknown_scenario(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)

    with pytest.raises(ValueError, match="Escenario no soportado"):
        supervisor.build_simulation_command("robot_real_total", "mock", visualizers=True)


def test_start_simulation_sets_running_state(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)

    state = supervisor.start_simulation("lab_basic", "mock", visualizers=False)

    assert state["mode"] == "SIMULATION"
    assert state["operation"] == "starting"
    final_state = wait_for_status(supervisor, "ready")
    assert final_state["operation"] == "running"
    assert final_state["scenario"] == "lab_basic"


def test_real_safe_transition_stops_simulation_first(tmp_path: Path) -> None:
    calls: list[list[str]] = []

    def runner(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    supervisor = build_supervisor(tmp_path)
    supervisor._runner = runner
    supervisor.start_simulation("lab_basic", "mock", visualizers=False)
    wait_for_status(supervisor, "ready")

    state = supervisor.start_real_safe("mock", "enp2s0", visualizers=False)

    assert state["mode"] == "HARDWARE_SAFE_LAB"
    assert ["bash", "scripts/stop_voice_nav2_demo.sh"] in calls
    assert any("cleanup_sim_residuals" in event.message or "cleanup_sim_residuals" in str(event.detail) for event in supervisor._events)


def test_real_safe_can_refuse_transition_when_force_stop_is_disabled(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)
    supervisor.start_simulation("lab_basic", "mock", visualizers=False)
    wait_for_status(supervisor, "ready")

    with pytest.raises(RuntimeError, match="runtime activo"):
        supervisor.start_real_safe("mock", "enp2s0", visualizers=False, force_stop_existing=False)


def test_open_tool_rejects_unknown_id(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)

    with pytest.raises(ValueError, match="Herramienta no permitida"):
        supervisor.open_tool("shell_libre")


def test_open_tool_registry_can_be_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    supervisor = build_supervisor(tmp_path)
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr("control_center.supervisor.pid_is_alive", lambda pid: pid == 43210)
    killed: list[int] = []
    monkeypatch.setattr("control_center.supervisor.os.killpg", lambda pid, sig: killed.append(pid), raising=False)

    opened = supervisor.open_tool("voice_gateway")
    closed = supervisor.close_tools()

    assert opened["pid"] == 43210
    assert killed == [43210]
    assert closed["closed"][0]["tool"] == "voice_gateway"


def test_rosbag_start_and_stop_are_supervised(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    supervisor = build_supervisor(tmp_path)
    monkeypatch.setattr("control_center.supervisor.pid_is_alive", lambda pid: pid == 43210)
    killed: list[int] = []
    monkeypatch.setattr("control_center.supervisor.os.killpg", lambda pid, sig: killed.append(pid), raising=False)

    started = supervisor.start_rosbag("simulation_core", "demo label")
    stopped = supervisor.stop_rosbag()

    assert started["pid"] == 43210
    assert started["label"] == "demo-label"
    assert stopped["closed"][0]["tool"] == "rosbag2_record"
    assert killed == [43210]


def test_rosbag_rejects_unknown_preset(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)

    with pytest.raises(ValueError, match="Preset rosbag"):
        supervisor.start_rosbag("shell", "bad")


def test_real_mode_requires_presence_for_micro_movements(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)
    supervisor.configure_real_mode("HARDWARE_SAFE_LAB")

    with pytest.raises(RuntimeError, match="confirmacion presencial"):
        supervisor.configure_real_mode("HARDWARE_MICRO_LAB")

    state = supervisor.configure_real_mode("HARDWARE_MICRO_LAB", confirm_physical_presence=True)

    assert state["mode"] == "HARDWARE_MICRO_LAB"
    assert state["status"] == "armed"
    assert state["real_mode_armed"] is True


def test_real_mapped_mode_requires_validated_map(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)
    supervisor.configure_real_mode("HARDWARE_SAFE_LAB")

    with pytest.raises(RuntimeError, match="mapa real validado"):
        supervisor.configure_real_mode("HARDWARE_MAPPED_LAB", confirm_physical_presence=True)

    state = supervisor.configure_real_mode(
        "HARDWARE_MAPPED_LAB",
        confirm_physical_presence=True,
        map_validated=True,
    )

    assert state["mode"] == "HARDWARE_MAPPED_LAB"


def test_stale_running_state_is_reconciled_when_no_processes_exist(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)
    supervisor.state_file.write_text(
        json.dumps(
            {
                **supervisor._default_state(),
                "mode": "SIMULATION",
                "operation": "running",
                "status": "ready",
                "run_id": "old-run",
                "updated_at": "2000-01-01T00:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )

    state = supervisor.state()

    assert state["mode"] == "IDLE"
    assert "reconciliado" in state["last_error"]


def test_run_test_uses_allowlisted_command(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)

    result = supervisor.run_test("doctor_bootstrap_ready")

    assert result["status"] == "PASS"
    assert result["test"] == "doctor_bootstrap_ready"


def test_evidence_export_runs_selected_tests_and_diagnostics(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)

    result = supervisor.export_evidence(tests=["doctor_bootstrap_ready"], include_diagnostics=True)

    evidence_dir = Path(result["directory"])
    assert (evidence_dir / "selected_tests.json").exists()
    assert (evidence_dir / "diagnostics.json").exists()
    assert "doctor_bootstrap_ready" in (evidence_dir / "selected_tests.json").read_text(encoding="utf-8")


def test_runtime_config_validates_and_builds_environment(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)

    config = supervisor.update_runtime_config(
        {
            "ros_domain_id": "7",
            "rmw_implementation": "rmw_cyclonedds_cpp",
            "ros_localhost_only": "1",
            "target_mode": "HARDWARE_SAFE_LAB",
            "default_scenario": "lab_basic",
            "default_backend": "mock",
            "go2_interface": "enp2s0",
        }
    )
    env = supervisor._runtime_env()

    assert config["ros_domain_id"] == "7"
    assert env["ROS_DOMAIN_ID"] == "7"
    assert env["RMW_IMPLEMENTATION"] == "rmw_cyclonedds_cpp"
    assert env["ROS_LOCALHOST_ONLY"] == "1"
    assert env["TFG_TARGET_MODE"] == "HARDWARE_SAFE_LAB"


def test_runtime_config_rejects_fastdds_and_bad_domain(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)

    with pytest.raises(ValueError, match="RMW no soportado"):
        supervisor.update_runtime_config({"rmw_implementation": "rmw_fastrtps_cpp"})

    with pytest.raises(ValueError, match="ROS_DOMAIN_ID"):
        supervisor.update_runtime_config({"ros_domain_id": "999"})


def test_control_center_api_exposes_state_and_validates_payload(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)
    client = TestClient(create_app(supervisor))

    state = client.get("/api/control/state")
    assert state.status_code == 200
    assert state.json()["mode"] == "IDLE"

    bad = client.post(
        "/api/control/start-simulation",
        json={"scenario": "nope", "backend": "mock", "visualizers": False},
    )
    assert bad.status_code == 409

    good = client.post(
        "/api/control/start-simulation",
        json={"scenario": "lab_basic", "backend": "mock", "visualizers": False},
    )
    assert good.status_code == 200
    assert good.json()["mode"] == "SIMULATION"


def test_control_center_api_exposes_diagnostics_and_real_mode(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)
    client = TestClient(create_app(supervisor))

    diagnostics = client.get("/api/control/diagnostics")
    assert diagnostics.status_code == 200
    assert "git" in diagnostics.json()

    safe = client.post("/api/control/real-mode", json={"mode": "HARDWARE_SAFE_LAB"})
    assert safe.status_code == 200
    assert safe.json()["mode"] == "HARDWARE_SAFE_LAB"

    micro = client.post(
        "/api/control/real-mode",
        json={"mode": "HARDWARE_MICRO_LAB", "confirm_physical_presence": True},
    )
    assert micro.status_code == 200
    assert micro.json()["status"] == "armed"


def test_control_center_api_updates_runtime_config(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)
    client = TestClient(create_app(supervisor))

    response = client.post(
        "/api/control/runtime-config",
        json={
            "ros_domain_id": "9",
            "rmw_implementation": "rmw_cyclonedds_cpp",
            "ros_localhost_only": "0",
            "target_mode": "SIMULATION",
            "default_scenario": "lab_interaction",
            "default_backend": "mock",
            "go2_interface": "enp2s0",
        },
    )

    assert response.status_code == 200
    assert response.json()["default_scenario"] == "lab_interaction"
    assert client.get("/api/control/state").json()["runtime_config"]["ros_domain_id"] == "9"


def test_control_center_api_starts_and_stops_rosbag(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    supervisor = build_supervisor(tmp_path)
    monkeypatch.setattr("control_center.supervisor.pid_is_alive", lambda pid: pid == 43210)
    client = TestClient(create_app(supervisor))

    started = client.post(
        "/api/control/rosbag/start",
        json={"preset": "simulation_core", "label": "api smoke"},
    )
    stopped = client.post("/api/control/rosbag/stop")

    assert started.status_code == 200
    assert started.json()["label"] == "api-smoke"
    assert stopped.status_code == 200
    assert stopped.json()["closed"][0]["tool"] == "rosbag2_record"
