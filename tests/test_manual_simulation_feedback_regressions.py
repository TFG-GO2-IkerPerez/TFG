from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from intent_parser import (  # noqa: E402
    CommandAction,
    CommandTarget,
    HighLevelCommand,
    RuleIntentParser,
)
from task_manager import TaskManager  # noqa: E402
from tests.asgi_client import ASGISyncClient  # noqa: E402
from voice_gateway.app import create_app  # noqa: E402
from voice_gateway.config import get_settings  # noqa: E402


def _gateway_client(tmp_path: Path) -> ASGISyncClient:
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        semantic_interpreter_backend="rules",
        semantic_interpreter_gemini_api_key="",
        semantic_interpreter_local_endpoint="",
        semantic_interpreter_release_tier="unpromoted",
        semantic_interpreter_strict_promotion=False,
        command_log_path=tmp_path / "commands.jsonl",
        activity_root=tmp_path / "activity",
        diagnostics_root=tmp_path / "diagnostics",
    )
    return ASGISyncClient(create_app(settings))


@pytest.mark.parametrize("utterance", ("vea", "bea", "v a", "b a"))
def test_asr_go_to_variants_keep_the_known_bottle_target(utterance: str) -> None:
    command = RuleIntentParser().parse(f"{utterance} la botella verde")

    assert command.action == CommandAction.FIND_VISUAL_TARGET
    assert command.parameters["target_name"] == "green_bottle"


@pytest.mark.parametrize(
    ("utterance", "destination"),
    (
        ("ve a la zona segura", "safe_zone"),
        ("ve a la zona de inspeccion", "inspection_station"),
        ("ve a la zona de carga", "charging_station"),
        ("ve a la zona de vertido", "hazard_dump"),
        ("ve al laberinto", "obstacle_labyrinth"),
        ("ve al objetivo amarillo", "yellow_target"),
    ),
)
def test_known_simulation_destinations_remain_navigable(
    utterance: str, destination: str
) -> None:
    command = RuleIntentParser().parse(utterance)

    assert command.action in {
        CommandAction.GO_TO_POSE,
        CommandAction.GO_TO_CHARGING_STATION,
        CommandAction.FIND_VISUAL_TARGET,
    }
    assert (
        command.parameters.get("location_name") == destination
        or command.parameters.get("target_name") == destination
    )


def test_inspection_approach_and_photo_keep_distinct_action_boundaries() -> None:
    parser = RuleIntentParser()

    inspect = parser.parse("inspecciona la botella verde")
    approach = parser.parse("acercate a la botella verde")
    photo = parser.parse("saca foto a la botella verde")

    assert (inspect.action, approach.action, photo.action) == (
        CommandAction.INSPECT,
        CommandAction.FIND_VISUAL_TARGET,
        CommandAction.TAKE_SNAPSHOT,
    )


def test_arm_release_and_priority_commands_remain_safe_and_distinct() -> None:
    parser = RuleIntentParser()

    arm = parser.parse("levanta el brazo")
    release = parser.parse("suelta la botella verde")
    cancel = parser.parse("cancela la aproximacion y vuelve a la zona segura")
    abort = parser.parse("aborta a zona segura")

    assert arm.action == CommandAction.ARM_READY
    assert release.action == CommandAction.GRIPPER_OPEN
    assert release.target == CommandTarget.ARM
    assert cancel.action == CommandAction.STOP
    assert abort.action == CommandAction.EMERGENCY_ABORT_TO_SAFE_ZONE
    assert abort.parameters["location_name"] == "safe_zone"
    assert abort.parameters["priority"] == "emergency"


@pytest.mark.parametrize(
    ("utterance", "closed_actions", "candidate_actions"),
    (
        (
            "ponte junto a la botella verde",
            {CommandAction.FIND_VISUAL_TARGET},
            {"approach"},
        ),
        ("retrata la botella verde", {CommandAction.TAKE_SNAPSHOT}, {"take_snapshot"}),
        (
            "agarra la botella verde con cuidado",
            {CommandAction.GRASP_OBJECT},
            {"grasp"},
        ),
        ("presiona el boton rojo suavemente", {CommandAction.PRESS_BUTTON}, {"press"}),
        ("revisa de cerca la caja azul", {CommandAction.INSPECT}, {"inspect"}),
        (
            "desplaza suavemente la pelota naranja",
            {CommandAction.PUSH_OBJECT},
            {"push"},
        ),
    ),
)
def test_difficult_paraphrases_stay_closed_or_become_safe_candidates(
    tmp_path: Path,
    utterance: str,
    closed_actions: set[CommandAction],
    candidate_actions: set[str],
) -> None:
    command = RuleIntentParser().parse(utterance)
    if command.action in closed_actions:
        return

    response = _gateway_client(tmp_path).post(
        "/api/semantic-interpret", json={"text": utterance}
    )
    candidate = response.json()["candidate"]

    assert response.status_code == 200
    assert candidate["candidate_status"] == "proposed"
    assert candidate["requested_action"] in candidate_actions
    assert candidate["safety"]["may_publish_ros"] is False
    assert candidate["safety"]["may_call_task_manager"] is False
    assert candidate["safety"]["must_pass_safety_supervisor"] is True


def test_missing_target_gets_an_actionable_spoken_recovery(tmp_path: Path) -> None:
    response = _gateway_client(tmp_path).post(
        "/api/dialogue-turn", json={"text": "ve a", "session_id": "missing-target"}
    )
    payload = response.json()

    assert response.status_code == 200
    assert payload["spoken_response"].strip()
    assert any(reply.strip() for reply in payload["suggested_replies"])
    assert payload["execution_ready"] is False


class _ImpossibleRuntime:
    def execute(self, _command: HighLevelCommand) -> dict[str, object]:
        raise RuntimeError("target is unavailable")

    def snapshot(self) -> dict[str, object]:
        return {"runtime": "impossible"}


def test_impossible_runtime_command_never_remains_busy() -> None:
    manager = TaskManager(hardware_runtime=_ImpossibleRuntime())
    command = RuleIntentParser().parse("robot para")

    outcome = manager.handle_command(command)

    assert outcome.executed is False
    assert manager.snapshot()["state"] != "executing"
