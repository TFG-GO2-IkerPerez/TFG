from intent_parser import CommandAction, CommandTarget, RuleIntentParser


def test_parse_forward_distance() -> None:
    parser = RuleIntentParser()

    command = parser.parse("Robot, avanza 2 metros")

    assert command.action == CommandAction.MOVE_FORWARD
    assert command.target == CommandTarget.BASE
    assert command.parameters["distance_m"] == 2.0


def test_parse_half_meter() -> None:
    parser = RuleIntentParser()

    command = parser.parse("avanza medio metro")

    assert command.action == CommandAction.MOVE_FORWARD
    assert command.parameters["distance_m"] == 0.5


def test_parse_inspection_target() -> None:
    parser = RuleIntentParser()

    command = parser.parse("inspecciona el panel electrico")

    assert command.action == CommandAction.INSPECT
    assert command.parameters["target_name"] == "panel electrico"


def test_parse_unknown_command() -> None:
    parser = RuleIntentParser()

    command = parser.parse("haz algo sorprendente")

    assert command.action == CommandAction.UNKNOWN
    assert command.target == CommandTarget.UNKNOWN


def test_arm_ready_is_not_misclassified_as_stop() -> None:
    parser = RuleIntentParser()

    command = parser.parse("prepara brazo")

    assert command.action == CommandAction.ARM_READY
    assert command.target == CommandTarget.ARM
