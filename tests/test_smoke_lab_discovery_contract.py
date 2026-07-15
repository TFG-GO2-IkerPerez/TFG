from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SMOKE = REPO_ROOT / "scripts" / "smoke_lab_discovery_hri.sh"


def test_smoke_launches_owned_headless_mock_discovery_demo() -> None:
    content = SMOKE.read_text(encoding="utf-8")

    assert "set -Eeuo pipefail" in content
    assert "--backend mock" in content
    assert "--scenario lab_discovery" in content
    assert "--headless" in content
    assert "--no-browser" in content
    assert "pgrep -x gzserver" in content
    assert 'TFG_TARGET_MODE="SIMULATION"' in content
    assert 'TFG_SIM_ROS_LOCALHOST_ONLY="1"' in content
    assert 'TFG_SIM_ROS_DOMAIN_ID="$ros_domain_id"' in content
    assert 'export ROS_DOMAIN_ID="$ros_domain_id"' in content
    assert 'export RMW_IMPLEMENTATION="$rmw_implementation"' in content
    assert "verify_runtime_transport" in content
    assert "runtime.env" in content
    assert "RMW_IMPLEMENTATION=$rmw_implementation" in content


def test_smoke_rejects_real_or_shared_dds_environment() -> None:
    content = SMOKE.read_text(encoding="utf-8")

    assert "guard_safe_simulation_env" in content
    assert "TFG_GO2_REAL_MOTION_ENABLE" in content
    assert "TFG_GO2_REAL_NAV_ENABLE" in content
    assert "TFG_GO2_REAL_ARM_ENABLE" in content
    assert "TFG_GO2_REAL_FULL_ENABLE" in content
    assert "no se permiten flags reales en lab_discovery smoke" in content
    assert "TFG_SIM_CYCLONEDDS_URI" in content
    assert "VOICE_GATEWAY_CYCLONEDDS_URI" in content
    assert "no se acepta una configuracion DDS personalizada" in content
    assert "rmw_cyclonedds_cpp" in content


def test_smoke_bounds_long_operations_and_cleans_up() -> None:
    content = SMOKE.read_text(encoding="utf-8")

    assert "timeout --foreground --kill-after=20s" in content
    assert "timeout --foreground --kill-after=5s" in content
    assert "trap cleanup EXIT" in content
    assert "stop_voice_nav2_demo.sh" in content
    assert "verify_demo_stopped" in content
    assert "/api/health" in content
    assert "check_no_existing_demo" in content
    assert "Ya hay un Voice Gateway activo" in content
    assert "no se ejecutara stop sobre procesos ajenos" in content
    assert "request_graceful_owned_shutdown" in content
    assert "expected_owned_runtime_regex" in content
    assert "graceful_runtime_processes_stopped" in content
    assert 'kill -TERM -- "-$pid"' in content
    assert '[[ "$process_group" == "$pid" ]]' in content
    assert '[[ "$owner" == "$(id -u)" ]]' in content
    assert "ros2 launch bringup voice_nav2_sim_demo.launch.py" in content
    assert "TFG_DISCOVERY_SMOKE_GRACEFUL_STOP_TIMEOUT_S" in content
    ownership = content.index("owned_demo=1")
    launcher = content.index('bash "$repo_root/scripts/run_voice_nav2_demo.sh"')
    assert ownership < launcher


def test_smoke_cleanup_requires_final_verification_after_stopper_failure() -> None:
    content = SMOKE.read_text(encoding="utf-8")

    graceful = content.index("request_graceful_owned_shutdown")
    stopper = content.index('bash "$repo_root/scripts/stop_voice_nav2_demo.sh"')
    final_verification = content.index("if ! verify_demo_stopped;", stopper)
    ownership_cleared = content.index("owned_demo=0", final_verification)

    assert graceful < stopper < final_verification < ownership_cleared
    assert "se exige la verificacion final propia" in content
    assert "La verificacion final encontro procesos o gateway" in content


def test_smoke_enforces_scan_before_hri_orders() -> None:
    content = SMOKE.read_text(encoding="utf-8")

    health_check = content.index('health_payload.get("target_mode") != "SIMULATION"')
    empty_inventory = content.index(
        "El inventario debe estar vacio antes del reconocimiento inicial"
    )
    blocked_object_command = content.index('"text": "robot, ve a la pelota azul"')
    blocked_code = content.index('blocked_detail.get("code") != "scan_first_blocked"')
    scan_command = content.index('"text": "robot, explora el laboratorio"')
    scan_complete = content.index(
        'wait_for_action("explore_environment", scan_baseline, SCAN_TIMEOUT)'
    )
    hri_command = content.index('"text": "robot, acercate a la pelota"')

    assert (
        health_check
        < empty_inventory
        < blocked_object_command
        < blocked_code
        < scan_command
        < scan_complete
        < hri_command
    )


def test_smoke_requires_duplicate_ordinal_exact_id_and_navigation() -> None:
    content = SMOKE.read_text(encoding="utf-8")

    assert 'groups.get("ball", [])' in content
    assert '"text": "la segunda"' in content
    assert 'parameters.get("object_id") != expected_object_id' in content
    assert 'parameters.get("target_name") != expected_object_id' in content
    assert 'command.get("action") != "find_visual_target"' in content
    assert '"navigating" not in navigation_phases' in content


def test_smoke_requires_clean_discovery_navigation_logs() -> None:
    content = SMOKE.read_text(encoding="utf-8")

    verifier = content.index("verify_clean_discovery_navigation() {")
    invocation = content.index("verify_clean_discovery_navigation", verifier + 1)

    assert 'collision_log="$runtime_log_dir/collision_monitor.log"' in content
    assert 'nav2_log="$runtime_log_dir/nav2.log"' in content
    assert '[[ -s "$collision_log" ]]' in content
    assert '[[ -s "$nav2_log" ]]' in content
    assert '"Robot to stop due to PolygonStop"' in content
    assert '"Failed to make progress|No valid trajectories|Goal failed"' in content
    assert '"Goal succeeded"' in content
    assert verifier < invocation


def test_smoke_rescan_is_fail_closed_until_a_new_revision() -> None:
    content = SMOKE.read_text(encoding="utf-8")

    initial_revision = content.index('first_revision = str(inventory.get("updated_at")')
    rescan = content.index('"source": "smoke_lab_discovery_hri_rescan"')
    invalidated = content.index(
        'invalidated_inventory.get("available") or invalidated_inventory.get("detections")'
    )
    blocked = content.index('"source": "smoke_lab_discovery_hri_rescan_guard"')
    graph_blocked = content.index('graph_during_rescan.get("execution_ready") is True')
    new_revision = content.index(
        'rescanned_revision in {"", first_revision, invalidated_revision}'
    )
    executable = content.index('if selected.get("execution_ready") is not True')

    assert (
        initial_revision
        < rescan
        < invalidated
        < blocked
        < graph_blocked
        < new_revision
        < executable
    )


def test_smoke_seed_produces_two_valid_navigable_balls(monkeypatch) -> None:
    from mock_hw.environment_discovery import discovery_inventory_for_scenario
    from voice_gateway.perception_events import normalize_inventory

    monkeypatch.setenv("TFG_DISCOVERY_SEED", "42")
    monkeypatch.setenv("TFG_DISCOVERY_MIN_OBJECTS", "8")
    monkeypatch.setenv("TFG_DISCOVERY_MAX_OBJECTS", "8")

    inventory = normalize_inventory(discovery_inventory_for_scenario())
    balls = [
        item
        for item in inventory["detections"]
        if item.get("object_class") == "ball" and item.get("validated") is True
    ]

    assert [item["object_id"] for item in balls] == [
        "discovery_ball_blue_1",
        "discovery_ball_orange_1",
    ]
    assert all({"x_m", "y_m"}.issubset(item["approach_goal"]) for item in balls)
