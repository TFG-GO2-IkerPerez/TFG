"""Guardas offline de las capas de seguridad real (P1): twist_mux, catalogo
WebRTC y completitud de la allowlist de gaits. Una regresion que rompa la
cadena de arbitraje o el catalogo falla en CI sin necesidad de robot.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from go2_webrtc_preflight import load_catalog, run_preflight, validate_catalog
from intent_parser import CommandAction

REPO = Path(__file__).resolve().parents[1]
TWIST_MUX = REPO / "config" / "go2" / "twist_mux_go2.yaml"
ALLOWLIST = REPO / "config" / "go2" / "action_allowlist.yaml"


# --------------------------------------------------------------------------- #
# twist_mux: arbitraje por prioridad + dead-man + locks sin auto-resume        #
# --------------------------------------------------------------------------- #
def _twist_mux_params() -> dict:
    data = yaml.safe_load(TWIST_MUX.read_text(encoding="utf-8"))
    return data["twist_mux"]["ros__parameters"]


def test_twist_mux_emergency_has_highest_priority() -> None:
    topics = _twist_mux_params()["topics"]
    priorities = {name: cfg["priority"] for name, cfg in topics.items()}
    assert priorities["emergency"] == max(priorities.values())
    # Orden esperado emergency > manual > voice > navigation.
    assert priorities["emergency"] > priorities["manual"]
    assert priorities["manual"] > priorities["voice"]
    assert priorities["voice"] > priorities["navigation"]


def test_twist_mux_every_source_has_deadman_timeout() -> None:
    topics = _twist_mux_params()["topics"]
    for name, cfg in topics.items():
        assert cfg.get("timeout", 0) > 0, f"{name} sin dead-man (timeout)"


def test_twist_mux_output_feeds_fail_closed_chain() -> None:
    params = _twist_mux_params()
    assert params["cmd_vel_out"] == "cmd_vel_arbitrated"


def test_twist_mux_locks_do_not_auto_resume() -> None:
    locks = _twist_mux_params()["locks"]
    assert "emergency_stop" in locks
    assert "obstacle_interlock" in locks
    # timeout 0.0 => el lock no caduca solo (sin auto-resume).
    assert locks["emergency_stop"]["timeout"] == 0.0
    assert locks["obstacle_interlock"]["timeout"] == 0.0


# --------------------------------------------------------------------------- #
# Catalogo WebRTC + preflight read-only                                        #
# --------------------------------------------------------------------------- #
def test_webrtc_catalog_is_internally_consistent() -> None:
    catalog = load_catalog()
    assert validate_catalog(catalog) == []


def test_webrtc_preflight_marks_control_as_non_publishable() -> None:
    catalog = load_catalog()
    report = run_preflight(catalog)
    assert report["valid"] is True
    assert report["control_publish_policy"] == "only_via_bridge_envelope"
    assert report["control_count"] >= 4
    # rt/api/sport/request debe estar como control (no publicable directo).
    control = {e["topic"] for e in catalog["control_topics"]}
    assert "rt/api/sport/request" in control
    assert "rt/uslam/client_command" in control


def test_webrtc_preflight_reports_presence_against_live_topics() -> None:
    catalog = load_catalog()
    available = ["rt/sportmodestate", "rt/lowstate", "/rosout"]
    report = run_preflight(catalog, available)
    assert "rt/sportmodestate" in report["observation_topics_present"]
    assert "rt/uslam/localization/odom" in report["observation_topics_missing"]
    assert report["checked_against_live_topics"] is True


def test_webrtc_preflight_detects_unmarked_control_topic(tmp_path: Path) -> None:
    bad = {
        "version": "test",
        "read_only_topics": [{"topic": "rt/lowstate"}],
        "control_topics": [{"topic": "rt/api/sport/request"}],  # falta el flag.
    }
    problems = validate_catalog(bad)
    assert any("do_not_publish_directly" in p for p in problems)


# --------------------------------------------------------------------------- #
# Completitud de la allowlist de gaits frente a CommandAction                   #
# --------------------------------------------------------------------------- #
def test_action_allowlist_maps_all_locomotion_commands() -> None:
    gait_to_api = yaml.safe_load(ALLOWLIST.read_text(encoding="utf-8"))["gait_to_api"]

    # Acciones que llegan a la rama de locomocion/navegacion del runtime real.
    locomotion_actions = {
        CommandAction.MOVE_FORWARD,
        CommandAction.MOVE_BACKWARD,
        CommandAction.TURN_LEFT,
        CommandAction.TURN_RIGHT,
        CommandAction.GO_TO_POSE,
        CommandAction.RETURN_HOME,
        CommandAction.APPROACH_MARKER,
        CommandAction.FIND_VISUAL_TARGET,
        CommandAction.PATROL_ROUTE,
        CommandAction.PATROL_HAZARDOUS_ZONES,
        CommandAction.EXPLORE_ENVIRONMENT,
        CommandAction.INSPECT_HAZARD_ZONE,
        CommandAction.GO_TO_CHARGING_STATION,
    }
    for action in locomotion_actions:
        assert gait_to_api.get(action.value) == "Move", action.value

    # Las paradas mapean a StopMove.
    assert gait_to_api[CommandAction.STOP.value] == "StopMove"
    assert gait_to_api[CommandAction.EMERGENCY_ABORT_TO_SAFE_ZONE.value] == "StopMove"
