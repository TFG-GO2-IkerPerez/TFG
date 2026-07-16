from __future__ import annotations

import json
from pathlib import Path

from intent_parser import CommandAction, RuleIntentParser
from voice_gateway.app import ACTION_CONTRACT, LAB_ACTION_PROFILES
from voice_gateway.dialogue_manager import DialogueManager


REPO_ROOT = Path(__file__).resolve().parents[1]
GRAPH_PATH = REPO_ROOT / "config/hri/proactive_assistant_graph.json"

# Dialogue-only, future, blocked, or semantic affordances that are intentionally
# not executable ROS actions. Executable actions must live in ACTION_CONTRACT.
PSEUDO_AFFORDANCES = {
    "approach_object",
    "approach_person_without_consent",
    "ask_for_marker",
    "ask_for_permission",
    "ask_goal",
    "avoid_if_nav2_validated",
    "bring_or_hold_object",
    "cancel",
    "carry_until_d1_validated",
    "climb",
    "confirm_execute",
    "contact",
    "contact_charger_without_permission",
    "contact_unknown_equipment",
    "continue_after_emergency_without_reset",
    "conversation",
    "cross_blocked_area",
    "demo_capabilities",
    "describe_capabilities",
    "describe_place",
    "describe_plan",
    "dialogue_reset",
    "do_not_touch",
    "drag",
    "explain_block",
    "explain_capabilities",
    "follow_without_consent",
    "go_to_known_place",
    "grasp",
    "grasp_unless_tool_validated",
    "hold_if_d1_validated",
    "hold_if_safe",
    "inspect",
    "inspect_area",
    "inspect_object",
    "inspect_without_contact",
    "inspect_zone",
    "kick",
    "leave_geofence",
    "mark_blocked_zone",
    "new_task",
    "photo",
    "photo_without_permission",
    "press",
    "press_unknown_system",
    "press_until_d1_validated",
    "push",
    "push_if_clear",
    "push_if_safe",
    "safe_alternatives",
    "take_snapshot_after_arrival",
    "take_snapshot_with_permission",
    "touch_marker_if_safe",
    "touch_marker_until_d1_validated",
    "use_tool_until_validated",
}


def load_graph() -> dict[str, object]:
    return json.loads(GRAPH_PATH.read_text(encoding="utf-8"))


def action_names() -> set[str]:
    return {str(item["action"]) for item in ACTION_CONTRACT}


def test_action_contract_examples_parse_to_declared_actions() -> None:
    parser = RuleIntentParser()
    for item in ACTION_CONTRACT:
        expected = str(item["action"])
        examples = item.get("examples", [])
        assert examples, f"{expected} has no voice examples"
        for example in examples:
            parsed = parser.parse(str(example))
            assert parsed.action != CommandAction.UNKNOWN, example
            assert (
                parsed.action.value == expected
            ), f"{example!r} parsed as {parsed.action.value}, expected {expected}"


def test_lab_action_profiles_cover_every_executable_action() -> None:
    actions = action_names()
    profiles = set(LAB_ACTION_PROFILES)
    assert actions <= profiles
    assert profiles <= actions
    for profile in LAB_ACTION_PROFILES.values():
        assert profile["simulation"]
        assert profile["lab_safe"]
        assert profile["lab_micro"]


def test_graph_affordances_are_declared_or_explicitly_pseudo() -> None:
    graph = load_graph()
    known_actions = action_names() | PSEUDO_AFFORDANCES
    object_classes = graph["object_classes"]
    for object_id, profile in object_classes.items():
        assert profile["label"], object_id
        assert profile["risk"], object_id
        assert profile["default_question"], object_id
        assert profile["allowed_actions"], object_id
        assert profile["blocked_actions"], object_id
        assert profile["reason"], object_id
        for action in profile["allowed_actions"]:
            assert action in known_actions, f"{object_id} allows undeclared {action}"
        for action in profile["blocked_actions"]:
            assert action in known_actions, f"{object_id} blocks undeclared {action}"


def test_closed_action_groups_reference_declared_actions_or_pseudo_dialogue() -> None:
    graph = load_graph()
    known_actions = action_names() | PSEUDO_AFFORDANCES
    for group_id, actions in graph["closed_action_groups"].items():
        assert actions, group_id
        for action in actions:
            assert action in known_actions, f"{group_id} references undeclared {action}"


def test_demo_scenarios_are_dialogue_reachable() -> None:
    graph = load_graph()
    scenario_ids = {item["id"] for item in graph["demo_scenarios"]}
    assert {
        "bottle_interaction",
        "ball_interaction",
        "marker_interaction",
        "person_interaction",
        "obstacle_interaction",
    } <= scenario_ids
    for scenario in graph["demo_scenarios"]:
        assert scenario["start_phrase"]
        assert scenario["expected_dialogue"]


def test_dialogue_policy_uses_closed_orchestrator_without_runtime_llm() -> None:
    graph = load_graph()
    assert "llm_policy" not in graph
    policy = graph["dialogue_policy"]
    assert policy["controller"] == "closed_graph_orchestrator"
    assert policy["external_model_status"] == "disabled_current_phase"
    assert "SafetySupervisor" in policy["execution_rule"]
    assert "publish ROS commands directly" in policy["forbidden"]


def test_formal_state_graph_is_reachable_and_structurally_closed() -> None:
    graph = load_graph()
    contexts = graph["contexts"]
    model = graph["formal_state_model"]
    formal_states = set(model["states"])
    terminal_states = set(model["terminal_states"])
    initial = model["initial"]

    assert initial in formal_states
    assert terminal_states <= formal_states
    assert formal_states <= set(contexts)

    for context_id, node in contexts.items():
        targets = node.get("next", [])
        assert isinstance(targets, list), context_id
        assert len(targets) == len(set(targets)), context_id
        for target in targets:
            assert (
                target in contexts
            ), f"undeclared transition: {context_id} -> {target}"

    reachable: set[str] = set()
    pending = [initial]
    while pending:
        state = pending.pop()
        if state in reachable:
            continue
        reachable.add(state)
        pending.extend(
            target
            for target in contexts[state].get("next", [])
            if target in formal_states and target not in reachable
        )

    assert reachable == formal_states
    for state in terminal_states:
        assert contexts[state].get("next", []) == [], state


def test_formal_state_aliases_match_context_metadata() -> None:
    graph = load_graph()
    contexts = graph["contexts"]
    formal_states = set(graph["formal_state_model"]["states"])
    state_aliases = graph["state_aliases"]

    for state in formal_states:
        primary_alias = contexts[state].get("operational_alias")
        declared = state_aliases.get(state)
        if primary_alias is None:
            assert declared is None, state
            continue
        assert declared is not None, state
        aliases = declared.split("|")
        assert aliases[0] == primary_alias, state

    for state, declared in state_aliases.items():
        assert state in formal_states
        aliases = declared.split("|")
        assert aliases and all(aliases), state
        assert len(aliases) == len(set(aliases)), state
        for alias in aliases:
            assert alias in contexts, f"undeclared alias: {state} -> {alias}"
            assert alias not in formal_states, f"formal state used as alias: {alias}"


def test_declared_lifecycle_matches_runtime_completion_and_locking() -> None:
    graph = load_graph()
    model = graph["formal_state_model"]
    contexts = graph["contexts"]
    terminal_states = set(model["terminal_states"])

    assert "this JSON is not runtime authority" in model["authority"]
    assert "task_completed" not in terminal_states
    assert "new_task" in contexts["task_completed"]["suggestions"]
    assert "asking_goal" in contexts["task_completed"]["next"]

    assert terminal_states == {"emergency_stopped"}
    emergency = contexts["emergency_stopped"]
    assert emergency["next"] == []
    assert "operational_alias" not in emergency
    assert "emergency_stopped" not in graph["state_aliases"]
    release_actions = set(model["terminal_release_actions"]["emergency_stopped"])
    assert release_actions == {"dialogue_reset", "cancel"}
    assert release_actions <= set(emergency["suggestions"])

    dialogue = DialogueManager(graph)
    session_id = "contract-lifecycle"
    candidate = dialogue.process_turn(
        "robot, explora el laboratorio", session_id=session_id
    )
    assert candidate.candidate_command_text
    executing = dialogue.record_execution(
        session_id=session_id,
        expected_command_text=candidate.candidate_command_text,
        outcome={"accepted": True, "executed": True},
        command_action="explore_environment",
    )
    assert executing["graph_node"] == "navigating"
    completed = dialogue.sync_runtime_state(
        session_id,
        {
            "available": True,
            "phase": "completed",
            "action": "explore_environment",
            "action_id": "offline-completed",
        },
    )
    assert completed["graph_node"] == "task_complete"
    assert completed["formal_state"] == "task_completed"

    locked = dialogue.sync_runtime_state(
        session_id,
        {
            "available": True,
            "phase": "emergency_stopped",
            "action": "stop",
            "action_id": "offline-emergency",
        },
    )
    assert locked["graph_node"] == "emergency_stopped"
    assert locked["safety_lock"] == "runtime_emergency_stopped"
    rejected = dialogue.process_turn(
        "robot, avanza 20 centimetros", session_id=session_id
    )
    assert rejected.blocked is True
    assert rejected.graph_node == "emergency_stopped"
    assert rejected.safety_lock == "runtime_emergency_stopped"

    cancelled = dialogue.process_turn("cancela", session_id=session_id)
    assert cancelled.graph_node == "idle"
    assert cancelled.safety_lock is None
    dialogue.sync_runtime_state(
        session_id,
        {
            "available": True,
            "phase": "emergency_stopped",
            "action": "stop",
            "action_id": "offline-emergency-reset",
        },
    )
    reset = dialogue.process_turn("reinicia conversacion", session_id=session_id)
    assert reset.graph_node == "idle"
    assert reset.safety_lock is None


def test_contingencies_reference_declared_actions_and_graph_nodes() -> None:
    graph = load_graph()
    known_actions = action_names() | PSEUDO_AFFORDANCES
    known_graph_nodes = set(graph["contexts"])
    formal_states = set(graph["formal_state_model"]["states"])
    contingencies = graph["contingencies"]
    assert {
        "marker_not_visible",
        "zone_occupied",
        "object_unreachable",
        "object_fallen",
        "spill_risk",
        "low_perception_confidence",
        "emergency_or_user_discomfort",
    } <= set(contingencies)
    for contingency_id, profile in contingencies.items():
        assert profile["label"], contingency_id
        assert profile["trigger_examples"], contingency_id
        assert profile["response"], contingency_id
        assert profile["graph_node"] in known_graph_nodes, contingency_id
        assert profile["formal_state"] in formal_states, contingency_id
        for action in profile["safe_actions"]:
            assert action in known_actions, f"{contingency_id} safe {action}"
        for action in profile["blocked_actions"]:
            assert action in known_actions, f"{contingency_id} blocked {action}"
