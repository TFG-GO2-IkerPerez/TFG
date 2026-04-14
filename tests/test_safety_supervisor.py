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

