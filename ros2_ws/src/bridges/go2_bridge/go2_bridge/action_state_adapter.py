"""Fail-closed projection of authenticated Go2 execution into HRI action state."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import re
from typing import Mapping

from .authority import (
    EnvelopeAuthorityVerifier,
    PhysicalCompletionAuthorityVerifier,
    load_authority_keyring_from_env,
    load_authority_producer_id,
)
from .envelope_translator import GO2_BRIDGE_TOPIC
from .physical_completion import COMPLETION_PREDICATE


ACTION_STATE_TOPIC = "/tfg/hri/action_state"
BRIDGE_STATUS_TOPIC = "/tfg/go2/command_bridge/status"
ACTION_STATE_SOURCE = "go2_bridge.authenticated_action_state"
ACTION_STATE_EVIDENCE_CONTRACT = "authenticated_correlated_go2_execution_v1"
MAX_MESSAGE_BYTES = 256 * 1024
DEFAULT_MAX_CORRELATIONS = 256

_TOKEN = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_ROBOT_IDENTITY = re.compile(r"^sha256:[0-9a-f]{64}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_FAILED_STATES = frozenset({"execution_error", "priority_stop_failed", "stop_failed"})
_CANCELED_STATES = frozenset(
    {"canceled_by_stop", "canceled_by_shutdown", "interrupted_by_stop"}
)
_PRIORITY_COMMANDS = (
    "report_status",
    "stop",
    "emergency_stop",
    "emergency_abort_to_safe_zone",
    "cancel",
    "interrupt",
)
_NEXT_ACTIONS = {
    "completed": ("report_status", "take_snapshot", "return_home", "new_task"),
    "failed": ("report_status", "return_home", "retry_safe", "stop"),
    "canceled": ("report_status", "return_home", "new_task"),
}


def _public_state_message(phase: str, action: str) -> str:
    if phase == "accepted":
        return "He recibido la orden. Te avisare cuando el robot confirme el resultado."
    if phase == "completed":
        if action == "stop":
            return "Me he detenido. Ya puedes indicarme otra tarea."
        if action == "take_snapshot":
            return "La foto ya esta guardada. Puedes pedirme otra tarea cuando quieras."
        return "He terminado la tarea y el robot ha confirmado el resultado. Que hacemos ahora?"
    if phase == "failed":
        return (
            "No he podido terminar la tarea. Estoy detenido y puedes pedirme el estado."
        )
    if phase == "canceled":
        return "He cancelado la tarea. Estoy disponible para otra indicacion."
    return "Estado actualizado."


def _strict_json_object(raw: object, *, label: str) -> dict[str, object]:
    try:
        encoded = raw if isinstance(raw, bytes) else str(raw or "").encode("utf-8")
    except UnicodeError as exc:
        raise ValueError(f"{label} is not valid UTF-8") from exc
    if not encoded or len(encoded) > MAX_MESSAGE_BYTES:
        raise ValueError(f"{label} size is invalid")

    def reject_duplicates(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"{label} contains duplicate JSON keys")
            result[key] = value
        return result

    def reject_constant(value: str) -> object:
        raise ValueError(f"{label} contains invalid JSON constant {value}")

    try:
        payload = json.loads(
            encoded.decode("utf-8"),
            object_pairs_hook=reject_duplicates,
            parse_constant=reject_constant,
        )
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{label} is not valid JSON") from exc
    if not isinstance(payload, dict):
        raise ValueError(f"{label} must be a JSON object")
    return payload


def _token(value: object, field: str) -> str:
    if not isinstance(value, str) or _TOKEN.fullmatch(value) is None:
        raise ValueError(f"{field} is invalid")
    return value


def _positive_int(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{field} must be a positive integer")
    return value


def signed_envelope_sha256(envelope: Mapping[str, object]) -> str:
    """Match the command bridge's canonical signed-envelope correlation digest."""

    try:
        canonical = json.dumps(
            dict(envelope),
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("ascii")
    except (TypeError, ValueError) as exc:
        raise ValueError("signed command envelope is not canonicalizable") from exc
    return hashlib.sha256(canonical).hexdigest()


def command_binding_for_envelope(
    envelope: Mapping[str, object],
) -> dict[str, object]:
    """Build the exact binding signed into terminal command-bridge evidence."""

    command_id = _token(envelope.get("command_id"), "command_id")
    routing = envelope.get("vendor_routing")
    if not isinstance(routing, dict):
        raise ValueError("vendor_routing is required for Go2 execution correlation")
    api_name = _token(routing.get("api_name"), "vendor_routing.api_name")
    api_id = _positive_int(routing.get("api_id"), "vendor_routing.api_id")
    is_stop = routing.get("is_stop")
    if not isinstance(is_stop, bool):
        raise ValueError("vendor_routing.is_stop must be boolean")
    target_profile = _token(routing.get("profile"), "vendor_routing.profile")
    command_set = _token(routing.get("command_set"), "vendor_routing.command_set")
    return {
        "command_id": command_id,
        "api_name": api_name,
        "api_id": api_id,
        "is_stop": is_stop,
        "target_profile": target_profile,
        "command_set": command_set,
        "envelope_sha256": signed_envelope_sha256(envelope),
    }


def _approved_robot_identity(envelope: Mapping[str, object]) -> str:
    routing = envelope.get("vendor_routing")
    approval = (
        routing.get("command_set_approval") if isinstance(routing, dict) else None
    )
    robot = approval.get("robot") if isinstance(approval, dict) else None
    identity = robot.get("identity") if isinstance(robot, dict) else None
    if not isinstance(identity, str) or _ROBOT_IDENTITY.fullmatch(identity) is None:
        raise ValueError("approved robot identity is missing or invalid")
    return identity


def _timestamp_from_ns(timestamp_ns: int) -> str:
    seconds, nanoseconds = divmod(timestamp_ns, 1_000_000_000)
    instant = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(
        seconds=seconds,
        microseconds=nanoseconds // 1_000,
    )
    return instant.isoformat(timespec="microseconds")


@dataclass(frozen=True)
class _CommandCorrelation:
    command_id: str
    action: str
    target: str
    started_at: str
    robot_identity: str
    binding: dict[str, object]
    command_authority: dict[str, str]


class AuthenticatedGo2ActionStateAdapter:
    """Project authenticated command admission and correlated terminal evidence."""

    def __init__(
        self,
        *,
        command_verifier: EnvelopeAuthorityVerifier,
        completion_verifier: PhysicalCompletionAuthorityVerifier,
        max_correlations: int = DEFAULT_MAX_CORRELATIONS,
    ) -> None:
        if (
            isinstance(max_correlations, bool)
            or not isinstance(max_correlations, int)
            or not 1 <= max_correlations <= 4096
        ):
            raise ValueError("max_correlations must be in 1..4096")
        self._command_verifier = command_verifier
        self._completion_verifier = completion_verifier
        self._max_correlations = max_correlations
        self._correlations: OrderedDict[str, _CommandCorrelation] = OrderedDict()
        self._accepted_commands = 0
        self._published_states = 0
        self._rejected_messages = 0
        self._last_error: str | None = None

    def _reject(self, code: str) -> None:
        self._rejected_messages += 1
        self._last_error = code

    @staticmethod
    def _correlation(
        envelope: Mapping[str, object], authority: Mapping[str, object]
    ) -> _CommandCorrelation:
        if envelope.get("schema") != "tfg.go2.real_command.v1":
            raise ValueError("command schema is invalid")
        if envelope.get("mode") != "hardware":
            raise ValueError("command mode is not hardware")
        action = _token(envelope.get("action"), "action")
        target = _token(envelope.get("target"), "target")
        started_at = str(envelope.get("timestamp") or "").strip()
        if not started_at:
            raise ValueError("command timestamp is missing")
        binding = command_binding_for_envelope(envelope)
        return _CommandCorrelation(
            command_id=str(binding["command_id"]),
            action=action,
            target=target,
            started_at=started_at,
            robot_identity=_approved_robot_identity(envelope),
            binding=binding,
            command_authority={
                "producer_id": _token(authority.get("producer_id"), "producer_id"),
                "key_id": _token(authority.get("key_id"), "key_id"),
                "key_version": _token(authority.get("key_version"), "key_version"),
                "nonce": _token(authority.get("nonce"), "nonce"),
            },
        )

    def _observe_command(
        self, envelope: Mapping[str, object]
    ) -> _CommandCorrelation | None:
        if not isinstance(envelope, Mapping):
            self._reject("command_payload_invalid")
            return None
        try:
            authority = self._command_verifier.verify(envelope)
            correlation = self._correlation(envelope, authority)
        except (TypeError, ValueError, RuntimeError):
            self._reject("command_signature_identity_or_contract_invalid")
            return None

        existing = self._correlations.get(correlation.command_id)
        if existing is not None:
            if existing == correlation:
                self._correlations.move_to_end(correlation.command_id)
                self._last_error = None
                return existing
            self._reject("command_correlation_conflict")
            return None

        self._correlations[correlation.command_id] = correlation
        while len(self._correlations) > self._max_correlations:
            self._correlations.popitem(last=False)
        self._accepted_commands += 1
        self._last_error = None
        return correlation

    def observe_command(self, envelope: Mapping[str, object]) -> bool:
        """Retain authenticated action metadata before its terminal status arrives."""

        return self._observe_command(envelope) is not None

    @staticmethod
    def _accepted_action_state(
        correlation: _CommandCorrelation,
    ) -> dict[str, object]:
        return {
            "schema": "tfg.hri.action_state.v1",
            "action_id": correlation.command_id,
            "command_id": correlation.command_id,
            "action": correlation.action,
            "target": correlation.target,
            "phase": "accepted",
            "message": (
                "Authenticated Go2 command accepted for execution correlation; "
                "physical completion is still pending."
            ),
            "public_message": _public_state_message("accepted", correlation.action),
            "goal_label": None,
            "nav2_status": None,
            "started_at": correlation.started_at,
            "updated_at": correlation.started_at,
            "can_accept_normal_command": False,
            "allowed_priority_commands": list(_PRIORITY_COMMANDS),
            "suggested_next_actions": ["report_status", "stop", "cancel"],
            "source": ACTION_STATE_SOURCE,
            "extra": {
                "evidence_contract": ACTION_STATE_EVIDENCE_CONTRACT,
                "read_only": True,
                "control_capable": False,
                "bridge_state": "command_authenticated",
                "completion_pending": True,
                "command_binding": dict(correlation.binding),
                "command_authority": dict(correlation.command_authority),
                "robot_identity": correlation.robot_identity,
            },
        }

    def action_state_from_command(
        self, envelope: Mapping[str, object]
    ) -> dict[str, object] | None:
        """Return a truthful non-terminal state for one authenticated command."""

        correlation = self._observe_command(envelope)
        if correlation is None:
            return None
        state = self._accepted_action_state(correlation)
        self._published_states += 1
        return state

    def observe_command_raw(self, raw: object) -> bool:
        try:
            payload = _strict_json_object(raw, label="Go2 command envelope")
        except (TypeError, ValueError):
            self._reject("command_payload_invalid")
            return False
        return self.observe_command(payload)

    def action_state_from_raw_command(self, raw: object) -> dict[str, object] | None:
        try:
            payload = _strict_json_object(raw, label="Go2 command envelope")
        except (TypeError, ValueError):
            self._reject("command_payload_invalid")
            return None
        return self.action_state_from_command(payload)

    @staticmethod
    def _validate_physical_completion(
        evidence: object, correlation: _CommandCorrelation
    ) -> dict[str, object]:
        if not isinstance(evidence, dict):
            raise ValueError("physical completion evidence is missing")
        if evidence.get("predicate") != COMPLETION_PREDICATE:
            raise ValueError("physical completion predicate is invalid")
        if evidence.get("command_id") != correlation.command_id:
            raise ValueError("physical completion command correlation is invalid")
        if evidence.get("robot_identity") != correlation.robot_identity:
            raise ValueError("physical completion robot identity is invalid")
        _token(evidence.get("command_kind"), "physical_completion.command_kind")
        _token(evidence.get("calibration_id"), "physical_completion.calibration_id")
        digest = evidence.get("calibration_evidence_sha256")
        if not isinstance(digest, str) or _SHA256.fullmatch(digest) is None:
            raise ValueError("physical completion calibration digest is invalid")
        sequence_start = _positive_int(
            evidence.get("authority_sequence_start"),
            "physical_completion.authority_sequence_start",
        )
        sequence_end = _positive_int(
            evidence.get("authority_sequence_end"),
            "physical_completion.authority_sequence_end",
        )
        source_start = _positive_int(
            evidence.get("source_stamp_start_ns"),
            "physical_completion.source_stamp_start_ns",
        )
        source_end = _positive_int(
            evidence.get("source_stamp_end_ns"),
            "physical_completion.source_stamp_end_ns",
        )
        if sequence_end <= sequence_start or source_end <= source_start:
            raise ValueError("physical completion evidence did not advance")
        _positive_int(
            evidence.get("stationary_sample_count"),
            "physical_completion.stationary_sample_count",
        )
        return dict(evidence)

    @staticmethod
    def _terminal_outcome(
        payload: Mapping[str, object], correlation: _CommandCorrelation
    ) -> tuple[str, str, dict[str, object] | None] | None:
        state = str(payload.get("state") or "")
        evidence = payload.get("evidence")
        if not isinstance(evidence, dict):
            raise ValueError("terminal evidence is missing")

        if state == "completed":
            physical = AuthenticatedGo2ActionStateAdapter._validate_physical_completion(
                evidence.get("physical_completion"), correlation
            )
            return (
                "completed",
                "Go2 execution completed with authenticated correlated physical evidence.",
                physical,
            )
        if state in _FAILED_STATES:
            return (
                "failed",
                f"Go2 execution ended with authenticated failure state {state}.",
                None,
            )
        if state in _CANCELED_STATES:
            return (
                "canceled",
                f"Go2 execution ended with authenticated cancellation state {state}.",
                None,
            )
        if state == "stop_executed":
            if bool(correlation.binding["is_stop"]):
                return (
                    "completed",
                    "Go2 StopMove execution was authenticated and correlated.",
                    None,
                )
            reason = str(evidence.get("reason") or "")
            phase = "failed" if reason == "execution_error" else "canceled"
            return (
                phase,
                "Authenticated StopMove evidence ended the correlated Go2 action.",
                None,
            )
        # A dispatch acknowledgement is not execution completion.
        if state == "priority_stop_dispatched":
            return None
        return None

    @staticmethod
    def _action_state(
        *,
        payload: Mapping[str, object],
        correlation: _CommandCorrelation,
        bridge_authority: Mapping[str, object],
        phase: str,
        message: str,
        physical_completion: dict[str, object] | None,
    ) -> dict[str, object]:
        generated_at_ns = _positive_int(
            payload.get("generated_at_ns"), "generated_at_ns"
        )
        extra: dict[str, object] = {
            "evidence_contract": ACTION_STATE_EVIDENCE_CONTRACT,
            "read_only": True,
            "control_capable": False,
            "bridge_state": payload.get("state"),
            "command_binding": dict(correlation.binding),
            "command_authority": dict(correlation.command_authority),
            "bridge_authority": {
                key: bridge_authority[key]
                for key in (
                    "producer_id",
                    "key_id",
                    "key_version",
                    "nonce",
                    "sequence",
                )
            },
            "robot_identity": correlation.robot_identity,
        }
        if physical_completion is not None:
            extra["physical_completion"] = physical_completion
        return {
            "schema": "tfg.hri.action_state.v1",
            # Hardware has no separate Nav2 action identifier at this boundary.
            # The signed command id is the exact end-to-end correlation key, so
            # expose it in both fields instead of publishing an anonymous terminal.
            "action_id": correlation.command_id,
            "command_id": correlation.command_id,
            "action": correlation.action,
            "target": correlation.target,
            "phase": phase,
            "message": message,
            "public_message": _public_state_message(phase, correlation.action),
            "goal_label": None,
            "nav2_status": None,
            "started_at": correlation.started_at,
            "updated_at": _timestamp_from_ns(generated_at_ns),
            "can_accept_normal_command": True,
            "allowed_priority_commands": list(_PRIORITY_COMMANDS),
            "suggested_next_actions": list(_NEXT_ACTIONS[phase]),
            "source": ACTION_STATE_SOURCE,
            "extra": extra,
        }

    def action_state_from_status(
        self, payload: Mapping[str, object]
    ) -> dict[str, object] | None:
        """Return one terminal action state, or nothing when trust is incomplete."""

        if not isinstance(payload, Mapping):
            self._reject("terminal_payload_invalid")
            return None
        command_id = str(payload.get("command_id") or "")
        if not command_id:
            self._reject("terminal_signature_or_identity_invalid")
            return None
        correlation = self._correlations.get(command_id)
        if correlation is None:
            self._reject("terminal_correlation_missing")
            return None
        try:
            evidence = payload.get("evidence")
            if not isinstance(evidence, dict):
                raise ValueError("terminal evidence is missing")
            if payload.get("api_name") != correlation.binding["api_name"]:
                raise ValueError("terminal API identity does not match the command")
            if payload.get("is_stop") != correlation.binding["is_stop"]:
                raise ValueError("terminal stop identity does not match the command")
            if evidence.get("command_binding") != correlation.binding:
                raise ValueError("terminal command binding is not exact")
            outcome = self._terminal_outcome(payload, correlation)
            if outcome is None:
                self._reject("terminal_state_does_not_prove_action_outcome")
                return None
            phase, message, physical_completion = outcome
        except (KeyError, TypeError, ValueError, RuntimeError):
            self._reject("terminal_execution_evidence_invalid")
            return None

        # Cryptographic replay state is committed only after the payload proves
        # a terminal outcome. Otherwise a signed acknowledgement or malformed
        # evidence could consume command_id and suppress the valid terminal.
        try:
            bridge_authority = self._completion_verifier.verify(payload)
            if bridge_authority.get("command_id") != command_id:
                raise ValueError("terminal authority correlation changed")
            state = self._action_state(
                payload=payload,
                correlation=correlation,
                bridge_authority=bridge_authority,
                phase=phase,
                message=message,
                physical_completion=physical_completion,
            )
        except (KeyError, TypeError, ValueError, RuntimeError):
            self._reject("terminal_signature_or_identity_invalid")
            return None

        # Consume the command only after a terminal outcome has been proven.
        # A signed acknowledgement or malformed evidence must not prevent a
        # later valid terminal from closing the same physical action.
        self._correlations.pop(command_id, None)
        self._published_states += 1
        self._last_error = None
        return state

    def action_state_from_raw_status(self, raw: object) -> dict[str, object] | None:
        try:
            payload = _strict_json_object(raw, label="Go2 terminal status")
        except (TypeError, ValueError):
            self._reject("terminal_payload_invalid")
            return None
        return self.action_state_from_status(payload)

    def status(self) -> dict[str, object]:
        return {
            "schema": "tfg.go2.action-state-adapter.status.v1",
            "read_only": True,
            "control_capable": False,
            "completion_source": "authenticated_correlated_terminal_execution_only",
            "pending_correlations": len(self._correlations),
            "max_correlations": self._max_correlations,
            "accepted_commands": self._accepted_commands,
            "published_states": self._published_states,
            "rejected_messages": self._rejected_messages,
            "last_error": self._last_error,
        }


def build_authenticated_adapter_from_env(
    *,
    terminal_max_age_s: float = 30.0,
    terminal_future_skew_s: float = 5.0,
    max_correlations: int = DEFAULT_MAX_CORRELATIONS,
) -> AuthenticatedGo2ActionStateAdapter:
    """Require all authority configuration before creating the ROS projection."""

    keys = load_authority_keyring_from_env(required=True)
    producer_id = load_authority_producer_id(required=True)
    if producer_id is None:  # Defensive: required=True already fails closed.
        raise ValueError("command authority producer identity is unavailable")
    return AuthenticatedGo2ActionStateAdapter(
        command_verifier=EnvelopeAuthorityVerifier(
            keys, expected_producer_id=producer_id
        ),
        completion_verifier=PhysicalCompletionAuthorityVerifier(
            keys,
            max_age_s=terminal_max_age_s,
            max_future_skew_s=terminal_future_skew_s,
        ),
        max_correlations=max_correlations,
    )


__all__ = [
    "ACTION_STATE_EVIDENCE_CONTRACT",
    "ACTION_STATE_SOURCE",
    "ACTION_STATE_TOPIC",
    "AuthenticatedGo2ActionStateAdapter",
    "BRIDGE_STATUS_TOPIC",
    "GO2_BRIDGE_TOPIC",
    "build_authenticated_adapter_from_env",
    "command_binding_for_envelope",
    "signed_envelope_sha256",
]
