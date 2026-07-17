"""Cola/ledger HRI server-side con maquina de estados formal.

Convierte el historial local del navegador en estado global del sistema:
cada orden ejecutable que pasa por el gateway queda registrada con un
ciclo de vida explicito y transiciones validadas. La cola NUNCA ejecuta
ordenes por si misma: solo registra, correlaciona con el action_state
runtime y permite cancelar entradas no ejecutadas.

FSM del ciclo de vida de una orden (FASE 2):

    previewed -> awaiting_confirmation -> executing -> {completed, failed,
    blocked, canceled, emergency_cleared}
    previewed/awaiting_confirmation -> canceled (descarte humano)
    cualquiera-no-terminal -> rejected_runtime_busy (guard 409)
    rejected_runtime_busy -> queued_after_busy (reoferta al liberarse)

Transiciones prohibidas testeadas (auditoria 2026-06-12):
    executing -> previewed            (una orden en curso no vuelve a preview)
    emergency_cleared -> executing    (tras emergencia hace falta orden nueva)
    blocked -> executing              (un bloqueo de seguridad exige re-preview)
    completed -> executing            (una orden terminada no se re-ejecuta)
"""

from __future__ import annotations

import threading
from collections import deque
from datetime import datetime, timezone
from typing import Any

QUEUE_STATES = (
    "previewed",
    "awaiting_confirmation",
    "rejected_runtime_busy",
    "queued_after_busy",
    "executing",
    "completed",
    "failed",
    "blocked",
    "canceled",
    "emergency_cleared",
)

TERMINAL_QUEUE_STATES = {
    "completed",
    "failed",
    "blocked",
    "canceled",
    "emergency_cleared",
    "rejected_runtime_busy",
}

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "previewed": {
        "awaiting_confirmation",
        "executing",
        "canceled",
        "rejected_runtime_busy",
    },
    "awaiting_confirmation": {"executing", "canceled", "rejected_runtime_busy"},
    "rejected_runtime_busy": {"queued_after_busy", "canceled"},
    "queued_after_busy": {"executing", "canceled", "rejected_runtime_busy"},
    "executing": {"completed", "failed", "blocked", "canceled", "emergency_cleared"},
    "completed": set(),
    "failed": set(),
    "blocked": set(),
    "canceled": set(),
    "emergency_cleared": set(),
}

# Fase runtime (action_state) -> estado terminal de la entrada en ejecucion.
RUNTIME_PHASE_TO_QUEUE_STATE = {
    "completed": "completed",
    "failed": "failed",
    "blocked": "blocked",
    "canceled": "canceled",
    "emergency_stopped": "emergency_cleared",
}
ACTIVE_RUNTIME_PHASES = {
    "accepted",
    "dispatching",
    "navigating",
    "dwell",
    "preempting",
    "awaiting_choice",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class InvalidTransition(ValueError):
    """Transicion de estado prohibida por la FSM del ciclo de vida."""


class HriCommandLedger:
    """Registro thread-safe de ordenes con transiciones validadas."""

    def __init__(self, max_entries: int = 50) -> None:
        self._lock = threading.RLock()
        self._entries: deque[dict[str, Any]] = deque(maxlen=max_entries)
        self._sequence = 0

    def _transition(self, entry: dict[str, Any], new_state: str, reason: str) -> None:
        current = str(entry["state"])
        if new_state not in QUEUE_STATES:
            raise InvalidTransition(f"Estado desconocido: {new_state}")
        if new_state not in ALLOWED_TRANSITIONS.get(current, set()):
            raise InvalidTransition(
                f"Transicion prohibida: {current} -> {new_state} "
                f"(entrada {entry['entry_id']})"
            )
        entry["state"] = new_state
        entry["reason"] = str(reason or "")
        entry["updated_at"] = _utc_now()

    def record(
        self,
        *,
        command_id: str,
        text: str,
        action: str,
        target: str = "",
        source: str = "text",
        state: str = "executing",
        reason: str = "",
        safety_level: str = "",
    ) -> dict[str, Any]:
        if state not in QUEUE_STATES:
            raise InvalidTransition(f"Estado desconocido: {state}")
        with self._lock:
            self._sequence += 1
            entry = {
                "entry_id": self._sequence,
                "command_id": command_id,
                "text": str(text),
                "action": str(action),
                "target": str(target),
                "source": str(source),
                "safety_level": str(safety_level),
                "state": state,
                "reason": str(reason or ""),
                "linked_action_id": None,
                "created_at": _utc_now(),
                "updated_at": _utc_now(),
            }
            self._entries.appendleft(entry)
            return dict(entry)

    def transition(
        self, entry_id: int, new_state: str, reason: str = ""
    ) -> dict[str, Any]:
        with self._lock:
            for entry in self._entries:
                if entry["entry_id"] == int(entry_id):
                    self._transition(entry, new_state, reason)
                    return dict(entry)
        raise KeyError(f"Entrada {entry_id} no encontrada")

    def settle_from_runtime(
        self, state_payload: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Correlaciona el action_state runtime con la entrada en ejecucion.

        En fases activas enlaza `command_id` con `action_id`. En una fase terminal
        exige cualquiera de esos identificadores si viene publicado; el fallback
        temporal por recencia queda limitado a productores legacy sin ningun ID.
        """
        phase = str(state_payload.get("phase") or "").strip().lower()
        queue_state = RUNTIME_PHASE_TO_QUEUE_STATE.get(phase)
        if queue_state is None and phase not in ACTIVE_RUNTIME_PHASES:
            return None
        incoming_command_id = str(state_payload.get("command_id") or "").strip()
        incoming_action_id = str(state_payload.get("action_id") or "").strip()
        if incoming_command_id == "none":
            incoming_command_id = ""
        if incoming_action_id == "none":
            incoming_action_id = ""
        with self._lock:
            candidates = [e for e in self._entries if e["state"] == "executing"]
            match = None
            if incoming_command_id:
                match = next(
                    (e for e in candidates if e["command_id"] == incoming_command_id),
                    None,
                )
                if match is None:
                    # Un ID explicito ajeno nunca puede liquidar la orden mas
                    # reciente. El fallback temporal solo existe para productores
                    # legacy que no publican ningun command_id.
                    return None
            elif incoming_action_id:
                match = next(
                    (
                        entry
                        for entry in candidates
                        if entry.get("linked_action_id") == incoming_action_id
                    ),
                    None,
                )
                if match is None:
                    # Un action_id explicito solo es autoritativo tras enlazarse con
                    # su command_id durante una fase activa.
                    return None
            elif queue_state is not None and candidates:
                # Fallback legacy solo si el productor no publica ningun ID.
                match = candidates[0]

            if match is None:
                return None
            if incoming_action_id:
                linked_action_id = str(match.get("linked_action_id") or "")
                if linked_action_id and linked_action_id != incoming_action_id:
                    return None
                if any(
                    entry is not match
                    and entry.get("linked_action_id") == incoming_action_id
                    for entry in candidates
                ):
                    return None
                match["linked_action_id"] = incoming_action_id
            if queue_state is not None:
                self._transition(
                    match,
                    queue_state,
                    str(state_payload.get("message") or ""),
                )
            return dict(match)

    def settle_from_bridge(
        self, state_payload: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Settle only exact physical-bridge failures; dispatch is not completion."""
        bridge_state = str(state_payload.get("state") or "")
        queue_state = {
            "rejected": "failed",
            "execution_error": "failed",
            "priority_stop_failed": "failed",
            "interrupted_by_stop": "failed",
            "canceled_by_stop": "failed",
            "canceled_by_shutdown": "failed",
        }.get(bridge_state)
        command_id = str(state_payload.get("command_id") or "")
        if queue_state is None or not command_id:
            return None
        with self._lock:
            match = next(
                (
                    entry
                    for entry in self._entries
                    if entry["state"] == "executing"
                    and entry["command_id"] == command_id
                ),
                None,
            )
            if match is None:
                return None
            self._transition(
                match,
                queue_state,
                str(state_payload.get("error") or bridge_state),
            )
            return dict(match)

    def reoffer_after_busy(self) -> list[dict[str, Any]]:
        """Marca como reofertables las entradas rechazadas por runtime ocupado."""
        offered = []
        with self._lock:
            for entry in self._entries:
                if entry["state"] == "rejected_runtime_busy":
                    self._transition(
                        entry,
                        "queued_after_busy",
                        "Runtime libre: reoferta pendiente de confirmacion humana.",
                    )
                    offered.append(dict(entry))
        return offered

    def cancel(
        self, entry_id: int, reason: str = "Cancelada por el operador."
    ) -> dict[str, Any]:
        with self._lock:
            for entry in self._entries:
                if entry["entry_id"] == int(entry_id):
                    if entry["state"] == "executing":
                        raise InvalidTransition(
                            "Una orden en ejecucion no se cancela desde la cola: "
                            "usa stop o emergencia."
                        )
                    self._transition(entry, "canceled", reason)
                    return dict(entry)
        raise KeyError(f"Entrada {entry_id} no encontrada")

    def clear_settled(self) -> int:
        """Elimina entradas terminales; nunca toca las activas."""
        with self._lock:
            keep = [e for e in self._entries if e["state"] not in TERMINAL_QUEUE_STATES]
            removed = len(self._entries) - len(keep)
            self._entries.clear()
            self._entries.extend(keep)
            return removed

    def snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(entry) for entry in self._entries]
