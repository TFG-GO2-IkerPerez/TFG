from __future__ import annotations

import inspect
import subprocess
import threading
import time
import json
import os
from pathlib import Path
from typing import Any

import pytest
import httpx
from tests.asgi_client import ASGISyncClient as TestClient

pytest.importorskip("fastapi")

os.environ.setdefault("TFG_CONTROL_CENTER_NO_IMPORT_APP", "1")

from control_center.app import (  # noqa: E402
    RuntimeConfigRequest,
    SimulationStartRequest,
    create_app,
)
import control_center.app as control_center_app  # noqa: E402
import control_center.supervisor as supervisor_module  # noqa: E402
from control_center.supervisor import ControlCenterSupervisor  # noqa: E402


class InstantPopen:
    pid = 43210

    def __init__(self, command: list[str], **_: Any) -> None:
        self.command = command

    def wait(self) -> int:
        return 0


class MilestonePopen:
    pid = 43211

    def __init__(self, command: list[str], **kwargs: Any) -> None:
        self.command = command
        self.returncode = 0
        stdout = kwargs.get("stdout")
        if stdout is not None:
            stdout.write(
                "\n".join(
                    [
                        "Summary: 8 packages finished [4.03s]",
                        "[PASS] Gazebo factory listo: /spawn_entity disponible.",
                        "[PASS] Nav2 operativo y pose inicial publicada.",
                        "[TFG] Arrancando Voice Gateway en Docker host-network...",
                        "[PASS] Demo lista",
                    ]
                )
                + "\n"
            )
            stdout.flush()

    def poll(self) -> int:
        return self.returncode

    def wait(self) -> int:
        raise AssertionError("poll path should be used for milestone-capable popen")


class NvidiaMismatchPopen:
    pid = 43212

    def __init__(self, command: list[str], **kwargs: Any) -> None:
        self.command = command
        self.returncode = 1
        stdout = kwargs.get("stdout")
        if stdout is not None:
            stdout.write(
                "[FAIL] Runtime NVIDIA incoherente: modulo cargado 595.71.05, "
                "modulo instalado 595.84.\n"
                "[FAIL] Reinicia Ubuntu antes de arrancar Gazebo o RViz; "
                "no reinstales ni repitas el arranque.\n"
            )
            stdout.flush()

    def poll(self) -> int:
        return self.returncode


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
        async_start_jobs=False,
        network_probes_enabled=False,
    )


def test_health_uses_a_relative_control_path_without_host_details(
    tmp_path: Path,
) -> None:
    supervisor = build_supervisor(tmp_path)
    client = TestClient(create_app(supervisor), base_url="http://127.0.0.1:18110")

    response = client.get("/api/control/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "control-center",
        "control_path": "/control",
    }
    assert str(supervisor.repo_root) not in response.text


def write_complete_hri_release(
    repo: Path,
    checks: tuple[str, ...] = ("asr_readiness", "semantic_interpreter_contract"),
) -> tuple[Path, dict[str, Any]]:
    release_dir = repo / "var" / "hri_offline_release"
    release_dir.mkdir(parents=True, exist_ok=True)
    timestamp = time.strftime("%Y%m%d-%H%M%S")
    rows = [
        {
            "name": name,
            "status": "PASS",
            "duration_s": index + 1,
            "log": f"var/hri_offline_release/{timestamp}/{name}.log",
        }
        for index, name in enumerate(checks)
    ]
    recorded_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    payload: dict[str, Any] = {
        "schema": "tfg.hri-offline-release.v2",
        "version": "2026.07.hri-offline-release-v2",
        "timestamp": timestamp,
        "recorded_at": recorded_at,
        "started_at": recorded_at,
        "status": "PASS",
        "complete": True,
        "scope": "offline_hri_no_robot_no_ros_gui",
        "pytest_scope": "tests/test_control_center.py",
        "git": {
            "branch": "feature/test-release",
            "commit": "0" * 40,
        },
        "freshness": {
            "age_seconds": 0,
            "max_age_seconds": 300,
            "is_fresh": True,
        },
        "termination_signal": None,
        "required_checks": list(checks),
        "required_results": [{"name": name, "status": "PASS"} for name in checks],
        "checks": rows,
        "integrity": {
            "required_order_valid": True,
            "missing_checks": [],
            "duplicate_checks": [],
            "unexpected_checks": [],
            "non_pass_checks": [],
            "git_commit_present": True,
            "timestamps_fresh": True,
        },
    }
    path = release_dir / "latest.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path, payload


def configure_live_real_runtime(
    supervisor: ControlCenterSupervisor,
    mode: str,
) -> None:
    policy = supervisor_module.REAL_MODE_POLICIES[mode]
    permission_key = (
        "navigation_allowed"
        if policy["movement"] in {"mapped", "full"}
        else "movement_allowed"
    )
    supervisor._set_state(
        mode=mode,
        operation="running",
        status="ready",
        launched_profile=mode,
        real_mode_configured=False,
        real_mode_policy=policy,
    )

    def fetch_gateway(path: str, timeout: float = 1.0) -> dict[str, Any]:
        del timeout
        if path == "/api/runtime-contract":
            return {
                "available": True,
                "data": {
                    "target_mode": "HARDWARE",
                    "deployment_profile": mode,
                },
            }
        if path == "/api/runtime/go2-bridge":
            return {
                "available": True,
                "data": {
                    "available": True,
                    "fresh": True,
                    "state": {"backend": "sdk2", "armed": True},
                },
            }
        if path == "/api/runtime/motion-safety":
            return {
                "available": True,
                "data": {
                    "available": True,
                    "fresh": True,
                    "state": {
                        "target_mode": mode,
                        permission_key: True,
                        "blocking_reasons": [],
                        "navigation_blocking_reasons": [],
                    },
                },
            }
        raise AssertionError(f"unexpected gateway path: {path}")

    supervisor._fetch_gateway_json = fetch_gateway
    supervisor.gateway_runtime_action_state = lambda: {
        "available": True,
        "state": {"phase": "idle", "action": "none"},
    }


def allow_real_motion_configuration(
    supervisor: ControlCenterSupervisor,
    mode: str = "HARDWARE_MICRO_LAB",
) -> None:
    configure_live_real_runtime(supervisor, mode)
    supervisor.hri_offline_release_snapshot = lambda: {
        "eligible": True,
        "status": "PASS",
    }
    supervisor.go2_command_set_snapshot = lambda mode=None: {
        "id": "go2_sport_mode_2026_06",
        "verified_on_robot": True,
        "approval": {"valid": True, "status": "valid", "mode": mode},
    }


def wait_for_status(supervisor: ControlCenterSupervisor, status: str) -> dict[str, Any]:
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        state = supervisor.state()
        if state["status"] == status and not (
            status == "ready"
            and state["mode"] == "IDLE"
            and state["operation"] == "idle"
        ):
            return state
        time.sleep(0.02)
    return supervisor.state()


def test_simulation_command_is_allowlisted(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)

    command = supervisor.build_simulation_command(
        "lab_semantic", "mock", visualizers=False
    )

    assert command == [
        "bash",
        "scripts/run_voice_nav2_demo.sh",
        "--backend",
        "mock",
        "--scenario",
        "lab_semantic",
        "--no-browser",
        "--stop-compose-project",
        "--headless",
    ]


def test_simulation_command_rejects_unknown_scenario(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)

    with pytest.raises(ValueError, match="Escenario no soportado"):
        supervisor.build_simulation_command(
            "robot_real_total", "mock", visualizers=True
        )


def test_real_safe_command_requires_interface_and_confirms_readonly(
    tmp_path: Path,
) -> None:
    supervisor = build_supervisor(tmp_path)

    with pytest.raises(ValueError, match="interfaz Go2 es obligatoria"):
        supervisor.build_real_safe_command("mock", "  ", visualizers=False)

    with pytest.raises(ValueError, match="solo lectura"):
        supervisor.build_real_safe_command("mock", "eno1", visualizers=False)

    command = supervisor.build_real_safe_command(
        "mock", "eno1", visualizers=False, confirm_readonly=True
    )

    assert command == [
        "bash",
        "scripts/run_go2_lab_safe_voice.sh",
        "--backend",
        "mock",
        "--interface",
        "eno1",
        "--confirm-readonly",
        "--no-browser",
        "--headless",
    ]


def test_real_safe_endpoint_rejects_omitted_interface(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)
    client = TestClient(create_app(supervisor))

    response = client.post("/api/control/start-real-safe", json={})

    assert response.status_code == 409
    assert "interfaz Go2 es obligatoria" in response.json()["detail"]


def test_real_safe_endpoint_requires_explicit_readonly_confirmation(
    tmp_path: Path,
) -> None:
    supervisor = build_supervisor(tmp_path)
    client = TestClient(create_app(supervisor))

    rejected = client.post(
        "/api/control/start-real-safe",
        json={"backend": "mock", "interface": "eno1", "visualizers": False},
    )
    accepted = client.post(
        "/api/control/start-real-safe",
        json={
            "backend": "mock",
            "interface": "eno1",
            "visualizers": False,
            "confirm_readonly": True,
        },
    )

    assert rejected.status_code == 409
    assert "solo lectura" in rejected.json()["detail"]
    assert accepted.status_code == 200
    assert accepted.json()["real_mode_armed"] is False


def test_control_api_rejects_untrusted_browser_origin(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)
    client = TestClient(create_app(supervisor))

    rejected = client.post(
        "/api/control/runtime-config",
        json={},
        headers={"origin": "https://untrusted.example"},
    )
    accepted = client.post(
        "/api/control/runtime-config",
        json={},
        headers={"origin": "http://127.0.0.1:8000"},
    )

    assert rejected.status_code == 403
    assert "Origen web no autorizado" in rejected.json()["detail"]
    assert accepted.status_code == 200
    assert "access-control-allow-origin" not in accepted.headers


def test_start_simulation_sets_running_state(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)

    state = supervisor.start_simulation("lab_basic", "mock", visualizers=False)

    assert state["mode"] == "SIMULATION"
    assert state["operation"] == "running"
    final_state = wait_for_status(supervisor, "ready")
    assert final_state["operation"] == "running"
    assert final_state["scenario"] == "lab_basic"


def test_start_simulation_emits_startup_milestones_from_start_log(
    tmp_path: Path,
) -> None:
    supervisor = ControlCenterSupervisor(
        repo_root=build_repo(tmp_path),
        runner=fake_runner,
        popen_factory=MilestonePopen,
        async_start_jobs=False,
        network_probes_enabled=False,
    )

    state = supervisor.start_simulation("lab_basic", "mock", visualizers=False)

    assert state["status"] == "ready"
    messages = [event.message for event in supervisor._events]
    assert "Paquetes ROS preparados." in messages
    assert "Gazebo listo para insertar el robot." in messages
    assert "Nav2 operativo y pose inicial publicada." in messages
    assert "Voice Gateway arrancando en red local." in messages
    assert "Demo lista." in messages


def test_start_simulation_surfaces_actionable_failure_from_start_log(
    tmp_path: Path,
) -> None:
    supervisor = ControlCenterSupervisor(
        repo_root=build_repo(tmp_path),
        runner=fake_runner,
        popen_factory=NvidiaMismatchPopen,
        async_start_jobs=False,
        network_probes_enabled=False,
    )

    state = supervisor.start_simulation("lab_basic", "mock", visualizers=False)

    assert state["status"] == "error"
    assert state["last_error"].startswith("Reinicia Ubuntu")
    assert supervisor._events[-1].detail["error"] == state["last_error"]
    assert state["last_error"] in supervisor._events[-1].message


def test_stop_cancels_start_wrapper_and_late_result_cannot_restore_runtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    created = threading.Event()
    finished = threading.Event()
    holder: dict[str, Any] = {}

    class BlockingPopen:
        pid = 54321

        def __init__(self, command: list[str], **_: Any) -> None:
            self.command = command
            self.returncode: int | None = None
            holder["proc"] = self
            created.set()

        def poll(self) -> int | None:
            if self.returncode is not None:
                finished.set()
            return self.returncode

    supervisor = ControlCenterSupervisor(
        repo_root=build_repo(tmp_path),
        runner=fake_runner,
        popen_factory=BlockingPopen,
        async_start_jobs=True,
        network_probes_enabled=False,
    )
    monkeypatch.setattr(
        supervisor_module,
        "pid_is_alive",
        lambda _pid: holder.get("proc") is not None
        and holder["proc"].returncode is None,
    )

    def fake_killpg(_pid: int, requested_signal: int) -> None:
        holder["proc"].returncode = -requested_signal

    monkeypatch.setattr(supervisor_module.os, "killpg", fake_killpg)

    starting = supervisor.start_simulation("lab_basic", "mock", visualizers=False)
    assert starting["operation"] == "starting"
    assert created.wait(1.0)
    run_id = str(starting["run_id"])
    deadline = time.monotonic() + 1.0
    while not (supervisor.runs_dir / run_id / "wrapper_pid.txt").exists():
        assert time.monotonic() < deadline
        time.sleep(0.01)

    stopped = supervisor.stop_runtime()

    assert stopped["mode"] == "IDLE"
    assert stopped["operation"] == "idle"
    assert finished.wait(2.0)
    time.sleep(0.05)
    assert supervisor.state()["mode"] == "IDLE"
    assert not (supervisor.runs_dir / run_id / "wrapper_pid.txt").exists()


def test_operational_guide_idle_recommends_discovery_start(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)

    guide = supervisor.operational_guide()

    assert guide["schema"] == "tfg.control_center.operational_guide.v1"
    assert guide["stage"] == "idle"
    assert guide["primary_action"] == {
        "type": "start_simulation",
        "label": "Lanzar descubrimiento",
        "scenario": "lab_discovery",
        "backend": "whisper",
    }
    assert guide["voice_prompts"][0]["mode"] == "load"
    assert any(
        item["command"] == "ayuda" and item["mode"] == "dialogue"
        for item in guide["voice_prompts"]
    )
    assert any(
        item["command"] == "haz la demo guiada de capacidades"
        and item["mode"] == "load"
        for item in guide["voice_prompts"]
    )


def test_operational_guide_includes_release_and_go2_readiness_checks(
    tmp_path: Path,
) -> None:
    repo = build_repo(tmp_path)
    write_complete_hri_release(
        repo,
        checks=("asr_readiness", "gpu_watchdog"),
    )
    readiness_dir = repo / "var" / "go2_lab_safe" / "static_readiness_unit"
    readiness_dir.mkdir(parents=True)
    (repo / "var" / "go2_lab_safe" / "static_readiness_latest.txt").write_text(
        str(readiness_dir) + "\n",
        encoding="utf-8",
    )
    (readiness_dir / "summary.txt").write_text(
        "\n".join(
            [
                "Go2 static readiness",
                "status=WARN",
                "pass=5",
                "warn=24",
                "fail=0",
                f"logs={readiness_dir}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    supervisor = ControlCenterSupervisor(
        repo_root=repo,
        runner=fake_runner,
        popen_factory=InstantPopen,
        async_start_jobs=False,
        network_probes_enabled=False,
    )

    checklist = {
        item["label"]: item for item in supervisor.operational_guide()["checklist"]
    }

    assert checklist["Release offline"] == {
        "label": "Release offline",
        "status": "ok",
        "detail": "PASS (2 checks)",
    }
    assert checklist["Go2 estatico"] == {
        "label": "Go2 estatico",
        "status": "warn",
        "detail": "WARN: 24 avisos, 0 fallos",
    }


def test_operational_guide_discovery_without_inventory_recommends_scan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    supervisor = build_supervisor(tmp_path)
    supervisor._set_state(
        mode="SIMULATION",
        operation="running",
        status="ready",
        scenario="lab_discovery",
    )
    monkeypatch.setattr(
        supervisor,
        "gateway_health",
        lambda: {"available": True, "url": "http://127.0.0.1:8000/api/health"},
    )
    monkeypatch.setattr(
        supervisor,
        "gateway_runtime_action_state",
        lambda: {"available": True, "state": {"phase": "idle"}},
    )
    monkeypatch.setattr(
        supervisor,
        "_fetch_gateway_json",
        lambda *_args, **_kwargs: {
            "available": True,
            "data": {
                "inventory": {"available": False, "detection_count": 0},
                "scan_gate": {"scan_ready": False},
            },
        },
    )

    guide = supervisor.operational_guide()

    assert guide["stage"] == "scan_required"
    assert guide["primary_action"]["command"] == "robot, explora el laboratorio"
    assert guide["voice_prompts"][0]["intent"] == "explore_environment"
    assert guide["voice_prompts"][0]["priority"] is True
    assert any(item["command"] == "mira alrededor" for item in guide["voice_prompts"])


def test_operational_guide_inventory_ready_uses_natural_object_prompt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    supervisor = build_supervisor(tmp_path)
    supervisor._set_state(
        mode="SIMULATION",
        operation="running",
        status="ready",
        scenario="lab_discovery",
    )
    monkeypatch.setattr(
        supervisor,
        "gateway_health",
        lambda: {"available": True, "url": "http://127.0.0.1:8000/api/health"},
    )
    monkeypatch.setattr(
        supervisor,
        "gateway_runtime_action_state",
        lambda: {"available": True, "state": {"phase": "idle"}},
    )
    monkeypatch.setattr(
        supervisor,
        "_fetch_gateway_json",
        lambda *_args, **_kwargs: {
            "available": True,
            "data": {
                "inventory": {
                    "available": True,
                    "detection_count": 1,
                    "summary": {"motion_ready_count": 1},
                    "detections": [
                        {
                            "object_id": "ball_blue_1",
                            "label": "ball_blue_1",
                            "object_class": "ball",
                            "color": "blue",
                        }
                    ],
                },
                "scan_gate": {"scan_ready": True},
            },
        },
    )

    guide = supervisor.operational_guide()

    assert guide["stage"] == "inventory_ready"
    prompts = {item["label"]: item for item in guide["voice_prompts"]}
    commands = [item["command"] for item in guide["voice_prompts"]]
    assert prompts["Que hago ahora"]["mode"] == "dialogue"
    assert "que puedo hacer ahora" in commands
    assert prompts["Inventario"]["mode"] == "dialogue"
    assert "mira alrededor" in commands
    assert "ponte cerca de la pelota azul" in commands
    assert "mirame la pelota azul" in commands
    assert "robot, estado" in commands
    assert "robot para" in commands
    assert len(commands) == 6
    assert guide["primary_action"]["mode"] == "dialogue"
    assert guide["primary_action"]["command"] == "que puedo hacer ahora"


def test_operational_guide_real_safe_uses_lab_voice_cheatsheet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    supervisor = build_supervisor(tmp_path)
    supervisor._set_state(
        mode="HARDWARE_SAFE_LAB",
        operation="running",
        status="ready",
    )
    monkeypatch.setattr(supervisor, "gateway_health", lambda: {"available": True})
    monkeypatch.setattr(
        supervisor,
        "gateway_runtime_action_state",
        lambda: {"available": True, "state": {"phase": "idle"}},
    )
    monkeypatch.setattr(
        supervisor,
        "_lab_voice_cheatsheet_probe",
        lambda: {
            "available": True,
            "version": "test-cheatsheet",
            "source_endpoint": "/api/lab-voice-cheatsheet",
            "hardware_safe_now": [
                {
                    "phrase": "robot, saca una foto",
                    "intent": "take_snapshot",
                    "effect": "observabilidad sin movimiento",
                },
                {
                    "phrase": "robot, captura camara externa",
                    "intent": "take_snapshot",
                    "effect": "captura segura",
                },
            ],
            "hardware_recognized_but_blocked": [
                {
                    "phrase": "robot, avanza 20 centimetros",
                    "intent": "move_forward",
                    "reason": "bloqueado",
                }
            ],
        },
    )

    guide = supervisor.operational_guide()

    commands = [item["command"] for item in guide["voice_prompts"]]
    prompts = {item["command"]: item for item in guide["voice_prompts"]}
    assert guide["stage"] == "real_safe"
    assert guide["voice_cheatsheet"]["available"] is True
    assert guide["voice_cheatsheet"]["version"] == "test-cheatsheet"
    assert "robot, saca una foto" in commands
    assert "robot, captura camara externa" in commands
    assert "robot, avanza 20 centimetros" not in commands
    assert prompts["robot, saca una foto"]["source"] == "lab_voice_cheatsheet"
    assert prompts["robot, saca una foto"]["mode"] == "preview"
    assert prompts["robot, saca una foto"]["detail"] == "observabilidad sin movimiento"
    blocked = {item["command"]: item for item in guide["blocked_voice_prompts"]}
    assert set(blocked) == {"robot, avanza 20 centimetros"}
    assert blocked["robot, avanza 20 centimetros"]["blocked"] is True
    assert blocked["robot, avanza 20 centimetros"]["source"] == "lab_voice_cheatsheet"
    assert blocked["robot, avanza 20 centimetros"]["reason"] == "bloqueado"
    assert blocked["robot, avanza 20 centimetros"]["mode"] == "blocked"
    sections = {item["key"]: item for item in guide["voice_help_sections"]}
    assert set(sections) == {
        "hardware_safe_now",
        "hardware_recognized_but_blocked",
    }
    assert sections["hardware_safe_now"]["status"] == "available"
    assert sections["hardware_safe_now"]["items"][0]["phrase"] == "robot, saca una foto"
    assert sections["hardware_recognized_but_blocked"]["status"] == "blocked"
    assert (
        sections["hardware_recognized_but_blocked"]["items"][0]["phrase"]
        == "robot, avanza 20 centimetros"
    )


def test_operational_guide_simulation_exposes_cheatsheet_help_sections(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    supervisor = build_supervisor(tmp_path)
    supervisor._set_state(
        mode="SIMULATION",
        operation="running",
        status="ready",
        scenario="lab_semantic",
    )
    monkeypatch.setattr(supervisor, "gateway_health", lambda: {"available": True})
    monkeypatch.setattr(
        supervisor,
        "gateway_runtime_action_state",
        lambda: {"available": True, "state": {"phase": "idle"}},
    )
    monkeypatch.setattr(supervisor, "_perception_inventory_probe", lambda: {})
    monkeypatch.setattr(
        supervisor,
        "_lab_voice_cheatsheet_probe",
        lambda: {
            "available": True,
            "version": "test-cheatsheet",
            "source_endpoint": "/api/lab-voice-cheatsheet",
            "simulation_only": [
                {
                    "phrase": "robot, busca la pelota naranja",
                    "intent": "find_visual_target",
                    "effect": "solo simulacion",
                }
            ],
            "object_dialogue": [
                {
                    "phrase": "que puedes hacer con la botella",
                    "intent": "capability_query",
                    "effect": "dialogo",
                }
            ],
            "hardware_recognized_but_blocked": [
                {
                    "phrase": "robot, avanza 20 centimetros",
                    "intent": "move_forward",
                    "reason": "hardware bloqueado",
                }
            ],
        },
    )

    guide = supervisor.operational_guide()

    sections = {item["key"]: item for item in guide["voice_help_sections"]}
    assert set(sections) == {"simulation_only", "object_dialogue"}
    assert sections["simulation_only"]["status"] == "available"
    assert sections["simulation_only"]["items"][0]["phrase"] == (
        "robot, busca la pelota naranja"
    )
    assert sections["object_dialogue"]["items"][0]["phrase"] == (
        "que puedes hacer con la botella"
    )
    assert all(section["status"] == "available" for section in sections.values())


def test_operational_guide_runtime_busy_only_priority_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    supervisor = build_supervisor(tmp_path)
    supervisor._set_state(
        mode="SIMULATION",
        operation="running",
        status="ready",
        scenario="lab_discovery",
    )
    monkeypatch.setattr(supervisor, "gateway_health", lambda: {"available": True})
    monkeypatch.setattr(
        supervisor,
        "gateway_runtime_action_state",
        lambda: {
            "available": True,
            "state": {"phase": "navigating", "action": "find_visual_target"},
        },
    )

    guide = supervisor.operational_guide()

    assert guide["stage"] == "runtime_busy"
    assert {item["intent"] for item in guide["voice_prompts"]} == {
        "report_status",
        "stop",
        "interrupt",
    }
    assert all(item["priority"] for item in guide["voice_prompts"])


def test_operational_guide_endpoint(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)
    client = TestClient(create_app(supervisor))

    response = client.get("/api/control/operational-guide")

    assert response.status_code == 200
    payload = response.json()
    assert payload["schema"] == "tfg.control_center.operational_guide.v1"
    assert "semantic_interpreter" in payload
    check = next(
        item for item in payload["checklist"] if item["label"] == "Comprension"
    )
    assert check["detail"] in {"rules", "rules_fallback", "unavailable", "unknown"}


def test_state_exposes_semantic_benchmark_as_technical_test(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)
    client = TestClient(create_app(supervisor))

    response = client.get("/api/control/state")

    assert response.status_code == 200
    tests = response.json()["commands"]["tests"]
    semantic_benchmark = tests["benchmark_semantic_interpreter"]
    assert semantic_benchmark["label"] == "Benchmark comprension HRI"
    assert semantic_benchmark["timeout"] == 60
    gemini_smoke = tests["smoke_semantic_gemini_config"]
    assert gemini_smoke["label"] == "Smoke Gemini semantico"
    assert gemini_smoke["timeout"] == 60
    local_model_smoke = tests["smoke_semantic_local_model_config"]
    assert local_model_smoke["label"] == "Smoke modelo local semantico"
    assert local_model_smoke["timeout"] == 60
    go2_static_readiness = tests["go2_static_readiness"]
    assert go2_static_readiness["label"] == "Readiness Go2 estatico"
    assert go2_static_readiness["timeout"] == 120
    utterance_eval = tests["smoke_hri_utterance_eval"]
    assert utterance_eval["label"] == "Evaluacion frases HRI"
    assert utterance_eval["timeout"] == 90
    asr_readiness = tests["smoke_asr_readiness"]
    assert asr_readiness["label"] == "Smoke readiness ASR"
    assert asr_readiness["timeout"] == 60


def test_start_simulation_rejects_transition_state(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)
    supervisor._set_state(mode="SIMULATION", operation="starting", status="starting")

    with pytest.raises(RuntimeError, match="cambiando de estado"):
        supervisor.start_simulation("lab_basic", "mock", visualizers=False)


def test_real_safe_transition_stops_simulation_first(tmp_path: Path) -> None:
    calls: list[list[str]] = []

    def runner(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    supervisor = build_supervisor(tmp_path)
    supervisor._runner = runner
    supervisor.start_simulation("lab_basic", "mock", visualizers=False)
    wait_for_status(supervisor, "ready")

    state = supervisor.start_real_safe(
        "mock", "enp2s0", visualizers=False, confirm_readonly=True
    )

    assert state["mode"] == "HARDWARE_SAFE_LAB"
    assert ["bash", "scripts/stop_voice_nav2_demo.sh"] in calls
    assert any(
        "cleanup_sim_residuals" in event.message
        or "cleanup_sim_residuals" in str(event.detail)
        for event in supervisor._events
    )


def test_stop_runtime_recovers_when_stop_script_fails_but_host_is_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []

    def runner(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        if command[:2] == ["bash", "scripts/stop_voice_nav2_demo.sh"]:
            return subprocess.CompletedProcess(command, 124, "", "")
        if command[:2] == ["pgrep", "-f"]:
            return subprocess.CompletedProcess(command, 1, "", "")
        return subprocess.CompletedProcess(command, 0, "", "")

    supervisor = build_supervisor(tmp_path)
    supervisor._runner = runner
    monkeypatch.setattr(supervisor, "gateway_health", lambda: {"available": False})
    monkeypatch.setattr(supervisor, "_simulation_residuals_alive", lambda: False)
    supervisor._set_state(mode="SIMULATION", operation="running", status="ready")

    state = supervisor.stop_runtime()

    assert state["mode"] == "IDLE"
    assert state["operation"] == "idle"
    assert any("scripts/stop_voice_nav2_demo.sh" in call for call in calls)
    assert any("cleanup_sim_residuals" in event.message for event in supervisor._events)


def test_simulation_cleanup_reuses_validated_stop_without_pkill(tmp_path: Path) -> None:
    calls: list[list[str]] = []

    def runner(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    supervisor = build_supervisor(tmp_path)
    supervisor._runner = runner

    supervisor._cleanup_simulation_residuals("test")

    assert calls == [["bash", "scripts/stop_voice_nav2_demo.sh"]]


def test_simulation_residual_detector_recognizes_visual_and_legacy_profiles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    proc_root = tmp_path / "proc"
    proc_root.mkdir()
    processes = {
        21001: (
            b"ros2\0launch\0robot_bringup\0go2_visual_state_publisher.launch.py\0",
            b"TFG_TARGET_MODE=SIMULATION\0",
        ),
        21002: (
            b"bash\0scripts/run_voice_nav2_demo.sh\0--robot-profile\0turtlebot_legacy\0",
            b"TFG_SIM_SCENARIO=lab_semantic\0",
        ),
        21003: (
            b"ros2\0launch\0robot_bringup\0go2_visual_state_publisher.launch.py\0",
            b"TFG_TARGET_MODE=HARDWARE_SAFE_LAB\0",
        ),
    }
    for pid, (cmdline, environ) in processes.items():
        proc_dir = proc_root / str(pid)
        proc_dir.mkdir()
        (proc_dir / "cmdline").write_bytes(cmdline)
        (proc_dir / "environ").write_bytes(environ)

    real_path = Path
    monkeypatch.setattr(
        supervisor_module,
        "Path",
        lambda value: proc_root if str(value) == "/proc" else real_path(value),
    )
    monkeypatch.setattr(
        ControlCenterSupervisor,
        "_protected_process_ids",
        classmethod(lambda cls: set()),
    )

    assert ControlCenterSupervisor._simulation_residual_process_ids() == [21001, 21002]


def test_real_safe_can_refuse_transition_when_force_stop_is_disabled(
    tmp_path: Path,
) -> None:
    supervisor = build_supervisor(tmp_path)
    supervisor.start_simulation("lab_basic", "mock", visualizers=False)
    wait_for_status(supervisor, "ready")

    with pytest.raises(RuntimeError, match="runtime activo"):
        supervisor.start_real_safe(
            "mock",
            "enp2s0",
            visualizers=False,
            force_stop_existing=False,
            confirm_readonly=True,
        )


def test_open_tool_rejects_unknown_id(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)

    with pytest.raises(ValueError, match="Herramienta no permitida"):
        supervisor.open_tool("shell_libre")


def test_open_tool_requires_graphical_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    supervisor = build_supervisor(tmp_path)
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)

    with pytest.raises(RuntimeError, match="sesion grafica"):
        supervisor.open_tool("rviz_sim")


def test_open_tool_rejects_transition_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    supervisor = build_supervisor(tmp_path)
    supervisor._set_state(mode="SIMULATION", operation="starting", status="starting")
    monkeypatch.setenv("DISPLAY", ":0")

    with pytest.raises(RuntimeError, match="arrancar o parar"):
        supervisor.open_tool("rviz_sim")


def test_open_tool_registry_can_be_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    supervisor = build_supervisor(tmp_path)
    monkeypatch.setenv("DISPLAY", ":0")
    alive = {43210}
    monkeypatch.setattr(
        "control_center.supervisor.pid_is_alive", lambda pid: pid in alive
    )
    killed: list[tuple[int, int]] = []

    def killpg(pid: int, sig: int) -> None:
        killed.append((pid, sig))
        alive.discard(pid)

    monkeypatch.setattr(
        "control_center.supervisor.os.killpg",
        killpg,
        raising=False,
    )

    opened = supervisor.open_tool("voice_gateway")
    closed = supervisor.close_tools()

    assert opened["pid"] == 43210
    assert killed == [(43210, supervisor_module.signal.SIGTERM)]
    assert closed["closed"][0]["tool"] == "voice_gateway"
    assert closed["failed"] == []


def test_rosbag_start_and_stop_are_supervised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    supervisor = build_supervisor(tmp_path)
    alive = {43210}
    monkeypatch.setattr(
        "control_center.supervisor.pid_is_alive", lambda pid: pid in alive
    )
    killed: list[tuple[int, int]] = []

    def killpg(pid: int, sig: int) -> None:
        killed.append((pid, sig))
        alive.discard(pid)

    monkeypatch.setattr(
        "control_center.supervisor.os.killpg",
        killpg,
        raising=False,
    )

    started = supervisor.start_rosbag("simulation_core", "demo label")
    stopped = supervisor.stop_rosbag()

    assert started["pid"] == 43210
    assert started["label"] == "demo-label"
    assert stopped["closed"][0]["tool"] == "rosbag2_record"
    assert killed == [(43210, supervisor_module.signal.SIGTERM)]


def test_close_tools_escalates_and_retains_a_surviving_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    supervisor = build_supervisor(tmp_path)
    supervisor._write_tool_registry(
        [{"tool": "rosbag2_record", "pid": 43210, "run_id": "bag-1"}]
    )
    monkeypatch.setattr(
        "control_center.supervisor.pid_is_alive", lambda pid: pid == 43210
    )
    monkeypatch.setattr("control_center.supervisor.PROCESS_TERM_TIMEOUT_S", 0.0)
    monkeypatch.setattr("control_center.supervisor.PROCESS_KILL_TIMEOUT_S", 0.0)
    signals: list[int] = []
    monkeypatch.setattr(
        "control_center.supervisor.os.killpg",
        lambda _pid, sig: signals.append(sig),
        raising=False,
    )

    result = supervisor.close_tools()

    assert signals == [
        supervisor_module.signal.SIGTERM,
        supervisor_module.signal.SIGKILL,
    ]
    assert result["closed"] == []
    assert result["failed"][0]["pid"] == 43210
    assert result["remaining"][0]["termination_error"].startswith("PID 43210")
    assert supervisor._read_tool_registry()[0]["pid"] == 43210


def test_rosbag_rejects_unknown_preset(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)

    with pytest.raises(ValueError, match="Preset rosbag"):
        supervisor.start_rosbag("shell", "bad")


def test_rosbag_rejects_transition_state(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)
    supervisor._set_state(mode="SIMULATION", operation="starting", status="starting")

    with pytest.raises(RuntimeError, match="arrancando o parando"):
        supervisor.start_rosbag("simulation_core", "demo")


def test_real_mode_requires_presence_for_micro_movements(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)
    allow_real_motion_configuration(supervisor)

    with pytest.raises(RuntimeError, match="confirmacion presencial"):
        supervisor.configure_real_mode("HARDWARE_MICRO_LAB")

    state = supervisor.configure_real_mode(
        "HARDWARE_MICRO_LAB", confirm_physical_presence=True
    )

    assert state["mode"] == "HARDWARE_MICRO_LAB"
    assert state["status"] == "ready"
    assert state["real_mode_configured"] is True
    assert state["real_mode_armed"] is False


def test_real_mapped_mode_requires_validated_map(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)
    allow_real_motion_configuration(supervisor, "HARDWARE_MAPPED_LAB")

    with pytest.raises(RuntimeError, match="mapa real validado"):
        supervisor.configure_real_mode(
            "HARDWARE_MAPPED_LAB", confirm_physical_presence=True
        )

    state = supervisor.configure_real_mode(
        "HARDWARE_MAPPED_LAB",
        confirm_physical_presence=True,
        map_validated=True,
    )

    assert state["mode"] == "HARDWARE_MAPPED_LAB"


def test_real_full_mode_preserves_all_physical_gates(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)
    allow_real_motion_configuration(supervisor, "HARDWARE_FULL_LAB")

    with pytest.raises(RuntimeError, match="confirmacion presencial"):
        supervisor.configure_real_mode("HARDWARE_FULL_LAB")
    with pytest.raises(RuntimeError, match="mapa real validado"):
        supervisor.configure_real_mode(
            "HARDWARE_FULL_LAB", confirm_physical_presence=True
        )
    with pytest.raises(RuntimeError, match="habilitacion explicita"):
        supervisor.configure_real_mode(
            "HARDWARE_FULL_LAB",
            confirm_physical_presence=True,
            map_validated=True,
        )

    state = supervisor.configure_real_mode(
        "HARDWARE_FULL_LAB",
        confirm_physical_presence=True,
        map_validated=True,
        allow_full=True,
    )

    assert state["real_mode_configured"] is True
    assert state["real_mode_armed"] is False


def test_real_movement_mode_requires_release_evidence_v2(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)
    configure_live_real_runtime(supervisor, "HARDWARE_MICRO_LAB")

    with pytest.raises(RuntimeError, match="release evidence HRI v2"):
        supervisor.configure_real_mode(
            "HARDWARE_MICRO_LAB",
            confirm_physical_presence=True,
        )


def test_real_movement_mode_requires_private_command_set_approval(
    tmp_path: Path,
) -> None:
    supervisor = build_supervisor(tmp_path)
    configure_live_real_runtime(supervisor, "HARDWARE_MICRO_LAB")
    supervisor.hri_offline_release_snapshot = lambda: {
        "eligible": True,
        "status": "PASS",
    }

    with pytest.raises(RuntimeError, match="aprobacion privada"):
        supervisor.configure_real_mode(
            "HARDWARE_MICRO_LAB",
            confirm_physical_presence=True,
        )


def test_real_mode_verification_requires_the_profile_actually_launched(
    tmp_path: Path,
) -> None:
    supervisor = build_supervisor(tmp_path)
    configure_live_real_runtime(supervisor, "HARDWARE_SAFE_LAB")
    supervisor.hri_offline_release_snapshot = lambda: {"eligible": True}
    supervisor.go2_command_set_snapshot = lambda mode=None: {
        "verified_on_robot": True,
        "approval": {"valid": True, "mode": mode},
    }

    with pytest.raises(RuntimeError, match="seleccion de fase no cambia"):
        supervisor.configure_real_mode(
            "HARDWARE_MICRO_LAB",
            confirm_physical_presence=True,
        )

    state = supervisor._read_state()
    assert state["mode"] == "HARDWARE_SAFE_LAB"
    assert state["launched_profile"] == "HARDWARE_SAFE_LAB"


def test_real_safe_mode_can_only_be_verified_against_live_gateway_profile(
    tmp_path: Path,
) -> None:
    supervisor = build_supervisor(tmp_path)
    configure_live_real_runtime(supervisor, "HARDWARE_SAFE_LAB")

    state = supervisor.configure_real_mode("HARDWARE_SAFE_LAB")

    assert state["mode"] == "HARDWARE_SAFE_LAB"
    assert state["status"] == "ready"
    assert state["real_mode_configured"] is True


def test_stale_running_state_is_reconciled_when_no_processes_exist(
    tmp_path: Path,
) -> None:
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


def test_stale_idle_emergency_state_does_not_block_next_start(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)
    supervisor.state_file.write_text(
        json.dumps(
            {
                **supervisor._default_state(),
                "mode": "IDLE",
                "operation": "emergency_stop",
                "status": "blocked",
                "updated_at": "2000-01-01T00:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )

    state = supervisor.state()

    assert state["mode"] == "IDLE"
    assert state["operation"] == "idle"
    assert state["ui_locks"]["can_start_simulation"] is True
    assert "reconciliado" in state["last_error"]


def test_emergency_stop_state_is_not_treated_as_transition(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)
    supervisor._set_state(
        mode="SIMULATION", operation="emergency_stop", status="blocked"
    )

    state = supervisor.state()

    assert state["ui_locks"]["transitioning"] is False
    assert state["ui_locks"]["can_stop"] is True


def test_emergency_stop_endpoint_runs_off_the_async_event_loop(tmp_path: Path) -> None:
    app = create_app(build_supervisor(tmp_path))
    route = next(
        route
        for route in app.routes
        if getattr(route, "path", None) == "/api/control/emergency-stop"
    )

    assert inspect.iscoroutinefunction(route.endpoint) is False


def test_emergency_stop_endpoint_runs_allowlisted_stop_and_blocks_state(
    tmp_path: Path,
) -> None:
    commands: list[list[str]] = []

    def recording_runner(
        command: list[str], **_: Any
    ) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    supervisor = ControlCenterSupervisor(
        repo_root=build_repo(tmp_path),
        runner=recording_runner,
        popen_factory=InstantPopen,
        async_start_jobs=False,
        network_probes_enabled=False,
    )
    client = TestClient(create_app(supervisor))

    response = client.post("/api/control/emergency-stop")

    assert response.status_code == 200
    payload = response.json()
    assert payload["errors"] == []
    assert payload["stop_path"] == "local_shutdown_only"
    assert payload["state"]["operation"] == "emergency_stop"
    assert payload["state"]["status"] == "blocked"
    assert payload["local_shutdown_completed"] is True
    assert ["bash", "scripts/stop_go2_lab_safe_voice.sh"] in commands
    assert ["bash", "scripts/stop_voice_nav2_demo.sh"] in commands


def test_hardware_emergency_stop_uses_gateway_ros_path_not_simulation_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    supervisor = build_supervisor(tmp_path)
    supervisor._set_state(
        mode="HARDWARE_MICRO_LAB",
        operation="running",
        status="ready",
        real_mode_armed=True,
        real_mode_policy={
            "label": "Go2 micro-movimientos",
            "movement": "micro",
        },
    )
    monkeypatch.setattr(
        supervisor,
        "_post_gateway_emergency_stop",
        lambda: {
            "available": True,
            "data": {
                "emergency_stop": {
                    "kind": "hard_stop",
                    "direct_zero_twist_published": True,
                    "sdk_stop_dispatched": True,
                    "sdk_stop_state": "priority_stop_dispatched",
                    "bridge_command_id": "control-emergency-test-1",
                }
            },
        },
    )
    cleanup_commands: list[list[str]] = []

    def cleanup_runner(command: list[str], *_args: Any, **_kwargs: Any) -> list[str]:
        cleanup_commands.append(command)
        return []

    monkeypatch.setattr(supervisor, "_run_fixed_command", cleanup_runner)

    result = supervisor.emergency_stop()

    assert result["stop_path"] == "gateway_ros_emergency"
    assert result["gateway_stop"]["available"] is True
    assert result["errors"] == []
    assert result["ros_stop_requested"] is True
    assert result["physical_stop_confirmed"] is False
    assert result["local_shutdown_completed"] is True
    assert result["state"]["status"] == "blocked"
    assert ["bash", "scripts/stop_go2_lab_safe_voice.sh"] in cleanup_commands
    assert ["bash", "scripts/emergency_stop_sim.sh"] not in cleanup_commands


def test_hardware_emergency_stop_reports_unconfirmed_gateway_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    supervisor = build_supervisor(tmp_path)
    supervisor._set_state(mode="HARDWARE_SAFE_LAB", operation="running", status="ready")
    monkeypatch.setattr(
        supervisor,
        "_post_gateway_emergency_stop",
        lambda: {
            "available": True,
            "data": {"emergency_stop": {"direct_zero_twist_published": False}},
        },
    )

    result = supervisor.emergency_stop()

    assert result["physical_stop_confirmed"] is False
    assert "no confirmo priority_stop_dispatched" in result["errors"][0]
    assert result["local_shutdown_completed"] is True


def test_emergency_shutdown_environment_drops_secrets_and_proxies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "must-not-leak")
    monkeypatch.setenv("TFG_GO2_AUTHORITY_KEY", "must-not-leak")
    monkeypatch.setenv("HTTPS_PROXY", "http://user:password@example.invalid")
    monkeypatch.setenv("ROS_DOMAIN_ID", "42")
    supervisor = build_supervisor(tmp_path)

    shutdown_env = supervisor._shutdown_env()

    assert "OPENAI_API_KEY" not in shutdown_env
    assert "TFG_GO2_AUTHORITY_KEY" not in shutdown_env
    assert "HTTPS_PROXY" not in shutdown_env
    assert shutdown_env["NO_PROXY"] == "127.0.0.1,localhost,::1"
    assert shutdown_env["ROS_DOMAIN_ID"] == "42"


def test_actuating_emergency_stop_does_not_hide_failed_sdk_with_zero_twist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    supervisor = build_supervisor(tmp_path)
    supervisor._set_state(
        mode="HARDWARE_MICRO_LAB",
        operation="running",
        status="ready",
        real_mode_armed=True,
    )
    monkeypatch.setattr(
        supervisor,
        "_post_gateway_emergency_stop",
        lambda: {
            "available": True,
            "data": {
                "outcome": {"accepted": True, "executed": True},
                "emergency_stop": {
                    "direct_zero_twist_published": True,
                    "sdk_stop_dispatched": False,
                    "sdk_stop_state": "priority_stop_failed",
                },
            },
        },
    )

    result = supervisor.emergency_stop()

    assert result["ros_stop_requested"] is False
    assert result["physical_stop_confirmed"] is False
    assert "priority_stop_dispatched" in result["errors"][0]


def test_emergency_stop_rejects_uncorrelated_sdk_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    supervisor = build_supervisor(tmp_path)
    supervisor._set_state(
        mode="HARDWARE_MICRO_LAB", operation="running", status="ready"
    )
    monkeypatch.setattr(
        supervisor,
        "_post_gateway_emergency_stop",
        lambda: {
            "available": True,
            "data": {
                "emergency_stop": {
                    "sdk_stop_dispatched": True,
                    "sdk_stop_state": "priority_stop_dispatched",
                    "bridge_command_id": "",
                }
            },
        },
    )

    result = supervisor.emergency_stop()

    assert result["ros_stop_requested"] is False
    assert result["local_shutdown_completed"] is True
    assert "command_id correlacionado" in result["errors"][0]


def test_real_operational_truth_never_infers_motion_permission_from_phase(
    tmp_path: Path,
) -> None:
    supervisor = build_supervisor(tmp_path)

    truth = supervisor.real_operational_truth(
        {
            **supervisor._default_state(),
            "mode": "HARDWARE_MICRO_LAB",
            "operation": "running",
            "status": "ready",
            "real_mode_configured": True,
            "real_mode_policy": {
                "label": "Go2 micro-movimientos",
                "movement": "micro",
            },
            "runtime_action": {
                "available": True,
                "url": "http://127.0.0.1:8000/api/runtime/action-state",
                "state": {"phase": "idle", "action": "none"},
            },
            "go2_readiness": {"status": "PASS", "fail": 0},
        }
    )

    assert truth["configured_phase"]["configured"] is True
    assert truth["ros_action"]["available"] is True
    assert truth["motion_permitted"] is False
    assert truth["motion_permission"] == "blocked"
    assert any(
        gate["gate"] == "telemetria_motion_gate" for gate in truth["blocking_gates"]
    )


def test_real_operational_truth_opens_only_with_fresh_live_gates_and_vendor_ids(
    tmp_path: Path,
) -> None:
    supervisor = build_supervisor(tmp_path)
    truth = supervisor.real_operational_truth(
        {
            **supervisor._default_state(),
            "mode": "HARDWARE_MICRO_LAB",
            "launched_profile": "HARDWARE_MICRO_LAB",
            "real_mode_configured": True,
            "real_mode_policy": {"label": "Go2 micro", "movement": "micro"},
            "gateway_runtime_contract": {
                "available": True,
                "data": {
                    "target_mode": "HARDWARE",
                    "deployment_profile": "HARDWARE_MICRO_LAB",
                },
            },
            "runtime_action": {
                "available": True,
                "state": {"phase": "idle", "action": "none"},
            },
            "go2_readiness": {"status": "PASS", "fail": 0},
            "release_gate": {"eligible": True},
            "go2_command_set": {
                "verified_on_robot": True,
                "approval": {
                    "configured": True,
                    "valid": True,
                    "status": "valid",
                    "approval_id": "pytest-approval",
                },
            },
            "go2_bridge": {
                "available": True,
                "data": {
                    "available": True,
                    "fresh": True,
                    "state": {
                        "state": "ready",
                        "backend": "sdk2",
                        "armed": True,
                    },
                },
            },
            "motion_safety": {
                "available": True,
                "data": {
                    "available": True,
                    "fresh": True,
                    "age_seconds": 0.1,
                    "state": {
                        "target_mode": "HARDWARE_MICRO_LAB",
                        "movement_allowed": True,
                        "navigation_allowed": False,
                        "blocking_reasons": [],
                    },
                },
            },
        }
    )

    assert truth["motion_permitted"] is True
    assert truth["motion_permission"] == "allowed"
    assert truth["blocking_gates"] == []
    assert truth["telemetry"]["motion_gate_available"] is True
    assert truth["runtime_profile"]["matches_configured_phase"] is True


def test_process_snapshot_hides_dead_pid_file_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    supervisor = build_supervisor(tmp_path)
    pid_file = supervisor.repo_root / "var" / "voice_nav2_demo" / "latest" / "pids.env"
    pid_file.parent.mkdir(parents=True)
    pid_file.write_text(
        "DEAD_PID=99999999\nLIVE_PID=12345\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "control_center.supervisor.pid_is_alive", lambda pid: pid == 12345
    )

    snapshot = supervisor.process_snapshot()

    assert snapshot["tracked"] == [
        {"source": "simulation", "name": "LIVE_PID", "pid": 12345, "alive": True}
    ]


def test_run_test_uses_allowlisted_command(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)

    result = supervisor.run_test("doctor_bootstrap_ready")

    assert result["status"] == "PASS"
    assert result["test"] == "doctor_bootstrap_ready"


def test_semantic_gemini_smoke_is_allowlisted_from_control_center(
    tmp_path: Path,
) -> None:
    seen: list[list[str]] = []

    def runner(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        seen.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    supervisor = ControlCenterSupervisor(
        repo_root=build_repo(tmp_path),
        runner=runner,
        popen_factory=InstantPopen,
        async_start_jobs=False,
        network_probes_enabled=False,
    )

    result = supervisor.run_test("smoke_semantic_gemini_config")

    assert result["status"] == "PASS"
    assert result["test"] == "smoke_semantic_gemini_config"
    assert seen == [["bash", "scripts/smoke_semantic_gemini_config.sh"]]


def test_semantic_local_model_smoke_is_allowlisted_from_control_center(
    tmp_path: Path,
) -> None:
    seen: list[list[str]] = []

    def runner(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        seen.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    supervisor = ControlCenterSupervisor(
        repo_root=build_repo(tmp_path),
        runner=runner,
        popen_factory=InstantPopen,
        async_start_jobs=False,
        network_probes_enabled=False,
    )

    result = supervisor.run_test("smoke_semantic_local_model_config")

    assert result["status"] == "PASS"
    assert result["test"] == "smoke_semantic_local_model_config"
    assert seen == [["bash", "scripts/smoke_semantic_local_model_config.sh"]]


def test_go2_static_readiness_is_allowlisted_from_control_center(
    tmp_path: Path,
) -> None:
    seen: list[list[str]] = []

    def runner(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        seen.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    supervisor = ControlCenterSupervisor(
        repo_root=build_repo(tmp_path),
        runner=runner,
        popen_factory=InstantPopen,
        async_start_jobs=False,
        network_probes_enabled=False,
    )

    result = supervisor.run_test("go2_static_readiness")

    assert result["status"] == "PASS"
    assert result["test"] == "go2_static_readiness"
    assert seen == [
        [
            "bash",
            "scripts/go2_lab_static_readiness.sh",
            "--no-preflight",
            "--no-ping",
            "--no-probe",
        ]
    ]


def test_lab_discovery_preview_is_allowlisted_from_control_center(
    tmp_path: Path,
) -> None:
    seen: list[list[str]] = []

    def runner(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        seen.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    supervisor = ControlCenterSupervisor(
        repo_root=build_repo(tmp_path),
        runner=runner,
        popen_factory=InstantPopen,
        async_start_jobs=False,
        network_probes_enabled=False,
    )

    result = supervisor.run_test("preview_lab_discovery_map")

    assert result["status"] == "PASS"
    assert result["test"] == "preview_lab_discovery_map"
    assert seen == [
        [
            "bash",
            "scripts/render_lab_discovery_map_preview.sh",
            "--seed",
            "42",
            "--min-objects",
            "8",
            "--max-objects",
            "8",
        ]
    ]
    assert (
        supervisor.state()["commands"]["tests"]["preview_lab_discovery_map"]["label"]
        == "Preview mapa lab_discovery"
    )


def test_lab_discovery_preview_artifacts_are_reported_from_safe_evidence_root(
    tmp_path: Path,
) -> None:
    repo = build_repo(tmp_path)
    artifact_dir = repo / "var/control_center/evidence/lab_discovery_map/unit"
    artifact_dir.mkdir(parents=True)
    svg = artifact_dir / "map_preview.svg"
    summary = artifact_dir / "map_preview.json"
    svg.write_text("<svg />", encoding="utf-8")
    summary.write_text("{}", encoding="utf-8")

    def runner(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        stdout = kwargs["stdout"]
        stdout.write(f"[PASS] Preview lab_discovery: {svg}\n")
        stdout.write(f"[INFO] Summary: {summary}\n")
        stdout.write("[PASS] Preview lab_discovery: /tmp/outside.svg\n")
        return subprocess.CompletedProcess(command, 0, "", "")

    supervisor = ControlCenterSupervisor(
        repo_root=repo,
        runner=runner,
        popen_factory=InstantPopen,
        async_start_jobs=False,
        network_probes_enabled=False,
    )

    result = supervisor.run_test("preview_lab_discovery_map")

    assert result["status"] == "PASS"
    assert result["artifacts"]["kind"] == "lab_discovery_map_preview"
    assert result["artifacts"]["files"]["map_preview_svg"]["path"] == str(svg)
    assert (
        result["artifacts"]["files"]["map_preview_json"]["media_type"]
        == "application/json"
    )
    assert "/tmp/outside.svg" not in json.dumps(result["artifacts"])


def test_lab_discovery_release_gate_is_allowlisted_from_control_center(
    tmp_path: Path,
) -> None:
    seen: list[list[str]] = []

    def runner(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        seen.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    supervisor = ControlCenterSupervisor(
        repo_root=build_repo(tmp_path),
        runner=runner,
        popen_factory=InstantPopen,
        async_start_jobs=False,
        network_probes_enabled=False,
    )

    result = supervisor.run_test("validate_lab_discovery_release")

    assert result["status"] == "PASS"
    assert seen == [["bash", "scripts/validate_lab_discovery_release.sh"]]
    contract = supervisor.state()["commands"]["tests"]["validate_lab_discovery_release"]
    assert contract == {"label": "Gate lab_discovery completo", "timeout": 1800}


def test_lab_discovery_release_artifacts_stay_under_safe_evidence_root(
    tmp_path: Path,
) -> None:
    repo = build_repo(tmp_path)
    artifact_dir = repo / "var/control_center/evidence/lab_discovery_release/unit"
    artifact_dir.mkdir(parents=True)
    smoke_log = artifact_dir / "smoke.log"
    summary_json = artifact_dir / "summary.json"
    summary_markdown = artifact_dir / "summary.md"
    gate_json = artifact_dir / "gate.json"
    smoke_log.write_text("complete\n", encoding="utf-8")
    summary_json.write_text("{}\n", encoding="utf-8")
    summary_markdown.write_text("# summary\n", encoding="utf-8")
    gate_json.write_text(
        json.dumps({"schema": "tfg.lab-discovery-release.v1", "status": "PASS"}),
        encoding="utf-8",
    )

    def runner(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        stdout = kwargs["stdout"]
        stdout.write(f"[INFO] Smoke log: {smoke_log}\n")
        stdout.write(f"[INFO] Summary JSON: {summary_json}\n")
        stdout.write(f"[INFO] Summary Markdown: {summary_markdown}\n")
        stdout.write(f"[INFO] Gate JSON: {gate_json}\n")
        stdout.write("[INFO] Gate JSON: /tmp/outside.json\n")
        return subprocess.CompletedProcess(command, 0, "", "")

    supervisor = ControlCenterSupervisor(
        repo_root=repo,
        runner=runner,
        popen_factory=InstantPopen,
        async_start_jobs=False,
        network_probes_enabled=False,
    )

    result = supervisor.run_test("validate_lab_discovery_release")

    assert result["artifacts"]["kind"] == "lab_discovery_release"
    assert result["artifacts"]["status"] == "PASS"
    assert set(result["artifacts"]["files"]) == {
        "smoke_log",
        "summary_json",
        "summary_markdown",
        "gate_json",
    }
    assert "/tmp/outside.json" not in json.dumps(result["artifacts"])


def test_go2_static_readiness_artifacts_are_reported_from_safe_root(
    tmp_path: Path,
) -> None:
    repo = build_repo(tmp_path)
    artifact_dir = repo / "var/go2_lab_safe/static_readiness_unit"
    artifact_dir.mkdir(parents=True)
    (artifact_dir / "summary.txt").write_text(
        "\n".join(
            [
                "Go2 static readiness",
                "status=WARN",
                "interface=enp2s0",
                "ros_domain_id=42",
                "rmw=rmw_cyclonedds_cpp",
                "pass=4",
                "warn=2",
                "fail=0",
                f"logs={artifact_dir}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (artifact_dir / "env.txt").write_text("ROS_DOMAIN_ID=42\n", encoding="utf-8")
    (artifact_dir / "blocked_motion_policy.txt").write_text(
        "No ejecutar movimiento real.\n", encoding="utf-8"
    )

    def runner(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        assert command == [
            "bash",
            "scripts/go2_lab_static_readiness.sh",
            "--no-preflight",
            "--no-ping",
            "--no-probe",
        ]
        stdout = kwargs["stdout"]
        stdout.write(f"Logs: {artifact_dir}\n")
        stdout.write("logs=/tmp/outside\n")
        return subprocess.CompletedProcess(command, 0, "", "")

    supervisor = ControlCenterSupervisor(
        repo_root=repo,
        runner=runner,
        popen_factory=InstantPopen,
        async_start_jobs=False,
        network_probes_enabled=False,
    )

    result = supervisor.run_test("go2_static_readiness")

    assert result["status"] == "PASS"
    assert result["artifacts"]["kind"] == "go2_static_readiness"
    assert result["artifacts"]["summary"]["status"] == "WARN"
    assert result["artifacts"]["summary"]["pass"] == 4
    assert result["artifacts"]["summary"]["warn"] == 2
    assert result["artifacts"]["summary"]["fail"] == 0
    assert result["artifacts"]["files"]["summary_txt"]["path"] == str(
        artifact_dir / "summary.txt"
    )
    assert (
        result["artifacts"]["files"]["blocked_motion_policy_txt"]["media_type"]
        == "text/plain"
    )
    assert "/tmp/outside" not in json.dumps(result["artifacts"])


def test_hri_utterance_eval_artifact_is_reported_from_safe_evidence_root(
    tmp_path: Path,
) -> None:
    repo = build_repo(tmp_path)
    artifact_dir = repo / "var/control_center/evidence/hri_utterance"
    artifact_dir.mkdir(parents=True)
    report = artifact_dir / "latest.json"
    report.write_text(
        json.dumps(
            {
                "corpus_version": "2026.07-test",
                "total_scenarios": 2,
                "total_turns": 3,
                "passed_scenarios": 2,
                "failed_scenarios": 0,
                "pass_rate": 1.0,
                "expectation_summary": {
                    "total": 4,
                    "passed": 4,
                    "failed": 0,
                    "by_prefix": {"semantic_interpreter": {"total": 1, "passed": 1}},
                },
            }
        ),
        encoding="utf-8",
    )

    def runner(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        assert command == [
            "bash",
            "-lc",
            "TFG_HRI_UTTERANCE_REPORT="
            "var/control_center/evidence/hri_utterance/latest.json "
            "scripts/smoke_hri_utterance_eval.sh",
        ]
        stdout = kwargs["stdout"]
        stdout.write(f"[INFO] Report: {report}\n")
        stdout.write("[INFO] Report: /tmp/outside.json\n")
        return subprocess.CompletedProcess(command, 0, "", "")

    supervisor = ControlCenterSupervisor(
        repo_root=repo,
        runner=runner,
        popen_factory=InstantPopen,
        async_start_jobs=False,
        network_probes_enabled=False,
    )

    result = supervisor.run_test("smoke_hri_utterance_eval")

    assert result["status"] == "PASS"
    assert result["artifacts"]["kind"] == "hri_utterance_eval"
    assert result["artifacts"]["files"]["report_json"]["path"] == str(report)
    assert result["artifacts"]["summary"]["pass_rate"] == 1.0
    assert (
        result["artifacts"]["summary"]["expectation_summary"]["by_prefix"][
            "semantic_interpreter"
        ]["passed"]
        == 1
    )
    assert "/tmp/outside.json" not in json.dumps(result["artifacts"])


def test_evidence_export_runs_selected_tests(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)

    result = supervisor.export_evidence(
        tests=["doctor_bootstrap_ready"], include_diagnostics=False
    )

    evidence_dir = Path(result["directory"])
    assert (evidence_dir / "selected_tests.json").exists()
    assert (evidence_dir / "control_state.json").exists()
    assert "doctor_bootstrap_ready" in (evidence_dir / "selected_tests.json").read_text(
        encoding="utf-8"
    )


def test_evidence_export_includes_readiness_gates(tmp_path: Path) -> None:
    repo = build_repo(tmp_path)
    write_complete_hri_release(
        repo,
        checks=("pytest_fast_offline",),
    )
    readiness_dir = repo / "var" / "go2_lab_safe" / "static_readiness_unit"
    readiness_dir.mkdir(parents=True)
    (repo / "var" / "go2_lab_safe" / "static_readiness_latest.txt").write_text(
        str(readiness_dir) + "\n",
        encoding="utf-8",
    )
    (readiness_dir / "summary.txt").write_text(
        "\n".join(
            [
                "Go2 static readiness",
                "status=WARN",
                "pass=5",
                "warn=24",
                "fail=0",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    supervisor = ControlCenterSupervisor(
        repo_root=repo,
        runner=fake_runner,
        popen_factory=InstantPopen,
        async_start_jobs=False,
        network_probes_enabled=False,
    )

    result = supervisor.export_evidence(tests=[], include_diagnostics=False)

    evidence_dir = Path(result["directory"])
    gates = json.loads((evidence_dir / "readiness_gates.json").read_text())
    summary = (evidence_dir / "SUMMARY.md").read_text(encoding="utf-8")
    assert gates["schema"] == "tfg.control_center.readiness_gates.v1"
    assert gates["release_gate"]["status"] == "PASS"
    assert gates["go2_readiness"]["status"] == "WARN"
    assert gates["go2_readiness"]["fail"] == 0
    assert gates["policy"]["cloud_required"] is False
    assert "readiness_gates.json" in summary


def test_evidence_export_includes_contract_snapshot_when_diagnostics_enabled(
    tmp_path: Path,
) -> None:
    supervisor = build_supervisor(tmp_path)

    result = supervisor.export_evidence(tests=[], include_diagnostics=True)

    evidence_dir = Path(result["directory"])
    assert (evidence_dir / "contracts.json").exists()
    assert "action_contract" in (evidence_dir / "contracts.json").read_text(
        encoding="utf-8"
    )
    assert (evidence_dir / "visual_capture.json").exists()
    assert (evidence_dir / "ui_static" / "control.html").exists()
    assert result["visual_evidence"]["status"] in {
        "no_graphical_session",
        "static_snapshot_only",
        "captured",
    }


def test_evidence_export_redacts_sensitive_state_and_events(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)
    supervisor._set_state(
        gateway_url="http://user:secret-token@example.local/demo",
        last_error="CONTROL_SECRET=redaction-fixture-value",
    )
    supervisor.emit(
        "warn",
        "Evento con secreto",
        {
            "EXTERNAL_TOKEN": "redaction-token-value",
            "nested": ["SESSION_TOKEN=redaction-token-value"],
        },
    )

    result = supervisor.export_evidence(tests=[], include_diagnostics=False)

    evidence_dir = Path(result["directory"])
    exported = (evidence_dir / "control_state.json").read_text(encoding="utf-8") + (
        evidence_dir / "events.json"
    ).read_text(encoding="utf-8")
    assert "secret-token" not in exported
    assert "redaction-fixture-value" not in exported
    assert "redaction-token-value" not in exported
    assert "[REDACTED]" in exported


def test_evidence_export_records_visual_capture_attempts_when_display_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setenv("PATH", "")
    supervisor = build_supervisor(tmp_path)

    result = supervisor.export_evidence(tests=[], include_diagnostics=False)

    evidence_dir = Path(result["directory"])
    capture = json.loads(
        (evidence_dir / "visual_capture.json").read_text(encoding="utf-8")
    )
    assert "display" in capture
    assert "attempts" in capture
    assert capture["status"] in {"static_snapshot_only", "captured"}


def test_contract_snapshot_uses_gateway_allowlist_and_handles_unavailable_gateway(
    tmp_path: Path,
) -> None:
    supervisor = build_supervisor(tmp_path)

    snapshot = supervisor.contract_snapshot()

    assert snapshot["summary"]["actions"] == 0
    assert snapshot["contracts"]["action_contract"]["available"] is False
    with pytest.raises(ValueError, match="Endpoint gateway no permitido"):
        supervisor._fetch_gateway_json("/api/not-allowed")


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


def test_runtime_config_uses_prepared_host_go2_interface(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TFG_GO2_INTERFACE", "eno1")
    supervisor = build_supervisor(tmp_path)

    assert supervisor._read_runtime_config()["go2_interface"] == "eno1"


def test_runtime_config_migrates_only_the_legacy_go2_interface(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TFG_GO2_INTERFACE", raising=False)
    supervisor = build_supervisor(tmp_path)
    assert supervisor._read_runtime_config()["go2_interface"] == ""

    monkeypatch.setenv("TFG_GO2_INTERFACE", "eno1")
    assert supervisor._read_runtime_config()["go2_interface"] == "eno1"

    supervisor.update_runtime_config({"go2_interface": "enxoperator"})
    assert supervisor._read_runtime_config()["go2_interface"] == "enxoperator"


def test_runtime_config_rejects_fastdds_and_bad_domain(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)

    with pytest.raises(ValueError, match="RMW no soportado"):
        supervisor.update_runtime_config({"rmw_implementation": "rmw_fastrtps_cpp"})

    with pytest.raises(ValueError, match="ROS_DOMAIN_ID"):
        supervisor.update_runtime_config({"ros_domain_id": "999"})


def test_control_center_app_exposes_required_routes(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)
    app = create_app(supervisor)
    paths = {getattr(route, "path", "") for route in app.routes}

    assert "/control" in paths
    assert "/demo" in paths
    assert "/api/control/state" in paths
    assert "/api/control/audio-preview" in paths
    assert "/api/control/start-simulation" in paths
    assert "/api/control/start-real-safe" in paths
    assert "/api/control/emergency-stop" in paths
    assert "/api/control/runtime-config" in paths
    assert "/api/control/resources" in paths
    assert "/api/control/rosbag/start" in paths
    assert "/api/control/contracts" in paths
    assert "/api/control/evidence/export" in paths
    assert (
        supervisor.state()["commands"]["tools"]["rviz_sim"]["requires_display"] is True
    )


def test_control_center_audio_preview_proxies_multipart_same_origin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict[str, object] = {}

    async def fake_post(body: bytes, content_type: str) -> httpx.Response:
        captured.update(body=body, content_type=content_type)
        return httpx.Response(
            200,
            json={"transcription": {"transcript": "mira que objetos hay"}},
            headers={"content-type": "application/json"},
        )

    monkeypatch.setattr(control_center_app, "_post_audio_to_gateway", fake_post)
    client = TestClient(create_app(build_supervisor(tmp_path)))

    response = client.post(
        "/api/control/audio-preview",
        files={"audio": ("command.wav", b"RIFF-test-audio", "audio/wav")},
    )

    assert response.status_code == 200
    assert response.json()["transcription"]["transcript"] == "mira que objetos hay"
    assert b"RIFF-test-audio" in captured["body"]
    assert str(captured["content_type"]).startswith("multipart/form-data;")
    assert response.headers["cache-control"] == "no-store"


def test_control_center_audio_preview_reports_gateway_startup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def unavailable(_body: bytes, _content_type: str) -> httpx.Response:
        request = httpx.Request("POST", control_center_app.AUDIO_PREVIEW_GATEWAY_URL)
        raise httpx.ConnectError("connection refused", request=request)

    monkeypatch.setattr(control_center_app, "_post_audio_to_gateway", unavailable)
    client = TestClient(create_app(build_supervisor(tmp_path)))

    response = client.post(
        "/api/control/audio-preview",
        files={"audio": ("command.webm", b"audio", "audio/webm")},
    )

    assert response.status_code == 503
    assert "Gateway" in response.json()["detail"]
    assert "Levantar todo" in response.json()["detail"]


def test_control_center_resources_endpoint_is_observability_only(
    tmp_path: Path,
) -> None:
    supervisor = build_supervisor(tmp_path)
    app = create_app(supervisor)
    client = TestClient(app)

    response = client.get("/api/control/resources")

    assert response.status_code == 200
    payload = response.json()
    assert payload["schema"] == "tfg.control_center.resources.v1"
    assert payload["policy"]["gpu_reset_allowed"] is False
    assert payload["policy"]["shutdown_action"] == "terminate_owned_processes_only"
    assert payload["policy"]["cloud_required"] is False


def test_control_center_resources_endpoint_removes_private_probe_details(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    supervisor = build_supervisor(tmp_path)
    monkeypatch.setattr(
        supervisor,
        "resources_snapshot",
        lambda: {
            "ram": {"available": False, "error": "/home/operator/.keys/authority.pem"},
            "gpu": {
                "available": False,
                "source": "nvidia-smi",
                "error": "subprocess failed --api-key=private-api-key /tmp/raw.log",
                "devices": [{"name": "NVIDIA API_KEY=private-api-key"}],
                "processes": [
                    {
                        "pid": 1234,
                        "name": "python --api-key=private-api-key",
                        "memory_used_mib": 512,
                    }
                ],
                "warnings": ["gpu_vram_high", "unexpected-warning"],
            },
        },
    )

    response = TestClient(create_app(supervisor)).get("/api/control/resources")

    assert response.status_code == 200
    payload = response.json()
    serialized = json.dumps(payload)
    assert "/home/operator" not in serialized
    assert "private-api-key" not in serialized
    assert "subprocess failed" not in serialized
    assert payload["ram"]["error"] == "meminfo_unavailable"
    assert payload["gpu"]["error"] == "resource_probe_unavailable"
    assert payload["gpu"]["devices"] == [{}]
    assert payload["gpu"]["processes"] == [{"pid": 1234, "memory_used_mib": 512}]
    assert payload["gpu"]["warnings"] == ["gpu_vram_high"]


def test_control_center_serves_only_safe_evidence_files(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)
    evidence_file = supervisor.evidence_dir / "lab_discovery_map/unit/map_preview.json"
    evidence_file.parent.mkdir(parents=True)
    evidence_file.write_text("{}", encoding="utf-8")
    outside = supervisor.repo_root / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    client = TestClient(create_app(supervisor))

    ok = client.get(
        "/api/control/evidence/file",
        params={"path": str(evidence_file.relative_to(supervisor.repo_root))},
    )
    rejected = client.get("/api/control/evidence/file", params={"path": str(outside)})

    assert ok.status_code == 200
    assert ok.text == "{}"
    assert rejected.status_code == 409


def test_control_center_serves_latest_simulation_snapshot_without_internal_path(
    tmp_path: Path,
) -> None:
    supervisor = build_supervisor(tmp_path)
    snapshot_dir = supervisor.repo_root / "var" / "sim_snapshots"
    snapshot_dir.mkdir(parents=True)
    older = snapshot_dir / "snapshot-old.ppm"
    latest = snapshot_dir / "snapshot-latest.ppm"
    older.write_bytes(b"P6\n1 1\n255\n\x00\x00\x00")
    latest_payload = b"P6\n2 1\n255\n\xff\x00\x00\x00\xff\x00"
    latest.write_bytes(latest_payload)
    os.utime(older, ns=(1, 1))
    os.utime(latest, ns=(2, 2))

    response = TestClient(create_app(supervisor)).get(
        "/api/control/simulation-snapshot"
    )

    assert response.status_code == 200
    assert response.content == latest_payload
    assert response.headers["content-type"].startswith("image/x-portable-pixmap")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert str(supervisor.repo_root) not in str(response.headers)
    assert str(supervisor.repo_root) not in response.text


def test_control_center_selects_front_and_orbital_snapshot_views(
    tmp_path: Path,
) -> None:
    supervisor = build_supervisor(tmp_path)
    snapshot_dir = supervisor.repo_root / "var" / "sim_snapshots"
    snapshot_dir.mkdir(parents=True)
    front_payload = b"P6\n1 1\n255\n\x10\x20\x30"
    external_payload = b"P6\n1 1\n255\n\x40\x50\x60"
    (snapshot_dir / "20260723_front_000001.ppm").write_bytes(front_payload)
    (snapshot_dir / "20260723_external_000001.ppm").write_bytes(external_payload)
    client = TestClient(create_app(supervisor))

    front = client.get(
        "/api/control/simulation-snapshot",
        params={"camera": "front"},
    )
    external = client.get(
        "/api/control/simulation-snapshot",
        params={"camera": "external"},
    )
    rejected = client.get(
        "/api/control/simulation-snapshot",
        params={"camera": "unknown"},
    )

    assert front.status_code == 200
    assert front.content == front_payload
    assert "fotografia-front.ppm" in front.headers["content-disposition"]
    assert external.status_code == 200
    assert external.content == external_payload
    assert "fotografia-external.ppm" in external.headers["content-disposition"]
    assert rejected.status_code == 404


def test_control_center_snapshot_route_ignores_symlinks_and_has_generic_404(
    tmp_path: Path,
) -> None:
    supervisor = build_supervisor(tmp_path)
    snapshot_dir = supervisor.repo_root / "var" / "sim_snapshots"
    snapshot_dir.mkdir(parents=True)
    outside = tmp_path / "private.ppm"
    outside.write_bytes(b"P6\n1 1\n255\n\xff\xff\xff")
    (snapshot_dir / "snapshot.ppm").symlink_to(outside)

    response = TestClient(create_app(supervisor)).get(
        "/api/control/simulation-snapshot"
    )

    assert response.status_code == 404
    assert "fotografia simulada" in response.json()["detail"].lower()
    assert str(outside) not in response.text
    assert str(supervisor.repo_root) not in response.text


def test_control_center_payload_models_keep_safe_defaults() -> None:
    simulation = SimulationStartRequest()
    runtime = RuntimeConfigRequest(rmw_implementation="rmw_cyclonedds_cpp")

    assert simulation.scenario == "lab_discovery"
    assert simulation.backend == "whisper"
    assert simulation.force_stop_existing is True
    assert runtime.rmw_implementation == "rmw_cyclonedds_cpp"


def test_state_exposes_ui_locks(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)
    idle = supervisor.state()
    supervisor._set_state(mode="SIMULATION", operation="starting", status="starting")
    starting = supervisor.state()

    assert idle["ui_locks"]["can_start_simulation"] is True
    assert idle["ui_locks"]["can_stop"] is False
    assert starting["ui_locks"]["transitioning"] is True
    assert starting["ui_locks"]["can_start_real_safe"] is False


def test_startup_reconciles_stale_transition_without_live_processes(
    tmp_path: Path,
) -> None:
    supervisor = build_supervisor(tmp_path)
    stale = supervisor._default_state()
    stale.update(
        {
            "mode": "SIMULATION",
            "operation": "starting",
            "status": "starting",
            "run_id": "stale-run",
            "updated_at": "2025-01-01T00:00:00+00:00",
        }
    )
    supervisor.state_file.write_text(json.dumps(stale), encoding="utf-8")

    reconciled = supervisor.reconcile_stale_state()

    assert reconciled["mode"] == "IDLE"
    assert reconciled["operation"] == "idle"
    assert reconciled["status"] == "ready"
    assert "no habia procesos vivos" in str(reconciled["last_error"])


def test_state_exposes_runtime_action_snapshot(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)
    supervisor.gateway_runtime_action_state = lambda: {
        "available": True,
        "state": {
            "phase": "completed",
            "action": "go_to_pose",
            "action_id": "action-123",
            "command_id": "command-456",
            "can_accept_normal_command": True,
        },
    }

    state = supervisor.state()

    assert state["runtime_action"]["available"] is True
    assert state["runtime_action"]["state"]["phase"] == "completed"
    assert state["runtime_action"]["state"]["action_id"] == "action-123"
    assert state["runtime_action"]["state"]["command_id"] == "command-456"
    assert (
        "/tfg/hri/action_state"
        in state["commands"]["rosbag_presets"]["simulation_core"]
    )


def test_state_exposes_semantic_backend_contract(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)
    supervisor.semantic_interpreter_status = lambda: {
        "available": True,
        "active_backend": "rules_fallback",
        "configured_backend": "local_model",
        "supported_backends": ["rules", "local_model", "api_model", "cloud_gemini"],
        "default_backend": "rules",
        "may_publish_ros": False,
        "may_call_task_manager": False,
        "cloud": {
            "provider": "gemini",
            "configured": True,
            "api_key_configured": False,
            "model": "gemini-test",
            "models": ["gemini-test", "gemini-backup"],
            "timeout_seconds": 2.0,
            "attempted": False,
            "request_in_flight": True,
            "backoff_active": True,
            "backoff_remaining_seconds": 28.4,
            "backoff_reason": "rate_limited",
            "backoff_models": {
                "gemini-test": {
                    "remaining_seconds": 28.4,
                    "reason": "rate_limited",
                }
            },
            "min_interval_seconds": 12.0,
            "cooldown_active": True,
            "cooldown_remaining_seconds": 8.4,
            "cooldown_models": {
                "gemini-test": {
                    "remaining_seconds": 8.4,
                    "reason": "rate_limit_guard",
                }
            },
        },
        "backend_contract": {
            "fallback_required": True,
            "dialogue_only_text_fragments": [
                "que ves",
                "mira alrededor",
                "ayuda",
                "dime tus opciones",
            ],
            "forbidden_capabilities": [
                "publish_ros",
                "call_task_manager",
                "execute_motion",
            ],
        },
    }

    state = supervisor.state()

    semantic = state["semantic_interpreter"]
    assert semantic["active_backend"] == "rules_fallback"
    assert semantic["cloud"]["configured"] is True
    assert semantic["cloud"]["api_key_configured"] is False
    assert semantic["cloud"]["model"] == "gemini-test"
    assert semantic["cloud"]["models"] == ["gemini-test", "gemini-backup"]
    assert semantic["cloud"]["request_in_flight"] is True
    assert semantic["cloud"]["cooldown_active"] is True
    assert semantic["cloud"]["cooldown_remaining_seconds"] == 8.4
    assert semantic["cloud"]["backoff_active"] is True
    assert semantic["cloud"]["backoff_reason"] == "rate_limited"
    assert (
        semantic["cloud"]["backoff_models"]["gemini-test"]["reason"] == "rate_limited"
    )
    assert semantic["supported_backends"] == [
        "rules",
        "local_model",
        "api_model",
        "cloud_gemini",
    ]
    assert semantic["default_backend"] == "rules"
    assert semantic["backend_contract"]["fallback_required"] is True
    assert (
        "mira alrededor" in semantic["backend_contract"]["dialogue_only_text_fragments"]
    )
    assert "ayuda" in semantic["backend_contract"]["dialogue_only_text_fragments"]
    assert "execute_motion" in semantic["backend_contract"]["forbidden_capabilities"]


def test_semantic_interpreter_status_preserves_cloud_backoff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    supervisor = build_supervisor(tmp_path)

    monkeypatch.setattr(
        supervisor,
        "_fetch_gateway_json",
        lambda *_args, **_kwargs: {
            "available": True,
            "data": {
                "runtime_status": "semantic_interpreter_cloud_gemini",
                "provider": {
                    "configured_backend": "cloud_gemini",
                    "active_backend": "rules_fallback",
                    "release_tier": "guarded_operational",
                    "strict_promotion": False,
                    "supported_backends": ["rules", "cloud_gemini"],
                    "default_backend": "rules",
                    "optional_model_enabled": True,
                    "may_publish_ros": False,
                    "may_call_task_manager": False,
                    "fallback": "Gemini temporarily unavailable",
                    "local_model": {
                        "provider": "local_http",
                        "configured": True,
                        "endpoint_configured": True,
                        "endpoint_is_loopback": True,
                        "model": "tfg-semantic-qwen3",
                        "format": "ollama_chat",
                        "keep_alive": "30m",
                        "attempted": True,
                        "first_before_cloud": True,
                        "timeout_seconds": 2.0,
                    },
                    "cloud": {
                        "provider": "gemini",
                        "configured": True,
                        "api_key_configured": True,
                        "model": "gemini-3.1-flash-lite",
                        "models": [
                            "gemini-3.1-flash-lite",
                            "gemini-3.5-flash",
                            "gemini-2.5-flash-lite",
                            "gemini-2.5-flash",
                        ],
                        "timeout_seconds": 6.0,
                        "attempted": False,
                        "request_in_flight": True,
                        "backoff_active": True,
                        "backoff_remaining_seconds": 29.7,
                        "backoff_reason": "unavailable",
                        "backoff_models": {
                            "gemini-3.1-flash-lite": {
                                "remaining_seconds": 29.7,
                                "reason": "unavailable",
                            }
                        },
                        "min_interval_seconds": 12.0,
                        "cooldown_active": True,
                        "cooldown_remaining_seconds": 7.5,
                        "cooldown_models": {
                            "gemini-3.1-flash-lite": {
                                "remaining_seconds": 7.5,
                                "reason": "rate_limit_guard",
                            }
                        },
                        "per_utterance_budget": {
                            "source": "semantic_interpreter_per_utterance",
                            "max_requests": 2,
                            "total_timeout_seconds": 8.0,
                            "requests_used": 2,
                            "remaining_requests": 0,
                            "elapsed_seconds": 6.4,
                            "exhausted": True,
                            "exhausted_reason": "max_requests",
                        },
                    },
                    "backend_contract": {"fallback_required": True},
                },
            },
        },
    )

    status = supervisor.semantic_interpreter_status()

    assert status["active_backend"] == "rules_fallback"
    assert status["release_tier"] == "guarded_operational"
    assert status["strict_promotion"] is False
    assert status["local_model"] == {
        "provider": "local_http",
        "configured": True,
        "endpoint_configured": True,
        "endpoint_is_loopback": True,
        "model": "tfg-semantic-qwen3",
        "format": "ollama_chat",
        "keep_alive": "30m",
        "attempted": True,
        "first_before_cloud": True,
        "timeout_seconds": 2.0,
    }
    assert status["cloud"]["api_key_configured"] is True
    assert status["cloud"]["models"] == [
        "gemini-3.1-flash-lite",
        "gemini-3.5-flash",
        "gemini-2.5-flash-lite",
        "gemini-2.5-flash",
    ]
    assert status["cloud"]["request_in_flight"] is True
    assert status["cloud"]["min_interval_seconds"] == 12.0
    assert status["cloud"]["cooldown_active"] is True
    assert status["cloud"]["cooldown_remaining_seconds"] == 7.5
    assert status["cloud"]["backoff_active"] is True
    assert status["cloud"]["backoff_reason"] == "unavailable"
    assert status["cloud"]["per_utterance_budget"] == {
        "source": "semantic_interpreter_per_utterance",
        "max_requests": 2,
        "total_timeout_seconds": 8.0,
        "requests_used": 2,
        "remaining_requests": 0,
        "elapsed_seconds": 6.4,
        "exhausted": True,
        "exhausted_reason": "max_requests",
    }
    assert (
        status["cloud"]["backoff_models"]["gemini-3.1-flash-lite"]["reason"]
        == "unavailable"
    )


def test_state_exposes_resource_snapshot(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)

    state = supervisor.state()

    assert state["resources"]["schema"] == "tfg.control_center.resources.v1"
    assert state["resources"]["policy"]["gpu_reset_allowed"] is False
    assert "ram" in state["resources"]
    assert "gpu" in state["resources"]
    assert state["release_gate"]["schema"] == (
        "tfg.control_center.hri_offline_release.v2"
    )
    assert state["release_gate"]["available"] is False
    assert state["release_gate"]["status"] == "missing"
    assert state["release_gate"]["eligible"] is False
    assert state["go2_readiness"]["schema"] == (
        "tfg.control_center.go2_static_readiness.v1"
    )
    assert state["go2_readiness"]["available"] is False
    assert state["go2_readiness"]["status"] == "missing"


def test_state_exposes_latest_hri_offline_release_gate(tmp_path: Path) -> None:
    repo = build_repo(tmp_path)
    _, evidence = write_complete_hri_release(
        repo,
        checks=("asr_readiness", "semantic_gemini_config"),
    )
    supervisor = ControlCenterSupervisor(
        repo_root=repo,
        runner=fake_runner,
        popen_factory=InstantPopen,
        async_start_jobs=False,
        network_probes_enabled=False,
    )

    release_gate = supervisor.state()["release_gate"]

    assert release_gate["available"] is True
    assert release_gate["status"] == "PASS"
    assert release_gate["timestamp"] == evidence["timestamp"]
    assert release_gate["complete"] is True
    assert release_gate["integrity_valid"] is True
    assert release_gate["fresh"] is True
    assert release_gate["eligible"] is True
    assert release_gate["check_count"] == 2
    assert release_gate["passed_count"] == 2
    assert release_gate["failed_count"] == 0
    assert release_gate["summary_path"] == "var/hri_offline_release/latest.json"


@pytest.mark.parametrize(
    ("mutation", "expected_error"),
    [
        ("version", "version_not_v2"),
        ("complete", "execution_incomplete"),
        ("required_results", "required_results_invalid"),
        ("integrity", "integrity_invalid"),
    ],
)
def test_hri_release_gate_fails_closed_on_invalid_v2_contract(
    tmp_path: Path,
    mutation: str,
    expected_error: str,
) -> None:
    repo = build_repo(tmp_path)
    path, original = write_complete_hri_release(repo)
    payload = json.loads(json.dumps(original))
    if mutation == "version":
        payload["version"] = "2026.06.hri-offline-release-v1"
    elif mutation == "complete":
        payload["complete"] = False
    elif mutation == "required_results":
        payload["required_results"] = []
    else:
        payload["integrity"]["missing_checks"] = ["asr_readiness"]
    path.write_text(json.dumps(payload), encoding="utf-8")
    supervisor = ControlCenterSupervisor(
        repo_root=repo,
        runner=fake_runner,
        popen_factory=InstantPopen,
        async_start_jobs=False,
        network_probes_enabled=False,
    )

    release_gate = supervisor.hri_offline_release_snapshot()

    assert release_gate["status"] == "invalid"
    assert release_gate["eligible"] is False
    assert expected_error in release_gate["validation_errors"]


def test_hri_release_gate_rejects_stale_evidence(tmp_path: Path) -> None:
    repo = build_repo(tmp_path)
    path, _ = write_complete_hri_release(repo)
    stale_time = time.time() - supervisor_module.HRI_OFFLINE_RELEASE_MAX_AGE_S - 1
    os.utime(path, (stale_time, stale_time))
    supervisor = ControlCenterSupervisor(
        repo_root=repo,
        runner=fake_runner,
        popen_factory=InstantPopen,
        async_start_jobs=False,
        network_probes_enabled=False,
    )

    release_gate = supervisor.hri_offline_release_snapshot()

    assert release_gate["status"] == "stale"
    assert release_gate["fresh"] is False
    assert release_gate["eligible"] is False
    assert "evidence_stale" in release_gate["validation_errors"]


def test_command_set_approval_snapshot_is_read_only_and_redacted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = build_repo(tmp_path)
    source_allowlist = (
        Path(__file__).resolve().parents[1] / "config/go2/action_allowlist.yaml"
    )
    allowlist = repo / "config/go2/action_allowlist.yaml"
    allowlist.parent.mkdir(parents=True)
    allowlist.write_text(source_allowlist.read_text(encoding="utf-8"), encoding="utf-8")
    approval_path = repo / "var/private/command-set-approval.json"
    monkeypatch.setenv("TFG_GO2_COMMAND_SET_APPROVAL_PATH", str(approval_path))

    def validator(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return {
            "approval_id": "lab-session-20260714",
            "approved_at": "2026-07-14T08:00:00+00:00",
            "expires_at": "2026-07-14T12:00:00+00:00",
            "profiles": ["micro_lab"],
            "command_set": "go2_sport_mode_2026_06",
            "approved_by": "private-operator",
            "robot": {"identity": "sha256:private"},
            "evidence": {"Move": {"path": "var/private/move.log"}},
        }

    monkeypatch.setattr(
        supervisor_module,
        "_go2_command_set_approval_validator",
        lambda: validator,
    )
    supervisor = ControlCenterSupervisor(
        repo_root=repo,
        runner=fake_runner,
        popen_factory=InstantPopen,
        async_start_jobs=False,
        network_probes_enabled=False,
    )

    snapshot = supervisor.go2_command_set_snapshot(mode="HARDWARE_MICRO_LAB")
    rendered = json.dumps(snapshot)

    assert snapshot["verified_on_robot"] is True
    assert snapshot["approval"]["valid"] is True
    assert snapshot["approval"]["read_only"] is True
    assert snapshot["approval"]["activation_effect"] == "none"
    assert snapshot["approval"]["approval_id"] == "lab-session-20260714"
    assert "private-operator" not in rendered
    assert "sha256:private" not in rendered
    assert "move.log" not in rendered
    assert str(approval_path) not in rendered


def test_state_exposes_latest_go2_static_readiness(tmp_path: Path) -> None:
    repo = build_repo(tmp_path)
    readiness_dir = repo / "var" / "go2_lab_safe" / "static_readiness_unit"
    readiness_dir.mkdir(parents=True)
    (repo / "var" / "go2_lab_safe" / "static_readiness_latest.txt").write_text(
        str(readiness_dir) + "\n",
        encoding="utf-8",
    )
    (readiness_dir / "summary.txt").write_text(
        "\n".join(
            [
                "Go2 static readiness",
                "status=WARN",
                "interface=enp2s0",
                "ros_domain_id=0",
                "rmw=rmw_cyclonedds_cpp",
                "ros_localhost_only=unset",
                "pass=5",
                "warn=24",
                "fail=0",
                f"logs={readiness_dir}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    supervisor = ControlCenterSupervisor(
        repo_root=repo,
        runner=fake_runner,
        popen_factory=InstantPopen,
        async_start_jobs=False,
        network_probes_enabled=False,
    )

    readiness = supervisor.state()["go2_readiness"]

    assert readiness["available"] is True
    assert readiness["status"] == "WARN"
    assert readiness["interface"] == "enp2s0"
    assert readiness["ros_domain_id"] == "0"
    assert readiness["rmw"] == "rmw_cyclonedds_cpp"
    assert readiness["pass"] == 5
    assert readiness["warn"] == 24
    assert readiness["fail"] == 0
    assert readiness["summary_path"] == (
        "var/go2_lab_safe/static_readiness_unit/summary.txt"
    )


def test_ui_locks_block_normal_hri_when_runtime_is_busy(tmp_path: Path) -> None:
    supervisor = build_supervisor(tmp_path)
    state = {
        **supervisor._default_state(),
        "mode": "SIMULATION",
        "operation": "running",
        "display": {"available": True},
        "gateway": {"available": True},
        "runtime_action": {
            "state": {
                "phase": "navigating",
                "can_accept_normal_command": False,
            }
        },
    }

    locks = supervisor.ui_locks(state)

    assert locks["action_phase"] == "navigating"
    assert locks["action_can_accept_normal_command"] is False
    assert "Accion ROS en curso" in locks["message"]


def test_control_center_static_ui_uses_runtime_events_and_piper_only() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    static_root = repo_root / "ros2_ws/src/apps/control_center/control_center/static"
    html = (static_root / "control.html").read_text(encoding="utf-8")
    css = (static_root / "control.css").read_text(encoding="utf-8")
    js = (static_root / "control.js").read_text(encoding="utf-8")

    launcher_start = html.index('<section class="simulation-launcher"')
    launcher_options = html.index(
        '<details class="advanced-details simulation-options">'
    )
    activity_start = html.index('<section class="simulation-activity-band"')
    hri_console_start = html.index('<section class="panel hri-console"')

    assert launcher_start < launcher_options < activity_start < hri_console_start
    assert 'class="advanced-details simulation-setup"' not in html
    assert "Ver diagnostico IA y JSON HRI" in html
    assert ">Levantar todo</button>" in html
    assert '<option value="lab_office">Oficina</option>' in html
    for control_id in (
        "scenario-select",
        "start-simulation-button",
        "transcript-value",
        "intent-value",
        "runtime-action-value",
        "runtime-phase-value",
    ):
        assert html.count(f'id="{control_id}"') == 1
    assert ".simulation-launcher-main" in css
    assert ".simulation-activity-band" in css

    assert 'id="runtime-action-value"' in html
    assert 'id="runtime-phase-value"' in html
    assert 'id="emergency-button"' in html
    assert 'id="real-phase-status"' in html
    assert 'id="real-motion-permission"' in html
    assert 'id="real-telemetry-status"' in html
    assert 'id="real-bridge-status"' in html
    assert 'id="real-command-set-status"' in html
    assert 'id="real-release-gate-status"' in html
    assert 'id="real-approval-status"' in html
    assert 'id="real-ros-action-status"' in html
    assert 'id="real-blocking-gates"' in html
    assert 'id="real-emergency-result"' in html
    assert 'id="accept-real-scan-button"' in html
    assert 'id="repeat-real-scan-button"' in html
    assert 'id="asr-backend-value"' in html
    assert 'id="semantic-backend-value"' in html
    assert 'id="semantic-cloud-value"' in html
    assert 'id="semantic-budget-value"' in html
    assert 'id="semantic-boundary-value"' in html
    assert 'id="semantic-contract-value"' in html
    assert 'id="semantic-canonical-value"' in html
    assert 'id="semantic-mapping-value"' in html
    assert 'id="semantic-reparse-boundary-value"' in html
    assert 'id="semantic-canonical-preview-button"' in html
    assert 'id="semantic-candidate-action-value"' in html
    assert 'id="semantic-candidate-object-value"' in html
    assert 'id="semantic-candidate-risk-value"' in html
    assert 'id="semantic-candidate-validation-value"' in html
    assert 'id="hri-block-reason-value"' in html
    assert 'id="gpu-summary"' in html
    assert 'id="release-summary"' in html
    assert 'id="go2-readiness-summary"' in html
    assert 'id="resources-output"' in html
    assert 'id="hri-alternatives-panel"' in html
    assert 'id="hri-alternatives-list"' in html
    assert 'id="microphone-select"' in html
    assert 'id="runtime-action-id-value"' in html
    assert 'id="runtime-command-id-value"' in html
    assert "/api/control/resources" in js
    assert 'api("/api/control/emergency-stop", { method: "POST" })' in js
    assert "Robot fisico: SIN CONFIRMACION" in js
    assert "indica la interfaz Ethernet real del Go2" in js
    assert "/api/runtime/events" in js
    assert "function gatewayRuntimeAvailable()" in js
    assert "function disconnectRuntimeEvents()" in js
    assert "if (!gatewayRuntimeAvailable())" in js
    assert "runtimeEventSource.close()" in js
    assert "currentState = state;" in js
    assert "connectRuntimeEvents();" in js
    assert "/api/perception/scan-review" in js
    assert "/api/control/evidence/file" in js
    assert "renderSemanticInterpreterStatus" in js
    assert "Observacion obsoleta: actualiza el inventario antes de mover." in js
    assert "rescanRequired" in js
    assert "actualiza el inventario" in js
    assert (
        'perceptionSummary.dataset.tone = staleCount || replacementCount ? "warn" : "ok";'
        in js
    )
    assert "Activo: ${formatToken(active)}" in js
    assert "renderRealOperationalTruth" in js
    assert "BLOQUEADO: sin confirmacion ROS" in js
    assert "available: state.runtime_action?.available === true" in js
    assert "semanticCloudValue" in js
    assert "operativo protegido" in js
    assert "Modelo auxiliar: grafo y SafetySupervisor conservan la autoridad" in js
    assert "sin GEMINI_API_KEY" in js
    assert "api_key_configured" in js
    assert "backoff_active" in js
    assert "backoff_remaining_seconds" in js
    assert "request_in_flight" in js
    assert "cooldown_active" in js
    assert "cooldown_remaining_seconds" in js
    assert "cooldown RPM" in js
    assert "per_utterance_budget" in js
    assert "fallback disponible" in js
    assert "Modelos preparados" in js
    assert "timeout_seconds" in js
    assert "renderAsrStatus" in js
    assert "asrReadinessLabel" in js
    assert "state.gateway?.body?.asr" in js
    assert "runtimeSummaryLabel(state)" in js
    assert "state?.started_at" in js
    assert "recentSupervisorEventLabel" in js
    assert "renderReleaseGateSummary" in js
    assert "renderGo2ReadinessSummary" in js
    assert "state.release_gate" in js
    assert "state.go2_readiness" in js
    assert "release_gate" in js
    assert "go2_readiness" in js
    assert "Paso: ${stepSummary}" in js
    assert "asrBackendValue.dataset.tone" in js
    assert "renderSemanticReparseHint" in js
    assert "reparse_hint" in js
    assert "canonical_text" in js
    assert "setSemanticCanonicalPreview" in js
    assert "semanticCanonicalPreviewButton" in js
    assert "previewTextCommand(command)" in js
    assert "renderHriAlternatives" in js
    assert "suggested_replies" in js
    assert "next_step_options" in js
    assert "resolveRuntimeSuggestion(reply)" in js
    assert "keepHriAlternatives" in js
    assert "semantic_interpreter" in js
    assert "backend_contract" in js
    assert "renderSemanticCandidateSummary" in js
    assert "renderHriBlockReason" in js
    assert "modelo no local bloqueado" in js
    assert "modelo local OK" in js
    assert "paquete falta" in js
    assert "dialogue.spoken_response" in js
    assert "hriBlockReason.hidden = false" in js
    assert "hriBlockReasonValue.dataset.tone" in js
    assert "keepHriBlockReason" in js
    assert "candidate_status" in js
    assert "risk_level" in js
    assert "confidence" in js
    assert "buildPerceptionObjectModels" in js
    assert "requires_real_perception_replacement" in js
    assert "last_seen_age_s" in js
    assert "canUsePerceptionPrompt" in js
    assert "runPerceptionObjectCommand" in js
    assert "queueEntryCanReview" in js
    assert "reviewQueueEntry" in js
    assert "previewTextCommand(text)" in js
    assert 'gatewayJson("/api/hri/queue/cancel"' in js
    assert "queue-actions" in css
    assert "schema_status" in js
    assert "policy_status" in js
    assert "fallback obligatorio" in js
    assert "artifact-link" in css
    assert "semantic-candidate-panel" in css
    assert '.interpretation-grid strong[data-tone="warn"]' in css
    assert '.semantic-status-panel strong[data-tone="danger"]' in css
    assert "semantic-status-panel" in css
    assert "semantic-reparse-panel" in css
    assert "perception-chip-actions" in css
    assert '.perception-panel strong[data-tone="warn"]' in css
    assert "#emergency-button" in css
    assert "position: sticky" in css
    assert "real-operational-grid" in css
    assert "health.motion_target_ready" in js
    assert 'addEventListener("pointerdown"' in js
    assert 'addEventListener("pointerup"' in js
    assert 'addEventListener("pointercancel"' in js
    assert 'addEventListener("keydown"' in js
    assert 'addEventListener("keyup"' in js
    assert "microphoneStorageKey" in js
    assert "new AbortController()" in js
    assert "ttsGeneration" in js
    assert "SpeechSynthesisUtterance" not in js
    assert ".speechSynthesis.speak" not in js
