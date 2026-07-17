"""Contrato orbital-first y recuperacion explicita de cobertura.

La camara orbital RGB-D fija es la via normal para reconocer un objetivo. Un
giro 360 no es precondicion de arranque: queda como recuperacion explicita de
cobertura cuando la observacion orbital no aporta geometria suficiente.

Este modulo es la decision compartida (libreria pura, sin ROS) que DEBEN usar la
ruta de voz y el grafo para no divergir. Decide, nunca ejecuta. Coherente con
`docs/architecture/06_Percepcion_sim_to_real.md` seccion 8.

Diseno fail-closed (revision adversaria 2026-06-19):
- Accion desconocida -> requiere reconocimiento espacial (no se asume segura).
- Edad de inventario desconocida (None) -> SCAN_STALE (no se asume fresco).
- En hardware (`require_localized`) se exigen detecciones VALIDADAS en 3D, no solo
  con pose: una localizacion degradada NO habilita (doc 06 seccion 7).
- La evidencia orbital autoritativa exige health, calibracion, TF y depth
  actuales. La cobertura global y su aceptacion solo pertenecen a la ruta de
  recuperacion explicita.
- El efector (gripper) y la navegacion (return_home) NO son acciones de
  observacion: requieren reconocimiento espacial como cualquier accion sobre el
  entorno.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum

PERCEPTION_HEALTH_SCHEMA = "tfg.perception.health.v1"
ORBITAL_RGBD_SOURCE = "yolo26_external_rgbd_map"
ORBITAL_RGBD_MODALITY = "external_rgbd_map"

# Acciones SIEMPRE permitidas, incluso sin reconocimiento: SOLO seguridad, estado,
# observacion sin desplazamiento y la recuperacion de cobertura. Todo lo demas
# (navegacion, brazo activo,
# pinza, acciones dirigidas a objetos) exige scan-ready. Fail-closed: una accion
# desconocida se considera dependiente del entorno.
#
# `arm_stow` se admite porque REPLIEGA el brazo a una pose segura y recogida; se
# asume que el controlador del brazo lo ejecuta con limites de par/colision. La
# pinza (gripper_open/close) NO esta aqui: abrir/cerrar el efector es manipulacion
# fisica sobre el entorno no mapeado. `return_home` tampoco: es navegacion; el
# repliegue inmediato se canaliza por emergency_abort_to_safe_zone.
ALWAYS_ALLOWED_ACTIONS: frozenset[str] = frozenset(
    {
        "stop",
        "report_status",
        "status",
        "emergency_abort_to_safe_zone",
        "explore_environment",  # recuperacion explicita de cobertura
        "take_snapshot",  # observacion sin desplazarse
        "arm_stow",  # replegar el brazo a pose segura (no toca el entorno)
    }
)

# Acciones meta de dialogo/UI que no tocan el entorno (nunca se bloquean).
DIALOGUE_META_ACTIONS: frozenset[str] = frozenset(
    {"cancel", "dialogue_reset", "new_task", "ask_goal"}
)


class ScanPhase(str, Enum):
    NEEDS_SCAN = "needs_scan"  # sin inventario util/precondiciones: hay que barrer
    SCANNING = "scanning"  # recuperacion de cobertura en curso
    SCAN_STALE = "scan_stale"  # inventario caduco/edad desconocida/salud caida
    ENVIRONMENT_READY = "environment_ready"  # inventario util, fresco y validado


@dataclass(frozen=True)
class ScanGateInputs:
    scan_in_progress: bool = False
    inventory_available: bool = False
    detection_count: int = 0
    localized_count: int = 0
    # Detecciones VALIDADAS (pose 3D + confianza suficiente). En hardware el gate
    # exige al menos una; una localizacion degradada (validated=False) no cuenta.
    validated_count: int = 0
    # Objetivos de la D455 orbital con evidencia completa en el frame actual.
    # El orquestador vuelve a validar el objetivo concreto y health ROS.
    orbital_ready_count: int = 0
    inventory_age_s: float | None = None
    max_inventory_age_s: float = 30.0
    # Disparadores de recuperacion: reinicio, cambio de montaje, TF invalido o
    # degradacion del sensor. No convierten el giro en precondicion de arranque.
    must_rescan: bool = False
    # En hardware exigimos detecciones VALIDADAS en 3D. En simulacion la verdad
    # semantica ya viene localizada; el flag endurece el gate para el robot real.
    require_localized: bool = False
    # Precondiciones del doc 06 seccion 8. Default permisivo para simulacion; el
    # llamante de hardware DEBE aportarlas desde readiness/Mode Manager/operador.
    perception_healthy: bool = True
    scan_coverage_complete: bool = True
    operator_accepted: bool = True


@dataclass(frozen=True)
class ScanGateDecision:
    allowed: bool
    phase: ScanPhase
    scan_ready: bool
    reason: str
    suggested_action: str | None = None
    blocked_actions_hint: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, object]:
        return {
            "allowed": self.allowed,
            "phase": self.phase.value,
            "scan_ready": self.scan_ready,
            "reason": self.reason,
            "suggested_action": self.suggested_action,
            "blocked_actions_hint": list(self.blocked_actions_hint),
        }


@dataclass(frozen=True)
class OrbitalTargetEvidence:
    """Autoridad orbital normal, alternativa al reconocimiento global."""

    authoritative: bool
    missing: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class SpatialHealthEvidence:
    """Salud ROS minima para preparar cualquier objetivo espacial hardware."""

    authoritative: bool
    missing: tuple[str, ...] = field(default_factory=tuple)


def _fresh_nonnegative_age(value: object, max_age_s: float) -> bool:
    if isinstance(value, bool):
        return False
    try:
        age = float(value)
    except (TypeError, ValueError):
        return False
    return math.isfinite(age) and 0.0 <= age <= max_age_s


def _has_finite_planar_pose(target: dict[str, object]) -> bool:
    candidates = [target]
    approach_goal = target.get("approach_goal")
    if isinstance(approach_goal, dict):
        candidates.append(approach_goal)
    for candidate in candidates:
        values: list[float] = []
        for key in ("x_m", "y_m"):
            value = candidate.get(key)
            if isinstance(value, bool):
                break
            try:
                parsed = float(value)
            except (TypeError, ValueError):
                break
            if not math.isfinite(parsed):
                break
            values.append(parsed)
        if len(values) == 2:
            return True
    return False


def evaluate_spatial_health_evidence(
    health: dict[str, object] | None,
    *,
    health_age_s: float | None,
    max_age_s: float,
    target_mode: str,
) -> SpatialHealthEvidence:
    """Validate normalized ROS health without trusting command/HTTP flags."""

    health_data = health if isinstance(health, dict) else {}
    signals = health_data.get("signals")
    signals = signals if isinstance(signals, dict) else {}
    expected_profile = (target_mode or "").strip().upper()
    missing: list[str] = []

    def require(condition: bool, reason: str) -> None:
        if not condition:
            missing.append(reason)

    require(
        health_data.get("schema") == PERCEPTION_HEALTH_SCHEMA,
        "health_schema",
    )
    require(health_data.get("state") == "READY", "health_ready")
    require(health_data.get("motion_target_ready") is True, "health_motion_ready")
    require(health_data.get("perception_not_ready") is False, "perception_ready")
    require(
        health_data.get("blocks_motion_preparation") is False,
        "motion_preparation_unblocked",
    )
    if expected_profile.startswith("HARDWARE"):
        require(
            str(health_data.get("profile") or "").strip().upper() == expected_profile,
            "health_profile",
        )
    require(_fresh_nonnegative_age(health_age_s, max_age_s), "health_freshness")
    require(
        _fresh_nonnegative_age(signals.get("last_frame_age_s"), max_age_s),
        "frame_freshness",
    )
    for key in ("calibration_valid", "tf_valid", "depth_valid"):
        require(signals.get(key) is True, key)

    return SpatialHealthEvidence(authoritative=not missing, missing=tuple(missing))


def evaluate_orbital_target_evidence(
    target: dict[str, object] | None,
    health: dict[str, object] | None,
    *,
    inventory_age_s: float | None,
    health_age_s: float | None,
    max_age_s: float,
    target_mode: str,
) -> OrbitalTargetEvidence:
    """Authorize skipping global coverage only for current external RGB-D truth.

    Every field is required explicitly. Missing or malformed evidence closes the
    exception and leaves the caller on the normal recovery/coverage path.
    """

    item = target if isinstance(target, dict) else {}
    health_data = health if isinstance(health, dict) else {}
    spatial_sources = health_data.get("spatial_sources")
    spatial_sources = spatial_sources if isinstance(spatial_sources, dict) else {}
    depth = spatial_sources.get("depth")
    depth = depth if isinstance(depth, dict) else {}
    spatial_validation = item.get("spatial_validation")
    spatial_validation = (
        spatial_validation if isinstance(spatial_validation, dict) else {}
    )
    source = str(item.get("source") or "").strip().lower()
    spatial_health = evaluate_spatial_health_evidence(
        health_data,
        health_age_s=health_age_s,
        max_age_s=max_age_s,
        target_mode=target_mode,
    )
    missing = list(spatial_health.missing)

    def require(condition: bool, reason: str) -> None:
        if not condition:
            missing.append(reason)

    require(source == ORBITAL_RGBD_SOURCE, "orbital_spatial_source")
    require(item.get("localized") is True, "localized")
    require(item.get("validated") is True, "validated")
    require(item.get("motion_target_ready") is True, "target_motion_ready")
    require(item.get("stale") is False, "target_not_stale")
    require(
        item.get("observed_in_current_frame") is True,
        "observed_in_current_frame",
    )
    require(item.get("ambiguous") is False, "unambiguous")
    require(bool(str(item.get("frame_id") or "").strip()), "localization_frame")
    require(_has_finite_planar_pose(item), "finite_planar_pose")
    require(
        _fresh_nonnegative_age(item.get("last_seen_age_s"), max_age_s),
        "target_freshness",
    )
    require(
        _fresh_nonnegative_age(inventory_age_s, max_age_s),
        "inventory_freshness",
    )
    require(
        spatial_validation.get("source") == ORBITAL_RGBD_SOURCE
        and spatial_validation.get("modality") == ORBITAL_RGBD_MODALITY
        and spatial_validation.get("status") == "validated"
        and spatial_validation.get("motion_target_ready") is True,
        "spatial_validation",
    )

    require(depth.get("source_mode") == ORBITAL_RGBD_MODALITY, "depth_source_mode")
    require(depth.get("aligned") is True, "depth_aligned")
    require(depth.get("fresh") is True, "depth_fresh")
    require(
        _fresh_nonnegative_age(depth.get("age_seconds"), max_age_s),
        "depth_age",
    )
    require(depth.get("timestamps_synchronized") is True, "depth_synchronized")
    require(
        depth.get("external_calibration_valid") is True,
        "orbital_calibration_valid",
    )

    return OrbitalTargetEvidence(authoritative=not missing, missing=tuple(missing))


def requires_scan(action: str) -> bool:
    """True si la accion depende del entorno y exige reconocimiento espacial.

    Normaliza a minusculas para que el casing del llamante (p.ej. 'STOP') no
    rompa el reconocimiento de acciones de seguridad/observacion.
    """

    normalized = (action or "").strip().lower()
    if normalized in ALWAYS_ALLOWED_ACTIONS or normalized in DIALOGUE_META_ACTIONS:
        return False
    return True


def evaluate_scan_phase(inputs: ScanGateInputs) -> ScanPhase:
    """Fase de reconocimiento a partir de senales crudas, sin reloj propio."""

    if inputs.scan_in_progress:
        return ScanPhase.SCANNING
    has_inventory = inputs.inventory_available and inputs.detection_count > 0
    orbital_ready = (
        inputs.require_localized and has_inventory and inputs.orbital_ready_count > 0
    )
    if orbital_ready:
        age = inputs.inventory_age_s
        if not _fresh_nonnegative_age(age, inputs.max_inventory_age_s):
            return ScanPhase.SCAN_STALE
        if not inputs.perception_healthy:
            return ScanPhase.SCAN_STALE
        return ScanPhase.ENVIRONMENT_READY

    if inputs.must_rescan:
        return ScanPhase.NEEDS_SCAN

    if inputs.require_localized:
        # Hardware: no basta con tener pose; debe estar validada (3D + confianza).
        has_inventory = has_inventory and inputs.validated_count > 0
    if not has_inventory:
        return ScanPhase.NEEDS_SCAN

    # Cobertura y aceptacion pertenecen a una recuperacion global ya iniciada.
    if not (inputs.scan_coverage_complete and inputs.operator_accepted):
        return ScanPhase.NEEDS_SCAN

    # Frescura fail-closed: edad desconocida se trata como caducada.
    age = inputs.inventory_age_s
    if age is None or age > inputs.max_inventory_age_s:
        return ScanPhase.SCAN_STALE

    # Salud de percepcion caida invalida el inventario aunque sea reciente.
    if not inputs.perception_healthy:
        return ScanPhase.SCAN_STALE

    return ScanPhase.ENVIRONMENT_READY


def is_scan_ready(inputs: ScanGateInputs) -> bool:
    return evaluate_scan_phase(inputs) is ScanPhase.ENVIRONMENT_READY


def gate_action(action: str, inputs: ScanGateInputs) -> ScanGateDecision:
    """Decide si una accion puede ejecutarse segun la evidencia del entorno.

    Acciones de seguridad, observacion y recuperacion pasan siempre. El resto
    solo cuando el entorno esta reconocido. Nunca ejecuta: solo decide.
    """

    phase = evaluate_scan_phase(inputs)
    ready = phase is ScanPhase.ENVIRONMENT_READY

    if not requires_scan(action):
        return ScanGateDecision(
            allowed=True,
            phase=phase,
            scan_ready=ready,
            reason="Accion de seguridad/observacion: disponible sin reconocimiento previo.",
        )

    if ready:
        return ScanGateDecision(
            allowed=True,
            phase=phase,
            scan_ready=True,
            reason="Entorno reconocido: la accion puede dirigirse a objetos descubiertos.",
        )

    if phase is ScanPhase.SCANNING:
        reason = (
            "Estoy completando una recuperacion explicita de cobertura. Cuando "
            "termine y valide el inventario, reevaluo el objetivo."
        )
    elif phase is ScanPhase.SCAN_STALE:
        reason = (
            "El inventario del entorno no es fiable (caducado, sin edad conocida o "
            "percepcion degradada). Actualizo la observacion espacial antes de actuar."
        )
    else:
        reason = (
            "Primero debo obtener evidencia espacial actual del objetivo con la "
            "camara orbital. Si su cobertura no basta, solicita recuperacion explicita."
        )

    return ScanGateDecision(
        allowed=False,
        phase=phase,
        scan_ready=False,
        reason=reason,
        suggested_action=(
            "take_snapshot" if inputs.require_localized else "explore_environment"
        ),
        blocked_actions_hint=(action,),
    )


def _int_from_summary(summary: object, key: str) -> int:
    if isinstance(summary, dict):
        try:
            return int(summary.get(key, 0))
        except (TypeError, ValueError):
            return 0
    return 0


def _motion_ready_count_from_summary(summary: object) -> int:
    if isinstance(summary, dict) and "motion_ready_count" in summary:
        return _int_from_summary(summary, "motion_ready_count")
    return _int_from_summary(summary, "validated_count")


def _current_motion_ready_count(detections: object, summary: object) -> int:
    """Count current motion targets from item evidence, never a stale summary."""

    if not isinstance(detections, list):
        return _motion_ready_count_from_summary(summary)
    return sum(
        1
        for detection in detections
        if isinstance(detection, dict)
        and not bool(detection.get("stale", False))
        and detection.get("observed_in_current_frame") is not False
        and bool(
            detection.get("motion_target_ready", detection.get("validated", False))
        )
    )


def _localized_count_from_detections(detections: object, summary: object) -> int:
    if not isinstance(detections, list):
        return _int_from_summary(summary, "localized_count")
    return sum(
        1
        for detection in detections
        if isinstance(detection, dict) and bool(detection.get("localized", False))
    )


def _current_orbital_ready_count(detections: object, *, max_age_s: float) -> int:
    if not isinstance(detections, list):
        return 0
    count = 0
    for item in detections:
        if not isinstance(item, dict):
            continue
        spatial_validation = item.get("spatial_validation")
        if not isinstance(spatial_validation, dict):
            continue
        if (
            str(item.get("source") or "").strip().lower() == ORBITAL_RGBD_SOURCE
            and item.get("localized") is True
            and item.get("validated") is True
            and item.get("motion_target_ready") is True
            and item.get("stale") is False
            and item.get("observed_in_current_frame") is True
            and item.get("ambiguous") is False
            and bool(str(item.get("frame_id") or "").strip())
            and _has_finite_planar_pose(item)
            and _fresh_nonnegative_age(item.get("last_seen_age_s"), max_age_s)
            and spatial_validation.get("source") == ORBITAL_RGBD_SOURCE
            and spatial_validation.get("modality") == ORBITAL_RGBD_MODALITY
            and spatial_validation.get("status") == "validated"
            and spatial_validation.get("motion_target_ready") is True
        ):
            count += 1
    return count


def scan_inputs_from_inventory(
    inventory: dict[str, object] | None,
    *,
    inventory_age_s: float | None = None,
    scan_in_progress: bool = False,
    must_rescan: bool = False,
    require_localized: bool = False,
    max_inventory_age_s: float = 30.0,
    perception_healthy: bool = True,
    scan_coverage_complete: bool = True,
    operator_accepted: bool = True,
) -> ScanGateInputs:
    """Deriva ScanGateInputs del payload tfg.perception.inventory.v1 publicado.

    `inventory_age_s` lo calcula el llamante (nodo/gateway) a partir de los
    timestamps; aqui se mantiene puro y sin reloj. Si no se aporta (None), el gate
    lo trata como caducado (fail-closed). En hardware el llamante debe ademas
    pasar `require_localized=True`, `perception_healthy` (desde readiness),
    `scan_coverage_complete` y `operator_accepted`. Inventarios nuevos publican
    `motion_ready_count`; inventarios antiguos caen a `validated_count`.
    """

    data = inventory if isinstance(inventory, dict) else {}
    detections = data.get("detections")
    detection_count = len(detections) if isinstance(detections, list) else 0
    summary = data.get("summary")
    return ScanGateInputs(
        scan_in_progress=scan_in_progress,
        inventory_available=bool(data.get("available")),
        detection_count=detection_count,
        localized_count=_localized_count_from_detections(detections, summary),
        validated_count=_current_motion_ready_count(detections, summary),
        orbital_ready_count=_current_orbital_ready_count(
            detections,
            max_age_s=max_inventory_age_s,
        ),
        inventory_age_s=inventory_age_s,
        max_inventory_age_s=max_inventory_age_s,
        must_rescan=must_rescan,
        require_localized=require_localized,
        perception_healthy=perception_healthy,
        scan_coverage_complete=scan_coverage_complete,
        operator_accepted=operator_accepted,
    )
