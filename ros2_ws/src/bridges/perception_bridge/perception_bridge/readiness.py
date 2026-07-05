"""Maquina de readiness de percepcion. Pura, determinista, sin ROS.

Decide si la percepcion puede AUTORIZAR un objetivo de movimiento. La regla dura
es: `motion_target_ready` solo es True en estado `READY`. Cualquier degradacion
(frame viejo, sin TF, depth invalido, detector caido, FPS bajo) baja a un estado
que NO autoriza movimiento. El Mode Manager (lo conecta Codex) debe consultar
esto antes de preparar cualquier perfil HARDWARE_* dependiente de vision.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class PerceptionState(str, Enum):
    UNAVAILABLE = "unavailable"  # sin backend / sin modelo cargado
    LOADING = "loading"  # modelo cargando
    DETECTING_2D = "detecting_2d"  # detecta pero sin localizacion 3D
    LOCALIZED_3D = "localized_3d"  # localiza pero aun no cumple todos los umbrales
    STALE = "stale"  # el ultimo frame es demasiado viejo
    DEGRADED = "degraded"  # algo fallo (TF/depth/FPS/confianza)
    READY = "ready"  # todo en orden: se puede autorizar objetivo


@dataclass(frozen=True)
class PerceptionInputs:
    model_loaded: bool = False
    loading: bool = False
    detector_alive: bool = True
    last_frame_age_s: float | None = None
    max_frame_age_s: float = 1.5
    detection_count: int = 0
    fps: float = 0.0
    min_fps: float = 4.0
    max_confidence: float = 0.0
    min_confidence: float = 0.4
    calibration_valid: bool = False
    tf_valid: bool = False
    depth_valid: bool = False
    nearest_distance_m: float | None = None
    min_safe_distance_m: float = 0.35


@dataclass(frozen=True)
class ReadinessResult:
    state: PerceptionState
    motion_target_ready: bool
    reasons: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, object]:
        return {
            "state": self.state.value,
            "motion_target_ready": self.motion_target_ready,
            "reasons": list(self.reasons),
        }


def evaluate_readiness(inputs: PerceptionInputs) -> ReadinessResult:
    """Evalua el estado de percepcion a partir de senales crudas.

    El orden de comprobacion va de lo mas bloqueante (no hay modelo) a lo mas
    fino (umbrales de distancia/FPS). `motion_target_ready` solo en READY.
    """

    reasons: list[str] = []

    if inputs.loading and not inputs.model_loaded:
        return ReadinessResult(
            PerceptionState.LOADING, False, ("modelo de percepcion cargando",)
        )
    if not inputs.model_loaded:
        return ReadinessResult(
            PerceptionState.UNAVAILABLE,
            False,
            ("modelo de percepcion no cargado",),
        )
    if not inputs.detector_alive:
        return ReadinessResult(
            PerceptionState.DEGRADED,
            False,
            ("watchdog: el detector no responde",),
        )

    age = inputs.last_frame_age_s
    if age is None:
        return ReadinessResult(
            PerceptionState.DETECTING_2D,
            False,
            ("aun no hay frames de camara",),
        )
    if age > inputs.max_frame_age_s:
        return ReadinessResult(
            PerceptionState.STALE,
            False,
            (f"frame demasiado viejo ({age:.2f}s > {inputs.max_frame_age_s:.2f}s)",),
        )

    if inputs.fps < inputs.min_fps:
        reasons.append(f"FPS bajo ({inputs.fps:.1f} < {inputs.min_fps:.1f})")
    if inputs.max_confidence < inputs.min_confidence:
        reasons.append(
            f"confianza insuficiente ({inputs.max_confidence:.2f} < "
            f"{inputs.min_confidence:.2f})"
        )

    # Sin calibracion/TF/depth solo podemos detectar en 2D: nunca autoriza mover.
    if not (inputs.calibration_valid and inputs.tf_valid and inputs.depth_valid):
        missing = [
            name
            for name, ok in (
                ("calibracion", inputs.calibration_valid),
                ("TF", inputs.tf_valid),
                ("depth/lidar", inputs.depth_valid),
            )
            if not ok
        ]
        return ReadinessResult(
            PerceptionState.DETECTING_2D,
            False,
            tuple(reasons + [f"sin localizacion 3D: falta {', '.join(missing)}"]),
        )

    if inputs.detection_count <= 0:
        return ReadinessResult(
            PerceptionState.LOCALIZED_3D,
            False,
            tuple(reasons + ["sin detecciones validas en el frame actual"]),
        )

    if (
        inputs.nearest_distance_m is not None
        and inputs.nearest_distance_m < inputs.min_safe_distance_m
    ):
        reasons.append(
            f"objeto demasiado cerca ({inputs.nearest_distance_m:.2f}m < "
            f"{inputs.min_safe_distance_m:.2f}m)"
        )

    if reasons:
        return ReadinessResult(PerceptionState.DEGRADED, False, tuple(reasons))

    return ReadinessResult(PerceptionState.READY, True, ())
