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
