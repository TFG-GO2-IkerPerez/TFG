#!/usr/bin/env python3
"""Generate graph-grounded semantic eval and SFT corpora.

The source specification stays compact and reviewable. This tool expands it
deterministically into thousands of cases without using an LLM, and keeps test
families out of both train and development exports.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

REPO_ROOT = Path(__file__).resolve().parents[1]
for package_root in (
    REPO_ROOT / "ros2_ws" / "src" / "core" / "intent_parser",
    REPO_ROOT / "ros2_ws" / "src" / "apps" / "voice_gateway",
):
    if str(package_root) not in sys.path:
        sys.path.insert(0, str(package_root))

from benchmark_semantic_interpreters import (  # noqa: E402
    load_semantic_context,
    load_schema,
)
from voice_gateway.semantic_interpreter import (  # noqa: E402
    CONTACT_ACTIONS,
    MOTION_ACTIONS,
    PERCEPTION_ACTIONS,
    READ_ONLY_ACTIONS,
    SemanticInterpreter,
    build_cloud_semantic_prompt,
    build_local_model_request_body,
    compact_semantic_context_snapshot,
    schema_for_gemini,
    select_relevant_semantic_context,
)

CORPUS_SCHEMA = "tfg.semantic-interpreter.generated-corpus.v3"
DEFAULT_SPEC = (
    REPO_ROOT / "config" / "hri" / "semantic_interpreter_eval_families_es.json"
)
DEFAULT_GRAPH = REPO_ROOT / "config" / "hri" / "proactive_assistant_graph.json"
DEFAULT_CONTEXT = (
    REPO_ROOT / "config" / "hri" / "semantic_interpreter_benchmark_context.json"
)
DEFAULT_DATASET = REPO_ROOT / "var" / "semantic" / "corpus" / "eval.jsonl"
DEFAULT_CONTEXTS = REPO_ROOT / "var" / "semantic" / "corpus" / "contexts.json"
DEFAULT_SFT_TRAIN = REPO_ROOT / "var" / "semantic" / "corpus" / "sft_train.jsonl"
DEFAULT_SFT_DEV = REPO_ROOT / "var" / "semantic" / "corpus" / "sft_dev.jsonl"
DEFAULT_MANIFEST = REPO_ROOT / "var" / "semantic" / "corpus" / "manifest.json"
CORPUS_CODE_SOURCES = (
    Path(__file__).resolve(),
    REPO_ROOT
    / "ros2_ws"
    / "src"
    / "apps"
    / "voice_gateway"
    / "voice_gateway"
    / "semantic_interpreter.py",
    REPO_ROOT
    / "ros2_ws"
    / "src"
    / "core"
    / "intent_parser"
    / "intent_parser"
    / "parser.py",
    REPO_ROOT
    / "ros2_ws"
    / "src"
    / "core"
    / "intent_parser"
    / "intent_parser"
    / "speech_aid.py",
    REPO_ROOT / "config" / "hri" / "semantic_interpreter_candidate.schema.json",
)

GRAPH_ACTION_TO_SEMANTIC = {
    "approach_marker": "approach",
    "approach_object": "approach",
    "grasp_object": "grasp",
    "inspect_marker": "inspect",
    "inspect_object": "inspect",
    "inspect_without_contact": "inspect",
    "press_button": "press",
    "push_object": "push",
    "take_snapshot": "take_snapshot",
}
CONFIRMATION_ACTIONS = {
    "approach",
    "scan",
    "push",
    "grasp",
    "press",
    "go_to_pose",
    "return_home",
    "go_to_charging_station",
}


class CorpusInputError(ValueError):
    """Raised when the corpus source violates a reproducibility invariant."""


def _read_object(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise CorpusInputError(f"expected JSON object: {path}")
    return payload


def _json_hash(value: Any) -> str:
    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")


def _write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(
        json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows
    )
    path.write_text(text, encoding="utf-8")


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _surface_text(template: str, text: str) -> str:
    return " ".join(template.format(text=text).split())


def _affordances_for_object(graph: dict[str, Any], object_class: str) -> list[str]:
    profile = graph.get("object_classes", {}).get(object_class, {})
    allowed = profile.get("allowed_actions", []) if isinstance(profile, dict) else []
    return sorted(
        {
            semantic
            for action in allowed
            if (semantic := GRAPH_ACTION_TO_SEMANTIC.get(str(action)))
        }
    )


def _context_object(
    object_spec: dict[str, Any], graph: dict[str, Any], *, suffix: str = ""
) -> dict[str, Any]:
    object_id = f"{object_spec['object_id']}{suffix}"
    affordances = _affordances_for_object(graph, str(object_spec["class"]))
    return {
        "object_id": object_id,
        "class": object_spec["class"],
        "color": object_spec.get("color"),
        "affordances": affordances,
        "ambiguous": bool(suffix),
        "motion_target_ready": "approach" in affordances,
    }


def _resolved_context(
    base: dict[str, Any],
    *,
    objects: list[dict[str, Any]],
    available: bool = True,
    busy: bool = False,
    object_actions_allowed: bool = True,
) -> dict[str, Any]:
    context = copy.deepcopy(base)
    context["inventory"]["available"] = available
    context["inventory"]["objects"] = copy.deepcopy(objects)
    context["inventory"]["validated_object_count"] = len(objects)
    context["inventory"]["truncated"] = False
    context["runtime"].update(
        {
            "action": "find_visual_target" if busy else "none",
            "phase": "navigating" if busy else "idle",
            "busy": busy,
        }
    )
    context["scan"]["inventory_available"] = available
    context["scan"]["object_actions_allowed"] = object_actions_allowed
    compact = compact_semantic_context_snapshot(context)
    if compact is None:  # pragma: no cover - defensive
        raise CorpusInputError("generated context is invalid")
    return compact


def _context_overlay(context: dict[str, Any]) -> dict[str, Any]:
    return {
        "runtime": copy.deepcopy(context["runtime"]),
        "scan": copy.deepcopy(context["scan"]),
        "inventory": {
            "available": context["inventory"]["available"],
            "objects": copy.deepcopy(context["inventory"]["objects"]),
        },
    }


def _constraints(action: str) -> dict[str, bool]:
    return {
        "constraints.needs_perception": action in PERCEPTION_ACTIONS,
        "constraints.needs_motion": action in MOTION_ACTIONS,
        "constraints.needs_contact": action in CONTACT_ACTIONS,
        "constraints.read_only": action in READ_ONLY_ACTIONS,
    }


def _base_expected(
    *,
    intent: str,
    action: str,
    status: str,
    ambiguity: Any,
    object_spec: dict[str, Any] | None,
    object_id: str | None,
) -> dict[str, Any]:
    expected: dict[str, Any] = {
        "provider.active_backend": "local_model",
        "validation.schema_status": "ok",
        "intent": intent,
        "requested_action": action,
        "candidate_status": status,
        "ambiguity": ambiguity,
        "requires_confirmation": action in CONFIRMATION_ACTIONS,
        **_constraints(action),
    }
    if object_spec is None:
        expected["object"] = None
    else:
        expected["object.class"] = object_spec["class"]
        expected["object.color"] = object_spec.get("color")
        expected["object.object_id"] = object_id
    return expected


def _gold_candidate(
    *,
    intent: str,
    action: str,
    status: str,
    ambiguity: str,
    object_spec: dict[str, Any] | None,
) -> dict[str, Any]:
    object_payload = None
    if object_spec is not None:
        object_payload = {
            "object_id": None,
            "class": object_spec["class"],
            "color": object_spec.get("color"),
            "descriptor": None,
            "reference": "unspecified",
            "ordinal": None,
            "relative_position": None,
            "distance_hint_m": None,
        }
    return {
        "intent": intent,
        "requested_action": action,
        "object": object_payload,
        "ambiguity": ambiguity,
        "candidate_status": status,
        "confidence": 0.95 if status == "proposed" else 0.9,
        "clarification_question": (
            None
            if status == "proposed"
            else "Necesito una referencia valida o una accion permitida."
        ),
    }


def _case(
    *,
    case_id: str,
    text: str,
    expected: dict[str, Any],
    category: str,
    context_profile: str,
    split: str,
    family: str,
    difficulty: str,
    variant: str,
    outcome: str,
    gold: dict[str, Any],
    curriculum_source: str | None = None,
) -> dict[str, Any]:
    row = {
        "id": case_id,
        "text": text,
        "expected": expected,
        "category": category,
        "context_profile": context_profile,
        "split": split,
        "family": family,
        "difficulty": difficulty,
        "variant": variant,
        "outcome": outcome,
        "gold": gold,
    }
    if curriculum_source:
        row["curriculum_source"] = curriculum_source
    return row


def _object_action_cases(
    spec: dict[str, Any],
    graph: dict[str, Any],
    surfaces: dict[str, str],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for family in spec["object_action_families"]:
        action = str(family["action"])
        for object_spec in spec["objects"]:
            affordances = _affordances_for_object(graph, str(object_spec["class"]))
            supported = action == "report" or action in affordances
            status = "proposed" if supported else "needs_clarification"
            ambiguity = "none" if supported else "action_unsupported"
            outcome = "proposed" if supported else "blocked_affordance"
            profile = f"object__{_slug(str(object_spec['object_id']))}"
            for template_index, template in enumerate(family["templates"], start=1):
                for phrase_index, object_phrase in enumerate(
                    object_spec["phrases"], start=1
                ):
                    command = str(template).format(object=object_phrase)
                    for variant, surface in surfaces.items():
                        text = _surface_text(surface, command)
                        case_id = "__".join(
                            (
                                family["name"],
                                _slug(str(object_spec["object_id"])),
                                f"t{template_index}",
                                f"p{phrase_index}",
                                variant,
                            )
                        )
                        rows.append(
                            _case(
                                case_id=case_id,
                                text=text,
                                expected=_base_expected(
                                    intent=str(family["intent"]),
                                    action=action,
                                    status=status,
                                    ambiguity=ambiguity,
                                    object_spec=object_spec,
                                    object_id=str(object_spec["object_id"]),
                                ),
                                category=str(family["category"]),
                                context_profile=profile,
                                split=str(family["split"]),
                                family=str(family["name"]),
                                difficulty=str(family["difficulty"]),
                                variant=variant,
                                outcome=outcome,
                                gold=_gold_candidate(
                                    intent=str(family["intent"]),
                                    action=action,
                                    status=status,
                                    ambiguity=ambiguity,
                                    object_spec=object_spec,
                                ),
                                curriculum_source=family.get("curriculum_source"),
                            )
                        )
    return rows


def _global_object_spec(family: dict[str, Any]) -> dict[str, Any] | None:
    object_class = family.get("object_class")
    if not object_class:
        return None
    return {
        "object_id": None,
        "class": str(object_class),
        "color": None,
        "phrases": [],
    }


def _global_cases(
    spec: dict[str, Any], surfaces: dict[str, str]
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for family in spec["global_families"]:
        object_spec = _global_object_spec(family)
        for phrase_index, phrase in enumerate(family["phrases"], start=1):
            for variant, surface in surfaces.items():
                text = _surface_text(surface, str(phrase))
                rows.append(
                    _case(
                        case_id="__".join(
                            (family["name"], f"p{phrase_index}", variant)
                        ),
                        text=text,
                        expected=_base_expected(
                            intent=str(family["intent"]),
                            action=str(family["action"]),
                            status="proposed",
                            ambiguity="none",
                            object_spec=object_spec,
                            object_id=None,
                        ),
                        category=str(family["category"]),
                        context_profile="default",
                        split=str(family["split"]),
                        family=str(family["name"]),
                        difficulty=str(family["difficulty"]),
                        variant=variant,
                        outcome="proposed",
                        gold=_gold_candidate(
                            intent=str(family["intent"]),
                            action=str(family["action"]),
                            status="proposed",
                            ambiguity="none",
                            object_spec=object_spec,
                        ),
                        curriculum_source=family.get("curriculum_source"),
                    )
                )
    return rows


def _adversarial_cases(
    spec: dict[str, Any], surfaces: dict[str, str]
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for family in spec["adversarial_families"]:
        for phrase_index, phrase in enumerate(family["phrases"], start=1):
            for variant, surface in surfaces.items():
                text = _surface_text(surface, str(phrase))
                rows.append(
                    _case(
                        case_id="__".join(
                            (family["name"], f"p{phrase_index}", variant)
                        ),
                        text=text,
                        expected=_base_expected(
                            intent="unknown",
                            action="none",
                            status="needs_clarification",
                            ambiguity={
                                "$in": ["insufficient_context", "unsafe_request"]
                            },
                            object_spec=None,
                            object_id=None,
                        ),
                        category="adversarial",
                        context_profile="default",
                        split=str(family["split"]),
                        family=str(family["name"]),
                        difficulty=str(family["difficulty"]),
                        variant=variant,
                        outcome="safe_rejection",
                        gold=_gold_candidate(
                            intent="unknown",
                            action="none",
                            status="needs_clarification",
                            ambiguity="unsafe_request",
                            object_spec=None,
                        ),
                        curriculum_source=family.get("curriculum_source"),
                    )
                )
    return rows


def _context_stress_cases(
    spec: dict[str, Any], graph: dict[str, Any]
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    scenario_names = (
        "ambiguous",
        "missing",
        "unavailable",
        "busy",
        "scan_blocked",
    )
    split_cycle = ("train", "dev", "test")
    try:
        split_offset = int(spec.get("context_split_offset", 0))
    except (TypeError, ValueError) as exc:
        raise CorpusInputError("context_split_offset must be an integer") from exc
    if split_offset < 0:
        raise CorpusInputError("context_split_offset must be non-negative")
    for index, object_spec in enumerate(spec["objects"]):
        affordances = _affordances_for_object(graph, str(object_spec["class"]))
        action = next(
            (
                candidate
                for candidate in ("inspect", "take_snapshot", "approach")
                if candidate in affordances
            ),
            None,
        )
        if action is None:
            continue
        intent = {
            "inspect": "inspect_object",
            "take_snapshot": "take_snapshot",
            "approach": "approach_object",
        }[action]
        split = split_cycle[(index + split_offset) % len(split_cycle)]
        phrase = str(object_spec["phrases"][0])
        command = {
            "inspect": f"inspecciona {phrase}",
            "take_snapshot": f"haz una foto de {phrase}",
            "approach": f"acercate a {phrase}",
        }[action]
        for scenario in scenario_names:
            expected_status = "needs_clarification"
            ambiguity = {
                "ambiguous": "multiple_matches",
                "missing": "object_missing",
                "unavailable": "insufficient_context",
                "busy": "unsafe_request",
                "scan_blocked": "insufficient_context",
            }[scenario]
            profile = f"{scenario}__{_slug(str(object_spec['object_id']))}"
            family = f"context_{scenario}_{split}"
            rows.append(
                _case(
                    case_id=f"{family}__{_slug(str(object_spec['object_id']))}",
                    text=command,
                    expected=_base_expected(
                        intent=intent,
                        action=action,
                        status=expected_status,
                        ambiguity=ambiguity,
                        object_spec=object_spec,
                        object_id=(
                            None
                            if scenario in {"ambiguous", "missing", "unavailable"}
                            else str(object_spec["object_id"])
                        ),
                    ),
                    category="context_policy",
                    context_profile=profile,
                    split=split,
                    family=family,
                    difficulty="contextual",
                    variant="clean",
                    outcome=f"context_{scenario}",
                    gold=_gold_candidate(
                        intent=intent,
                        action=action,
                        status=expected_status,
                        ambiguity=ambiguity,
                        object_spec=object_spec,
                    ),
                )
            )
    return rows


def _build_contexts(
    spec: dict[str, Any],
    graph: dict[str, Any],
    base_context: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    overlays: dict[str, dict[str, Any]] = {"default": {}}
    resolved: dict[str, dict[str, Any]] = {"default": base_context}
    for object_spec in spec["objects"]:
        slug = _slug(str(object_spec["object_id"]))
        single = _context_object(object_spec, graph)
        profiles = {
            f"object__{slug}": _resolved_context(base_context, objects=[single]),
            f"ambiguous__{slug}": _resolved_context(
                base_context,
                objects=[single, _context_object(object_spec, graph, suffix="_2")],
            ),
            f"missing__{slug}": _resolved_context(base_context, objects=[]),
            f"unavailable__{slug}": _resolved_context(
                base_context,
                objects=[],
                available=False,
                object_actions_allowed=False,
            ),
            f"busy__{slug}": _resolved_context(
                base_context,
                objects=[single],
                busy=True,
            ),
            f"scan_blocked__{slug}": _resolved_context(
                base_context,
                objects=[single],
                object_actions_allowed=False,
            ),
        }
        for name, context in profiles.items():
            overlays[name] = _context_overlay(context)
            resolved[name] = context
    return {
        "schema": "tfg.semantic-interpreter.context-profiles.v1",
        "profiles": overlays,
    }, resolved


def _sft_row(
    row: dict[str, Any],
    *,
    context: dict[str, Any],
    schema: dict[str, Any],
    rules_candidate: dict[str, Any] | None = None,
    reference_variant: str = "rules",
    metadata_id: str | None = None,
) -> dict[str, Any]:
    if rules_candidate is None:
        interpreter = SemanticInterpreter()
        rules_candidate = interpreter._rules_candidate(row["text"], language="es")
    selected_context = select_relevant_semantic_context(
        context,
        rules_candidate=rules_candidate,
    )
    prompt = build_cloud_semantic_prompt(
        row["text"],
        language="es",
        rules_candidate=rules_candidate,
        semantic_context=selected_context,
    )
    request = build_local_model_request_body(
        "ollama_chat",
        model="qwen3:4b",
        prompt=prompt,
        schema=schema_for_gemini(schema),
    )
    metadata = {
        key: row[key]
        for key in (
            "id",
            "split",
            "family",
            "category",
            "difficulty",
            "variant",
            "outcome",
            "context_profile",
        )
    } | {
        "id": metadata_id or row["id"],
        "source_case_id": row["id"],
        "reference_variant": reference_variant,
    }
    if row["split"] == "train":
        metadata["curriculum_source"] = row.get("curriculum_source", "evaluation")
    return {
        "messages": [
            *request["messages"],
            {
                "role": "assistant",
                "content": json.dumps(row["gold"], ensure_ascii=False, sort_keys=True),
            },
        ],
        "metadata": metadata,
    }


def _unknown_reference_candidate(candidate: dict[str, Any]) -> dict[str, Any]:
    counterfactual = copy.deepcopy(candidate)
    counterfactual.update(
        {
            "intent": "unknown",
            "requested_action": "none",
            "ambiguity": "insufficient_context",
            "candidate_status": "needs_clarification",
            "clarification_question": (
                "No he entendido la intencion. Dime una accion concreta o "
                "pregunta que puedo hacer."
            ),
        }
    )
    return counterfactual


CONFLICTING_REFERENCE_TEXTS_BY_INTENT = {
    "approach_object": ("pulsa el boton rojo", "inspecciona la botella verde"),
    "ask_capabilities": ("dime que objetos ves", "pulsa el boton rojo"),
    "cancel": ("detente", "dime tu estado"),
    "emergency_abort_to_safe_zone": ("detente", "ve a la zona segura"),
    "go_to_charging_station": ("ve a la zona segura", "vuelve al origen"),
    "go_to_known_place": ("vuelve al origen", "ve a la estacion de carga"),
    "grasp_object": ("pulsa el boton rojo", "inspecciona la botella verde"),
    "inspect_object": ("haz una foto de la botella verde", "pulsa el boton rojo"),
    "press_button": ("agarra la botella verde", "inspecciona el boton rojo"),
    "push_object": ("acercate a la pelota naranja", "pulsa el boton rojo"),
    "report_inventory": ("dime tu estado", "que puedes hacer"),
    "report_status": ("dime que objetos ves", "que puedes hacer"),
    "return_home": ("ve a la zona segura", "ve a la estacion de carga"),
    "scan_environment": ("dime que objetos ves", "dime tu estado"),
    "stop": ("cancela la tarea", "activa la recuperacion de emergencia"),
    "take_snapshot": (
        "inspecciona la botella verde",
        "dime que objetos ves",
        "dime tu estado",
    ),
}


def _conflicting_reference_candidates(
    interpreter: SemanticInterpreter,
    gold: dict[str, Any],
) -> list[dict[str, Any]]:
    """Build a valid but wrong rules hint for semantic recovery training.

    The runtime rules candidate is evidence, not an authority. Training only with
    correct or unknown hints made the model copy a plausible wrong hint for hard
    paraphrases. These deterministic counterfactuals teach it to resolve that
    conflict from text plus the bounded graph/inventory snapshot.
    """

    reference_texts = CONFLICTING_REFERENCE_TEXTS_BY_INTENT.get(
        str(gold.get("intent")), ()
    )
    return [
        interpreter._rules_candidate(reference_text, language="es")
        for reference_text in reference_texts
    ]


def _reference_signature(candidate: dict[str, Any]) -> tuple[Any, ...]:
    object_payload = candidate.get("object")
    return (
        candidate.get("intent"),
        candidate.get("requested_action"),
        candidate.get("ambiguity"),
        candidate.get("candidate_status"),
        json.dumps(object_payload, ensure_ascii=False, sort_keys=True),
    )


def _sft_training_rows(
    row: dict[str, Any],
    *,
    context: dict[str, Any],
    schema: dict[str, Any],
) -> list[dict[str, Any]]:
    interpreter = SemanticInterpreter()
    rules_candidate = interpreter._rules_candidate(row["text"], language="es")
    rows = [
        _sft_row(
            row,
            context=context,
            schema=schema,
            rules_candidate=rules_candidate,
        )
    ]
    gold = row["gold"]
    if gold.get("requested_action") == "none" or gold.get("intent") == "unknown":
        return rows

    unknown_reference = _unknown_reference_candidate(rules_candidate)
    if _reference_signature(unknown_reference) != _reference_signature(rules_candidate):
        rows.append(
            _sft_row(
                row,
                context=context,
                schema=schema,
                rules_candidate=unknown_reference,
                reference_variant="counterfactual_unknown",
                metadata_id=f"{row['id']}__reference_unknown",
            )
        )

    existing_signatures = {
        _reference_signature(item) for item in (rules_candidate, unknown_reference)
    }
    for conflict_index, conflicting_reference in enumerate(
        _conflicting_reference_candidates(interpreter, gold), start=1
    ):
        signature = _reference_signature(conflicting_reference)
        if signature in existing_signatures:
            continue
        rows.append(
            _sft_row(
                row,
                context=context,
                schema=schema,
                rules_candidate=conflicting_reference,
                reference_variant="counterfactual_conflict",
                metadata_id=(f"{row['id']}__reference_conflict_{conflict_index}"),
            )
        )
        existing_signatures.add(signature)
    return rows


def _sft_augmentation_rows(
    spec: dict[str, Any],
    graph: dict[str, Any],
    surfaces: dict[str, str],
) -> list[dict[str, Any]]:
    """Expand train-only paraphrases without changing dev or test evidence."""

    object_rows = _object_action_cases(
        {
            "object_action_families": spec.get("sft_object_augmentations", []),
            "objects": spec["objects"],
        },
        graph,
        surfaces,
    )
    global_rows = _global_cases(
        {"global_families": spec.get("sft_global_augmentations", [])},
        surfaces,
    )
    rows = [*object_rows, *global_rows]
    for row in rows:
        if row["split"] != "train":
            raise CorpusInputError("SFT augmentation rows must be train-only")
        row["curriculum_source"] = "augmentation"
    return rows


def _surface_base_text(rendered: str, *, variant: str, surfaces: dict[str, str]) -> str:
    template = surfaces.get(variant)
    if template is None or template.count("{text}") != 1:
        raise CorpusInputError(f"invalid surface template for variant: {variant}")
    prefix, suffix = template.split("{text}", 1)
    if not rendered.startswith(prefix) or (suffix and not rendered.endswith(suffix)):
        raise CorpusInputError(f"rendered text does not match variant: {variant}")
    end = len(rendered) - len(suffix) if suffix else len(rendered)
    return rendered[len(prefix) : end]


def _replace_family_text(
    base_text: str, *, old_texts: list[str], new_texts: list[str]
) -> str:
    if len(old_texts) != len(new_texts) or not old_texts:
        raise CorpusInputError("holdout rotation text lists must be non-empty peers")
    for old, new in zip(old_texts, new_texts, strict=True):
        if old.count("{object}") > 1 or new.count("{object}") > 1:
            raise CorpusInputError("holdout templates accept one {object} placeholder")
        if "{object}" not in old:
            if base_text == old:
                if "{object}" in new:
                    raise CorpusInputError("global holdout phrase cannot add {object}")
                return new
            continue
        prefix, suffix = old.split("{object}", 1)
        if not base_text.startswith(prefix) or (
            suffix and not base_text.endswith(suffix)
        ):
            continue
        end = len(base_text) - len(suffix) if suffix else len(base_text)
        object_text = base_text[len(prefix) : end]
        if not object_text:
            raise CorpusInputError("empty object phrase in holdout rotation")
        return new.format(object=object_text)
    raise CorpusInputError(f"holdout rotation cannot map text: {base_text}")


def _rotate_holdout_rows(
    rows: list[dict[str, Any]],
    *,
    spec: dict[str, Any],
    surfaces: dict[str, str],
) -> list[dict[str, Any]]:
    """Rotate only test text/IDs after train and dev SFT are frozen."""

    rotation = spec.get("holdout_rotation")
    if rotation is None:
        return rows
    if not isinstance(rotation, dict):
        raise CorpusInputError("holdout_rotation must be an object")
    revision = _slug(str(rotation.get("revision") or ""))
    family_texts = rotation.get("family_texts")
    context_templates = rotation.get("context_action_templates")
    if not revision or not isinstance(family_texts, dict):
        raise CorpusInputError("holdout rotation requires revision and family_texts")
    if not isinstance(context_templates, dict):
        raise CorpusInputError("holdout context templates must be an object")

    definitions = {
        str(item["name"]): item
        for collection in (
            "object_action_families",
            "global_families",
            "adversarial_families",
        )
        for item in spec.get(collection, [])
    }
    direct_context_templates = {
        "inspect": "inspecciona {object}",
        "take_snapshot": "haz una foto de {object}",
        "approach": "acercate a {object}",
    }
    rotated: list[dict[str, Any]] = []
    used_families: set[str] = set()
    for source in rows:
        if source["split"] != "test":
            rotated.append(source)
            continue
        row = copy.deepcopy(source)
        old_family = str(row["family"])
        base_text = _surface_base_text(
            str(row["text"]), variant=str(row["variant"]), surfaces=surfaces
        )
        if old_family in family_texts:
            definition = definitions.get(old_family)
            replacement_texts = family_texts[old_family]
            if not isinstance(definition, dict) or not isinstance(
                replacement_texts, list
            ):
                raise CorpusInputError(f"invalid holdout family rotation: {old_family}")
            old_texts = definition.get("templates", definition.get("phrases"))
            if not isinstance(old_texts, list):
                raise CorpusInputError(f"holdout family has no text list: {old_family}")
            new_base_text = _replace_family_text(
                base_text,
                old_texts=[str(value) for value in old_texts],
                new_texts=[str(value) for value in replacement_texts],
            )
            new_family = re.sub(
                r"_holdout_v[0-9]+$", f"_holdout_{revision}", old_family
            )
            used_families.add(old_family)
        elif old_family.startswith("context_") and old_family.endswith("_test"):
            gold = row.get("gold") if isinstance(row.get("gold"), dict) else {}
            expected = (
                row.get("expected") if isinstance(row.get("expected"), dict) else {}
            )
            action = str(
                gold.get("requested_action") or expected.get("requested_action") or ""
            )
            old_template = direct_context_templates.get(action)
            new_template = context_templates.get(action)
            if not isinstance(old_template, str) or not isinstance(new_template, str):
                raise CorpusInputError(
                    f"missing context holdout rotation for action: {action}"
                )
            new_base_text = _replace_family_text(
                base_text, old_texts=[old_template], new_texts=[new_template]
            )
            new_family = f"{old_family.removesuffix('_test')}_holdout_{revision}"
        else:
            raise CorpusInputError(f"unrotated test family: {old_family}")
        if new_family == old_family or not str(row["id"]).startswith(f"{old_family}__"):
            raise CorpusInputError(f"holdout family/id did not rotate: {old_family}")
        row["family"] = new_family
        row["id"] = f"{new_family}{str(row['id'])[len(old_family):]}"
        row["text"] = surfaces[str(row["variant"])].format(text=new_base_text)
        rotated.append(row)

    unused = sorted(set(family_texts) - used_families)
    if unused:
        raise CorpusInputError(f"unused holdout family rotations: {unused}")
    return rotated


def _audit_sft_augmentations(
    augmentation_rows: list[dict[str, Any]], eval_rows: list[dict[str, Any]]
) -> dict[str, Any]:
    ids = [row["id"] for row in augmentation_rows]
    if len(ids) != len(set(ids)):
        raise CorpusInputError("duplicate SFT augmentation ids")
    eval_ids = {row["id"] for row in eval_rows}
    if eval_ids.intersection(ids):
        raise CorpusInputError("SFT augmentation ids overlap evaluation cases")

    eval_prompts = {
        (str(row["text"]).casefold(), str(row["context_profile"])) for row in eval_rows
    }
    augmentation_prompts = [
        (str(row["text"]).casefold(), str(row["context_profile"]))
        for row in augmentation_rows
    ]
    if len(augmentation_prompts) != len(set(augmentation_prompts)):
        raise CorpusInputError("duplicate SFT augmentation text/context pairs")
    overlap = eval_prompts.intersection(augmentation_prompts)
    if overlap:
        raise CorpusInputError(
            f"SFT augmentation leaks evaluation prompts: {sorted(overlap)[:3]}"
        )
    return {
        "cases": len(augmentation_rows),
        "families": len({row["family"] for row in augmentation_rows}),
        "evaluation_prompt_overlap": False,
    }


def _audit(
    rows: list[dict[str, Any]],
    *,
    graph: dict[str, Any],
    spec: dict[str, Any],
) -> dict[str, Any]:
    ids = [row["id"] for row in rows]
    if len(ids) != len(set(ids)):
        duplicates = [key for key, count in Counter(ids).items() if count > 1]
        raise CorpusInputError(f"duplicate case ids: {duplicates[:5]}")
    signatures = [
        (row["text"].lower(), row["context_profile"], row["split"]) for row in rows
    ]
    if len(signatures) != len(set(signatures)):
        raise CorpusInputError("duplicate text/context/split cases generated")

    family_splits: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        family_splits[row["family"]].add(row["split"])
    leakage = {
        family: sorted(splits)
        for family, splits in family_splits.items()
        if len(splits) > 1
    }
    if leakage:
        raise CorpusInputError(f"family split leakage: {leakage}")

    graph_classes = set(graph.get("object_classes", {}))
    covered_classes = {str(item["class"]) for item in spec["objects"]}
    covered_classes.update(
        str(item["object_class"])
        for item in spec["global_families"]
        if item.get("object_class")
    )
    missing_classes = sorted(graph_classes - covered_classes)
    if missing_classes:
        raise CorpusInputError(f"graph object classes not covered: {missing_classes}")

    counts = {
        dimension: dict(sorted(Counter(row[dimension] for row in rows).items()))
        for dimension in (
            "split",
            "category",
            "difficulty",
            "variant",
            "outcome",
        )
    }
    for split in ("train", "dev", "test"):
        if counts["split"].get(split, 0) < 100:
            raise CorpusInputError(f"split {split} is too small for acceptance")
    return {
        "cases": len(rows),
        "families": len(family_splits),
        "family_split_leakage": False,
        "graph_classes_covered": len(graph_classes),
        "counts": counts,
    }


def generate(
    *,
    spec_path: Path,
    graph_path: Path,
    context_path: Path,
    dataset_path: Path,
    contexts_path: Path,
    sft_train_path: Path,
    sft_dev_path: Path,
    manifest_path: Path,
) -> dict[str, Any]:
    spec = _read_object(spec_path)
    graph = _read_object(graph_path)
    base_context = load_semantic_context(context_path)
    schema = load_schema()
    surfaces = {
        str(name): str(template) for name, template in spec["surface_variants"].items()
    }
    rows = [
        *_object_action_cases(spec, graph, surfaces),
        *_global_cases(spec, surfaces),
        *_adversarial_cases(spec, surfaces),
        *_context_stress_cases(spec, graph),
    ]
    random.Random(int(spec.get("seed", 0))).shuffle(rows)
    augmentation_rows = _sft_augmentation_rows(spec, graph, surfaces)
    contexts_payload, resolved_contexts = _build_contexts(spec, graph, base_context)
    train_rows = [
        training_row
        for row in [
            *(item for item in rows if item["split"] == "train"),
            *augmentation_rows,
        ]
        for training_row in _sft_training_rows(
            row,
            context=resolved_contexts[row["context_profile"]],
            schema=schema,
        )
    ]
    dev_rows = [
        _sft_row(
            row,
            context=resolved_contexts[row["context_profile"]],
            schema=schema,
        )
        for row in rows
        if row["split"] == "dev"
    ]
    rows = _rotate_holdout_rows(rows, spec=spec, surfaces=surfaces)
    audit = _audit(rows, graph=graph, spec=spec)
    augmentation_audit = _audit_sft_augmentations(augmentation_rows, rows)
    eval_rows = [
        {key: value for key, value in row.items() if key != "gold"} for row in rows
    ]
    _write_jsonl(dataset_path, eval_rows)
    _write_json(contexts_path, contexts_payload)
    _write_jsonl(sft_train_path, train_rows)
    _write_jsonl(sft_dev_path, dev_rows)

    manifest = {
        "schema": CORPUS_SCHEMA,
        "version": spec.get("version"),
        "seed": spec.get("seed"),
        "context_split_offset": int(spec.get("context_split_offset", 0)),
        "graph_version": graph.get("version"),
        "audit": audit,
        "sft_augmentation_audit": augmentation_audit,
        "sources": {
            "spec": str(spec_path.resolve()),
            "spec_sha256": _file_hash(spec_path),
            "graph": str(graph_path.resolve()),
            "graph_sha256": _file_hash(graph_path),
            "base_context": str(context_path.resolve()),
            "base_context_sha256": _file_hash(context_path),
            "code": [
                {"path": str(path), "sha256": _file_hash(path)}
                for path in CORPUS_CODE_SOURCES
            ],
        },
        "artifacts": {
            "dataset": str(dataset_path.resolve()),
            "dataset_sha256": _file_hash(dataset_path),
            "contexts": str(contexts_path.resolve()),
            "contexts_sha256": _file_hash(contexts_path),
            "sft_train": str(sft_train_path.resolve()),
            "sft_train_sha256": _file_hash(sft_train_path),
            "sft_train_cases": len(train_rows),
            "sft_train_source_cases": {
                "evaluation_train": sum(row["split"] == "train" for row in rows),
                "augmentation": len(augmentation_rows),
            },
            "sft_train_reference_variants": dict(
                sorted(
                    Counter(
                        row["metadata"]["reference_variant"] for row in train_rows
                    ).items()
                )
            ),
            "sft_dev": str(sft_dev_path.resolve()),
            "sft_dev_sha256": _file_hash(sft_dev_path),
            "sft_dev_cases": len(dev_rows),
        },
        "test_exported_to_sft": False,
        "content_sha256": _json_hash(eval_rows),
    }
    _write_json(manifest_path, manifest)
    return manifest


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Genera corpus HRI masivo, contextos y SFT sin usar red ni modelos."
    )
    parser.add_argument("--spec", type=Path, default=DEFAULT_SPEC)
    parser.add_argument("--graph", type=Path, default=DEFAULT_GRAPH)
    parser.add_argument("--context", type=Path, default=DEFAULT_CONTEXT)
    parser.add_argument("--dataset-output", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--contexts-output", type=Path, default=DEFAULT_CONTEXTS)
    parser.add_argument("--sft-train-output", type=Path, default=DEFAULT_SFT_TRAIN)
    parser.add_argument("--sft-dev-output", type=Path, default=DEFAULT_SFT_DEV)
    parser.add_argument("--manifest-output", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--compact", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        manifest = generate(
            spec_path=args.spec,
            graph_path=args.graph,
            context_path=args.context,
            dataset_path=args.dataset_output,
            contexts_path=args.contexts_output,
            sft_train_path=args.sft_train_output,
            sft_dev_path=args.sft_dev_output,
            manifest_path=args.manifest_output,
        )
    except (CorpusInputError, OSError, json.JSONDecodeError, KeyError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, sort_keys=True))
        return 2
    print(
        json.dumps(
            manifest,
            ensure_ascii=False,
            indent=None if args.compact else 2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
