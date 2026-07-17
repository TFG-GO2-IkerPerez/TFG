from intent_parser import RuleIntentParser
from safety_supervisor import SafetySupervisor


def test_long_move_requires_confirmation() -> None:
    parser = RuleIntentParser()
    supervisor = SafetySupervisor()

    decision = supervisor.evaluate(parser.parse("avanza 2 metros"))

    assert decision.allowed is True
    assert decision.requires_confirmation is True
    assert decision.safety_level == "confirm"


def test_too_long_move_is_blocked() -> None:
    parser = RuleIntentParser()
    supervisor = SafetySupervisor(max_distance_m=3.0)

    decision = supervisor.evaluate(parser.parse("avanza 4 metros"))

    assert decision.allowed is False
    assert decision.safety_level == "blocked"


def test_arm_action_requires_confirmation() -> None:
    parser = RuleIntentParser()
    supervisor = SafetySupervisor()

    decision = supervisor.evaluate(parser.parse("abre pinza"))

    assert decision.allowed is True
    assert decision.requires_confirmation is True


def test_navigation_goal_requires_confirmation() -> None:
    parser = RuleIntentParser()
    supervisor = SafetySupervisor()

    decision = supervisor.evaluate(parser.parse("navega a x 1 y 2"))

    assert decision.allowed is True
    assert decision.requires_confirmation is True
    assert decision.safety_level == "confirm"


def test_far_navigation_goal_is_blocked() -> None:
    parser = RuleIntentParser()
    supervisor = SafetySupervisor(max_nav_goal_distance_m=3.0)

    decision = supervisor.evaluate(parser.parse("navega a x 4 y 4"))

    assert decision.allowed is False
    assert decision.safety_level == "blocked"


def test_navigation_goal_outside_geofence_is_blocked() -> None:
    parser = RuleIntentParser()
    supervisor = SafetySupervisor(max_nav_goal_distance_m=20.0)

    decision = supervisor.evaluate(parser.parse("navega a x 4.2 y 0"))

    assert decision.allowed is False
    assert decision.safety_level == "blocked"
    assert "geofence" in decision.reason


def test_snapshot_is_read_only_allowed() -> None:
    parser = RuleIntentParser()
    supervisor = SafetySupervisor()

    decision = supervisor.evaluate(parser.parse("saca una foto"))

    assert decision.allowed is True
    assert decision.requires_confirmation is False


def test_patrol_and_mock_pick_require_confirmation() -> None:
    parser = RuleIntentParser()
    supervisor = SafetySupervisor()

    patrol = supervisor.evaluate(parser.parse("patrulla la ruta de inspeccion"))
    pick = supervisor.evaluate(parser.parse("recoge la muestra del marcador aruco 23"))

    assert patrol.allowed is True
    assert patrol.requires_confirmation is True
    assert pick.allowed is True
    assert pick.requires_confirmation is True


def test_hazard_patrol_and_hazard_inspection_require_confirmation() -> None:
    parser = RuleIntentParser()
    supervisor = SafetySupervisor()

    patrol = supervisor.evaluate(parser.parse("patrulla las zonas peligrosas"))
    inspect = supervisor.evaluate(parser.parse("inspecciona el vertido peligroso"))

    assert patrol.allowed is True
    assert patrol.requires_confirmation is True
    assert inspect.allowed is True
    assert inspect.requires_confirmation is True


def test_object_interactions_use_strict_object_contracts() -> None:
    parser = RuleIntentParser()
    supervisor = SafetySupervisor()

    push_ball = supervisor.evaluate(parser.parse("robot, empuja la pelota naranja"))
    push_box = supervisor.evaluate(parser.parse("robot, empuja la caja azul"))
    grasp_bottle = supervisor.evaluate(parser.parse("robot, coge la botella verde"))
    grasp_box = supervisor.evaluate(parser.parse("robot, coge la caja azul"))
    press_button = supervisor.evaluate(parser.parse("robot, pulsa el boton rojo"))

    assert push_ball.allowed is True
    assert push_ball.requires_confirmation is True
    assert push_box.allowed is False
    assert "pelota" in str(push_box.reason)
    assert grasp_bottle.allowed is True
    assert grasp_bottle.requires_confirmation is True
    assert grasp_box.allowed is False
    assert "agarre" in str(grasp_box.reason)
    assert press_button.allowed is True
    assert press_button.requires_confirmation is True


def test_visual_search_requires_confirmation_but_orbital_refresh_does_not() -> None:
    parser = RuleIntentParser()
    supervisor = SafetySupervisor()

    visual = supervisor.evaluate(parser.parse("busca el punto amarillo"))
    exploration = supervisor.evaluate(parser.parse("explora el laboratorio"))

    assert visual.allowed is True
    assert visual.requires_confirmation is True
    assert exploration.allowed is True
    assert exploration.requires_confirmation is False


def test_emergency_abort_and_status_are_always_allowed() -> None:
    parser = RuleIntentParser()
    supervisor = SafetySupervisor(emergency_stop_engaged=True)

    abort = supervisor.evaluate(parser.parse("aborta emergencia a zona segura"))
    status = supervisor.evaluate(parser.parse("estado"))

    assert abort.allowed is True
    assert status.allowed is True


def test_hardware_safe_lab_blocks_motion_but_allows_read_only_and_stop() -> None:
    parser = RuleIntentParser()
    supervisor = SafetySupervisor(target_mode="HARDWARE")

    move = supervisor.evaluate(parser.parse("robot, avanza medio metro"))
    micro_move = supervisor.evaluate(parser.parse("robot, avanza 20 centimetros"))
    snapshot = supervisor.evaluate(parser.parse("saca una foto"))
    stop = supervisor.evaluate(parser.parse("robot para"))
    abort = supervisor.evaluate(parser.parse("aborta emergencia a zona segura"))

    assert move.allowed is False
    assert move.safety_level == "blocked"
    assert "hardware seguro" in move.reason
    assert micro_move.allowed is False
    assert "Micro-movimiento reconocido" in micro_move.reason
    assert snapshot.allowed is True
    assert stop.allowed is True
    assert abort.allowed is True
    assert "sin navegar" in abort.reason


def test_hardware_micro_lab_allows_only_bounded_motion_when_enabled() -> None:
    parser = RuleIntentParser()
    supervisor = SafetySupervisor(target_mode="HARDWARE", real_motion_enabled=True)

    short_move = supervisor.evaluate(parser.parse("robot, avanza 20 centimetros"))
    long_move = supervisor.evaluate(parser.parse("robot, avanza medio metro"))
    short_turn = supervisor.evaluate(parser.parse("robot, gira izquierda 15 grados"))
    long_turn = supervisor.evaluate(parser.parse("robot, gira izquierda 90 grados"))

    assert short_move.allowed is True
    assert short_move.requires_confirmation is True
    assert short_move.safety_level == "confirm"
    assert long_move.allowed is False
    assert short_turn.allowed is True
    assert short_turn.requires_confirmation is True
    assert long_turn.allowed is False


def test_hardware_navigation_flag_works_but_arm_stays_simulation_only() -> None:
    parser = RuleIntentParser()
    safe = SafetySupervisor(target_mode="HARDWARE")
    nav_enabled = SafetySupervisor(target_mode="HARDWARE", real_navigation_enabled=True)
    arm_enabled = SafetySupervisor(target_mode="HARDWARE", real_arm_enabled=True)
    installed_arm = SafetySupervisor(
        target_mode="HARDWARE",
        real_arm_enabled=True,
        hardware_arm_capability_enabled=True,
    )

    blocked_nav = safe.evaluate(parser.parse("robot, ve al punto 32"))
    allowed_nav = nav_enabled.evaluate(parser.parse("robot, ve al punto 32"))
    blocked_arm = safe.evaluate(parser.parse("robot, abre pinza"))
    missing_arm = arm_enabled.evaluate(parser.parse("robot, abre pinza"))
    allowed_arm = installed_arm.evaluate(parser.parse("robot, abre pinza"))

    assert blocked_nav.allowed is False
    assert "TFG_GO2_REAL_NAV_ENABLE" in blocked_nav.reason
    assert allowed_nav.allowed is True
    assert allowed_nav.requires_confirmation is True
    assert blocked_arm.allowed is False
    assert "exclusivamente en simulacion" in blocked_arm.reason
    assert missing_arm.allowed is False
    assert allowed_arm.allowed is False
    assert "exclusivamente en simulacion" in allowed_arm.reason


def test_hardware_full_lab_profile_never_enables_d1_arm() -> None:
    parser = RuleIntentParser()
    supervisor = SafetySupervisor(target_mode="HARDWARE_FULL_LAB")
    supervisor_with_arm = SafetySupervisor(
        target_mode="HARDWARE_FULL_LAB",
        hardware_arm_capability_enabled=True,
    )

    move = supervisor.evaluate(parser.parse("robot, avanza medio metro"))
    nav = supervisor.evaluate(parser.parse("robot, ve al punto 32"))
    arm = supervisor.evaluate(parser.parse("robot, abre pinza"))
    installed_arm = supervisor_with_arm.evaluate(parser.parse("robot, abre pinza"))

    assert supervisor.requested_target_mode == "HARDWARE_FULL_LAB"
    assert supervisor.target_mode == "HARDWARE"
    assert supervisor.real_full_enabled is True
    assert move.allowed is True
    assert move.requires_confirmation is True
    assert move.safety_level == "confirm"
    assert nav.allowed is True
    assert nav.requires_confirmation is True
    assert arm.allowed is False
    assert installed_arm.allowed is False
    assert "exclusivamente en simulacion" in installed_arm.reason
