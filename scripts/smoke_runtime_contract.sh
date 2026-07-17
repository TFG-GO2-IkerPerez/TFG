#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

export TFG_REPO_ROOT="$repo_root"
export PYTHONPATH="$repo_root/ros2_ws/src/bridges/perception_bridge:$repo_root/ros2_ws/src/apps/voice_gateway:$repo_root/ros2_ws/src/core/intent_parser:$repo_root/ros2_ws/src/core/safety_supervisor:$repo_root/ros2_ws/src/core/task_manager:$repo_root/ros2_ws/src/mocks/mock_hw:${PYTHONPATH:-}"
python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

"$python_bin" - <<'PY'
from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.asgi_sync_client import ASGISyncClient as TestClient
from intent_parser import RuleIntentParser
from task_manager import TaskManager
from task_manager import runtime as runtime_module
from task_manager.runtime import GO2_BRIDGE_TOPIC, UnitreeRealRuntime
from voice_gateway.app import create_app
from voice_gateway.config import get_settings


def build_client(tmp: Path) -> TestClient:
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=tmp / "commands.jsonl",
        activity_root=tmp / "activity",
        diagnostics_root=tmp / "diagnostics",
    )
    return TestClient(create_app(settings))


def post_text(client: TestClient, text: str) -> dict[str, object]:
    response = client.post(
        "/api/text-command",
        json={"text": text, "auto_confirm": True, "source": "smoke_runtime_contract"},
    )
    if response.status_code != 200:
        raise SystemExit(f"[FAIL] HTTP {response.status_code}: {response.text}")
    return response.json()


def post_text_response(client: TestClient, text: str):
    return client.post(
        "/api/text-command",
        json={"text": text, "auto_confirm": True, "source": "smoke_runtime_contract"},
    )


with TemporaryDirectory(prefix="tfg-runtime-contract-") as raw_tmp:
    tmp = Path(raw_tmp)
    os.environ.pop("TFG_TARGET_MODE", None)
    os.environ.pop("TFG_GO2_REAL_MOTION_ENABLE", None)
    sim = build_client(tmp / "sim")
    payload = sim.get("/api/runtime-contract").json()
    assert payload["target_mode"] == "SIMULATION", payload
    assert payload["deployment_profile"] == "SIMULATION", payload
    assert payload["safety_boundary"]["external_llm_may_publish_ros"] is False
    assert payload["interfaces"]["simulation"]["navigation"].startswith("Nav2")
    sim_move = post_text(sim, "robot, avanza 20 centimetros")
    assert sim_move["outcome"]["executed"] is True, sim_move
    print("[PASS] SIMULATION usa runtime mock/Gazebo y permite micro-movimiento simulado.")

    os.environ["TFG_TARGET_MODE"] = "HARDWARE"
    os.environ.pop("TFG_GO2_REAL_MOTION_ENABLE", None)
    os.environ.pop("TFG_GO2_COMMAND_AUDIT_LOG", None)
    hardware = build_client(tmp / "hardware")
    contract = hardware.get("/api/runtime-contract").json()
    assert contract["target_mode"] == "HARDWARE", contract
    assert contract["deployment_profile"] == "HARDWARE_SAFE_LAB", contract
    assert contract["runtime_strategy"] == "UnitreeRealRuntime", contract
    assert "take_snapshot" in contract["interfaces"]["hardware_safe_lab"]["allowed_actions"]
    assert "move_forward" in contract["interfaces"]["hardware_safe_lab"]["blocked_actions"]
    status = post_text(hardware, "robot, estado")
    assert status["outcome"]["executed"] is True, status
    assert status["outcome"]["execution"]["hardware_command_sent"] is False, status
    move_response = post_text_response(hardware, "robot, avanza 20 centimetros")
    if move_response.status_code == 409:
        move = move_response.json()
        assert move["detail"]["code"] == "scan_first_blocked", move
    else:
        move = move_response.json()
        assert move_response.status_code == 200, move
        assert move["outcome"]["executed"] is False, move
        assert move["outcome"]["safety"]["safety_level"] == "blocked", move
    print("[PASS] HARDWARE_SAFE_LAB permite lectura/estado y bloquea movimiento.")

    os.environ["TFG_GO2_REAL_MOTION_ENABLE"] = "1"
    os.environ["TFG_GO2_COMMAND_TRANSPORT"] = "audit_log"
    os.environ["TFG_GO2_COMMAND_AUDIT_LOG"] = str(tmp / "hardware_micro" / "go2_commands.jsonl")
    micro = build_client(tmp / "hardware_micro")
    micro_contract = micro.get("/api/runtime-contract").json()
    assert micro_contract["deployment_profile"] == "HARDWARE_MICRO_LAB"
    assert micro_contract["interfaces"]["hardware_micro_lab"]["status"] == "implemented_gated"
    parser = RuleIntentParser()
    manager = TaskManager()
    outcome = manager.handle_command(
        parser.parse("robot, avanza 20 centimetros"),
        auto_confirm=True,
    )
    assert outcome.executed is True, outcome
    assert outcome.safety.safety_level == "confirm", outcome
    assert outcome.execution["adapter_command_accepted"] is True, outcome
    assert outcome.execution["hardware_command_sent"] is False, outcome
    print("[PASS] HARDWARE_MICRO_LAB acepta micro-movimiento auditado con flag explicito.")

    os.environ["TFG_TARGET_MODE"] = "HARDWARE_FULL_LAB"
    os.environ.pop("TFG_GO2_REAL_MOTION_ENABLE", None)
    os.environ.pop("TFG_GO2_REAL_NAV_ENABLE", None)
    os.environ.pop("TFG_GO2_REAL_ARM_ENABLE", None)
    os.environ.pop("TFG_GO2_REAL_FULL_ENABLE", None)
    os.environ["TFG_GO2_COMMAND_AUDIT_LOG"] = str(tmp / "hardware_full" / "go2_commands.jsonl")
    full = build_client(tmp / "hardware_full")
    full_contract = full.get("/api/runtime-contract").json()
    assert full_contract["target_mode"] == "HARDWARE", full_contract
    assert full_contract["deployment_profile"] == "HARDWARE_FULL_LAB", full_contract
    assert full_contract["interfaces"]["hardware_mapped_lab"]["status"] == "implemented_gated"
    assert full_contract["interfaces"]["hardware_arm_lab"]["status"] == "implemented_gated"
    parser = RuleIntentParser()
    manager = TaskManager()
    nav = manager.handle_command(parser.parse("robot, ve al punto 32"), auto_confirm=True)
    arm_single = manager.handle_command(parser.parse("robot, abre pinza"), auto_confirm=True)
    assert arm_single.executed is False, arm_single
    assert arm_single.requires_confirmation is True, arm_single
    assert arm_single.required_confirmations == 2, arm_single
    assert arm_single.confirmations_provided == 1, arm_single
    arm = manager.handle_command(parser.parse("robot, abre pinza"), confirmation_count=2)
    assert nav.executed is True, nav
    assert nav.execution["armed_flags"]["full"] is True, nav
    assert arm.executed is True, arm
    assert arm.execution["category"] == "arm", arm
    print("[PASS] HARDWARE_FULL_LAB directo arma navegacion y brazo en audit_log.")

    os.environ["TFG_TARGET_MODE"] = "HARDWARE_MICRO_LAB"
    os.environ["TFG_GO2_COMMAND_TRANSPORT"] = "ros2_topic"
    os.environ.pop("TFG_GO2_ALLOW_SUPERVISED_PUBLISH", None)
    os.environ.pop("TFG_GO2_GATE_REPORT_PATH", None)
    os.environ.pop("TFG_GO2_COMMAND_TOPIC", None)
    guarded_runtime = UnitreeRealRuntime()
    try:
        guarded_runtime.execute_locomotion_gait("move_forward", {"distance_m": 0.2})
    except RuntimeError as exc:
        assert "TFG_GO2_ALLOW_SUPERVISED_PUBLISH" in str(exc), exc
    else:
        raise AssertionError("ros2_topic publico sin gate supervisado")
    print("[PASS] ros2_topic queda bloqueado sin flag e informe presencial.")

    gate_report_path = tmp / "gate_report_latest.json"
    gate_report_path.write_text(
        json.dumps(
            {
                "version": "2026.05.go2-gate-report-v1",
                "all_required_evidence_passed": True,
                "control_publish_remains_disabled": True,
                "activation_effect": "none",
                "gates": [
                    {"id": gate_id, "required": True, "status": "PASS"}
                    for gate_id in (
                        "vendor_control_contract_reviewed",
                        "physical_stop_path_validated",
                        "rosbag_observability_active",
                        "clear_micro_area_marked",
                        "supervisor_present",
                    )
                ],
            }
        ),
        encoding="utf-8",
    )
    os.environ["TFG_GO2_ALLOW_SUPERVISED_PUBLISH"] = "1"
    os.environ["TFG_GO2_GATE_REPORT_PATH"] = str(gate_report_path)
    os.environ["TFG_GO2_COMMAND_TOPIC"] = "/api/sport/request"
    guarded_runtime = UnitreeRealRuntime()
    try:
        guarded_runtime.execute_locomotion_gait("move_forward", {"distance_m": 0.2})
    except RuntimeError as exc:
        assert "bridge fijo" in str(exc), exc
    else:
        raise AssertionError("runtime publico directamente a topic vendor")
    print("[PASS] ros2_topic rechaza topics vendor directos.")

    published_commands: list[list[str]] = []

    def fake_run(command: list[str], **_: object) -> None:
        published_commands.append(command)

    os.environ["TFG_GO2_COMMAND_TOPIC"] = GO2_BRIDGE_TOPIC
    runtime_module.subprocess.run = fake_run
    supervised_runtime = UnitreeRealRuntime()
    published = supervised_runtime.execute_locomotion_gait(
        "move_forward", {"distance_m": 0.2}
    )
    assert published["hardware_command_sent"] is True, published
    assert published_commands and GO2_BRIDGE_TOPIC in published_commands[0]
    print("[PASS] ros2_topic solo acepta bridge fijo tras gates supervisados.")

print("[PASS] contrato runtime sim-to-real verificado sin robot real.")
PY
