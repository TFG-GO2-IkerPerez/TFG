from __future__ import annotations

import ast
import subprocess
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "validate_simulation_release.sh"


def _plan(*args: str) -> list[str]:
    result = subprocess.run(
        ["bash", str(SCRIPT), "--plan", *args],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.splitlines()


def test_release_plan_orders_contract_runtime_safety_and_cleanup() -> None:
    steps = _plan()

    assert steps.index("git_diff_check") < steps.index("audit_docs_links")
    assert steps.index("audit_repository_structure") < steps.index(
        "docker_compose_config"
    )
    assert steps.index("docker_compose_config") < steps.index(
        "doctor_ubuntu_accelerated_host"
    )
    assert steps.index("doctor_ubuntu_accelerated_host") < steps.index("pytest_full")
    assert steps.index("pytest_full") < steps.index("validate_hri_offline_release")
    assert steps.index("validate_hri_offline_release") < steps.index(
        "smoke_voice_local_roundtrip"
    )
    assert steps.index("smoke_voice_local_roundtrip") < steps.index(
        "smoke_semantic_local_model_live"
    )
    assert steps.index("smoke_semantic_local_model_live") < steps.index(
        "smoke_perception_inventory"
    )
    assert steps.index("smoke_perception_inventory") < steps.index(
        "audit_perception_inventory_contract"
    )
    assert steps.index("audit_perception_inventory_contract") < steps.index(
        "pytest_perception_lidar_fusion"
    )
    assert steps.index("smoke_tfg_control_center") < steps.index(
        "smoke_nav2_sim_headless"
    )
    assert steps.index("smoke_nav2_sim_headless") < steps.index(
        "smoke_nav2_sim_slam_headless"
    )
    assert steps.index("smoke_nav2_sim_slam_headless") < steps.index(
        "simulation_stack_start"
    )
    assert steps.index("simulation_stack_start") < steps.index(
        "smoke_nav2_safety_layers"
    )
    assert steps.index("smoke_hri_action_lifecycle") < steps.index(
        "smoke_voice_nav2_motion"
    )
    assert steps.index("smoke_voice_nav2_motion") < steps.index(
        "smoke_voice_nav2_action_catalog"
    )
    assert steps.index("smoke_voice_nav2_action_catalog") < steps.index(
        "smoke_voice_nav2_object_goals"
    )
    assert steps.index("smoke_voice_nav2_object_goals") < steps.index(
        "smoke_voice_nav2_stress"
    )
    assert steps.index("smoke_voice_nav2_stress") < steps.index("simulation_stack_stop")
    assert steps.index("validate_lab_discovery_release") < steps.index(
        "smoke_nav2_sim_graphical"
    )
    assert steps.index("smoke_nav2_sim_graphical") < steps.index(
        "smoke_tfg_control_center_graphical"
    )
    assert steps[-1] == "final_zero_residuals"


def test_headless_plan_only_omits_graphical_smoke() -> None:
    steps = _plan("--headless-only")

    assert "smoke_tfg_control_center_graphical" not in steps
    assert "smoke_nav2_sim_graphical" not in steps
    assert steps[-1] == "final_zero_residuals"


def test_release_gate_rejects_existing_evidence_directory(tmp_path: Path) -> None:
    output = tmp_path / "existing"
    output.mkdir()

    result = subprocess.run(
        ["bash", str(SCRIPT), "--headless-only", "--output", str(output)],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 2
    assert "directorio de evidencia ya existe" in result.stderr


def test_release_gate_has_strict_runtime_cleanup_contract() -> None:
    content = SCRIPT.read_text(encoding="utf-8")

    assert "stop_voice_nav2_demo.sh" in content
    assert "final_residual_processes.log" in content
    assert "final_residual_ports.log" in content
    assert "final_residual_containers.log" in content
    assert "TFG_SIM_RELEASE_OWNED_PORTS" in content
    assert 'owned_port_regex="${owned_ports//,/|}"' in content
    assert 'docker compose -f "$repo_root/compose/compose.yaml"' in content
    assert 'comm -13 "$baseline_containers"' in content
    assert "gpu-reset" not in content
    assert 'run_zero_residual_check "initial_zero_residuals" "false"' in content
    assert content.index('runtime_touched="true"') > content.index(
        'run_zero_residual_check "initial_zero_residuals" "false"'
    )
    assert content.index('runtime_touched="true"') < content.index(
        'run_step "git_diff_check"'
    )
    assert 'export TFG_TARGET_MODE="SIMULATION"' in content
    assert 'export TFG_GO2_REAL_MOTION_ENABLE="0"' in content
    assert "final_residual_processes_after_force.log" in content
    assert 'run_zero_residual_check "final_zero_residuals"' in content
    assert 'scope": "ubuntu_native_simulation_no_physical_robot"' in content
    assert 'pgrep -af "$runtime_process_pattern"' in content
    assert 'pkill -TERM -f "$runtime_process_pattern"' in content
    assert "bt_navigator" in content
    assert "controller_server" in content
    assert 'run_step "smoke_voice_nav2_motion"' in content
    assert 'run_step "smoke_voice_nav2_action_catalog"' in content
    assert 'run_step "smoke_voice_nav2_object_goals"' in content
    assert 'run_step "smoke_voice_nav2_stress"' in content
    assert 'run_step "smoke_nav2_sim_headless"' in content
    assert 'run_step "smoke_nav2_sim_slam_headless"' in content
    assert 'run_step "smoke_nav2_sim_graphical"' in content
    assert 'run_step "smoke_perception_inventory"' in content
    assert 'run_step "pytest_perception_lidar_fusion"' in content

    graphical = (
        REPO_ROOT / "scripts" / "smoke_tfg_control_center_graphical.sh"
    ).read_text(encoding="utf-8")
    assert '"$api_base/emergency-stop"' in graphical
    assert '"emergency_stop_verified": true' in graphical
    assert '"runtime_stop_verified": true' in graphical


def test_nav2_smoke_requires_live_nodes_topics_and_laserscan() -> None:
    content = (REPO_ROOT / "scripts" / "smoke_nav2_sim.sh").read_text(encoding="utf-8")

    assert "probe_nav2_runtime" in content
    assert "TFG_NAV2_SMOKE_PROBE_TIMEOUT" in content
    for topic in ("/scan", "/odom", "/cmd_vel", "/tf", "/map"):
        assert topic in content
    for node in ("/planner_server", "/controller_server", "/bt_navigator"):
        assert node in content
    assert "sensor_msgs/msg/LaserScan" in content
    assert "if (( probe_rc != 0 ))" in content


def test_release_gate_heartbeat_does_not_delay_fast_steps() -> None:
    content = SCRIPT.read_text(encoding="utf-8")

    assert 'sleep "$heartbeat_s"' not in content
    assert "next_heartbeat=$((SECONDS + heartbeat_s))" in content
    assert "sleep 1" in content


def test_local_voice_roundtrip_is_non_actuating_and_uses_real_audio() -> None:
    script = REPO_ROOT / "scripts/smoke_voice_local_roundtrip.sh"
    content = script.read_text(encoding="utf-8")

    assert "TTSService" in content
    assert "FasterWhisperTranscriber" in content
    assert "RuleIntentParser" in content
    assert '"may_publish_ros": False' in content
    assert '"may_call_task_manager": False' in content
    assert '"may_generate_motion_command": False' in content
    assert "TFG_VOICE_ROUNDTRIP_MAX_SECONDS" in content
    assert "ctranslate2.get_cuda_device_count()" in content
    assert 'language.startswith("es")' in content
    assert "expected_target" in content
    assert "expected_object_class" in content
    assert "keyword_checks" in content
    assert "copy_with_preroll" in content

    heredocs = content.split("<<'PY'\n")
    assert len(heredocs) == 3
    for index, heredoc in enumerate(heredocs[1:], start=1):
        source = heredoc.split("\nPY\n", 1)[0]
        ast.parse(source, filename=f"{script.name}:heredoc-{index}")


def test_docker_context_excludes_local_models_training_and_private_state() -> None:
    ignored = {
        line.strip()
        for line in (REPO_ROOT / ".dockerignore")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }

    assert ".venv" in ignored
    assert ".venv-*" in ignored
    assert ".deps" in ignored
    assert "var/" in ignored
    assert "privado/" in ignored
    assert ".env" in ignored
