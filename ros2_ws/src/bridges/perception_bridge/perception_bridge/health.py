"""Snapshot de salud de percepcion. Puro, JSON estable, sin publicar movimiento.

El Mode Manager (lo cablea Codex) consumira este snapshot para mostrar
`perception_not_ready` y bloquear objetivos dependientes de vision. Este modulo
NUNCA publica comandos ni autoriza nada: solo describe el estado.
"""

from __future__ import annotations

import json
from typing import Any

from .readiness import (
    PerceptionInputs,
    PerceptionState,
    ReadinessResult,
    evaluate_readiness,
)

HEALTH_SCHEMA = "tfg.perception.health.v1"

# Perfiles de despliegue que EXIGEN percepcion real lista antes de preparar
# cualquier objetivo dependiente de vision.
VISION_DEPENDENT_PROFILES = (
    "HARDWARE_MICRO_LAB",
    "HARDWARE_MAPPED_LAB",
    "HARDWARE_ARM_LAB",
    "HARDWARE_FULL_LAB",
)


def build_health_snapshot(
    inputs: PerceptionInputs,
    *,
    updated_at: str,
    backend_name: str = "unknown",
    profile: str | None = None,
) -> dict[str, Any]:
    """Construye un snapshot de salud estable y accionable.

    `profile` permite marcar `blocks_motion_preparation`: en perfiles que dependen
    de vision, si no estamos READY se debe bloquear la preparacion de movimiento.
    """

    result: ReadinessResult = evaluate_readiness(inputs)
    vision_dependent = profile in VISION_DEPENDENT_PROFILES if profile else False
    blocks_motion = vision_dependent and not result.motion_target_ready
    return {
        "schema": HEALTH_SCHEMA,
        "updated_at": updated_at,
        "backend": backend_name,
        "profile": profile,
        "state": result.state.value,
        "motion_target_ready": result.motion_target_ready,
        "vision_dependent_profile": vision_dependent,
        "blocks_motion_preparation": blocks_motion,
        "perception_not_ready": not result.motion_target_ready,
        "reasons": list(result.reasons),
        "signals": {
            "model_loaded": inputs.model_loaded,
            "detector_alive": inputs.detector_alive,
            "last_frame_age_s": inputs.last_frame_age_s,
            "fps": inputs.fps,
            "max_confidence": inputs.max_confidence,
            "calibration_valid": inputs.calibration_valid,
            "tf_valid": inputs.tf_valid,
            "depth_valid": inputs.depth_valid,
            "detection_count": inputs.detection_count,
        },
    }


def health_to_json(snapshot: dict[str, Any]) -> str:
    return json.dumps(snapshot, ensure_ascii=False, sort_keys=True)


def is_motion_blocked(snapshot: dict[str, Any]) -> bool:
    return bool(snapshot.get("blocks_motion_preparation"))


# Estados que un Mode Manager debe tratar como "no preparar movimiento".
NON_READY_STATES = tuple(
    state.value for state in PerceptionState if state is not PerceptionState.READY
)
