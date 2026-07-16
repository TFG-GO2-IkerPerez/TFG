"""Contrato scan-first: barrido 360 obligatorio antes de actuar sobre el entorno.

Tanto `lab_discovery` (sim) como el robot real arrancan en observacion: hasta
completar un barrido 360 que publique un inventario localizado, solo se permiten
parada, emergencia, estado y observacion. Voz operativa, grafo y acciones
dirigidas a objetos quedan bloqueadas.

Este modulo es la decision compartida (libreria pura, sin ROS) que DEBEN usar la
ruta de voz y el grafo para no divergir. Decide, nunca ejecuta. Coherente con
`docs/architecture/06_Percepcion_sim_to_real.md` seccion 8.

Diseno fail-closed (revision adversaria 2026-06-19):
- Accion desconocida -> requiere barrido (no se asume segura).
- Edad de inventario desconocida (None) -> SCAN_STALE (no se asume fresco).
- En hardware (`require_localized`) se exigen detecciones VALIDADAS en 3D, no solo
  con pose: una localizacion degradada NO habilita (doc 06 seccion 7).
- Salud de percepcion, cobertura del giro y aceptacion del operador son
  precondiciones del gate; el llamante de hardware las aporta desde readiness/
  Mode Manager. En simulacion tienen default permisivo.
- El efector (gripper) y la navegacion (return_home) NO son acciones de
  observacion: requieren barrido como cualquier accion sobre el entorno.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

# Acciones SIEMPRE permitidas, incluso sin barrido: SOLO seguridad, estado,
# observacion sin desplazamiento y el propio barrido. Coincide con lo que el doc
# 06 seccion 8 autoriza sin barrido. Todo lo demas (navegacion, brazo activo,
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
        "explore_environment",  # el barrido 360 en si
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
    SCANNING = "scanning"  # barrido 360 en curso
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
    inventory_age_s: float | None = None
    max_inventory_age_s: float = 30.0
    # Disparadores de re-barrido: reinicio, cambio de montaje, TF invalido,
    # degradacion del sensor. Cualquiera obliga a repetir el barrido.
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


def requires_scan(action: str) -> bool:
    """True si la accion depende del entorno y exige barrido previo.

    Normaliza a minusculas para que el casing del llamante (p.ej. 'STOP') no
    rompa el reconocimiento de acciones de seguridad/observacion.
    """

    normalized = (action or "").strip().lower()
    if normalized in ALWAYS_ALLOWED_ACTIONS or normalized in DIALOGUE_META_ACTIONS:
        return False
    return True


def evaluate_scan_phase(inputs: ScanGateInputs) -> ScanPhase:
    """Fase del barrido a partir de senales crudas. Determinista, sin reloj propio."""

    if inputs.scan_in_progress:
        return ScanPhase.SCANNING
    if inputs.must_rescan:
        return ScanPhase.NEEDS_SCAN

    has_inventory = inputs.inventory_available and inputs.detection_count > 0
    if inputs.require_localized:
        # Hardware: no basta con tener pose; debe estar validada (3D + confianza).
        has_inventory = has_inventory and inputs.validated_count > 0
    if not has_inventory:
        return ScanPhase.NEEDS_SCAN

    # Cobertura del giro y aceptacion del operador son requisitos del barrido.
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
    """Decide si una accion puede ejecutarse segun el estado del barrido.

    Acciones de seguridad/observacion/barrido pasan siempre. El resto solo cuando
    el entorno esta reconocido (scan-ready). Nunca ejecuta: solo decide.
    """

    phase = evaluate_scan_phase(inputs)
    ready = phase is ScanPhase.ENVIRONMENT_READY

    if not requires_scan(action):
        return ScanGateDecision(
            allowed=True,
            phase=phase,
            scan_ready=ready,
            reason="Accion de seguridad/observacion: disponible sin barrido previo.",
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
            "Estoy completando el barrido 360. Cuando termine y revise el "
            "inventario, habilito las acciones sobre objetos."
        )
    elif phase is ScanPhase.SCAN_STALE:
        reason = (
            "El inventario del entorno no es fiable (caducado, sin edad conocida o "
            "percepcion degradada). Repito el barrido 360 antes de actuar."
        )
    else:
        reason = (
            "Primero debo reconocer el entorno: un barrido 360 que construya un "
            "inventario localizado. Hasta entonces no actuo sobre objetos."
        )

    return ScanGateDecision(
        allowed=False,
        phase=phase,
        scan_ready=False,
        reason=reason,
        suggested_action="explore_environment",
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
        inventory_age_s=inventory_age_s,
        max_inventory_age_s=max_inventory_age_s,
        must_rescan=must_rescan,
        require_localized=require_localized,
        perception_healthy=perception_healthy,
        scan_coverage_complete=scan_coverage_complete,
        operator_accepted=operator_accepted,
    )
