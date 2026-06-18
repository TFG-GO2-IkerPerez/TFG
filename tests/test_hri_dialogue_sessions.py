from __future__ import annotations

import json
from pathlib import Path

import pytest

from voice_gateway.dialogue_manager import DialogueManager


REPO_ROOT = Path(__file__).resolve().parents[1]
GRAPH_PATH = REPO_ROOT / "config/hri/proactive_assistant_graph.json"


def load_graph() -> dict[str, object]:
    return json.loads(GRAPH_PATH.read_text(encoding="utf-8"))


def test_idle_session_expiry_discards_stale_candidate() -> None:
    now = [100.0]
    manager = DialogueManager(
        load_graph(),
        session_idle_timeout_s=5.0,
        clock=lambda: now[0],
    )
    turn = manager.process_turn(
        "robot, empuja la pelota naranja",
        session_id="stale-candidate",
    )
    assert turn.candidate_command_text == "robot, empuja la pelota naranja"

    now[0] += 6.0
    snapshot = manager.snapshot("stale-candidate")

    assert snapshot["turns"] == 0
    assert snapshot.get("last_candidate_command_text") is None
    assert manager.lifecycle_snapshot()["expired_sessions_total"] == 1


def test_capacity_evicts_oldest_unlocked_session_only() -> None:
    now = [100.0]
    manager = DialogueManager(
        load_graph(),
        session_idle_timeout_s=60.0,
        max_sessions=2,
        clock=lambda: now[0],
    )
    manager.process_turn("hola robot", session_id="oldest")
    now[0] += 1.0
    manager.process_turn("hola robot", session_id="second")
    now[0] += 1.0
    manager.process_turn("hola robot", session_id="third")

    assert manager.snapshot("oldest")["turns"] == 0
    assert manager.snapshot("second")["turns"] == 1
    health = manager.lifecycle_snapshot()
    assert health["active_sessions"] == 2
    assert health["evicted_sessions_total"] == 1


def test_safety_locked_sessions_never_expire_or_get_evicted() -> None:
    now = [100.0]
    manager = DialogueManager(
        load_graph(),
        session_idle_timeout_s=5.0,
        max_sessions=2,
        clock=lambda: now[0],
    )
    manager.process_turn("me da miedo", session_id="locked-a")
    now[0] += 1.0
    manager.process_turn("demasiado cerca", session_id="locked-b")
    now[0] += 20.0

    health = manager.lifecycle_snapshot()
    assert health["active_sessions"] == 2
    assert health["locked_sessions"] == 2
    assert health["expired_sessions_total"] == 0
    with pytest.raises(RuntimeError, match="lock de seguridad"):
        manager.process_turn("hola robot", session_id="third")
