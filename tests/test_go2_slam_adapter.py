"""Tests offline del Go2SlamAdapter (P2): enum cerrado, nunca strings libres."""

from __future__ import annotations

import pytest

from task_manager.go2_slam_adapter import (
    USLAM_COMMAND_TOPIC,
    Go2SlamAdapter,
    NavigationState,
)


def test_mapping_commands_build_closed_strings() -> None:
    adapter = Go2SlamAdapter()

    start = adapter.start_mapping()
    assert start["command_string"] == "mapping/start"
    assert start["topic"] == USLAM_COMMAND_TOPIC
    assert start["command_kind"] == "uslam_string"
    assert start["published"] is False
    assert adapter.state == NavigationState.MAPPING

    saved = adapter.save_map("lab_a1")
    assert saved["command_string"] == "mapping/save/lab_a1"


def test_navigation_and_cancel_states() -> None:
    adapter = Go2SlamAdapter()

    nav = adapter.navigate_to("punto_3")
    assert nav["command_string"] == "navigation/start/punto_3"
    assert adapter.state == NavigationState.NAVIGATING

    cancel = adapter.cancel()
    assert cancel["command_string"] == "navigation/cancel"
    assert adapter.state == NavigationState.ABORTED


def test_unknown_module_or_action_is_rejected() -> None:
    adapter = Go2SlamAdapter()
    with pytest.raises(ValueError):
        adapter.build_command("system", "exec", "rm")
    with pytest.raises(ValueError):
        adapter.build_command("navigation", "fly")


def test_unsafe_arguments_are_rejected() -> None:
    adapter = Go2SlamAdapter()
    with pytest.raises(ValueError):
        adapter.save_map("bad/name")  # barra -> inyeccion de subcomando.
    with pytest.raises(ValueError):
        adapter.save_map("bad name")  # espacio.
    with pytest.raises(ValueError):
        adapter.save_map("../escape")


def test_missing_or_extra_argument_is_rejected() -> None:
    adapter = Go2SlamAdapter()
    with pytest.raises(ValueError):
        adapter.build_command("mapping", "save")  # falta arg.
    with pytest.raises(ValueError):
        adapter.build_command("mapping", "start", "x")  # no acepta arg.


def test_interpret_state_maps_to_closed_enum() -> None:
    assert Go2SlamAdapter.interpret_state("REACHED") == NavigationState.REACHED
    assert Go2SlamAdapter.interpret_state("no_path") == NavigationState.NO_PATH
    assert (
        Go2SlamAdapter.interpret_state("goal_occupied") == NavigationState.GOAL_OCCUPIED
    )
    assert Go2SlamAdapter.interpret_state("loquesea") == NavigationState.UNKNOWN
