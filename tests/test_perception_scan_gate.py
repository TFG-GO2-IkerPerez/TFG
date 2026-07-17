"""Contrato orbital-first y recuperacion de cobertura. Offline.

La regla: hasta scan-ready, solo seguridad/observacion/barrido; el resto
bloqueado. Vale para sim (lab_discovery) y robot real. Endurecido tras revision
adversaria: gripper/return_home gateados, edad desconocida = caducado, hardware
exige detecciones validadas, salud/cobertura/operador son precondiciones.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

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
    evaluate_orbital_target_evidence,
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


def _orbital_target() -> dict[str, object]:
    return {
        "object_id": "ball_blue_1",
        "source": "yolo26_external_rgbd_map",
        "localized": True,
        "validated": True,
        "motion_target_ready": True,
        "stale": False,
        "observed_in_current_frame": True,
        "ambiguous": False,
        "last_seen_age_s": 0.1,
        "frame_id": "map",
        "x_m": 1.2,
        "y_m": -0.4,
        "spatial_validation": {
            "source": "yolo26_external_rgbd_map",
            "modality": "external_rgbd_map",
            "status": "validated",
            "motion_target_ready": True,
        },
    }


def _orbital_health() -> dict[str, object]:
    return {
        "schema": "tfg.perception.health.v1",
        "profile": "HARDWARE_FULL_LAB",
        "state": "READY",
        "motion_target_ready": True,
        "perception_not_ready": False,
        "blocks_motion_preparation": False,
        "signals": {
            "last_frame_age_s": 0.1,
            "calibration_valid": True,
            "tf_valid": True,
            "depth_valid": True,
        },
        "spatial_sources": {
            "depth": {
                "source_mode": "external_rgbd_map",
                "aligned": True,
                "fresh": True,
                "age_seconds": 0.1,
                "timestamps_synchronized": True,
                "external_calibration_valid": True,
            }
        },
    }


def test_current_authoritative_orbital_rgbd_target_opens_coverage_exception() -> None:
    evidence = evaluate_orbital_target_evidence(
        _orbital_target(),
        _orbital_health(),
        inventory_age_s=0.1,
        health_age_s=0.1,
        max_age_s=5.0,
        target_mode="HARDWARE_FULL_LAB",
    )

    assert evidence.authoritative is True
    assert evidence.missing == ()


@pytest.mark.parametrize(
    ("field", "unsafe_value", "missing"),
    [
        ("source", "go2_front_camera_2d", "orbital_spatial_source"),
        ("localized", False, "localized"),
        ("validated", False, "validated"),
        ("motion_target_ready", False, "target_motion_ready"),
        ("stale", True, "target_not_stale"),
        ("observed_in_current_frame", False, "observed_in_current_frame"),
        ("ambiguous", True, "unambiguous"),
        ("frame_id", "", "localization_frame"),
        ("last_seen_age_s", 5.1, "target_freshness"),
    ],
)
def test_orbital_exception_fails_closed_for_each_target_evidence(
    field: str, unsafe_value: object, missing: str
) -> None:
    target = _orbital_target()
    target[field] = unsafe_value

    evidence = evaluate_orbital_target_evidence(
        target,
        _orbital_health(),
        inventory_age_s=0.1,
        health_age_s=0.1,
        max_age_s=5.0,
        target_mode="HARDWARE_FULL_LAB",
    )

    assert evidence.authoritative is False
    assert missing in evidence.missing


@pytest.mark.parametrize(
    ("field", "missing"),
    [
        ("calibration_valid", "calibration_valid"),
        ("tf_valid", "tf_valid"),
        ("depth_valid", "depth_valid"),
    ],
)
def test_orbital_exception_requires_explicit_healthy_spatial_signals(
    field: str, missing: str
) -> None:
    health = deepcopy(_orbital_health())
    health["signals"][field] = False

    evidence = evaluate_orbital_target_evidence(
        _orbital_target(),
        health,
        inventory_age_s=0.1,
        health_age_s=0.1,
        max_age_s=5.0,
        target_mode="HARDWARE_FULL_LAB",
    )

    assert evidence.authoritative is False
    assert missing in evidence.missing


def test_go2_2d_camera_never_opens_orbital_gate_even_with_spoofed_flags() -> None:
    target = _orbital_target()
    target.update(
        {
            "source": "go2_front_camera_2d",
            "localized": True,
            "validated": True,
            "motion_target_ready": True,
        }
    )

    evidence = evaluate_orbital_target_evidence(
        target,
        _orbital_health(),
        inventory_age_s=0.1,
        health_age_s=0.1,
        max_age_s=5.0,
        target_mode="HARDWARE_FULL_LAB",
    )

    assert evidence.authoritative is False
    assert "orbital_spatial_source" in evidence.missing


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
    assert "recuperacion" in decision.reason.lower()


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


def test_hardware_orbital_target_is_ready_without_global_coverage_review() -> None:
    payload = {
        "available": True,
        "detections": [_orbital_target()],
    }

    inputs = scan_inputs_from_inventory(
        payload,
        inventory_age_s=0.1,
        require_localized=True,
        perception_healthy=True,
        scan_coverage_complete=False,
        operator_accepted=False,
        must_rescan=True,
        max_inventory_age_s=5.0,
    )

    assert inputs.orbital_ready_count == 1
    assert evaluate_scan_phase(inputs) is ScanPhase.ENVIRONMENT_READY
    assert gate_action("find_visual_target", inputs).allowed is True


def test_hardware_without_orbital_evidence_suggests_snapshot_not_default_turn() -> None:
    inputs = ScanGateInputs(require_localized=True)

    decision = gate_action("find_visual_target", inputs)

    assert decision.allowed is False
    assert decision.suggested_action == "take_snapshot"
    assert "360" not in decision.reason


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
