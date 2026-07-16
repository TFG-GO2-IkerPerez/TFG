from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SMOKE = ROOT / "scripts" / "smoke_tfg_control_center_scan_first_graphical.sh"


def _source() -> str:
    return SMOKE.read_text(encoding="utf-8")


def test_smoke_is_bounded_and_reuses_public_entrypoints() -> None:
    source = _source()

    assert "set -Eeuo pipefail" in source
    assert "TFG_SCAN_GRAPHICAL_STARTUP_TIMEOUT_S" in source
    assert "TFG_SCAN_GRAPHICAL_WORKFLOW_TIMEOUT_S" in source
    assert "TFG_SCAN_GRAPHICAL_SCAN_TIMEOUT_S" in source
    assert "TFG_SCAN_GRAPHICAL_ACTION_TIMEOUT_S" in source
    assert "timeout --foreground --kill-after" in source
    assert (
        '"$control_python" -m uvicorn control_center.app:create_app --factory' in source
    )
    assert 'click("#start-simulation-button")' in source
    assert "start-simulation|state" in source
    assert 'setValue("#scenario-select", "lab_discovery")' in source
    assert 'setValue("#backend-select", "mock")' in source


def test_smoke_drives_the_control_center_scan_first_workflow() -> None:
    source = _source()
    main = source[source.index("async function main()") :]

    for selector in (
        "#text-command-form",
        "#execute-candidate-button",
        "#perception-summary",
        "#perception-list .perception-chip",
        "#hri-alternatives-list button",
        "#runtime-action-value",
        "#runtime-phase-value",
    ):
        assert selector in source

    for phrase in (
        "robot, explora el laboratorio",
        "robot, acercate a la pelota",
        "segunda",
    ):
        assert phrase in source

    for endpoint in (
        "/api/perception/inventory",
        "/api/runtime/action-state",
        "/api/runtime/events-snapshot",
    ):
        assert endpoint in source

    initial_scan = main.index("const firstScan = await runScan()")
    environment_change = main.index("/api/update-environment", initial_scan)
    rescan = main.index("const rescanUi = await runScan", environment_change)
    ambiguity = main.index('await submitText("robot, acercate a la pelota")', rescan)
    ordinal = main.index('await submitText("la segunda")', ambiguity)
    dispatch = main.index('await click("#execute-candidate-button")', ordinal)
    assert initial_scan < environment_change < rescan < ambiguity < ordinal < dispatch


def test_smoke_requires_real_terminal_and_motion_evidence() -> None:
    source = _source()

    assert "/tfg/hri/action_state" in source
    assert "function actionStateSamples()" in source
    assert 'check("terminal_ros_truth", "PASS")' in source
    assert "sample.action_id === terminal.action_id" in source
    assert "sample.command_id === terminal.command_id" in source
    assert 'terminal.phase !== "completed"' in source
    assert '!phases.includes("navigating")' in source
    assert "ros2 topic echo /odom" in source
    assert "stationaryYawRad >= minimumYawRad" in source
    assert "expectedScans * (2 * Math.PI - 0.45)" in source
    assert "geometry.path_distance_m >= 0.15" in source
    assert "finalErrorM <= 0.45" in source
    assert 'source: "/odom nav_msgs/msg/Odometry pose.pose"' in source


def test_environment_change_requires_real_rescan_invalidation() -> None:
    source = _source()

    assert "/api/update-environment" in source
    assert "inventory.available !== true" in source
    assert "inventory.detections.length === 0" in source
    assert "candidate.body?.scan_gate?.scan_ready === false" in source
    assert "previousInventoryRevision" in source
    assert "rescannedInventory.updated_at === firstRevision" in source
    assert (
        "Material environment change was not published before the UI rescan" in source
    )
    assert '"rescan_measured_geometry"' in source


def test_machine_readable_evidence_contract_is_versioned() -> None:
    source = _source()

    assert "tfg.control-center-scan-first-graphical-smoke.v1" in source
    assert "tfg.control-center-scan-first-graphical-evidence.v1" in source
    assert "tfg.control-center-scan-first-graphical-workflow.v1" in source
    assert 'latest = root.parent / "latest.json"' in source
    assert '"truth_sources"' in source
    assert '"physical_simulation": "/odom"' in source
    assert '"odom": artifact(root / "odom.csv")' in source
    assert '"action_state": artifact(root / "action-state.csv")' in source
    assert '"semantic_preload": artifact(root / "semantic-preload.json")' in source
    assert "TFG_SCAN_FIRST_GRAPHICAL_EVIDENCE_LINK_FILE" in source
