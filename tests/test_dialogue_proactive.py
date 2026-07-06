"""Proactividad del DialogueManager (C1): el robot guia hacia el grafo cuando el
usuario pide ayuda de muchas formas, y TODA sugerencia ejecutable que ofrece es un
comando real (anti-drift con el parser cerrado). No rompe los invariantes de voz:
la previsualizacion sigue sin hablar (eso lo cubre test_control_action_panel).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from tests.asgi_client import ASGISyncClient as TestClient  # noqa: E402
from intent_parser import CommandAction, RuleIntentParser  # noqa: E402
from voice_gateway.app import create_app  # noqa: E402
from voice_gateway.config import get_settings  # noqa: E402


def build_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, hardware: bool = False
) -> TestClient:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE" if hardware else "SIMULATION")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "0")
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        activity_recent_limit=10,
    )
    return TestClient(create_app(settings))


def _dialogue(client: TestClient, text: str, session_id: str) -> dict:
    response = client.post(
        "/api/dialogue-turn", json={"text": text, "session_id": session_id}
    )
    assert response.status_code == 200
    return response.json()


# Frases naturales nuevas que el robot debe entender como peticion de guia.
NEW_TRIGGERS = [
    "guiame",
    "dame ideas",
    "que me recomiendas",
]
HELP_TRIGGERS = [
    "ayuda",
    "que puedo decirte",
    "por donde empiezo",
    "no se que hacer",
    "ayudame a empezar",
]
DEMO_START_TRIGGERS = [
    "quiero probar la demo",
    "guiame por la demo",
    "empezamos",
    "por donde empiezo la simulacion",
]


@pytest.mark.parametrize("phrase", NEW_TRIGGERS)
def test_new_phrasings_get_proactive_guidance(
    phrase: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = build_client(tmp_path, monkeypatch)
    payload = _dialogue(client, phrase, f"proactive-{phrase.replace(' ', '-')}")
    assert payload["blocked"] is False, phrase
    assert payload["graph_node"] == "goal_selection", phrase
    assert payload["suggested_replies"], phrase


@pytest.mark.parametrize("phrase", HELP_TRIGGERS)
def test_help_phrasings_get_capabilities_without_command(
    phrase: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = build_client(tmp_path, monkeypatch)
    payload = _dialogue(client, phrase, f"help-{phrase.replace(' ', '-')}")
    assert payload["blocked"] is False, phrase
    assert payload["graph_node"] == "free_conversation", phrase
    assert payload["command"] is None, phrase
    assert "mira alrededor" in payload["suggested_replies"], phrase


@pytest.mark.parametrize("phrase", DEMO_START_TRIGGERS)
def test_demo_start_phrasings_get_guided_entrypoints_without_command(
    phrase: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = build_client(tmp_path, monkeypatch)
    payload = _dialogue(client, phrase, f"demo-start-{phrase.replace(' ', '-')}")
    assert payload["blocked"] is False, phrase
    assert payload["graph_node"] == "goal_selection", phrase
    assert payload["command"] is None, phrase
    assert "robot, explora el laboratorio" in payload["suggested_replies"], phrase
    assert "inicia la ruta guiada de objetos" in payload["suggested_replies"], phrase


def _executable_suggestions(payload: dict) -> list[str]:
    return [
        str(s)
        for s in payload.get("suggested_replies", [])
        if str(s).lower().startswith("robot")
    ]


def test_proactive_suggestions_are_real_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    parser = RuleIntentParser()
    suggestions: list[str] = []
    sim = build_client(tmp_path, monkeypatch)
    suggestions += _executable_suggestions(_dialogue(sim, "hola", "greet-sim"))
    suggestions += _executable_suggestions(
        _dialogue(sim, "recomiendame una tarea", "rec-sim")
    )
    hw = build_client(tmp_path / "hw", monkeypatch, hardware=True)
    suggestions += _executable_suggestions(
        _dialogue(hw, "recomiendame una tarea", "rec-hw")
    )
    assert suggestions, "no se recogieron sugerencias ejecutables"
    unknown = [
        s for s in suggestions if parser.parse(s).action == CommandAction.UNKNOWN
    ]
    assert unknown == [], f"sugerencias proactivas no ejecutables: {unknown}"
