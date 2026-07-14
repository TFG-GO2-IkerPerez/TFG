"""Production ROS2 consumer for audited Go2 high-level command envelopes."""

from __future__ import annotations

from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import threading
import time
from typing import Callable, Iterator
from uuid import uuid4

from go2_bridge.authority import (
    AuthorityKey,
    EnvelopeAuthorityVerifier,
    LiveSafetyAuthorityVerifier,
    PhysicalCompletionAuthoritySigner,
    TelemetryAuthorityVerifier,
    load_authority_key_from_env,
    load_authority_keyring_from_env,
    load_authority_producer_id,
    validate_command_set_approval,
)
from go2_bridge.physical_completion import (
    AuthenticatedOdometryCompletion,
    load_physical_completion_policy,
)
from go2_bridge.envelope_translator import (
    GO2_BRIDGE_TOPIC,
    AbstractBridgePublisher,
    DryRunBridge,
    EnvelopeTranslator,
    ScanStep,
    SPORT_STOPMOVE_API_ID,
    SPORT_STOPMOVE_API_NAME,
    UnimplementedBridgePublisher,
    VendorCommand,
    has_scan_metadata,
    plan_bounded_move_steps,
    plan_scan_segments,
)
from go2_bridge.operator_authorization import OperatorAuthorizationVerifier
from go2_bridge.sdk2_publisher import (
    SDK2_API_IDS,
    Sdk2BridgePublisher,
    Sdk2ConnectionConfig,
    validate_sdk2_command,
)


STATUS_TOPIC = "/tfg/go2/command_bridge/status"
AUDIT_TOPIC = "/tfg/go2/command_bridge/audit"
MOTION_SAFETY_STATE_TOPIC = "/tfg/go2/motion_safety_state"
TELEMETRY_STATUS_TOPIC = "/tfg/go2/telemetry_status"
MAX_COMMAND_MESSAGE_BYTES = 256 * 1024
MAX_SAFETY_MESSAGE_BYTES = 256 * 1024
MAX_PRIORITY_STOP_CALL_THREADS = 4
SIGNED_TERMINAL_STATES = frozenset(
    {
        "completed",
        "execution_error",
        "canceled_by_stop",
        "canceled_by_shutdown",
        "interrupted_by_stop",
        "priority_stop_dispatched",
        "priority_stop_failed",
        "stop_executed",
        "stop_failed",
    }
)
DEFAULT_QUEUE_SIZE = 32
MAX_REPLAY_IDENTITIES = 4096
MAX_REPLAY_FILE_BYTES = 1024 * 1024
DEFAULT_APPROVAL_REPO_ROOT = Path(__file__).resolve().parents[5]
REPLAY_STATE_SCHEMA = "tfg.go2.command-replay-state.v1"
REPLAY_HASH_DOMAIN = b"tfg.go2.command-replay.v1\0"
COMPLETION_SEQUENCE_SCHEMA = "tfg.go2.completion-sequence.v1"
TELEMETRY_REPLAY_STATE_SCHEMA = "tfg.go2.telemetry-replay-state.v1"
ACTUATING_TARGET_PROFILES = {
    "HARDWARE_MICRO_LAB": "micro_lab",
    "HARDWARE_MAPPED_LAB": "mapped_lab",
    "HARDWARE_FULL_LAB": "full_lab",
}
BRIDGE_GATE_REPORT_SCHEMA = "tfg.go2.gate-report.v2"
TRACKED_WORKTREE_DIGEST_FORMAT = "tfg.go2.tracked-worktree.v1"
ADAPTER_CONTRACT_VERSION = "2026.06.go2-real-adapter-contract-v4"
DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[5]
DEFAULT_ADAPTER_CONTRACT_PATH = (
    DEFAULT_REPO_ROOT / "config" / "lab" / "go2_real_adapter_contract.json"
)
DEFAULT_ACTION_ALLOWLIST_PATH = (
    DEFAULT_REPO_ROOT / "config" / "go2" / "action_allowlist.yaml"
)
DEFAULT_VAR_ROOT = DEFAULT_REPO_ROOT / "var"
DEFAULT_REPLAY_STATE_PATH = (
    DEFAULT_VAR_ROOT / "go2_command_bridge" / "replay_state.json"
)
DEFAULT_COMPLETION_SEQUENCE_PATH = (
    DEFAULT_VAR_ROOT / "go2_command_bridge" / "completion_sequence.json"
)
DEFAULT_TELEMETRY_REPLAY_STATE_PATH = (
    DEFAULT_VAR_ROOT / "go2_command_bridge" / "telemetry_replay_state.json"
)


def _require_persistent_state_schema(value: object) -> str:
    if value not in {COMPLETION_SEQUENCE_SCHEMA, TELEMETRY_REPLAY_STATE_SCHEMA}:
        raise ReplayStateError("Persistent sequence schema is invalid.")
    return str(value)


STRICT_STOP_ENVELOPE_FIELDS = frozenset(
    {
        "schema",
        "timestamp",
        "command_id",
        "mode",
        "category",
        "action",
        "target",
        "parameters",
        "transport",
        "topic",
        "msg_type",
        "armed_flags",
        "vendor_routing",
    }
)
STRICT_STOP_ROUTING_FIELDS = frozenset(
    {
        "command_set",
        "api_name",
        "api_id",
        "verify_on_robot",
        "profile",
        "is_stop",
        "requires_confirmation",
        "physical_send",
        "deduplicated",
        "rationale",
    }
)
STRICT_STOP_PROFILES = frozenset({"safe_lab", "micro_lab", "mapped_lab", "full_lab"})
STRICT_STOP_RATIONALE = "Parada enrutada a StopMove (nunca Move(0,0,0))."
OPERATOR_AUTHORIZATION_REJECTION = (
    "Operator authorization invalid or unavailable; Move rejected."
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_timestamp(value: object) -> datetime:
    text = str(value or "").strip()
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError("timestamp ausente o invalido.") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamp debe incluir zona horaria.")
    return parsed.astimezone(timezone.utc)


def validate_strict_stopmove_envelope(envelope: dict[str, object]) -> None:
    """Keep the unsigned StopMove exception exact, inert, and unambiguous."""

    if set(envelope) != STRICT_STOP_ENVELOPE_FIELDS:
        missing = sorted(STRICT_STOP_ENVELOPE_FIELDS - set(envelope))
        unknown = sorted(set(envelope) - STRICT_STOP_ENVELOPE_FIELDS)
        raise ValueError(
            "Envelope StopMove estricto invalido; "
            f"missing={missing}, unknown={unknown}."
        )
    _parse_timestamp(envelope.get("timestamp"))
    command_id = str(envelope.get("command_id") or "")
    if (
        not command_id
        or len(command_id) > 128
        or any(
            char
            not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_.:"
            for char in command_id
        )
    ):
        raise ValueError("Envelope StopMove estricto tiene command_id invalido.")
    expected_values = {
        "schema": "tfg.go2.real_command.v1",
        "mode": "hardware",
        "category": "safety",
        "action": "stop",
        "target": "system",
        "transport": "ros2_topic",
        "topic": GO2_BRIDGE_TOPIC,
        "msg_type": "std_msgs/msg/String",
    }
    for field_name, expected in expected_values.items():
        if envelope.get(field_name) != expected:
            raise ValueError(
                f"Envelope StopMove estricto exige {field_name}={expected!r}."
            )
    if envelope.get("parameters") != {"zero_motion": True, "clear_queue": True}:
        raise ValueError("Envelope StopMove estricto tiene parametros no canonicos.")
    flags = envelope.get("armed_flags")
    if (
        not isinstance(flags, dict)
        or set(flags)
        != {
            "motion",
            "navigation",
            "arm",
            "full",
        }
        or any(not isinstance(value, bool) for value in flags.values())
    ):
        raise ValueError("Envelope StopMove estricto tiene armed_flags invalidos.")
    routing = envelope.get("vendor_routing")
    if not isinstance(routing, dict) or set(routing) != STRICT_STOP_ROUTING_FIELDS:
        raise ValueError("Envelope StopMove estricto tiene vendor_routing invalido.")
    if routing.get("command_set") != "go2_sport_mode_2026_06":
        raise ValueError("Envelope StopMove estricto tiene command_set inesperado.")
    api_id = routing.get("api_id")
    if isinstance(api_id, bool) or api_id != SPORT_STOPMOVE_API_ID:
        raise ValueError("Envelope StopMove estricto exige api_id=1003.")
    if (
        routing.get("api_name") != SPORT_STOPMOVE_API_NAME
        or routing.get("is_stop") is not True
        or routing.get("requires_confirmation") is not False
        or routing.get("physical_send") is not True
        or routing.get("deduplicated") is not False
        or routing.get("rationale") != STRICT_STOP_RATIONALE
    ):
        raise ValueError(
            "Envelope StopMove estricto no representa una parada canonica."
        )
    if not isinstance(routing.get("verify_on_robot"), bool):
        raise ValueError("Envelope StopMove estricto exige verify_on_robot booleano.")
    if routing.get("profile") not in STRICT_STOP_PROFILES:
        raise ValueError("Envelope StopMove estricto tiene profile desconocido.")


def _completion_command_binding(item: "CommandWorkItem") -> dict[str, object]:
    envelope = item.authority_envelope
    if not isinstance(envelope, dict):
        raise RuntimeError("Terminal status has no retained command envelope.")
    try:
        canonical = json.dumps(
            envelope,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("ascii")
    except (TypeError, ValueError) as exc:
        raise RuntimeError("Command envelope cannot be bound to completion.") from exc
    routing = envelope.get("vendor_routing")
    routing_payload = routing if isinstance(routing, dict) else {}
    return {
        "command_id": item.command_id,
        "api_name": item.command.api_name,
        "api_id": item.command.api_id,
        "is_stop": item.command.is_stop,
        "target_profile": routing_payload.get("profile"),
        "command_set": routing_payload.get("command_set"),
        "envelope_sha256": hashlib.sha256(canonical).hexdigest(),
    }


def build_authenticated_terminal_status(
    payload: dict[str, object],
    *,
    signer: PhysicalCompletionAuthoritySigner,
    sequence: int,
    generated_at_ns: int | None = None,
) -> dict[str, object]:
    """Normalize one executor event into the strict signed terminal contract."""

    state = str(payload.get("state") or "")
    if state not in SIGNED_TERMINAL_STATES:
        raise ValueError("Only reviewed terminal bridge states may be signed.")
    command_id = str(payload.get("command_id") or "").strip()
    api_name = str(payload.get("api_name") or "").strip()
    is_stop = payload.get("is_stop")
    if not command_id or not api_name or not isinstance(is_stop, bool):
        raise ValueError("Terminal bridge status lacks command identity.")
    timestamp_ns = time.time_ns() if generated_at_ns is None else generated_at_ns
    if (
        isinstance(timestamp_ns, bool)
        or not isinstance(timestamp_ns, int)
        or timestamp_ns < 1
    ):
        raise ValueError("Terminal bridge timestamp must be a positive integer.")
    evidence = {
        key: value
        for key, value in payload.items()
        if key
        not in {
            "schema",
            "command_id",
            "state",
            "api_name",
            "is_stop",
            "authority",
        }
    }
    unsigned = {
        "schema": "tfg.go2.command_bridge.status.v1",
        "command_id": command_id,
        "generated_at_ns": timestamp_ns,
        "state": state,
        "api_name": api_name,
        "is_stop": is_stop,
        "evidence": evidence or {"result": state},
    }
    return signer.sign(unsigned, sequence=sequence)


class ReplayStateError(RuntimeError):
    """Persistent replay state is absent, corrupt, or unsafe to update."""


class TerminalAttestationError(RuntimeError):
    """A required SDK2 terminal status could not be authenticated/published."""


class PersistentReplayCache:
    """Cross-process replay cache containing only domain-separated SHA-256 ids."""

    def __init__(
        self,
        path: Path,
        *,
        var_root: Path = DEFAULT_VAR_ROOT,
        retention_s: float,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if not math.isfinite(retention_s) or retention_s <= 0.0:
            raise ReplayStateError("Replay retention must be finite and positive.")
        self.retention_s = float(retention_s)
        self._clock = clock or time.time
        self.path = self._resolve_path(path, var_root=var_root)
        self.lock_path = self.path.with_name(f".{self.path.name}.lock")
        self._entries: dict[tuple[str, str], float] = {}
        self._prepare_parent()
        with self._locked():
            entries, pruned = self._read_unlocked(now=self._clock())
            self._entries = entries
            if pruned:
                self._write_unlocked(entries)

    @staticmethod
    def _resolve_path(path: Path, *, var_root: Path) -> Path:
        root = var_root.expanduser().resolve()
        candidate = path.expanduser()
        if not candidate.is_absolute():
            candidate = root / candidate
        cursor = Path(candidate.anchor)
        for part in candidate.parts[1:]:
            cursor = cursor / part
            if cursor.exists() and cursor.is_symlink():
                raise ReplayStateError("Replay state path must not traverse symlinks.")
        resolved = candidate.resolve(strict=False)
        try:
            resolved.relative_to(root)
        except ValueError as exc:
            raise ReplayStateError(
                f"Replay state path must remain below private var root {root}."
            ) from exc
        return resolved

    def _prepare_parent(self) -> None:
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            details = self.path.parent.stat(follow_symlinks=False)
        except OSError as exc:
            raise ReplayStateError(
                "Replay state directory is not safely usable."
            ) from exc
        if not stat.S_ISDIR(details.st_mode) or details.st_uid != os.geteuid():
            raise ReplayStateError(
                "Replay state directory must be owned by the current user."
            )
        if stat.S_IMODE(details.st_mode) & 0o077:
            raise ReplayStateError("Replay state directory permissions must be 0700.")

    @contextmanager
    def _locked(self) -> Iterator[None]:
        flags = (
            os.O_RDWR
            | os.O_CREAT
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_NOFOLLOW", 0)
        )
        try:
            descriptor = os.open(self.lock_path, flags, 0o600)
        except OSError as exc:
            raise ReplayStateError("Replay lock file is not safely openable.") from exc
        try:
            details = os.fstat(descriptor)
            if (
                not stat.S_ISREG(details.st_mode)
                or details.st_uid != os.geteuid()
                or stat.S_IMODE(details.st_mode) != 0o600
            ):
                raise ReplayStateError(
                    "Replay lock must be a same-UID regular file with mode 0600."
                )
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            yield
        except OSError as exc:
            raise ReplayStateError("Replay state lock failed.") from exc
        finally:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_UN)
            finally:
                os.close(descriptor)

    @staticmethod
    def _canonical_bytes(entries: dict[tuple[str, str], float]) -> bytes:
        payload = {
            "schema": REPLAY_STATE_SCHEMA,
            "entries": [
                {"kind": kind, "digest": digest, "expires_at": expires_at}
                for (kind, digest), expires_at in sorted(entries.items())
            ],
        }
        return (
            json.dumps(
                payload,
                ensure_ascii=True,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            )
            + "\n"
        ).encode("ascii")

    def _read_unlocked(
        self, *, now: float
    ) -> tuple[dict[tuple[str, str], float], bool]:
        if not self.path.exists():
            return {}, False
        if self.path.is_symlink():
            raise ReplayStateError("Replay state file must not be a symlink.")
        flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            descriptor = os.open(self.path, flags)
        except OSError as exc:
            raise ReplayStateError("Replay state file is not safely readable.") from exc
        try:
            details = os.fstat(descriptor)
            if (
                not stat.S_ISREG(details.st_mode)
                or details.st_uid != os.geteuid()
                or stat.S_IMODE(details.st_mode) != 0o600
            ):
                raise ReplayStateError(
                    "Replay state must be a same-UID regular file with mode 0600."
                )
            if details.st_size > MAX_REPLAY_FILE_BYTES:
                raise ReplayStateError("Replay state file is unexpectedly large.")
            with os.fdopen(descriptor, "rb", closefd=False) as handle:
                raw = handle.read(MAX_REPLAY_FILE_BYTES + 1)
        finally:
            os.close(descriptor)
        if len(raw) > MAX_REPLAY_FILE_BYTES:
            raise ReplayStateError("Replay state file is unexpectedly large.")
        try:
            payload = json.loads(raw.decode("ascii"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ReplayStateError("Replay state is corrupt or not JSON.") from exc
        if (
            not isinstance(payload, dict)
            or set(payload) != {"schema", "entries"}
            or payload.get("schema") != REPLAY_STATE_SCHEMA
            or raw != self._canonical_bytes_from_payload(payload)
        ):
            raise ReplayStateError(
                "Replay state structure or canonical bytes are invalid."
            )
        raw_entries = payload.get("entries")
        if (
            not isinstance(raw_entries, list)
            or len(raw_entries) > 2 * MAX_REPLAY_IDENTITIES
        ):
            raise ReplayStateError("Replay state entry count is invalid.")
        entries: dict[tuple[str, str], float] = {}
        pruned = False
        counts = {"command_id": 0, "nonce": 0}
        for item in raw_entries:
            if not isinstance(item, dict) or set(item) != {
                "kind",
                "digest",
                "expires_at",
            }:
                raise ReplayStateError("Replay state entry structure is invalid.")
            kind = item.get("kind")
            digest = item.get("digest")
            expires_at = item.get("expires_at")
            if kind not in counts:
                raise ReplayStateError("Replay state entry kind is invalid.")
            if (
                not isinstance(digest, str)
                or len(digest) != 64
                or any(char not in "0123456789abcdef" for char in digest)
            ):
                raise ReplayStateError("Replay state digest is invalid.")
            if isinstance(expires_at, bool) or not isinstance(expires_at, (int, float)):
                raise ReplayStateError("Replay state expiry is invalid.")
            expiry = float(expires_at)
            if not math.isfinite(expiry):
                raise ReplayStateError("Replay state expiry must be finite.")
            key = (kind, digest)
            if key in entries:
                raise ReplayStateError("Replay state contains duplicate entries.")
            if expiry <= now:
                pruned = True
                continue
            counts[kind] += 1
            if counts[kind] > MAX_REPLAY_IDENTITIES:
                raise ReplayStateError(
                    "Replay state exceeds the bounded identity cache."
                )
            entries[key] = expiry
        return entries, pruned

    @staticmethod
    def _canonical_bytes_from_payload(payload: dict[str, object]) -> bytes:
        try:
            return (
                json.dumps(
                    payload,
                    ensure_ascii=True,
                    sort_keys=True,
                    separators=(",", ":"),
                    allow_nan=False,
                )
                + "\n"
            ).encode("ascii")
        except (TypeError, ValueError) as exc:
            raise ReplayStateError("Replay state cannot be canonicalized.") from exc

    def _write_unlocked(self, entries: dict[tuple[str, str], float]) -> None:
        if self.path.is_symlink():
            raise ReplayStateError("Replay state file must not be a symlink.")
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{self.path.name}.", suffix=".tmp", dir=self.path.parent
        )
        temporary = Path(temporary_name)
        try:
            os.fchmod(descriptor, 0o600)
            with os.fdopen(descriptor, "wb", closefd=True) as handle:
                handle.write(self._canonical_bytes(entries))
                handle.flush()
                os.fsync(handle.fileno())
            descriptor = -1
            if self.path.exists() and self.path.is_symlink():
                raise ReplayStateError("Replay state file became a symlink.")
            os.replace(temporary, self.path)
            directory_fd = os.open(
                self.path.parent,
                os.O_RDONLY | getattr(os, "O_DIRECTORY", 0),
            )
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except OSError as exc:
            raise ReplayStateError("Replay state atomic update failed.") from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            temporary.unlink(missing_ok=True)

    @staticmethod
    def _digest(kind: str, value: str) -> str:
        return hashlib.sha256(
            REPLAY_HASH_DOMAIN + kind.encode("ascii") + b"\0" + value.encode("utf-8")
        ).hexdigest()

    def remember(self, command_id: str, nonce: str | None) -> None:
        now = float(self._clock())
        if not math.isfinite(now):
            raise ReplayStateError("Replay clock is not finite.")
        candidates = [("command_id", self._digest("command_id", command_id))]
        if nonce is not None:
            candidates.append(("nonce", self._digest("nonce", nonce)))
        with self._locked():
            entries, _pruned = self._read_unlocked(now=now)
            for kind, digest in candidates:
                if (kind, digest) in entries:
                    label = "command_id" if kind == "command_id" else "nonce"
                    raise ValueError(f"{label} duplicado en el bridge fisico.")
            counts = {
                kind: sum(1 for stored_kind, _digest in entries if stored_kind == kind)
                for kind in ("command_id", "nonce")
            }
            for kind, _digest in candidates:
                if counts[kind] >= MAX_REPLAY_IDENTITIES:
                    raise ReplayStateError(
                        "Replay cache lleno dentro de la ventana valida; Move rechazado."
                    )
                counts[kind] += 1
            expires_at = now + self.retention_s
            for key in candidates:
                entries[key] = expires_at
            self._write_unlocked(entries)
            self._entries = entries

    def status(self) -> dict[str, object]:
        return {
            "configured": True,
            "path": str(self.path),
            "entry_count": len(self._entries),
            "stores_secrets": False,
            "identity_storage": "domain_separated_sha256",
        }


class PersistentCompletionSequence:
    """Crash-safe monotonic counter used by signed status/replay boundaries."""

    def __init__(
        self,
        path: Path,
        *,
        var_root: Path = DEFAULT_VAR_ROOT,
        schema: str = COMPLETION_SEQUENCE_SCHEMA,
    ) -> None:
        self.schema = _require_persistent_state_schema(schema)
        root = var_root.expanduser().resolve()
        candidate = path.expanduser()
        if not candidate.is_absolute():
            candidate = root / candidate
        cursor = Path(candidate.anchor)
        for part in candidate.parts[1:]:
            cursor = cursor / part
            if cursor.exists() and cursor.is_symlink():
                raise ReplayStateError(
                    "Completion sequence path must not traverse symlinks."
                )
        self.path = candidate.resolve(strict=False)
        try:
            self.path.relative_to(root)
        except ValueError as exc:
            raise ReplayStateError(
                "Completion sequence path must remain below the private var root."
            ) from exc
        self.lock_path = self.path.with_name(f".{self.path.name}.lock")
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            metadata = self.path.parent.stat(follow_symlinks=False)
        except OSError as exc:
            raise ReplayStateError(
                "Completion sequence directory is not safely usable."
            ) from exc
        if (
            not stat.S_ISDIR(metadata.st_mode)
            or metadata.st_uid != os.geteuid()
            or stat.S_IMODE(metadata.st_mode) & 0o077
        ):
            raise ReplayStateError(
                "Completion sequence directory must be same-UID with mode 0700."
            )

    @contextmanager
    def _locked(self) -> Iterator[None]:
        flags = (
            os.O_RDWR
            | os.O_CREAT
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_NOFOLLOW", 0)
        )
        try:
            descriptor = os.open(self.lock_path, flags, 0o600)
        except OSError as exc:
            raise ReplayStateError(
                "Completion sequence lock is not safely openable."
            ) from exc
        try:
            metadata = os.fstat(descriptor)
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_uid != os.geteuid()
                or stat.S_IMODE(metadata.st_mode) != 0o600
            ):
                raise ReplayStateError(
                    "Completion sequence lock must be same-UID with mode 0600."
                )
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            yield
        except OSError as exc:
            raise ReplayStateError("Completion sequence lock failed.") from exc
        finally:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_UN)
            finally:
                os.close(descriptor)

    def _canonical_bytes(self, value: int) -> bytes:
        return (
            json.dumps(
                {"schema": self.schema, "sequence": value},
                ensure_ascii=True,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            )
            + "\n"
        ).encode("ascii")

    def _read(self) -> int:
        if not self.path.exists():
            return 0
        if self.path.is_symlink():
            raise ReplayStateError("Completion sequence file must not be a symlink.")
        flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            descriptor = os.open(self.path, flags)
        except OSError as exc:
            raise ReplayStateError(
                "Completion sequence file is not safely readable."
            ) from exc
        try:
            metadata = os.fstat(descriptor)
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_uid != os.geteuid()
                or stat.S_IMODE(metadata.st_mode) != 0o600
                or metadata.st_size > 256
            ):
                raise ReplayStateError("Completion sequence file metadata is invalid.")
            with os.fdopen(descriptor, "rb", closefd=False) as handle:
                raw = handle.read(257)
        finally:
            os.close(descriptor)
        try:
            payload = json.loads(raw.decode("ascii"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ReplayStateError("Completion sequence state is corrupt.") from exc
        value = payload.get("sequence") if isinstance(payload, dict) else None
        if (
            not isinstance(payload, dict)
            or set(payload) != {"schema", "sequence"}
            or payload.get("schema") != self.schema
            or isinstance(value, bool)
            or not isinstance(value, int)
            or value < 0
            or raw != self._canonical_bytes(value)
        ):
            raise ReplayStateError("Completion sequence state is invalid.")
        return value

    def _write(self, value: int) -> None:
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{self.path.name}.", suffix=".tmp", dir=self.path.parent
        )
        temporary = Path(temporary_name)
        try:
            os.fchmod(descriptor, 0o600)
            with os.fdopen(descriptor, "wb", closefd=True) as handle:
                handle.write(self._canonical_bytes(value))
                handle.flush()
                os.fsync(handle.fileno())
            descriptor = -1
            if self.path.exists() and self.path.is_symlink():
                raise ReplayStateError("Completion sequence file became a symlink.")
            os.replace(temporary, self.path)
            directory_fd = os.open(
                self.path.parent,
                os.O_RDONLY | getattr(os, "O_DIRECTORY", 0),
            )
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except OSError as exc:
            raise ReplayStateError("Completion sequence update failed.") from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            temporary.unlink(missing_ok=True)

    def next(self) -> int:
        with self._locked():
            current = self._read()
            if current >= (2**63 - 1):
                raise ReplayStateError("Completion sequence is exhausted.")
            value = current + 1
            self._write(value)
            return value

    def advance_to(self, value: int) -> None:
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or not 1 <= value <= (2**63 - 1)
        ):
            raise ReplayStateError("Persistent sequence value is invalid.")
        with self._locked():
            current = self._read()
            if value <= current:
                raise ReplayStateError("Persistent sequence replay was rejected.")
            self._write(value)


def _default_git_runner(arguments: list[str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(arguments, check=False, capture_output=True)


def _git_stdout(
    repo_root: Path,
    arguments: list[str],
    *,
    git_runner: Callable[[list[str]], object],
) -> bytes:
    command = ["git", "-C", str(repo_root), *arguments]
    try:
        completed = git_runner(command)
    except OSError as exc:
        raise RuntimeError("No se pudo consultar el repositorio Git actual.") from exc
    returncode = getattr(completed, "returncode", None)
    stdout = getattr(completed, "stdout", None)
    if returncode != 0 or not isinstance(stdout, bytes):
        raise RuntimeError("No se pudo consultar el repositorio Git actual.")
    return stdout


def _current_tracked_worktree_binding(
    *,
    repo_root: Path = DEFAULT_REPO_ROOT,
    git_runner: Callable[[list[str]], object] = _default_git_runner,
) -> dict[str, object]:
    commit_bytes = _git_stdout(
        repo_root,
        ["rev-parse", "HEAD"],
        git_runner=git_runner,
    ).strip()
    try:
        commit = commit_bytes.decode("ascii")
    except UnicodeDecodeError as exc:
        raise RuntimeError("El commit Git actual no es valido.") from exc
    if len(commit) != 40 or any(
        character not in "0123456789abcdef" for character in commit
    ):
        raise RuntimeError("El commit Git actual no es valido.")

    tracked_paths = _git_stdout(
        repo_root,
        ["ls-files", "-z"],
        git_runner=git_runner,
    )
    digest = hashlib.sha256()
    digest.update(f"{TRACKED_WORKTREE_DIGEST_FORMAT}\0".encode("ascii"))
    tracked_file_count = 0
    for raw_path in sorted(path for path in tracked_paths.split(b"\0") if path):
        relative_path = raw_path.decode("utf-8", errors="surrogateescape")
        path = repo_root / relative_path
        try:
            metadata = path.lstat()
            if stat.S_ISREG(metadata.st_mode):
                content = path.read_bytes()
                kind = b"file"
            elif stat.S_ISLNK(metadata.st_mode):
                content = os.readlink(path).encode("utf-8", errors="surrogateescape")
                kind = b"symlink"
            else:
                raise RuntimeError(
                    "Tipo de archivo rastreado no admitido para el informe presencial: "
                    f"{relative_path}"
                )
            after = path.lstat()
        except OSError as exc:
            raise RuntimeError(
                "No se pudo leer el archivo rastreado para el informe presencial: "
                f"{relative_path}"
            ) from exc
        if (
            metadata.st_mode,
            metadata.st_size,
            metadata.st_mtime_ns,
            metadata.st_ctime_ns,
        ) != (
            after.st_mode,
            after.st_size,
            after.st_mtime_ns,
            after.st_ctime_ns,
        ):
            raise RuntimeError(
                "Archivo rastreado modificado durante la validacion del informe: "
                f"{relative_path}"
            )
        digest.update(len(raw_path).to_bytes(8, "big"))
        digest.update(raw_path)
        digest.update(len(kind).to_bytes(1, "big"))
        digest.update(kind)
        digest.update((metadata.st_mode & 0o7777).to_bytes(4, "big"))
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
        tracked_file_count += 1

    return {
        "format": TRACKED_WORKTREE_DIGEST_FORMAT,
        "algorithm": "sha256",
        "commit": commit,
        "sha256": digest.hexdigest(),
        "tracked_file_count": tracked_file_count,
    }


def _validate_gate_report_source_binding(
    report: dict[str, object],
    *,
    repo_root: Path,
    git_runner: Callable[[list[str]], object],
) -> None:
    git = report.get("git")
    report_commit = git.get("commit") if isinstance(git, dict) else None
    binding = report.get("tracked_worktree")
    expected_fields = {
        "format",
        "algorithm",
        "commit",
        "sha256",
        "tracked_file_count",
    }
    if not isinstance(binding, dict) or set(binding) != expected_fields:
        raise RuntimeError(
            "Informe presencial actuante sin tracked_worktree v2 exacto."
        )
    digest = binding.get("sha256")
    tracked_file_count = binding.get("tracked_file_count")
    if (
        binding.get("format") != TRACKED_WORKTREE_DIGEST_FORMAT
        or binding.get("algorithm") != "sha256"
        or binding.get("commit") != report_commit
        or not isinstance(digest, str)
        or len(digest) != 64
        or any(character not in "0123456789abcdef" for character in digest)
        or isinstance(tracked_file_count, bool)
        or not isinstance(tracked_file_count, int)
        or tracked_file_count < 1
    ):
        raise RuntimeError(
            "Informe presencial actuante con tracked_worktree v2 invalido."
        )

    current_binding = _current_tracked_worktree_binding(
        repo_root=repo_root,
        git_runner=git_runner,
    )
    if current_binding["commit"] != report_commit:
        raise RuntimeError(
            "Informe presencial actuante no corresponde al commit actual."
        )
    if binding != current_binding:
        raise RuntimeError(
            "Informe presencial actuante no corresponde al worktree rastreado actual."
        )


def validate_gate_report(
    path: Path,
    *,
    target_mode: str,
    max_age_s: float = 900.0,
    now: datetime | None = None,
    contract_path: Path = DEFAULT_ADAPTER_CONTRACT_PATH,
    repo_root: Path = DEFAULT_REPO_ROOT,
    git_runner: Callable[[list[str]], object] = _default_git_runner,
) -> dict[str, object]:
    if not math.isfinite(max_age_s) or not 1.0 <= max_age_s <= 3600.0:
        raise ValueError("max_age_s del informe presencial debe estar en 1..3600.")
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Informe presencial no legible: {path}") from exc
    if not isinstance(report, dict):
        raise RuntimeError("Informe presencial debe ser un objeto JSON.")
    integrity = report.get("integrity")
    if not isinstance(integrity, dict):
        raise RuntimeError("Informe presencial sin bloque integrity v2.")
    canonical_payload = {
        key: value for key, value in report.items() if key != "integrity"
    }
    canonical_bytes = json.dumps(
        canonical_payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    canonical_digest = hashlib.sha256(canonical_bytes).hexdigest()
    try:
        contract = json.loads(contract_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(
            f"Contrato Go2 no legible para validar gates: {contract_path}"
        ) from exc
    if not isinstance(contract, dict):
        raise RuntimeError("Contrato Go2 debe ser un objeto JSON.")
    if contract.get("version") != ADAPTER_CONTRACT_VERSION:
        raise RuntimeError("Version de contrato Go2 inesperada.")
    profiles = contract.get("profiles")
    profile_contract = profiles.get(target_mode) if isinstance(profiles, dict) else None
    if not isinstance(profile_contract, dict):
        raise RuntimeError(f"Perfil {target_mode} ausente del contrato Go2.")
    if profile_contract.get("canonical_target_profile") != target_mode:
        raise RuntimeError("Perfil Go2 incoherente con su nombre canonico.")
    if profile_contract.get("actuating") is not True:
        raise RuntimeError(
            "El bridge SDK2 exige un perfil actuante en el contrato Go2."
        )
    required_gate_ids = profile_contract.get("required_runtime_gates")
    if (
        not isinstance(required_gate_ids, list)
        or not required_gate_ids
        or any(
            not isinstance(gate_id, str) or not gate_id for gate_id in required_gate_ids
        )
        or len(required_gate_ids) != len(set(required_gate_ids))
    ):
        raise RuntimeError("Contrato Go2 sin required_runtime_gates valido y unico.")
    known_gate_ids = {
        item.get("id")
        for item in contract.get("activation_gates", [])
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }
    if not set(required_gate_ids) <= known_gate_ids:
        raise RuntimeError("Contrato Go2 referencia gates desconocidos.")

    report_profile = report.get("profile")
    report_required_ids = (
        report_profile.get("required_gate_ids")
        if isinstance(report_profile, dict)
        else None
    )
    report_actuating = (
        report_profile.get("actuating") if isinstance(report_profile, dict) else None
    )
    report_gates = report.get("gates")
    gates_by_id: dict[str, dict[str, object]] = {}
    duplicate_gate_ids: set[str] = set()
    malformed_gate_count = 0
    if isinstance(report_gates, list):
        for item in report_gates:
            if not isinstance(item, dict):
                malformed_gate_count += 1
                continue
            gate_id = item.get("id")
            if not isinstance(gate_id, str) or not gate_id:
                malformed_gate_count += 1
                continue
            if gate_id in gates_by_id:
                duplicate_gate_ids.add(gate_id)
            gates_by_id[gate_id] = item
    else:
        malformed_gate_count += 1
    unknown_gate_ids = set(gates_by_id) - known_gate_ids
    gate_statuses_pass = all(
        gates_by_id.get(gate_id, {}).get("status") == "PASS"
        and gates_by_id.get(gate_id, {}).get("evidence_exists") is True
        and gates_by_id.get(gate_id, {}).get("fresh") is True
        for gate_id in required_gate_ids
    )
    generated_at = _parse_timestamp(report.get("generated_at"))
    age_s = ((now or datetime.now(timezone.utc)) - generated_at).total_seconds()
    if report.get("canonical_target_profile") != target_mode:
        raise RuntimeError(
            "El perfil del informe presencial no coincide con el perfil actuante."
        )
    if not -5.0 <= age_s <= max_age_s:
        raise RuntimeError(
            f"El informe presencial esta caducado o fechado en el futuro; age_s={age_s:.1f}."
        )
    freshness = report.get("freshness")
    git = report.get("git")
    git_commit = git.get("commit") if isinstance(git, dict) else None
    checks = {
        "schema": report.get("schema") == BRIDGE_GATE_REPORT_SCHEMA,
        "status": report.get("status") == "complete",
        "complete": report.get("complete") is True,
        "profile": report.get("canonical_target_profile") == target_mode,
        "profile_actuating": report_actuating is True,
        "required_gate_ids": report_required_ids == required_gate_ids,
        "well_formed_gates": malformed_gate_count == 0,
        "known_gate_ids": not unknown_gate_ids,
        "no_duplicate_gates": not duplicate_gate_ids,
        "required_gate_statuses": gate_statuses_pass,
        "global_gates": report.get("all_required_global_gates_passed") is True,
        "profile_gates": report.get("all_required_profile_gates_passed") is True,
        "all_pass": report.get("all_required_evidence_passed") is True,
        "review_ready": report.get("ready_for_adapter_implementation_review") is True,
        "non_actuating_report": report.get("activation_effect") == "none",
        "publish_was_disabled": report.get("control_publish_remains_disabled") is True,
        "fresh": -5.0 <= age_s <= max_age_s,
        "freshness": (
            isinstance(freshness, dict)
            and freshness.get("is_fresh") is True
            and freshness.get("required_records_fresh") is True
        ),
        "git_commit": (
            isinstance(git_commit, str)
            and len(git_commit) == 40
            and all(char in "0123456789abcdef" for char in git_commit)
        ),
        "integrity_algorithm": integrity.get("algorithm") == "sha256",
        "integrity_digest": integrity.get("canonical_payload_sha256")
        == canonical_digest,
        "integrity_git": integrity.get("git_commit_present") is True,
        "integrity_freshness": integrity.get("timestamps_fresh") is True,
    }
    failed = [name for name, passed in checks.items() if not passed]
    if failed:
        raise RuntimeError(f"Informe presencial no apto: {failed}; age_s={age_s:.1f}.")
    _validate_gate_report_source_binding(
        report,
        repo_root=repo_root,
        git_runner=git_runner,
    )
    return report


@dataclass(frozen=True)
class BridgeRuntimeConfig:
    backend: str = "dry_run"
    armed: bool = False
    sdk2_domain_id: int | None = None
    sdk2_interface: str | None = None
    sdk2_timeout_s: float = 2.0
    queue_size: int = DEFAULT_QUEUE_SIZE
    target_mode: str = "SIMULATION"
    expected_profile: str | None = None
    gate_report_path: Path | None = None
    command_max_age_s: float = 10.0
    command_future_skew_s: float = 1.0
    safety_state_max_age_s: float = 1.0
    authority_keys: tuple[AuthorityKey, ...] = ()
    authority_signing_key: AuthorityKey | None = None
    authority_producer_id: str | None = None
    authority_error: str | None = None
    command_set_approval_path: Path | None = None
    action_allowlist_path: Path = DEFAULT_ACTION_ALLOWLIST_PATH
    replay_state_path: Path | None = None
    completion_sequence_path: Path | None = None
    telemetry_replay_state_path: Path | None = None
    physical_completion_calibration_path: Path | None = None

    @classmethod
    def from_env(cls) -> "BridgeRuntimeConfig":
        backend = os.getenv("TFG_GO2_BRIDGE_BACKEND", "dry_run").strip().lower()
        if backend not in {"dry_run", "unimplemented", "sdk2"}:
            raise ValueError(f"Unsupported TFG_GO2_BRIDGE_BACKEND={backend!r}.")
        armed = os.getenv("TFG_GO2_BRIDGE_ARMED", "0").strip() == "1"
        domain_raw = os.getenv("TFG_GO2_SDK2_DOMAIN_ID", "").strip()
        interface = os.getenv("TFG_GO2_SDK2_INTERFACE", "").strip() or None
        timeout_s = float(os.getenv("TFG_GO2_SDK2_TIMEOUT_S", "2.0"))
        target_mode = os.getenv("TFG_TARGET_MODE", "SIMULATION").strip().upper()
        gate_report_raw = os.getenv("TFG_GO2_GATE_REPORT_PATH", "").strip()
        command_max_age_s = float(os.getenv("TFG_GO2_BRIDGE_COMMAND_MAX_AGE_S", "10.0"))
        command_future_skew_s = float(
            os.getenv("TFG_GO2_BRIDGE_COMMAND_FUTURE_SKEW_S", "1.0")
        )
        safety_state_max_age_s = float(
            os.getenv("TFG_GO2_BRIDGE_SAFETY_MAX_AGE_S", "1.0")
        )
        approval_raw = os.getenv("TFG_GO2_COMMAND_SET_APPROVAL_PATH", "").strip()
        allowlist_raw = os.getenv("TFG_GO2_ACTION_ALLOWLIST_PATH", "").strip()
        replay_state_raw = os.getenv("TFG_GO2_BRIDGE_REPLAY_STATE_PATH", "").strip()
        completion_sequence_raw = os.getenv(
            "TFG_GO2_COMPLETION_SEQUENCE_PATH", ""
        ).strip()
        telemetry_replay_raw = os.getenv(
            "TFG_GO2_TELEMETRY_REPLAY_STATE_PATH", ""
        ).strip()
        completion_calibration_raw = os.getenv(
            "TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_PATH", ""
        ).strip()
        queue_size = int(
            os.getenv("TFG_GO2_BRIDGE_QUEUE_SIZE", str(DEFAULT_QUEUE_SIZE))
        )
        if not 1 <= queue_size <= 256:
            raise ValueError("TFG_GO2_BRIDGE_QUEUE_SIZE must be in 1..256.")
        domain_id = int(domain_raw) if domain_raw else None
        expected_profile = ACTUATING_TARGET_PROFILES.get(target_mode)
        gate_report_path = (
            Path(gate_report_raw).expanduser().resolve() if gate_report_raw else None
        )
        command_set_approval_path = (
            Path(approval_raw).expanduser().resolve() if approval_raw else None
        )
        action_allowlist_path = (
            Path(allowlist_raw).expanduser().resolve()
            if allowlist_raw
            else DEFAULT_ACTION_ALLOWLIST_PATH
        )
        replay_state_path = (
            Path(replay_state_raw).expanduser()
            if replay_state_raw
            else DEFAULT_REPLAY_STATE_PATH
        )
        completion_sequence_path = (
            Path(completion_sequence_raw).expanduser()
            if completion_sequence_raw
            else DEFAULT_COMPLETION_SEQUENCE_PATH
        )
        telemetry_replay_state_path = (
            Path(telemetry_replay_raw).expanduser()
            if telemetry_replay_raw
            else DEFAULT_TELEMETRY_REPLAY_STATE_PATH
        )
        physical_completion_calibration_path = (
            Path(completion_calibration_raw).expanduser().resolve()
            if completion_calibration_raw
            else None
        )
        authority_keys: tuple[AuthorityKey, ...] = ()
        authority_signing_key: AuthorityKey | None = None
        authority_producer_id: str | None = None
        authority_error: str | None = None
        if backend == "sdk2":
            if not armed:
                raise RuntimeError(
                    "SDK2 backend requires explicit TFG_GO2_BRIDGE_ARMED=1."
                )
            if domain_id is None or interface is None:
                raise RuntimeError(
                    "SDK2 backend requires explicit TFG_GO2_SDK2_DOMAIN_ID and "
                    "TFG_GO2_SDK2_INTERFACE."
                )
            if expected_profile is None:
                raise RuntimeError(
                    "SDK2 backend requires an actuating TFG_TARGET_MODE: "
                    "HARDWARE_MICRO_LAB, HARDWARE_MAPPED_LAB or HARDWARE_FULL_LAB."
                )
            if gate_report_path is None:
                raise RuntimeError("SDK2 backend requires TFG_GO2_GATE_REPORT_PATH.")
            validate_gate_report(gate_report_path, target_mode=target_mode)
            if not 2.0 <= command_max_age_s <= 30.0:
                raise ValueError(
                    "TFG_GO2_BRIDGE_COMMAND_MAX_AGE_S must be in 2..30 seconds."
                )
            if not 0.0 <= command_future_skew_s <= 5.0:
                raise ValueError(
                    "TFG_GO2_BRIDGE_COMMAND_FUTURE_SKEW_S must be in 0..5 seconds."
                )
            if not 0.2 <= safety_state_max_age_s <= 2.0:
                raise ValueError(
                    "TFG_GO2_BRIDGE_SAFETY_MAX_AGE_S must be in 0.2..2.0 seconds."
                )
            try:
                authority_signing_key = load_authority_key_from_env(required=True)
                authority_keys = load_authority_keyring_from_env(required=True)
                authority_producer_id = load_authority_producer_id(required=True)
            except ValueError as exc:
                # Keep the node available for unsigned priority StopMove while all
                # non-stop SDK2 traffic remains fail-closed.
                authority_keys = ()
                authority_signing_key = None
                authority_producer_id = None
                authority_error = str(exc)
        return cls(
            backend=backend,
            armed=armed,
            sdk2_domain_id=domain_id,
            sdk2_interface=interface,
            sdk2_timeout_s=timeout_s,
            queue_size=queue_size,
            target_mode=target_mode,
            expected_profile=expected_profile,
            gate_report_path=gate_report_path,
            command_max_age_s=command_max_age_s,
            command_future_skew_s=command_future_skew_s,
            safety_state_max_age_s=safety_state_max_age_s,
            authority_keys=authority_keys,
            authority_signing_key=authority_signing_key,
            authority_producer_id=authority_producer_id,
            authority_error=authority_error,
            command_set_approval_path=command_set_approval_path,
            action_allowlist_path=action_allowlist_path,
            replay_state_path=(replay_state_path if backend == "sdk2" else None),
            completion_sequence_path=(
                completion_sequence_path if backend == "sdk2" else None
            ),
            telemetry_replay_state_path=(
                telemetry_replay_state_path if backend == "sdk2" else None
            ),
            physical_completion_calibration_path=(
                physical_completion_calibration_path if backend == "sdk2" else None
            ),
        )


def build_publisher(config: BridgeRuntimeConfig) -> AbstractBridgePublisher:
    if config.backend == "dry_run":
        return DryRunBridge()
    if config.backend == "unimplemented":
        return UnimplementedBridgePublisher()
    if config.sdk2_domain_id is None or config.sdk2_interface is None:
        raise RuntimeError("SDK2 interface/domain configuration is incomplete.")
    if (
        config.expected_profile is None
        or config.target_mode not in ACTUATING_TARGET_PROFILES
        or config.gate_report_path is None
    ):
        raise RuntimeError(
            "SDK2 publisher requires an actuating profile and a bound gate report."
        )
    validate_gate_report(config.gate_report_path, target_mode=config.target_mode)
    return Sdk2BridgePublisher.connect(
        config=Sdk2ConnectionConfig(
            domain_id=config.sdk2_domain_id,
            interface=config.sdk2_interface,
            timeout_s=config.sdk2_timeout_s,
        ),
        armed=config.armed,
        allowed_apis={"StopMove", "Move"},
    )


@dataclass
class CommandWorkItem:
    command_id: str
    command: VendorCommand
    steps: tuple[ScanStep, ...]
    completion: threading.Event | None = None
    completion_success: list[bool] | None = None
    authority_envelope: dict[str, object] | None = None
    interrupt: threading.Event = field(default_factory=threading.Event, repr=False)
    stop_epoch: int = 0
    movement_fence: int = 0


@dataclass(frozen=True)
class SubmissionResult:
    accepted: bool
    command_id: str | None = None
    error: str | None = None


class LiveSafetyLatch:
    """Authenticated live-safety latch; unauthenticated data can only block."""

    def __init__(
        self,
        *,
        max_age_s: float = 1.0,
        clock: Callable[[], float] | None = None,
        utc_clock: Callable[[], datetime] | None = None,
        authority_verifier: LiveSafetyAuthorityVerifier | None = None,
    ) -> None:
        self.max_age_s = float(max_age_s)
        self._clock = clock or time.monotonic
        self._utc_clock = utc_clock or (lambda: datetime.now(timezone.utc))
        self._authority_verifier = authority_verifier
        self._lock = threading.RLock()
        self._payload: dict[str, object] = {}
        self._received_at: float | None = None
        self._authenticated = False
        self._authority_identity: dict[str, object] | None = None
        self._highest_sequences: dict[tuple[str, str, str], int] = {}
        self._seen_nonces: dict[str, float] = {}
        self._last_error: str | None = None

    @staticmethod
    def _blocking_payload(
        payload: dict[str, object] | None, *, error: str
    ) -> dict[str, object]:
        blocked = dict(payload or {})
        reasons = blocked.get("blocking_reasons")
        normalized_reasons = (
            [str(reason) for reason in reasons] if isinstance(reasons, list) else []
        )
        if "motion_safety_state_unauthenticated" not in normalized_reasons:
            normalized_reasons.append("motion_safety_state_unauthenticated")
        blocked["movement_allowed"] = False
        blocked["navigation_allowed"] = False
        blocked["blocking_reasons"] = normalized_reasons
        blocked["navigation_blocking_reasons"] = list(normalized_reasons)
        blocked["bridge_authentication_error"] = error
        return blocked

    def _store_blocked(self, payload: dict[str, object] | None, *, error: str) -> None:
        with self._lock:
            self._payload = self._blocking_payload(payload, error=error)
            self._received_at = self._clock()
            self._authenticated = False
            self._authority_identity = None
            self._last_error = error

    def update_raw(self, raw_message: str) -> dict[str, object]:
        if len(raw_message.encode("utf-8")) > MAX_SAFETY_MESSAGE_BYTES:
            self._store_blocked(
                None,
                error="motion_safety_state supera el limite de bytes; allowance bloqueado.",
            )
            return self.status()
        try:
            payload = json.loads(raw_message)
        except json.JSONDecodeError:
            error = (
                "motion_safety_state JSON invalido; allowance bloqueado por la "
                "frontera HMAC de aplicacion."
            )
            self._store_blocked(None, error=error)
            return self.status()
        if not isinstance(payload, dict):
            error = "motion_safety_state no es objeto JSON; allowance bloqueado."
            self._store_blocked(None, error=error)
            return self.status()
        verifier = self._authority_verifier
        if verifier is None:
            error = (
                "Verificador HMAC de motion_safety_state no configurado; DDS Security "
                "no sustituye esta frontera y el payload solo puede bloquear."
            )
            self._store_blocked(payload, error=error)
            return self.status()
        try:
            identity = verifier.verify(payload)
            sequence = identity.get("sequence")
            nonce = identity.get("nonce")
            if not isinstance(sequence, int) or isinstance(sequence, bool):
                raise RuntimeError("Secuencia HMAC de motion_safety_state invalida.")
            if not isinstance(nonce, str):
                raise RuntimeError("Nonce HMAC de motion_safety_state invalido.")
            identity_key = (
                str(identity.get("producer_id")),
                str(identity.get("key_id")),
                str(identity.get("key_version")),
            )
            now = self._clock()
            with self._lock:
                self._seen_nonces = {
                    value: expires_at
                    for value, expires_at in self._seen_nonces.items()
                    if expires_at > now
                }
                previous = self._highest_sequences.get(identity_key, 0)
                if sequence <= previous:
                    raise RuntimeError(
                        "Secuencia HMAC de motion_safety_state no es monotona."
                    )
                if nonce in self._seen_nonces:
                    raise RuntimeError("Nonce HMAC de motion_safety_state repetido.")
                self._highest_sequences[identity_key] = sequence
                self._seen_nonces[nonce] = now + max(2.0, self.max_age_s * 2.0)
                self._payload = dict(payload)
                self._received_at = now
                self._authenticated = True
                self._authority_identity = dict(identity)
                self._last_error = None
        except (TypeError, ValueError, RuntimeError) as exc:
            error = (
                "motion_safety_state sin autoridad HMAC valida; payload solo bloqueante: "
                f"{exc}"
            )
            self._store_blocked(payload, error=error)
        return self.status()

    def status(self) -> dict[str, object]:
        with self._lock:
            identity = dict(self._authority_identity or {})
            return {
                "boundary": "application_hmac_v1",
                "dds_security_relied_on": False,
                "verifier_configured": self._authority_verifier is not None,
                "last_payload_authenticated": self._authenticated,
                "last_sequence": identity.get("sequence"),
                "last_error": self._last_error,
            }

    def require_movement(self, *, target_mode: str) -> dict[str, object]:
        with self._lock:
            payload = dict(self._payload)
            received_at = self._received_at
            authenticated = self._authenticated
            authority_identity = dict(self._authority_identity or {})
        if received_at is None:
            raise RuntimeError("Falta motion_safety_state vivo en el bridge fisico.")
        receive_age_s = max(0.0, self._clock() - received_at)
        if receive_age_s > self.max_age_s:
            raise RuntimeError(
                "motion_safety_state obsoleto en bridge: "
                f"receive_age_s={receive_age_s:.3f}."
            )
        source_age_s = (
            self._utc_clock() - _parse_timestamp(payload.get("updated_at"))
        ).total_seconds()
        if not -1.0 <= source_age_s <= self.max_age_s:
            raise RuntimeError(
                "motion_safety_state tiene timestamp obsoleto o futuro: "
                f"source_age_s={source_age_s:.3f}."
            )
        if payload.get("schema") != "tfg.go2.live-motion-safety.v1":
            raise RuntimeError("Schema motion_safety_state inesperado en bridge.")
        if payload.get("target_mode") != target_mode:
            raise RuntimeError("motion_safety_state no coincide con TFG_TARGET_MODE.")
        if payload.get("movement_allowed") is not True:
            reasons = payload.get("blocking_reasons")
            raise RuntimeError(f"Movimiento bloqueado por estado vivo: {reasons}.")
        if not authenticated or self._authority_verifier is None:
            raise RuntimeError(
                "movement_allowed=true carece de autoridad HMAC valida; DDS Security "
                "no esta siendo usado como frontera de confianza."
            )
        try:
            verified_identity = self._authority_verifier.verify(payload)
        except (TypeError, ValueError) as exc:
            raise RuntimeError(
                f"Autoridad HMAC de motion_safety_state dejo de ser valida: {exc}"
            ) from exc
        if verified_identity != authority_identity:
            raise RuntimeError(
                "Identidad HMAC de motion_safety_state cambio dentro del latch."
            )
        reasons = payload.get("blocking_reasons")
        if not isinstance(reasons, list) or reasons:
            raise RuntimeError("motion_safety_state permitido pero inconsistente.")
        return {
            "age_s": max(receive_age_s, source_age_s),
            "receive_age_s": receive_age_s,
            "source_age_s": source_age_s,
            "payload": payload,
            "authority": authority_identity,
            "authentication_boundary": "application_hmac_v1",
        }


class BoundedCommandExecutor:
    """Single worker with bounded pending work and stop-first interruption."""

    def __init__(
        self,
        *,
        publisher: AbstractBridgePublisher,
        queue_size: int = DEFAULT_QUEUE_SIZE,
        event_callback: Callable[[dict[str, object]], None] | None = None,
        wait_fn: Callable[[threading.Event, float], bool] | None = None,
        movement_guard: Callable[[], object] | None = None,
        authority_guard: Callable[[CommandWorkItem], object] | None = None,
        physical_completion_begin: Callable[[CommandWorkItem], object] | None = None,
        physical_completion_wait: (
            Callable[[CommandWorkItem, object], dict[str, object]] | None
        ) = None,
        backend: str = "dry_run",
        priority_stop_wait_s: float = 1.0,
        priority_stop_timeout_s: float = 0.75,
        start_worker: bool = True,
    ) -> None:
        if queue_size < 1:
            raise ValueError("queue_size must be positive.")
        if not math.isfinite(priority_stop_wait_s) or priority_stop_wait_s <= 0.0:
            raise ValueError("priority_stop_wait_s must be finite and positive.")
        if not math.isfinite(priority_stop_timeout_s) or priority_stop_timeout_s <= 0.0:
            raise ValueError("priority_stop_timeout_s must be finite and positive.")
        self.publisher = publisher
        self.queue_size = queue_size
        self._event_callback = event_callback or (lambda _event: None)
        self._wait_fn = wait_fn or (lambda event, seconds: event.wait(seconds))
        self._movement_guard = movement_guard
        self._authority_guard = authority_guard
        self._physical_completion_begin = physical_completion_begin
        self._physical_completion_wait = physical_completion_wait
        self._backend = backend
        self._priority_stop_wait_s = float(priority_stop_wait_s)
        self._priority_stop_timeout_s = float(priority_stop_timeout_s)
        self._pending: deque[CommandWorkItem] = deque()
        self._condition = threading.Condition()
        self._active_item: CommandWorkItem | None = None
        self._stop_epoch = 0
        self._stop_completed_epoch = 0
        self._movement_publish_sequence = 0
        self._movement_publishes_inflight: set[int] = set()
        self._priority_stop_pending_limit = max(4, min(queue_size, 64))
        self._priority_stop_items: deque[CommandWorkItem] = deque()
        self._priority_stop_inflight = False
        self._priority_stop_thread: threading.Thread | None = None
        self._priority_stop_call_threads: set[threading.Thread] = set()
        self._terminal_attestation_error: str | None = None
        self._closed = False
        self._worker: threading.Thread | None = None
        if start_worker:
            self._worker = threading.Thread(
                target=self._worker_loop,
                name="go2-command-bridge-worker",
                daemon=True,
            )
            self._worker.start()

    def submit(self, item: CommandWorkItem) -> int:
        priority_thread: threading.Thread | None = None
        dropped_items: list[CommandWorkItem] = []
        superseded_stop: CommandWorkItem | None = None
        with self._condition:
            if self._closed:
                raise RuntimeError("command executor is closed.")
            if (
                not item.command.is_stop
                and self._terminal_attestation_error is not None
            ):
                raise RuntimeError(
                    "SDK2 movement blocked after terminal attestation failure."
                )
            if item.command.is_stop:
                self._stop_epoch += 1
                item.stop_epoch = self._stop_epoch
                item.movement_fence = self._movement_publish_sequence
                if self._active_item is not None:
                    self._active_item.interrupt.set()
                dropped_items = list(self._pending)
                self._pending.clear()
                if self._worker is not None and self._worker.is_alive():
                    if (
                        len(self._priority_stop_items)
                        >= self._priority_stop_pending_limit
                    ):
                        superseded_stop = self._priority_stop_items.popleft()
                    self._priority_stop_items.append(item)
                    if not self._priority_stop_inflight:
                        self._priority_stop_inflight = True
                        priority_thread = threading.Thread(
                            target=self._priority_stop_loop,
                            name="go2-priority-stop",
                            daemon=True,
                        )
                        self._priority_stop_thread = priority_thread
                else:
                    self._pending.appendleft(item)
            else:
                if len(self._pending) >= self.queue_size:
                    raise RuntimeError("command queue is full.")
                item.stop_epoch = self._stop_epoch
                self._pending.append(item)
            depth = len(self._pending)
            self._emit(item, "queued", queue_depth=depth)
            self._condition.notify()
        if priority_thread is not None:
            priority_thread.start()
        if superseded_stop is not None:
            self._emit(
                superseded_stop,
                "priority_stop_superseded_by_newer_stop",
                replacement_command_id=item.command_id,
            )
            if superseded_stop.completion_success is not None:
                superseded_stop.completion_success.append(False)
            if superseded_stop.completion is not None:
                superseded_stop.completion.set()
        for dropped_item in dropped_items:
            self._emit_terminal_best_effort(
                dropped_item,
                "canceled_by_stop",
                stop_command_id=item.command_id,
            )
            if dropped_item.completion_success is not None:
                dropped_item.completion_success.append(False)
            if dropped_item.completion is not None:
                dropped_item.completion.set()
        if dropped_items:
            self._emit(
                item,
                "pending_commands_dropped_for_stop",
                dropped=len(dropped_items),
            )
        return depth

    def _emit(self, item: CommandWorkItem, state: str, **details: object) -> bool:
        try:
            command_binding = (
                _completion_command_binding(item)
                if isinstance(item.authority_envelope, dict)
                else None
            )
            self._event_callback(
                {
                    "schema": "tfg.go2.command_bridge.status.v1",
                    "timestamp": _utc_now(),
                    "command_id": item.command_id,
                    "state": state,
                    "api_name": item.command.api_name,
                    "is_stop": item.command.is_stop,
                    **(
                        {"command_binding": command_binding}
                        if command_binding is not None
                        else {}
                    ),
                    **details,
                }
            )
            return True
        except Exception as exc:
            if self._backend == "sdk2" and state in SIGNED_TERMINAL_STATES:
                with self._condition:
                    self._terminal_attestation_error = type(exc).__name__
                raise TerminalAttestationError(
                    "Required SDK2 terminal attestation failed."
                ) from exc
            # Status is observational. A closing ROS context must never prevent
            # the SDK publisher from sending the command or the final StopMove.
            return False

    def _emit_terminal_best_effort(
        self, item: CommandWorkItem, state: str, **details: object
    ) -> bool:
        try:
            return self._emit(item, state, **details)
        except TerminalAttestationError:
            return False

    def status(self) -> dict[str, object]:
        with self._condition:
            failed = self._terminal_attestation_error is not None
            return {
                "terminal_attestation_healthy": not failed,
                "terminal_attestation_error": self._terminal_attestation_error,
                "movement_blocked": failed,
            }

    def _take(self) -> CommandWorkItem | None:
        with self._condition:
            while not self._pending and not self._closed:
                self._condition.wait()
            if self._closed:
                return None
            item = self._pending.popleft()
            self._active_item = item
            return item

    def _current_stop_epoch(self) -> int:
        with self._condition:
            return self._stop_epoch

    def _record_stop_success(self, stop_epoch: int) -> None:
        with self._condition:
            self._stop_completed_epoch = max(self._stop_completed_epoch, stop_epoch)
            self._condition.notify_all()

    def _wait_for_stop_epoch(self, stop_epoch: int) -> bool:
        deadline = time.monotonic() + self._priority_stop_wait_s
        with self._condition:
            while self._stop_completed_epoch < stop_epoch:
                remaining = deadline - time.monotonic()
                if remaining <= 0.0:
                    return False
                self._condition.wait(remaining)
            return True

    def _movement_fence_pending(self, movement_fence: int) -> bool:
        return any(
            sequence <= movement_fence for sequence in self._movement_publishes_inflight
        )

    def _finish_active(self, item: CommandWorkItem) -> None:
        with self._condition:
            if self._active_item is item:
                self._active_item = None

    def _execute(
        self,
        item: CommandWorkItem,
        interrupt: threading.Event | None = None,
    ) -> bool:
        interrupt = interrupt or item.interrupt
        self._emit(item, "executing", step_count=len(item.steps))
        executed = 0
        movement_may_be_active = False
        completion_context: object | None = None
        try:
            if (
                self._backend == "sdk2"
                and not item.command.is_stop
                and self._physical_completion_begin is not None
            ):
                completion_context = self._physical_completion_begin(item)
            for step in item.steps:
                if not item.command.is_stop and (
                    interrupt.is_set() or item.stop_epoch != self._current_stop_epoch()
                ):
                    if movement_may_be_active:
                        self._best_effort_stop(item, step.command, "interrupt")
                    self._emit(item, "interrupted_by_stop", executed_steps=executed)
                    return False
                if not step.command.is_stop:
                    if not self._wait_for_stop_epoch(item.stop_epoch):
                        raise RuntimeError(
                            "Priority StopMove pending or failed; movement remains blocked."
                        )
                    if self._authority_guard is not None:
                        self._authority_guard(item)
                    if self._movement_guard is not None:
                        self._movement_guard()
                    with self._condition:
                        interrupted_before_publish = (
                            interrupt.is_set() or item.stop_epoch != self._stop_epoch
                        )
                        if not interrupted_before_publish:
                            self._movement_publish_sequence += 1
                            movement_sequence = self._movement_publish_sequence
                            self._movement_publishes_inflight.add(movement_sequence)
                            publish_epoch = self._stop_epoch
                    if interrupted_before_publish:
                        self._emit(item, "interrupted_by_stop", executed_steps=executed)
                        return False
                    movement_may_be_active = True
                else:
                    movement_sequence = None
                    publish_epoch = self._current_stop_epoch()
                if step.command.is_stop:
                    priority = getattr(self.publisher, "publish_priority_stop", None)
                    if callable(priority):
                        priority(step.command)
                    else:
                        self.publisher.publish(step.command)
                    movement_may_be_active = False
                    self._record_stop_success(item.stop_epoch)
                else:
                    try:
                        self.publisher.publish(step.command)
                    finally:
                        with self._condition:
                            self._movement_publishes_inflight.discard(movement_sequence)
                            self._condition.notify_all()
                if not step.command.is_stop and (
                    interrupt.is_set() or publish_epoch != self._current_stop_epoch()
                ):
                    self._best_effort_stop(
                        item, step.command, "stop_raced_with_publish"
                    )
                    movement_may_be_active = False
                    self._emit(item, "interrupted_by_stop", executed_steps=executed + 1)
                    return False
                executed += 1
                self._emit(
                    item,
                    "step_executed",
                    step_kind=step.kind,
                    step_index=executed - 1,
                    segment_index=step.segment_index,
                )
                if step.hold_s > 0.0 and self._wait_fn(interrupt, step.hold_s):
                    if movement_may_be_active:
                        self._best_effort_stop(item, step.command, "interrupt")
                    self._emit(item, "interrupted_by_stop", executed_steps=executed)
                    return False
            if self._backend == "sdk2":
                if self._physical_completion_wait is None or completion_context is None:
                    self._emit(
                        item,
                        "dispatched_unconfirmed",
                        executed_steps=executed,
                    )
                else:
                    self._emit(item, "settling", executed_steps=executed)
                    evidence = self._physical_completion_wait(item, completion_context)
                    self._emit(
                        item,
                        "completed",
                        executed_steps=executed,
                        physical_completion=evidence,
                    )
            else:
                self._emit(item, "completed", executed_steps=executed)
            return True
        except Exception as exc:
            if movement_may_be_active:
                try:
                    self._best_effort_stop(item, item.command, "execution_error")
                except TerminalAttestationError:
                    pass
            self._emit_terminal_best_effort(
                item,
                "execution_error",
                error=str(exc),
                executed_steps=executed,
            )
            return False

    def _priority_stop_loop(self) -> None:
        while True:
            with self._condition:
                if not self._priority_stop_items:
                    self._priority_stop_inflight = False
                    self._priority_stop_thread = None
                    self._condition.notify_all()
                    return
                batch = tuple(self._priority_stop_items)
                self._priority_stop_items.clear()
                representative = batch[-1]
                movement_fence = max(item.movement_fence for item in batch)
                movement_overlap = self._movement_fence_pending(movement_fence)
                self._priority_stop_call_threads = {
                    thread
                    for thread in self._priority_stop_call_threads
                    if thread.is_alive()
                }
                at_capacity = (
                    len(self._priority_stop_call_threads)
                    >= MAX_PRIORITY_STOP_CALL_THREADS
                )

            for item in batch:
                self._emit(item, "priority_stop_executing")

            if at_capacity:
                for item in batch:
                    self._emit_terminal_best_effort(
                        item,
                        "priority_stop_failed",
                        error="priority StopMove call capacity exhausted",
                    )
                    if item.completion_success is not None:
                        item.completion_success.append(False)
                    if item.completion is not None:
                        item.completion.set()
                continue

            finished = threading.Event()
            failures: list[Exception] = []

            def dispatch(command: VendorCommand = representative.command) -> None:
                priority = getattr(self.publisher, "publish_priority_stop", None)
                if callable(priority):
                    priority(command)
                else:
                    self.publisher.publish(command)

            def invoke(
                *,
                dispatch_fn: Callable[[], None] = dispatch,
                overlap: bool = movement_overlap,
                fence: int = movement_fence,
                failure_list: list[Exception] = failures,
                finished_event: threading.Event = finished,
            ) -> None:
                first_failure: Exception | None = None
                try:
                    try:
                        dispatch_fn()
                    except Exception as exc:
                        first_failure = exc

                    if overlap:
                        with self._condition:
                            while self._movement_fence_pending(fence):
                                self._condition.wait()
                        try:
                            # Repeat behind an older Move so its late return cannot
                            # reopen motion after the priority stop.
                            dispatch_fn()
                        except Exception as exc:
                            failure_list.append(exc)
                    elif first_failure is not None:
                        failure_list.append(first_failure)
                finally:
                    finished_event.set()
                    with self._condition:
                        self._priority_stop_call_threads.discard(
                            threading.current_thread()
                        )
                        self._condition.notify_all()

            call_thread = threading.Thread(
                target=invoke,
                name="go2-priority-stop-sdk-call",
                daemon=True,
            )
            with self._condition:
                self._priority_stop_call_threads.add(call_thread)
            call_thread.start()
            completed_in_time = finished.wait(self._priority_stop_timeout_s)
            if not completed_in_time:
                for item in batch:
                    self._emit_terminal_best_effort(
                        item,
                        "priority_stop_failed",
                        error="priority StopMove call timed out",
                        timeout_s=self._priority_stop_timeout_s,
                    )
                    if item.completion_success is not None:
                        item.completion_success.append(False)
                    if item.completion is not None:
                        item.completion.set()
                # The SDK call is intentionally detached and bounded by
                # MAX_PRIORITY_STOP_CALL_THREADS. A later Stop starts a fresh
                # attempt; movement remains fenced until one succeeds.
                continue

            success = not failures
            with self._condition:
                if success:
                    # Stops queued while this call was running are covered: no
                    # movement can pass their epoch before this update.
                    later_items = tuple(self._priority_stop_items)
                    self._priority_stop_items.clear()
                    covered_items = batch + later_items
                    self._stop_completed_epoch = max(
                        self._stop_completed_epoch,
                        max(item.stop_epoch for item in covered_items),
                    )
                else:
                    covered_items = batch
                self._condition.notify_all()

            error = str(failures[0]) if failures else None
            for item in covered_items:
                if success:
                    attested = self._emit_terminal_best_effort(
                        item, "priority_stop_dispatched"
                    )
                else:
                    attested = self._emit_terminal_best_effort(
                        item, "priority_stop_failed", error=error
                    )
                if item.completion_success is not None:
                    item.completion_success.append(success and attested)
                if item.completion is not None:
                    item.completion.set()

    def _best_effort_stop(
        self, item: CommandWorkItem, reference: VendorCommand, reason: str
    ) -> None:
        stop = VendorCommand(
            transport="sport_api",
            topic=reference.topic,
            api_id=SPORT_STOPMOVE_API_ID,
            api_name=SPORT_STOPMOVE_API_NAME,
            parameters={},
            is_stop=True,
        )
        stop_epoch = self._current_stop_epoch()
        if stop_epoch > item.stop_epoch:
            # The priority coordinator owns this newer stop epoch and fences it
            # behind any in-flight Move. A second unsynchronised call here could
            # otherwise acknowledge that epoch too early.
            self._emit(item, "stop_delegated_to_priority", reason=reason)
            return
        try:
            priority = getattr(self.publisher, "publish_priority_stop", None)
            if callable(priority):
                priority(stop)
            else:
                self.publisher.publish(stop)
            self._record_stop_success(stop_epoch)
            self._emit(item, "stop_executed", reason=reason)
        except Exception as exc:
            self._emit_terminal_best_effort(
                item, "stop_failed", reason=reason, error=str(exc)
            )

    def _worker_loop(self) -> None:
        while True:
            item = self._take()
            if item is None:
                return
            success = False
            try:
                success = self._execute(item, item.interrupt)
            finally:
                self._finish_active(item)
                if item.completion_success is not None:
                    item.completion_success.append(success)
                if item.completion is not None:
                    item.completion.set()

    def process_next(self) -> bool:
        """Execute one pending item; intended for deterministic ROS-free tests."""
        with self._condition:
            if not self._pending:
                return False
            item = self._pending.popleft()
            self._active_item = item
        success = False
        try:
            success = self._execute(item, item.interrupt)
        finally:
            self._finish_active(item)
            if item.completion_success is not None:
                item.completion_success.append(success)
            if item.completion is not None:
                item.completion.set()
        return True

    def shutdown(self, timeout_s: float = 6.0) -> None:
        if not math.isfinite(timeout_s) or timeout_s < 0.0:
            raise ValueError("shutdown timeout_s must be finite and non-negative.")
        deadline = time.monotonic() + timeout_s
        with self._condition:
            already_closed = self._closed
            if not already_closed:
                self._closed = True
                self._stop_epoch += 1
                if self._active_item is not None:
                    self._active_item.interrupt.set()
                dropped_items = list(self._pending)
                self._pending.clear()
                self._condition.notify_all()
            else:
                dropped_items = []
        if already_closed:
            return
        for dropped_item in dropped_items:
            self._emit_terminal_best_effort(dropped_item, "canceled_by_shutdown")
            if dropped_item.completion_success is not None:
                dropped_item.completion_success.append(False)
            if dropped_item.completion is not None:
                dropped_item.completion.set()
        completion = threading.Event()
        completion_success: list[bool] = []
        stop = VendorCommand(
            transport="sport_api",
            topic="rt/api/sport/request",
            api_id=SPORT_STOPMOVE_API_ID,
            api_name=SPORT_STOPMOVE_API_NAME,
            parameters={},
            is_stop=True,
        )
        stop_item = CommandWorkItem(
            command_id=f"shutdown-{uuid4().hex}",
            command=stop,
            steps=(
                ScanStep(
                    kind="shutdown_stop",
                    command=stop,
                    hold_s=0.0,
                    segment_index=0,
                    purpose="shutdown_stop",
                ),
            ),
            completion=completion,
            completion_success=completion_success,
            stop_epoch=self._stop_epoch,
            movement_fence=self._movement_publish_sequence,
        )
        with self._condition:
            self._priority_stop_items.append(stop_item)
            priority_thread: threading.Thread | None = None
            if not self._priority_stop_inflight:
                self._priority_stop_inflight = True
                priority_thread = threading.Thread(
                    target=self._priority_stop_loop,
                    name="go2-priority-stop",
                    daemon=True,
                )
                self._priority_stop_thread = priority_thread
        if priority_thread is not None:
            priority_thread.start()
        stop_completed = completion.wait(timeout=max(0.0, deadline - time.monotonic()))
        if self._worker is not None:
            self._worker.join(timeout=max(0.0, deadline - time.monotonic()))
        worker_still_alive = self._worker is not None and self._worker.is_alive()
        if not stop_completed or completion_success != [True] or worker_still_alive:
            raise RuntimeError("Final StopMove was not confirmed by the SDK publisher.")


class CommandBridgeCore:
    """ROS-independent JSON parsing, revalidation, audit, and queue admission."""

    def __init__(
        self,
        *,
        publisher: AbstractBridgePublisher,
        backend: str,
        queue_size: int = DEFAULT_QUEUE_SIZE,
        status_callback: Callable[[dict[str, object]], None] | None = None,
        audit_callback: Callable[[dict[str, object]], None] | None = None,
        start_worker: bool = True,
        wait_fn: Callable[[threading.Event, float], bool] | None = None,
        expected_profile: str | None = None,
        target_mode: str = "SIMULATION",
        gate_report_path: Path | None = None,
        command_max_age_s: float = 10.0,
        command_future_skew_s: float = 1.0,
        live_safety_provider: Callable[[], dict[str, object]] | None = None,
        utc_clock: Callable[[], datetime] | None = None,
        replay_clock: Callable[[], float] | None = None,
        authority_verifier: EnvelopeAuthorityVerifier | None = None,
        operator_authorization_verifier: OperatorAuthorizationVerifier | None = None,
        authority_error: str | None = None,
        command_set_approval_path: Path | None = None,
        action_allowlist_path: Path = DEFAULT_ACTION_ALLOWLIST_PATH,
        approval_repo_root: Path = DEFAULT_APPROVAL_REPO_ROOT,
        replay_state_path: Path | None = None,
        replay_var_root: Path = DEFAULT_VAR_ROOT,
        priority_stop_wait_s: float = 1.0,
        priority_stop_timeout_s: float = 0.75,
        physical_completion_begin: Callable[[CommandWorkItem], object] | None = None,
        physical_completion_wait: (
            Callable[[CommandWorkItem, object], dict[str, object]] | None
        ) = None,
    ) -> None:
        self.backend = backend
        self.expected_profile = expected_profile
        self.target_mode = target_mode
        self.gate_report_path = gate_report_path
        self.command_max_age_s = command_max_age_s
        self.command_future_skew_s = command_future_skew_s
        self._live_safety_provider = live_safety_provider
        self._utc_clock = utc_clock or (lambda: datetime.now(timezone.utc))
        self._replay_clock = replay_clock or time.time
        self._authority_verifier = authority_verifier
        self._operator_authorization_verifier = operator_authorization_verifier
        self._authority_error = authority_error
        self.command_set_approval_path = command_set_approval_path
        self.action_allowlist_path = action_allowlist_path
        self.approval_repo_root = approval_repo_root
        self.translator = EnvelopeTranslator()
        self._status_callback = status_callback or (lambda _event: None)
        self._audit_callback = audit_callback or (lambda _event: None)
        self._safety_stop_lock = threading.RLock()
        self._safety_stop_latched = False
        self._command_id_lock = threading.RLock()
        self._replay_retention_s = command_max_age_s + command_future_skew_s
        self._seen_command_ids: dict[str, float] = {}
        self._seen_nonces: dict[str, float] = {}
        self._replay_store: PersistentReplayCache | None = None
        self._replay_error: str | None = None
        if backend == "sdk2":
            if replay_state_path is None:
                self._replay_error = (
                    "SDK2 replay persistence path is not configured; non-stop rejected."
                )
            else:
                try:
                    self._replay_store = PersistentReplayCache(
                        replay_state_path,
                        var_root=replay_var_root,
                        retention_s=self._replay_retention_s,
                        clock=self._replay_clock,
                    )
                except (OSError, ValueError, RuntimeError) as exc:
                    self._replay_error = str(exc)
        self.executor = BoundedCommandExecutor(
            publisher=publisher,
            queue_size=queue_size,
            event_callback=self._status,
            wait_fn=wait_fn,
            movement_guard=self._require_live_safety,
            authority_guard=self._validate_execution_authority,
            physical_completion_begin=physical_completion_begin,
            physical_completion_wait=physical_completion_wait,
            backend=backend,
            priority_stop_wait_s=priority_stop_wait_s,
            priority_stop_timeout_s=priority_stop_timeout_s,
            start_worker=start_worker,
        )

    def _require_live_safety(self) -> dict[str, object]:
        if self.backend != "sdk2":
            return {"required": False}
        if self._live_safety_provider is None:
            raise RuntimeError("SDK2 sin proveedor de motion_safety_state vivo.")
        result = self._live_safety_provider()
        if not isinstance(result, dict):
            raise RuntimeError(
                "Proveedor motion_safety_state devolvio un valor invalido."
            )
        with self._safety_stop_lock:
            self._safety_stop_latched = False
        return result

    def _validate_execution_authority(self, item: CommandWorkItem) -> None:
        if self.backend != "sdk2" or item.command.is_stop:
            return
        if not isinstance(item.authority_envelope, dict):
            raise RuntimeError("Trabajo SDK2 sin envelope de autoridad retenido.")
        self._validate_physical_authority(item.authority_envelope, item.command)
        self._validate_operator_authorization(item.authority_envelope, item.command)

    def _validate_operator_authorization(
        self,
        envelope: dict[str, object],
        command: VendorCommand,
    ) -> dict[str, object] | None:
        if self.backend != "sdk2" or command.is_stop:
            return None

        verifier = self._operator_authorization_verifier
        authorization = envelope.get("operator_authorization")
        command_id = envelope.get("command_id")
        if (
            verifier is None
            or not isinstance(authorization, dict)
            or not isinstance(command_id, str)
        ):
            raise RuntimeError(OPERATOR_AUTHORIZATION_REJECTION)

        try:
            verified = verifier.verify(authorization)
        except (TypeError, ValueError) as exc:
            raise RuntimeError(OPERATOR_AUTHORIZATION_REJECTION) from exc

        semantic_command = verified.get("command")
        canonical_target_profile = next(
            (
                target_mode
                for target_mode, profile in ACTUATING_TARGET_PROFILES.items()
                if profile == self.expected_profile
            ),
            None,
        )
        if (
            not isinstance(semantic_command, dict)
            or canonical_target_profile is None
            or self.target_mode != canonical_target_profile
            or semantic_command.get("command_id") != command_id
            or semantic_command.get("target_profile") != canonical_target_profile
        ):
            raise RuntimeError(OPERATOR_AUTHORIZATION_REJECTION)
        return verified

    def _remember_command_identity(
        self,
        command_id: str,
        nonce: str | None,
        *,
        now: float,
    ) -> None:
        if self.backend == "sdk2":
            store = self._replay_store
            if store is None:
                detail = self._replay_error or "persistent replay cache unavailable"
                raise RuntimeError(f"Replay persistente no disponible: {detail}")
            try:
                store.remember(command_id, nonce)
            except ReplayStateError as exc:
                self._replay_error = str(exc)
                self._replay_store = None
                raise RuntimeError(
                    f"Replay persistente fallo de forma cerrada: {exc}"
                ) from exc
            return
        with self._command_id_lock:
            self._seen_command_ids = {
                value: expires_at
                for value, expires_at in self._seen_command_ids.items()
                if expires_at > now
            }
            self._seen_nonces = {
                value: expires_at
                for value, expires_at in self._seen_nonces.items()
                if expires_at > now
            }
            if command_id in self._seen_command_ids:
                raise ValueError("command_id duplicado en el bridge fisico.")
            if nonce is not None and nonce in self._seen_nonces:
                raise ValueError("nonce duplicado en el bridge fisico.")
            if len(self._seen_command_ids) >= MAX_REPLAY_IDENTITIES or (
                nonce is not None and len(self._seen_nonces) >= MAX_REPLAY_IDENTITIES
            ):
                raise RuntimeError(
                    "Replay cache lleno dentro de la ventana valida; Move rechazado."
                )
            expires_at = now + self._replay_retention_s
            self._seen_command_ids[command_id] = expires_at
            if nonce is not None:
                self._seen_nonces[nonce] = expires_at

    def replay_status(self) -> dict[str, object]:
        if self._replay_store is not None:
            return {**self._replay_store.status(), "error": None}
        return {
            "configured": False,
            "stores_secrets": False,
            "identity_storage": "domain_separated_sha256",
            "error": self._replay_error,
        }

    def enforce_safety_now(self) -> bool:
        """Issue one priority StopMove when live safety is missing or blocked."""
        if self.backend != "sdk2":
            return False
        try:
            self._require_live_safety()
            return False
        except RuntimeError as exc:
            with self._safety_stop_lock:
                if self._safety_stop_latched:
                    return False
                self._safety_stop_latched = True
            stop = VendorCommand(
                transport="sport_api",
                topic="rt/api/sport/request",
                api_id=SPORT_STOPMOVE_API_ID,
                api_name=SPORT_STOPMOVE_API_NAME,
                parameters={},
                is_stop=True,
            )
            item = CommandWorkItem(
                command_id=f"safety-{uuid4().hex}",
                command=stop,
                steps=(
                    ScanStep(
                        kind="safety_stop",
                        command=stop,
                        hold_s=0.0,
                        segment_index=0,
                        purpose="live_safety_lost",
                    ),
                ),
            )
            self.executor.submit(item)
            self._audit(
                "safety_stop_requested", command_id=item.command_id, error=str(exc)
            )
            return True

    def _audit(self, outcome: str, **details: object) -> None:
        try:
            self._audit_callback(
                {
                    "schema": "tfg.go2.command_bridge.audit.v1",
                    "timestamp": _utc_now(),
                    "outcome": outcome,
                    "backend": self.backend,
                    **details,
                }
            )
        except Exception:
            return

    def _status(self, payload: dict[str, object]) -> None:
        try:
            enriched = dict(payload)
            enriched.setdefault("backend", self.backend)
            self._status_callback(enriched)
        except Exception:
            if (
                self.backend == "sdk2"
                and str(payload.get("state") or "") in SIGNED_TERMINAL_STATES
            ):
                raise
            return

    def _validate_physical_authority(
        self,
        envelope: dict[str, object],
        command: VendorCommand,
    ) -> dict[str, str] | None:
        if self.backend != "sdk2" or command.is_stop:
            return None
        verifier = self._authority_verifier
        if verifier is None:
            detail = self._authority_error or "authority key is not configured"
            raise RuntimeError(
                f"SDK2 authority verifier unavailable; non-stop rejected: {detail}."
            )
        authority_identity = verifier.verify(envelope)
        if self.expected_profile is None or self.gate_report_path is None:
            raise RuntimeError("SDK2 sin perfil e informe presencial vinculados.")
        now = self._utc_clock()
        validate_gate_report(
            self.gate_report_path,
            target_mode=self.target_mode,
            now=now,
        )
        if envelope.get("mode") != "hardware":
            raise ValueError("SDK2 solo acepta envelopes mode=hardware.")
        if envelope.get("transport") != "ros2_topic":
            raise ValueError("SDK2 exige transport=ros2_topic.")
        if envelope.get("msg_type") != "std_msgs/msg/String":
            raise ValueError("SDK2 exige msg_type=std_msgs/msg/String.")
        age_s = (now - _parse_timestamp(envelope.get("timestamp"))).total_seconds()
        if not -self.command_future_skew_s <= age_s <= self.command_max_age_s:
            raise ValueError(f"Envelope SDK2 obsoleto o futuro: age_s={age_s:.3f}.")

        routing = envelope.get("vendor_routing")
        if not isinstance(routing, dict):
            raise ValueError("SDK2 exige vendor_routing.")
        if routing.get("profile") != self.expected_profile:
            raise ValueError(
                "Perfil del envelope no coincide con el perfil fisico del bridge."
            )
        if routing.get("command_set") != "go2_sport_mode_2026_06":
            raise ValueError("Command-set SDK2 inesperado.")
        if routing.get("verify_on_robot") is not False:
            raise ValueError(
                "Movimiento SDK2 bloqueado hasta confirmar el command-set en el robot."
            )
        approval_path = self.command_set_approval_path
        if approval_path is None:
            raise RuntimeError(
                "Movimiento SDK2 bloqueado: falta command-set approval path."
            )
        approval = validate_command_set_approval(
            approval_path,
            allowlist_path=self.action_allowlist_path,
            expected_command_set="go2_sport_mode_2026_06",
            expected_api_ids={
                "StopMove": SDK2_API_IDS["StopMove"],
                "Move": SDK2_API_IDS["Move"],
            },
            expected_profile=self.expected_profile,
            now=now,
            repo_root=self.approval_repo_root,
        )
        if routing.get("command_set_approval") != approval:
            raise ValueError(
                "Command-set approval del envelope no coincide con el artefacto local."
            )
        if (
            routing.get("physical_send") is not True
            or routing.get("deduplicated") is True
        ):
            raise ValueError("Envelope SDK2 no autoriza envio fisico.")

        flags = envelope.get("armed_flags")
        if not isinstance(flags, dict):
            raise ValueError("Envelope SDK2 sin armed_flags.")
        required_flag = {
            "micro_lab": "motion",
            "mapped_lab": "navigation",
            "full_lab": "full",
        }[self.expected_profile]
        if flags.get(required_flag) is not True:
            raise ValueError(f"Envelope SDK2 sin armed_flags.{required_flag}=true.")
        self._require_live_safety()
        return authority_identity

    def handle_message(self, raw_message: str) -> SubmissionResult:
        command_id = uuid4().hex
        try:
            if len(raw_message.encode("utf-8")) > MAX_COMMAND_MESSAGE_BYTES:
                raise ValueError("command envelope supera el limite de bytes")
            envelope = json.loads(raw_message)
            if not isinstance(envelope, dict):
                raise ValueError("command envelope must be a JSON object.")
            upstream_id = str(envelope.get("command_id") or "").strip()
            if upstream_id:
                if len(upstream_id) > 128 or any(
                    char
                    not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_.:"
                    for char in upstream_id
                ):
                    raise ValueError("command_id contiene caracteres no permitidos.")
                command_id = upstream_id
            command = self.translator.translate(envelope)
            # Establish the only unsigned exception before consulting authority:
            # is_stop must agree with the reviewed StopMove name and API id.
            validate_sdk2_command(command)
            if command.is_stop:
                validate_strict_stopmove_envelope(envelope)
            authority_identity = self._validate_physical_authority(envelope, command)
            self._validate_operator_authorization(envelope, command)
            if not command.is_stop:
                nonce = (
                    authority_identity.get("nonce")
                    if authority_identity is not None
                    else None
                )
                self._remember_command_identity(
                    command_id,
                    nonce,
                    now=self._replay_clock(),
                )
            if has_scan_metadata(command):
                steps = tuple(plan_scan_segments(command))
            elif command.api_name == "Move":
                steps = tuple(plan_bounded_move_steps(command))
            else:
                steps = (
                    ScanStep(
                        kind="command",
                        command=command,
                        hold_s=0.0,
                        segment_index=0,
                        purpose="single_command",
                    ),
                )
            item = CommandWorkItem(
                command_id=command_id,
                command=command,
                steps=steps,
                authority_envelope=dict(envelope),
            )
            queue_depth = self.executor.submit(item)
        except (json.JSONDecodeError, TypeError, ValueError, RuntimeError) as exc:
            error = str(exc)
            self._audit("rejected", command_id=command_id, error=error)
            self._status(
                {
                    "schema": "tfg.go2.command_bridge.status.v1",
                    "timestamp": _utc_now(),
                    "command_id": command_id,
                    "state": "rejected",
                    "error": error,
                }
            )
            return SubmissionResult(False, command_id=command_id, error=error)

        self._audit(
            "accepted",
            command_id=command_id,
            api_name=command.api_name,
            is_stop=command.is_stop,
            queue_depth=queue_depth,
            step_count=len(steps),
        )
        return SubmissionResult(True, command_id=command_id)

    def shutdown(self) -> None:
        self.executor.shutdown()


def _load_ros() -> tuple[object, object, object]:
    try:
        import rclpy
        from rclpy.node import Node
        from std_msgs.msg import String
    except ImportError as exc:
        raise RuntimeError(
            "rclpy and std_msgs are required to run the ROS2 node."
        ) from exc
    return rclpy, Node, String


def create_ros_node(config: BridgeRuntimeConfig | None = None) -> object:
    _rclpy, Node, String = _load_ros()
    resolved = config or BridgeRuntimeConfig.from_env()
    publisher = build_publisher(resolved)
    authority_verifier = (
        EnvelopeAuthorityVerifier(
            resolved.authority_keys,
            expected_producer_id=resolved.authority_producer_id,
        )
        if resolved.authority_keys and resolved.authority_producer_id is not None
        else None
    )
    operator_authorization_verifier = (
        OperatorAuthorizationVerifier(resolved.authority_keys)
        if resolved.authority_keys
        else None
    )
    live_safety_verifier = (
        LiveSafetyAuthorityVerifier(
            resolved.authority_keys,
            expected_producer_id=resolved.authority_producer_id,
        )
        if resolved.authority_keys and resolved.authority_producer_id is not None
        else None
    )
    safety_latch = LiveSafetyLatch(
        max_age_s=resolved.safety_state_max_age_s,
        authority_verifier=live_safety_verifier,
    )
    terminal_signer: PhysicalCompletionAuthoritySigner | None = None
    terminal_sequence: PersistentCompletionSequence | None = None
    terminal_authority_error: str | None = None
    if resolved.backend == "sdk2":
        try:
            if resolved.authority_signing_key is None:
                raise RuntimeError("active completion signing key is unavailable")
            if resolved.completion_sequence_path is None:
                raise RuntimeError("completion sequence path is unavailable")
            terminal_signer = PhysicalCompletionAuthoritySigner(
                resolved.authority_signing_key
            )
            terminal_sequence = PersistentCompletionSequence(
                resolved.completion_sequence_path
            )
        except (OSError, TypeError, ValueError, RuntimeError) as exc:
            terminal_authority_error = str(exc)
    physical_completion: AuthenticatedOdometryCompletion | None = None
    physical_completion_error: str | None = None
    if resolved.backend == "sdk2":
        try:
            if not resolved.authority_keys:
                raise RuntimeError("telemetry authority keys are unavailable")
            if resolved.expected_profile is None:
                raise RuntimeError("physical completion profile is unavailable")
            if resolved.physical_completion_calibration_path is None:
                raise RuntimeError(
                    "TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_PATH is required"
                )
            if resolved.telemetry_replay_state_path is None:
                raise RuntimeError("telemetry replay state path is unavailable")
            policy = load_physical_completion_policy(
                resolved.physical_completion_calibration_path,
                expected_profile=resolved.expected_profile,
            )
            telemetry_replay_state = PersistentCompletionSequence(
                resolved.telemetry_replay_state_path,
                schema=TELEMETRY_REPLAY_STATE_SCHEMA,
            )
            physical_completion = AuthenticatedOdometryCompletion(
                verifier=TelemetryAuthorityVerifier(
                    resolved.authority_keys,
                    max_age_s=max(1.0, min(5.0, policy.sample_max_age_s * 2.0)),
                    max_future_skew_s=0.1,
                ),
                policy=policy,
                sequence_replay_guard=telemetry_replay_state.advance_to,
            )
        except (OSError, TypeError, ValueError, RuntimeError) as exc:
            physical_completion_error = str(exc)

    def _begin_physical_completion(item: CommandWorkItem) -> object:
        if terminal_signer is None or terminal_sequence is None:
            detail = terminal_authority_error or "terminal authority unavailable"
            raise RuntimeError(
                "SDK2 movement blocked before dispatch: authenticated terminal "
                f"status is unavailable ({detail})."
            )
        if physical_completion is None:
            detail = physical_completion_error or "completion tracker unavailable"
            raise RuntimeError(
                "SDK2 movement blocked before dispatch: physical completion "
                f"evidence is unavailable ({detail})."
            )
        return physical_completion.begin(item)

    def _wait_physical_completion(
        item: CommandWorkItem, baseline: object
    ) -> dict[str, object]:
        if physical_completion is None:
            raise RuntimeError("physical completion tracker is unavailable")
        return physical_completion.wait(item, baseline)  # type: ignore[arg-type]

    class Go2CommandBridgeNode(Node):
        def __init__(self) -> None:
            super().__init__("go2_command_bridge")
            self._status_publisher = self.create_publisher(String, STATUS_TOPIC, 20)
            self._audit_publisher = self.create_publisher(String, AUDIT_TOPIC, 50)
            self._core = CommandBridgeCore(
                publisher=publisher,
                backend=resolved.backend,
                queue_size=resolved.queue_size,
                status_callback=self._publish_status,
                audit_callback=self._publish_audit,
                expected_profile=resolved.expected_profile,
                target_mode=resolved.target_mode,
                gate_report_path=resolved.gate_report_path,
                command_max_age_s=resolved.command_max_age_s,
                command_future_skew_s=resolved.command_future_skew_s,
                live_safety_provider=(
                    lambda: safety_latch.require_movement(
                        target_mode=resolved.target_mode
                    )
                ),
                authority_verifier=authority_verifier,
                operator_authorization_verifier=operator_authorization_verifier,
                authority_error=resolved.authority_error,
                command_set_approval_path=resolved.command_set_approval_path,
                action_allowlist_path=resolved.action_allowlist_path,
                replay_state_path=resolved.replay_state_path,
                physical_completion_begin=(
                    _begin_physical_completion if resolved.backend == "sdk2" else None
                ),
                physical_completion_wait=(
                    _wait_physical_completion if resolved.backend == "sdk2" else None
                ),
            )
            self._subscription = self.create_subscription(
                String, GO2_BRIDGE_TOPIC, self._on_command, 20
            )
            self._safety_subscription = self.create_subscription(
                String,
                MOTION_SAFETY_STATE_TOPIC,
                self._on_motion_safety,
                10,
            )
            self._telemetry_subscription = self.create_subscription(
                String,
                TELEMETRY_STATUS_TOPIC,
                self._on_telemetry_status,
                20,
            )
            self._publish_ready()
            self._ready_timer = self.create_timer(0.5, self._publish_ready)

        @staticmethod
        def _message(payload: dict[str, object]) -> object:
            return String(data=json.dumps(payload, ensure_ascii=True, sort_keys=True))

        def _publish_status(self, payload: dict[str, object]) -> None:
            state = str(payload.get("state") or "")
            if resolved.backend != "sdk2" or state not in SIGNED_TERMINAL_STATES:
                self._status_publisher.publish(self._message(payload))
                return
            if terminal_signer is None or terminal_sequence is None:
                try:
                    self._status_publisher.publish(
                        self._message(
                            {
                                "schema": "tfg.go2.command_bridge.status.v1",
                                "timestamp": _utc_now(),
                                "command_id": payload.get("command_id"),
                                "state": "terminal_attestation_error",
                                "original_state": state,
                                "reason": "physical_completion_authority_unavailable",
                            }
                        )
                    )
                finally:
                    raise RuntimeError(
                        "physical completion terminal authority is unavailable"
                    )
            signed = build_authenticated_terminal_status(
                payload,
                signer=terminal_signer,
                sequence=terminal_sequence.next(),
            )
            self._status_publisher.publish(self._message(signed))

        def _publish_audit(self, payload: dict[str, object]) -> None:
            self._audit_publisher.publish(self._message(payload))

        def _on_command(self, message: object) -> None:
            self._core.handle_message(str(message.data))

        def _on_motion_safety(self, message: object) -> None:
            safety_latch.update_raw(str(message.data))
            self._core.enforce_safety_now()

        def _on_telemetry_status(self, message: object) -> None:
            if physical_completion is not None:
                physical_completion.update_raw(str(message.data))

        def _publish_ready(self) -> None:
            publisher_status: dict[str, object] = {}
            status = getattr(publisher, "status", None)
            if callable(status):
                try:
                    value = status()
                    if isinstance(value, dict):
                        publisher_status = value
                except Exception as exc:
                    publisher_status = {"status_error": str(exc)}
            self._publish_status(
                {
                    "schema": "tfg.go2.command_bridge.status.v1",
                    "timestamp": _utc_now(),
                    "state": "ready",
                    "backend": resolved.backend,
                    "armed": resolved.armed,
                    "input_topic": GO2_BRIDGE_TOPIC,
                    "motion_safety_topic": MOTION_SAFETY_STATE_TOPIC,
                    "authority": {
                        "required_for_non_stop_sdk2": resolved.backend == "sdk2",
                        "configured": authority_verifier is not None,
                        "operator_authorization_configured": (
                            operator_authorization_verifier is not None
                        ),
                        "configuration_error": resolved.authority_error,
                        "accepted_key_count": len(resolved.authority_keys),
                        "terminal_signing_configured": terminal_signer is not None,
                        "terminal_sequence_configured": terminal_sequence is not None,
                        "terminal_runtime": self._core.executor.status(),
                        "terminal_configuration_error": (
                            "physical_completion_authority_unavailable"
                            if terminal_authority_error
                            else None
                        ),
                        "command_set_approval_configured": (
                            resolved.command_set_approval_path is not None
                        ),
                    },
                    "motion_safety_authentication": safety_latch.status(),
                    "physical_completion": {
                        "required": resolved.backend == "sdk2",
                        "configured": physical_completion is not None,
                        "calibration_path_configured": (
                            resolved.physical_completion_calibration_path is not None
                        ),
                        "calibration_id": (
                            physical_completion.policy.calibration_id
                            if physical_completion is not None
                            else None
                        ),
                        "last_error": (
                            physical_completion.last_error
                            if physical_completion is not None
                            else physical_completion_error
                        ),
                        "telemetry_topic": TELEMETRY_STATUS_TOPIC,
                        "persistent_telemetry_replay_guard": (
                            resolved.telemetry_replay_state_path is not None
                        ),
                    },
                    "replay": self._core.replay_status(),
                    "publisher": publisher_status,
                }
            )
            self._core.enforce_safety_now()

        def destroy_node(self) -> bool:
            try:
                self._core.shutdown()
            except Exception:
                super().destroy_node()
                raise
            return super().destroy_node()

    return Go2CommandBridgeNode()


def main(args: list[str] | None = None) -> None:
    rclpy, _Node, _String = _load_ros()
    from rclpy.executors import ExternalShutdownException

    rclpy.init(args=args)
    node = None
    try:
        node = create_ros_node()
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        if node is not None:
            node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
