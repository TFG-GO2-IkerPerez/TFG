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
    assert steps.index("doctor_ubuntu_robotics_tools") < steps.index(
        "ros_offline_workspace_bridge"
    )
    assert steps.index("ros_offline_workspace_bridge") < steps.index("pytest_full")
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
    assert steps.index("final_repository_state") < steps.index("final_zero_residuals")
    assert steps[-1] == "final_zero_residuals"


def test_headless_plan_only_omits_graphical_smoke() -> None:
    steps = _plan("--headless-only")

    assert "smoke_tfg_control_center_graphical" not in steps
    assert "smoke_nav2_sim_graphical" not in steps
    assert steps[-2] == "final_repository_state"
    assert steps[-1] == "final_zero_residuals"


def test_ros_offline_only_plan_is_focal_and_keeps_a_release_manifest_result() -> None:
    assert _plan("--ros-offline-only") == [
        "ros_offline_workspace_bridge",
        "final_zero_residuals",
    ]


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


def test_final_repository_check_runs_inside_timeout_subshell(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "tracked.txt").write_text("clean\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "tracked.txt"], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=TFG Test",
            "-c",
            "user.email=tfg-test@example.invalid",
            "commit",
            "-qm",
            "initial",
        ],
        check=True,
    )
    commit = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    branch = subprocess.run(
        ["git", "-C", str(repo), "branch", "--show-current"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    content = SCRIPT.read_text(encoding="utf-8")
    function_source = (
        "run_final_repository_state_check() {"
        + content.split("run_final_repository_state_check() {", 1)[1].split("\n}", 1)[0]
        + "\n}"
    )
    harness = f"""
{function_source}
repo_root="$1"
git_commit_current="$2"
git_branch_current="$3"
export repo_root git_commit_current git_branch_current
export -f run_final_repository_state_check
timeout 5s bash -Eeuo pipefail -c run_final_repository_state_check
"""

    clean = subprocess.run(
        ["bash", "-Eeuo", "pipefail", "-c", harness, "bash", str(repo), commit, branch],
        text=True,
        capture_output=True,
        check=False,
    )
    assert clean.returncode == 0, clean.stderr

    (repo / "untracked.txt").write_text("dirty\n", encoding="utf-8")
    dirty = subprocess.run(
        ["bash", "-Eeuo", "pipefail", "-c", harness, "bash", str(repo), commit, branch],
        text=True,
        capture_output=True,
        check=False,
    )
    assert dirty.returncode == 1
    assert "El worktree termino con cambios" in dirty.stderr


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
    assert 'export TFG_SIM_RMW_IMPLEMENTATION="$RMW_IMPLEMENTATION"' in content
    assert 'RMW_IMPLEMENTATION" == "rmw_cyclonedds_cpp"' in content
    assert 'export TFG_GO2_REAL_MOTION_ENABLE="0"' in content
    assert "export PYTHONNOUSERSITE=1" in content
    assert "final_residual_processes_after_force.log" in content
    assert 'run_zero_residual_check "final_zero_residuals"' in content
    assert 'scope": "ubuntu_native_simulation_no_physical_robot"' in content
    assert '"required_results": required_results' in content
    assert '"schema": "tfg.simulation-release.v2"' in content
    assert '"complete": complete and integrity_ok' in content
    assert '"git_commit_present": git_commit_present' in content
    assert '"final_commit": git_final_commit' in content
    assert '"clean_at_end": clean_at_end' in content
    assert '"git_state_final_valid": git_state_final_valid' in content
    assert '"timestamps_fresh": timestamps_fresh' in content
    assert '"age_seconds": evidence_age_seconds' in content
    assert 'git_commit_current="$(git -C "$repo_root" rev-parse HEAD' in content
    assert 'git_commit_final="$(git -C "$repo_root" rev-parse HEAD' in content
    assert 'git_branch_final="$(git -C "$repo_root" branch --show-current' in content
    assert 'git -C "$repo_root" status --porcelain --untracked-files=all' in content
    assert (
        "export repo_root output_dir git_commit_current git_branch_current" in content
    )
    repository_check = content.split("run_final_repository_state_check() {", 1)[
        1
    ].split("\n}", 1)[0]
    assert "capture_final_repository_state" not in repository_check
    assert 'final_commit="$(git -C "$repo_root" rev-parse HEAD' in repository_check
    assert (
        'final_branch="$(git -C "$repo_root" branch --show-current' in repository_check
    )
    assert (
        'run_step "final_repository_state" 120 run_final_repository_state_check'
        in content
    )
    assert 'run_zero_residual_check "final_zero_residuals"' in content
    assert content.index('run_step "final_repository_state"') < content.rindex(
        'run_zero_residual_check "final_zero_residuals"'
    )
    assert (
        'TFG_GRAPHICAL_EVIDENCE_LINK_FILE="$output_dir/graphical_evidence.json"'
        in content
    )
    assert '"graphical_evidence_valid": graphical_evidence_valid' in content
    assert 'record_check "$name" "TIMEOUT"' in content
    assert 'record_check "$name" "TERMINATED"' in content
    assert 'pgrep -af "$runtime_process_pattern"' in content
    assert "terminate_runtime_processes_excluding_ancestors" in content
    assert "is_current_process_or_ancestor" in content
    assert 'kill -TERM "$candidate_pid"' in content
    assert 'pkill -TERM -f "$runtime_process_pattern"' not in content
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
    assert '"required_results": required_results' in graphical
    assert '"visual_windows_detected"' in graphical
    assert '"visual_render_captured"' in graphical
    assert "ImageGrab.grab(all_screens=True)" in graphical
    assert "xwininfo -root -tree" in graphical


def test_ros_offline_workspace_bridge_gate_is_local_non_actuating_and_complete() -> (
    None
):
    content = SCRIPT.read_text(encoding="utf-8")

    assert 'run_step "ros_offline_workspace_bridge"' in content
    assert "TFG_ROS_WORKSPACE" in content
    assert "PYTHONNOUSERSITE=1" in content
    assert "ROS_LOCALHOST_ONLY=1" in content
    assert 'source "$HOME/.config/tfg/ros_lab.env"' not in content
    assert "unset CYCLONEDDS_URI" in content
    assert "unset TFG_SIM_CYCLONEDDS_URI" in content
    assert "unset TFG_SIM_VOICE_GATEWAY_CYCLONEDDS_URI" in content
    assert "unset VOICE_GATEWAY_CYCLONEDDS_URI" in content
    assert 'TFG_GO2_BRIDGE_BACKEND="dry_run"' in content
    assert "TFG_GO2_BRIDGE_ARMED=0" in content
    assert 'TFG_GO2_ROBOT_IP=""' in content
    for package in (
        "go2_bridge",
        "go2_video_bridge",
        "perception_bridge",
        "task_manager",
    ):
        assert package in content
    assert "colcon build --symlink-install --packages-up-to" in content
    assert "colcon test --packages-select" in content
    assert "colcon test-result --verbose --all" in content
    assert (
        "ros2 launch go2_bridge go2_telemetry_adapter.launch.py --show-args" in content
    )
    assert (
        "ros2 launch perception_bridge perception_bridge.launch.py --show-args"
        in content
    )
    assert "smoke_go2_command_bridge.sh" in content
    assert "printf '%s\\n' \"ros_offline_workspace_bridge\"" in content
    assert "TFG_GO2_BRIDGE_BACKEND=dry_run" in content
    assert "TFG_GO2_BRIDGE_ARMED=0" in content
    assert 'TFG_GO2_ROBOT_IP=""' in content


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


def test_nav2_smoke_is_loopback_only_and_cleans_its_own_process_group() -> None:
    script = REPO_ROOT / "scripts" / "smoke_nav2_sim.sh"
    content = script.read_text(encoding="utf-8")

    assert "export ROS_LOCALHOST_ONLY=1" in content
    assert 'export RMW_IMPLEMENTATION="rmw_cyclonedds_cpp"' in content
    assert 'ros_domain_id="${TFG_NAV2_SMOKE_ROS_DOMAIN_ID:-43}"' in content
    assert "write_local_cyclonedds_profile" in content
    assert "pgrep -x gzserver" in content
    assert 'setsid "${run_cmd[@]}"' in content
    assert 'kill -TERM -- "-$nav2_process_group"' in content
    assert "stop_voice_nav2_demo.sh" not in content

    rejected = subprocess.run(
        ["bash", str(script), "--no-localhost-only"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )

    assert rejected.returncode == 2
    assert "solo admite DDS local" in rejected.stderr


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
    assert '"ve hacia la pelota naranja"' in content
    assert "piper_noise_scale=0.10" in content
    assert "piper_noise_w=0.10" in content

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
