"""Percepcion (VLM/YOLO/ArUco) como OBSERVACION, nunca como decisor (P3).

Principio de seguridad del TFG: ningun modelo de percepcion acciona el robot. La
percepcion solo produce OBSERVACIONES (objetos + confianza); el grafo HRI cerrado
DECIDE y el SafetySupervisor valida. Este modulo es la frontera que lo garantiza
en codigo, validable offline:

- `PerceptionObservation` es inmutable y NO contiene ninguna accion/comando.
- `to_command()` lanza siempre: una observacion no puede convertirse en comando.
- `ObservationGate` filtra por confianza minima y solo emite observaciones.

Credito (idea reimplementada, sin copiar codigo): Unitree-Go2-VLM (VLM como
percepcion, no como controlador).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DetectedObject:
    label: str
    confidence: float
    position_m: tuple[float, float, float] | None = None
    source: str = "vlm"


@dataclass(frozen=True)
class PerceptionObservation:
    source: str
    timestamp: float
    frame_id: str
    objects: tuple[DetectedObject, ...]
    kind: str = "observation"

    # Invariante de diseno: la percepcion no tiene autoridad de decision.
    is_decision_authority: bool = False

    def labels(self) -> tuple[str, ...]:
        return tuple(obj.label for obj in self.objects)

    def confident_objects(self, min_confidence: float) -> tuple[DetectedObject, ...]:
        return tuple(o for o in self.objects if o.confidence >= min_confidence)

    def to_command(self) -> "PerceptionObservation":
        raise RuntimeError(
            "Una observacion de percepcion NO acciona el robot. El grafo HRI "
            "decide y el SafetySupervisor valida; la percepcion solo observa."
        )


class ObservationGate:
    """Convierte detecciones crudas en observaciones inertes filtradas.

    No expone ningun metodo que produzca movimiento o comandos: por construccion,
    de aqui solo salen `PerceptionObservation`.
    """

    def __init__(self, *, min_confidence: float = 0.5) -> None:
        if not 0.0 <= min_confidence <= 1.0:
            raise ValueError("min_confidence debe estar en [0, 1].")
        self.min_confidence = float(min_confidence)

    def ingest(
        self,
        raw_objects: list[dict[str, object]] | list[DetectedObject],
        *,
        source: str,
        timestamp: float,
        frame_id: str = "camera",
    ) -> PerceptionObservation:
        accepted: list[DetectedObject] = []
        for raw in raw_objects:
            obj = self._coerce(raw, source)
            if obj.confidence >= self.min_confidence:
                accepted.append(obj)
        return PerceptionObservation(
            source=source,
            timestamp=float(timestamp),
            frame_id=frame_id,
            objects=tuple(accepted),
        )

    @staticmethod
    def _coerce(raw: object, source: str) -> DetectedObject:
        if isinstance(raw, DetectedObject):
            return raw
        if isinstance(raw, dict):
            position = raw.get("position_m")
            position_t = (
                tuple(float(v) for v in position)  # type: ignore[arg-type]
                if isinstance(position, (list, tuple)) and len(position) == 3
                else None
            )
            return DetectedObject(
                label=str(raw.get("label", "unknown")),
                confidence=float(raw.get("confidence", 0.0)),
                position_m=position_t,
                source=str(raw.get("source", source)),
            )
        raise TypeError(f"Deteccion no soportada: {type(raw)!r}")
