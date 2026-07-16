"""Contrato scan-first: barrido 360 antes de actuar sobre el entorno. Offline.

La regla: hasta scan-ready, solo seguridad/observacion/barrido; el resto
bloqueado. Vale para sim (lab_discovery) y robot real. Endurecido tras revision
adversaria: gripper/return_home gateados, edad desconocida = caducado, hardware
exige detecciones validadas, salud/cobertura/operador son precondiciones.
"""

from __future__ import annotations

from intent_parser import CommandAction
from perception_bridge.contracts import (
    BoundingBox2D,
    Detection2D,
    LocalizedObservation,
)
from perception_bridge.inventory import build_2d_inventory, build_localized_inventory
from perception_bridge.scan_gate import (
    ALWAYS_ALLOWED_ACTIONS,
    DIALOGUE_META_ACTIONS,
    ScanGateInputs,
    ScanPhase,
    evaluate_scan_phase,
    gate_action,
    is_scan_ready,
    requires_scan,
    scan_inputs_from_inventory,
)

# Entorno reconocido: inventario disponible, validado, fresco y precondiciones ok.
READY = ScanGateInputs(
    inventory_available=True,
    detection_count=3,
    localized_count=3,
    validated_count=3,
    inventory_age_s=2.0,
)


def test_always_allowed_actions_never_require_scan() -> None:
    for action in ALWAYS_ALLOWED_ACTIONS:
        assert requires_scan(action) is False, action
    needs = ScanGateInputs()
    for action in (
        "stop",
        "report_status",
        "emergency_abort_to_safe_zone",
        "explore_environment",
        "take_snapshot",
        "arm_stow",
    ):
        assert gate_action(action, needs).allowed is True, action


def test_gripper_and_return_home_are_gated_not_always_allowed() -> None:
    # Revision adversaria: la pinza es manipulacion fisica y return_home es
    # navegacion; ninguna es observacion -> exigen barrido.
    needs = ScanGateInputs()
    for action in ("gripper_open", "gripper_close", "return_home"):
        assert requires_scan(action) is True, action
        assert gate_action(action, needs).allowed is False, action
    # arm_stow si sigue permitido (repliegue seguro del brazo).
    assert gate_action("arm_stow", needs).allowed is True


def test_environment_actions_blocked_until_scan_ready() -> None:
    needs = ScanGateInputs()
    for action in (
        "find_visual_target",
        "approach_marker",
        "go_to_pose",
        "push_object",
        "grasp_object",
        "press_button",
    ):
        decision = gate_action(action, needs)
        assert decision.allowed is False, action
        assert decision.suggested_action == "explore_environment"
        assert decision.phase is ScanPhase.NEEDS_SCAN
    for action in ("find_visual_target", "push_object", "press_button"):
        assert gate_action(action, READY).allowed is True, action


def test_unknown_action_is_fail_closed() -> None:
    assert requires_scan("teleport_to_moon") is True
    assert gate_action("teleport_to_moon", ScanGateInputs()).allowed is False


def test_gate_is_case_insensitive_for_safety_actions() -> None:
    needs = ScanGateInputs()
    assert gate_action("STOP", needs).allowed is True
    assert gate_action("Explore_Environment", needs).allowed is True
    # Una accion sobre objetos en otro casing sigue bloqueada (fail-closed).
    assert gate_action("PUSH_OBJECT", needs).allowed is False


def test_phase_machine_transitions() -> None:
    assert evaluate_scan_phase(ScanGateInputs()) is ScanPhase.NEEDS_SCAN
    assert (
        evaluate_scan_phase(ScanGateInputs(scan_in_progress=True)) is ScanPhase.SCANNING
    )
    assert evaluate_scan_phase(READY) is ScanPhase.ENVIRONMENT_READY
    assert is_scan_ready(READY) is True
    stale = ScanGateInputs(
        inventory_available=True, detection_count=3, inventory_age_s=120.0
    )
    assert evaluate_scan_phase(stale) is ScanPhase.SCAN_STALE
    assert gate_action("push_object", stale).allowed is False


def test_unknown_age_is_fail_closed_stale() -> None:
    # Edad desconocida (None) NO se asume fresca: caducado por defecto.
    inputs = ScanGateInputs(
        inventory_available=True, detection_count=3, inventory_age_s=None
    )
    assert evaluate_scan_phase(inputs) is ScanPhase.SCAN_STALE
    assert is_scan_ready(inputs) is False


def test_must_rescan_forces_needs_scan_even_with_inventory() -> None:
    inputs = ScanGateInputs(
        inventory_available=True,
        detection_count=5,
        inventory_age_s=1.0,
        must_rescan=True,
    )
    assert evaluate_scan_phase(inputs) is ScanPhase.NEEDS_SCAN
    assert gate_action("approach_marker", inputs).allowed is False


def test_scan_in_progress_takes_priority() -> None:
    inputs = ScanGateInputs(
        scan_in_progress=True,
        inventory_available=True,
        detection_count=4,
        inventory_age_s=1.0,
    )
    assert evaluate_scan_phase(inputs) is ScanPhase.SCANNING
    decision = gate_action("go_to_pose", inputs)
    assert decision.allowed is False
    assert "barrido" in decision.reason.lower()


def test_require_localized_demands_validated_detections() -> None:
    # Sim: sin require_localized basta inventario fresco -> ready.
    sim_inputs = ScanGateInputs(
        inventory_available=True,
        detection_count=3,
        validated_count=0,
        inventory_age_s=2.0,
    )
    assert is_scan_ready(sim_inputs) is True
    # Hardware: exige detecciones VALIDADAS; con 0 validadas no esta ready aunque
    # haya pose localizada (localizacion degradada no habilita).
    hw_localized_not_validated = ScanGateInputs(
        inventory_available=True,
        detection_count=3,
        localized_count=3,
        validated_count=0,
        inventory_age_s=2.0,
        require_localized=True,
    )
    assert evaluate_scan_phase(hw_localized_not_validated) is ScanPhase.NEEDS_SCAN
    assert gate_action("grasp_object", hw_localized_not_validated).allowed is False
    # Con detecciones validadas si habilita.
    hw_validated = ScanGateInputs(
        inventory_available=True,
        detection_count=3,
        localized_count=3,
        validated_count=2,
        inventory_age_s=2.0,
        require_localized=True,
    )
    assert is_scan_ready(hw_validated) is True


def test_perception_health_and_coverage_and_operator_are_preconditions() -> None:
    base = dict(
        inventory_available=True,
        detection_count=3,
        validated_count=3,
        inventory_age_s=2.0,
    )
    # Salud de percepcion caida -> SCAN_STALE.
    assert (
        evaluate_scan_phase(ScanGateInputs(**base, perception_healthy=False))
        is ScanPhase.SCAN_STALE
    )
    # Cobertura incompleta del giro -> NEEDS_SCAN.
    assert (
        evaluate_scan_phase(ScanGateInputs(**base, scan_coverage_complete=False))
        is ScanPhase.NEEDS_SCAN
    )
    # Operador no acepto la sesion -> NEEDS_SCAN.
    assert (
        evaluate_scan_phase(ScanGateInputs(**base, operator_accepted=False))
        is ScanPhase.NEEDS_SCAN
    )


def test_scan_inputs_from_2d_inventory_payload() -> None:
    detections = [
        Detection2D("ball", 0.9, BoundingBox2D(0, 0, 10, 10), color="orange"),
        Detection2D("bottle", 0.8, BoundingBox2D(20, 0, 30, 30), color="green"),
    ]
    payload = build_2d_inventory(detections, updated_at="t").to_dict()
    inputs = scan_inputs_from_inventory(payload, inventory_age_s=1.0)
    assert inputs.inventory_available is True
    assert inputs.detection_count == 2
    assert inputs.validated_count == 0  # 2D no esta validado
    assert is_scan_ready(inputs) is True  # sim
    hw = scan_inputs_from_inventory(
        payload, inventory_age_s=1.0, require_localized=True
    )
    assert is_scan_ready(hw) is False  # hardware exige validadas


def test_scan_inputs_from_localized_inventory_payload() -> None:
    obs = LocalizedObservation(
        Detection2D("button", 0.9, BoundingBox2D(0, 0, 10, 10), color="red"),
        2.0,
        -0.4,
        2.04,
        -11.3,
        "map",
        "depth_camera_info_tf",
    )
    payload = build_localized_inventory([obs], updated_at="t").to_dict()
    inputs = scan_inputs_from_inventory(
        payload, inventory_age_s=1.0, require_localized=True
    )
    assert inputs.validated_count == 1
    assert is_scan_ready(inputs) is True


def test_scan_inputs_from_untrusted_localized_payload_blocks_hardware() -> None:
    obs = LocalizedObservation(
        Detection2D("bottle", 0.95, BoundingBox2D(0, 0, 10, 20), color="green"),
        1.2,
        -0.1,
        1.2,
        -4.0,
        "map",
        "visual_pose_guess",
    )
    payload = build_localized_inventory([obs], updated_at="t").to_dict()
    assert payload["summary"]["localized_count"] == 1
    assert payload["summary"]["validated_count"] == 0
    assert payload["summary"]["motion_ready_count"] == 0
    inputs = scan_inputs_from_inventory(
        payload, inventory_age_s=1.0, require_localized=True
    )
    assert inputs.validated_count == 0
    assert is_scan_ready(inputs) is False
    assert gate_action("approach_marker", inputs).allowed is False


def test_scan_inputs_recompute_stale_motion_readiness_from_detections() -> None:
    payload = {
        "available": True,
        "detections": [
            {
                "object_id": "ball_orange_1",
                "localized": True,
                "validated": True,
                "motion_target_ready": True,
                "observed_in_current_frame": False,
                "stale": True,
            }
        ],
        # A producer summary must not override per-object freshness evidence.
        "summary": {
            "localized_count": 1,
            "validated_count": 1,
            "motion_ready_count": 1,
        },
    }

    inputs = scan_inputs_from_inventory(
        payload, inventory_age_s=1.0, require_localized=True
    )

    assert inputs.localized_count == 1
    assert inputs.validated_count == 0
    assert is_scan_ready(inputs) is False


def test_scan_inputs_without_age_is_not_ready() -> None:
    payload = build_2d_inventory(
        [Detection2D("ball", 0.9, BoundingBox2D(0, 0, 10, 10), color="orange")],
        updated_at="t",
    ).to_dict()
    # Sin inventory_age_s el caller hace fail-closed (caducado).
    inputs = scan_inputs_from_inventory(payload)
    assert is_scan_ready(inputs) is False


def test_empty_inventory_is_not_scan_ready() -> None:
    payload = build_2d_inventory([], updated_at="t").to_dict()
    inputs = scan_inputs_from_inventory(payload, inventory_age_s=0.0)
    assert is_scan_ready(inputs) is False
    assert gate_action("find_visual_target", inputs).allowed is False


def test_always_allowed_actions_are_real_command_actions() -> None:
    # Anti-drift: cada accion siempre-permitida (que es un comando del robot) debe
    # existir como CommandAction; los metacomandos de dialogo son la excepcion.
    real_values = {action.value for action in CommandAction}
    assert ALWAYS_ALLOWED_ACTIONS <= real_values
    assert DIALOGUE_META_ACTIONS.isdisjoint(real_values)
    # La pinza y return_home son comandos reales pero NO deben estar permitidos.
    for gated in ("gripper_open", "gripper_close", "return_home", "push_object"):
        assert gated in real_values
        assert gated not in ALWAYS_ALLOWED_ACTIONS
