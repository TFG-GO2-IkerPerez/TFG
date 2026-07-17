"""Estado vivo que alimenta MotionSafetyGate sin acoplar su logica a ROS."""

from __future__ import annotations

import math
import time
from datetime import datetime, timezone
from threading import RLock
from typing import Callable, Iterable, Mapping

from .motion_safety_gate import MotionSafetyGate, build_motion_safety_gate


MAX_TELEMETRY_AUTHORITY_HIGH_WATER = 8


class LiveMotionSafetyState:
    def __init__(
        self,
        *,
        clock: Callable[[], float] | None = None,
        odom_max_age_s: float = 0.5,
        scan_max_age_s: float = 1.0,
        health_max_age_s: float = 3.0,
        motion_mode_max_age_s: float = 2.0,
        localization_max_age_s: float = 1.0,
        require_telemetry_attestation: bool = False,
        telemetry_attestation_max_age_s: float = 1.5,
        front_cone_deg: float = 35.0,
    ) -> None:
        self._clock = clock or time.monotonic
        self._lock = RLock()
        self._last_odom_at: float | None = None
        self._pose: tuple[float, float] | None = None
        self._first_heartbeat_seen = False
        self._scan_seen = False
        self._health_seen = False
        self._motion_mode_seen = False
        self._localization_seen = False
        self._last_scan_at: float | None = None
        self._last_health_at: float | None = None
        self._last_motion_mode_at: float | None = None
        self._last_localization_at: float | None = None
        self.require_telemetry_attestation = bool(require_telemetry_attestation)
        self.telemetry_attestation_max_age_s = float(telemetry_attestation_max_age_s)
        if not math.isfinite(self.telemetry_attestation_max_age_s) or not (
            0.2 <= self.telemetry_attestation_max_age_s <= 5.0
        ):
            raise ValueError("telemetry_attestation_max_age_s must be in 0.2..5.0")
        self._telemetry_attestation_at: float | None = None
        self._telemetry_attestation_deadline: float | None = None
        self._telemetry_attestation_ready = False
        self._telemetry_attestation_identity: dict[str, str] | None = None
        self._telemetry_attestation_sequence: int | None = None
        self._telemetry_generated_at_ns: int | None = None
        self._telemetry_sequence_high_water: dict[tuple[str, str, str], int] = {}
        self._telemetry_attestation_reason = "telemetry_attestation_missing"
        self.scan_max_age_s = float(scan_max_age_s)
        self.health_max_age_s = float(health_max_age_s)
        self.motion_mode_max_age_s = float(motion_mode_max_age_s)
        self.localization_max_age_s = float(localization_max_age_s)
        self.front_cone_rad = math.radians(front_cone_deg)
        self.gate: MotionSafetyGate = build_motion_safety_gate(
            odom_freshness_provider=self.odom_age_s,
            clock=self._clock,
            telemetry_attestation_provider=(
                self.telemetry_attestation_status
                if self.require_telemetry_attestation
                else None
            ),
        )
        # Publicar movimiento fisico nunca depende del opt-in historico de env.
        self.gate.require_fresh_odom = True
        self.gate.odom_max_age_s = float(odom_max_age_s)

    def odom_age_s(self) -> float | None:
        with self._lock:
            if self._last_odom_at is None:
                return None
            return max(0.0, self._clock() - self._last_odom_at)

    def pose(self) -> tuple[float, float] | None:
        with self._lock:
            return self._pose

    def heartbeat(self) -> None:
        with self._lock:
            watchdog = self.gate.link_watchdog
            watchdog.heartbeat()
            if not self._first_heartbeat_seen:
                # El primer dato establece la conexion inicial; no es una
                # reconexion tras perdida durante movimiento.
                watchdog.acknowledge_reconnect()
                self._first_heartbeat_seen = True

    def update_odom(self, *, x_m: float, y_m: float) -> None:
        if not (math.isfinite(x_m) and math.isfinite(y_m)):
            return
        with self._lock:
            self._pose = (float(x_m), float(y_m))
            self._last_odom_at = self._clock()
        self.heartbeat()

    def update_scan(
        self,
        ranges: Iterable[float],
        *,
        angle_min: float,
        angle_increment: float,
        range_min: float,
        range_max: float,
    ) -> float | None:
        nearest: float | None = None
        for index, raw in enumerate(ranges):
            angle = angle_min + index * angle_increment
            if abs(math.atan2(math.sin(angle), math.cos(angle))) > self.front_cone_rad:
                continue
            value = float(raw)
            if not math.isfinite(value) or value < range_min or value > range_max:
                continue
            nearest = value if nearest is None else min(nearest, value)
        self.gate.obstacle_interlock.update(nearest)
        with self._lock:
            self._scan_seen = True
            self._last_scan_at = self._clock()
        self.heartbeat()
        return nearest

    def update_health(
        self,
        *,
        battery_soc: float | None,
        motor_temp_c: float | None,
        fault: bool,
    ) -> None:
        if self.require_telemetry_attestation:
            self.close_health_from_raw(
                battery_soc=battery_soc,
                motor_temp_c=motor_temp_c,
                fault=fault,
            )
            return
        self.gate.health_guard.update(
            battery_soc=battery_soc,
            motor_temp_c=motor_temp_c,
            fault=fault,
        )
        with self._lock:
            self._health_seen = True
            self._last_health_at = self._clock()
        self.heartbeat()

    def update_motion_mode(self, mode: str | None) -> None:
        if self.require_telemetry_attestation:
            self.close_motion_mode_from_raw(mode)
            return
        normalized = str(mode).strip().lower() if mode is not None else None
        self.gate.motion_mode_gate.update(normalized or None)
        with self._lock:
            self._motion_mode_seen = True
            self._last_motion_mode_at = self._clock()
        self.heartbeat()

    def close_health_from_raw(
        self,
        *,
        battery_soc: float | None,
        motor_temp_c: float | None,
        fault: bool,
    ) -> bool:
        """Allow unsigned health to close a guard without opening or refreshing it."""

        health_guard = self.gate.health_guard
        invalid = (
            battery_soc is not None
            and (not math.isfinite(battery_soc) or not 0.0 <= battery_soc <= 1.0)
        ) or (
            motor_temp_c is not None
            and (not math.isfinite(motor_temp_c) or not -40.0 <= motor_temp_c <= 150.0)
        )
        unsafe = bool(
            fault
            or invalid
            or (battery_soc is not None and battery_soc < health_guard.min_battery_soc)
            or (
                motor_temp_c is not None
                and motor_temp_c > health_guard.max_motor_temp_c
            )
        )
        if not unsafe:
            return False
        with self._lock:
            health_guard.update(
                battery_soc=battery_soc,
                motor_temp_c=motor_temp_c,
                fault=bool(fault or invalid),
            )
        return True

    def close_motion_mode_from_raw(self, mode: str | None) -> bool:
        """Allow unsigned mode observations to block, never to open or refresh."""

        normalized = str(mode).strip().lower() if mode is not None else None
        motion_mode_gate = self.gate.motion_mode_gate
        if normalized == motion_mode_gate.required_mode:
            return False
        with self._lock:
            motion_mode_gate.update(normalized or None)
        return True

    def update_localization_quality(self, quality: float | None) -> None:
        self.gate.localization_gate.update(quality)
        with self._lock:
            self._localization_seen = True
            self._last_localization_at = self._clock()

    def update_telemetry_attestation(
        self,
        *,
        ready: bool,
        sequence: int,
        reason: str | None = None,
    ) -> bool:
        """Compatibility close-only path; positive acceptance needs bound values."""

        if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
            self.invalidate_telemetry_attestation(
                "telemetry_attestation_invalid_sequence"
            )
            return False
        if ready:
            self.invalidate_telemetry_attestation(
                "telemetry_attestation_identity_missing"
            )
            return False
        with self._lock:
            self._telemetry_attestation_ready = False
            self._telemetry_attestation_reason = str(
                reason or "telemetry_attestation_not_ready"
            )
        return False

    def accept_signed_telemetry(
        self,
        *,
        identity: Mapping[str, object],
        sequence: int,
        generated_at_ns: int,
        remaining_ttl_s: float,
        battery_soc: float,
        motor_temp_c: float,
        fault: bool,
        mode: str,
    ) -> bool:
        """Atomically bind authenticated values and their non-renewable deadline."""

        expected_identity_fields = {"producer_id", "key_id", "key_version", "nonce"}
        if set(identity) != expected_identity_fields:
            self.invalidate_telemetry_attestation(
                "telemetry_attestation_identity_invalid"
            )
            return False
        normalized_identity: dict[str, str] = {}
        for field_name in sorted(expected_identity_fields):
            value = identity.get(field_name)
            if not isinstance(value, str) or not value.strip():
                self.invalidate_telemetry_attestation(
                    "telemetry_attestation_identity_invalid"
                )
                return False
            normalized_identity[field_name] = value
        if (
            isinstance(sequence, bool)
            or not isinstance(sequence, int)
            or sequence < 1
            or isinstance(generated_at_ns, bool)
            or not isinstance(generated_at_ns, int)
            or generated_at_ns < 1
            or isinstance(remaining_ttl_s, bool)
            or not isinstance(remaining_ttl_s, (int, float))
            or not math.isfinite(float(remaining_ttl_s))
            or not 0.0 < float(remaining_ttl_s) <= self.telemetry_attestation_max_age_s
            or isinstance(battery_soc, bool)
            or not isinstance(battery_soc, (int, float))
            or not math.isfinite(float(battery_soc))
            or not 0.0 <= float(battery_soc) <= 1.0
            or isinstance(motor_temp_c, bool)
            or not isinstance(motor_temp_c, (int, float))
            or not math.isfinite(float(motor_temp_c))
            or not -40.0 <= float(motor_temp_c) <= 150.0
            or not isinstance(fault, bool)
            or not isinstance(mode, str)
            or not mode.strip()
            or mode != mode.strip().lower()
        ):
            self.invalidate_telemetry_attestation(
                "telemetry_attestation_values_invalid"
            )
            return False

        authority_id = (
            normalized_identity["producer_id"],
            normalized_identity["key_id"],
            normalized_identity["key_version"],
        )
        with self._lock:
            previous = self._telemetry_sequence_high_water.get(authority_id)
            if previous is not None and sequence <= previous:
                self._telemetry_attestation_ready = False
                self._telemetry_attestation_reason = "telemetry_attestation_replay"
                return False
            if (
                authority_id not in self._telemetry_sequence_high_water
                and len(self._telemetry_sequence_high_water)
                >= MAX_TELEMETRY_AUTHORITY_HIGH_WATER
            ):
                self._telemetry_attestation_ready = False
                self._telemetry_attestation_reason = (
                    "telemetry_attestation_authority_limit"
                )
                return False

            accepted_at = self._clock()
            self.gate.health_guard.update(
                battery_soc=float(battery_soc),
                motor_temp_c=float(motor_temp_c),
                fault=fault,
            )
            self.gate.motion_mode_gate.update(mode)
            self._health_seen = True
            self._motion_mode_seen = True
            self._last_health_at = accepted_at
            self._last_motion_mode_at = accepted_at
            self._telemetry_attestation_at = accepted_at
            self._telemetry_attestation_deadline = accepted_at + float(remaining_ttl_s)
            self._telemetry_attestation_identity = normalized_identity
            self._telemetry_attestation_sequence = sequence
            self._telemetry_generated_at_ns = generated_at_ns
            self._telemetry_sequence_high_water[authority_id] = sequence
            self._telemetry_attestation_ready = True
            self._telemetry_attestation_reason = ""
        self.heartbeat()
        return True

    def invalidate_telemetry_attestation(self, reason: str) -> None:
        with self._lock:
            self._telemetry_attestation_ready = False
            self._telemetry_attestation_reason = (
                str(reason).strip() or "telemetry_attestation_invalid"
            )

    def telemetry_attestation_status(self) -> tuple[bool, str]:
        if not self.require_telemetry_attestation:
            return True, ""
        with self._lock:
            received_at = self._telemetry_attestation_at
            deadline = self._telemetry_attestation_deadline
            identity = self._telemetry_attestation_identity
            sequence = self._telemetry_attestation_sequence
            generated_at_ns = self._telemetry_generated_at_ns
            ready = self._telemetry_attestation_ready
            reason = self._telemetry_attestation_reason
            now = self._clock()
        if (
            received_at is None
            or deadline is None
            or identity is None
            or sequence is None
            or generated_at_ns is None
        ):
            return False, "telemetry_attestation_missing"
        if now >= deadline:
            return False, "telemetry_attestation_stale"
        if not ready:
            return False, reason or "telemetry_attestation_not_ready"
        return True, ""

    def acknowledge(
        self,
        *,
        link: bool = False,
        obstacle: bool = False,
        health: bool = False,
    ) -> dict[str, bool]:
        return {
            "link": bool(link and self.gate.link_watchdog.acknowledge_reconnect()),
            "obstacle": bool(
                obstacle and self.gate.obstacle_interlock.acknowledge_clear()
            ),
            "health": bool(health and self.gate.health_guard.acknowledge_recovery()),
        }

    def snapshot(self) -> dict[str, object]:
        telemetry_allowed, telemetry_reason = self.telemetry_attestation_status()
        with self._lock:
            telemetry_sequence = self._telemetry_attestation_sequence
            telemetry_identity = (
                None
                if self._telemetry_attestation_identity is None
                else dict(self._telemetry_attestation_identity)
            )
            telemetry_generated_at_ns = self._telemetry_generated_at_ns
            telemetry_age_s = (
                None
                if self._telemetry_attestation_at is None
                else max(0.0, self._clock() - self._telemetry_attestation_at)
            )
            telemetry_remaining_s = (
                None
                if self._telemetry_attestation_deadline is None
                else max(0.0, self._telemetry_attestation_deadline - self._clock())
            )
            telemetry_deadline = self._telemetry_attestation_deadline
        return {
            "odom_age_s": self.odom_age_s(),
            "pose": self.pose(),
            "gate": self.gate.status(),
            "obstacle": self.gate.obstacle_interlock.status(),
            "health": self.gate.health_guard.status(),
            "link": self.gate.link_watchdog.status(),
            "motion_mode": self.gate.motion_mode_gate.status(),
            "localization": self.gate.localization_gate.status(),
            "telemetry_attestation": {
                "required": self.require_telemetry_attestation,
                "ready": telemetry_allowed,
                "reason": telemetry_reason or None,
                "identity": telemetry_identity,
                "sequence": telemetry_sequence,
                "generated_at_ns": telemetry_generated_at_ns,
                "age_s": telemetry_age_s,
                "remaining_s": telemetry_remaining_s,
                "deadline_monotonic": telemetry_deadline,
                "max_age_s": self.telemetry_attestation_max_age_s,
            },
        }

    def readiness(self, *, target_mode: str) -> dict[str, object]:
        """Return a non-actuating, fail-closed view for operators and the UI."""

        with self._lock:
            scan_seen = self._scan_seen
            health_seen = self._health_seen
            mode_seen = self._motion_mode_seen
            localization_seen = self._localization_seen
            now = self._clock()
            scan_age_s = (
                None
                if self._last_scan_at is None
                else max(0.0, now - self._last_scan_at)
            )
            health_age_s = (
                None
                if self._last_health_at is None
                else max(0.0, now - self._last_health_at)
            )
            motion_mode_age_s = (
                None
                if self._last_motion_mode_at is None
                else max(0.0, now - self._last_motion_mode_at)
            )
            localization_age_s = (
                None
                if self._last_localization_at is None
                else max(0.0, now - self._last_localization_at)
            )
        pose = self.pose()
        odom_age_s = self.odom_age_s()
        reasons: list[str] = []
        telemetry_allowed, telemetry_reason = self.telemetry_attestation_status()
        if not telemetry_allowed:
            reasons.append(telemetry_reason)
        if odom_age_s is None or odom_age_s > self.gate.odom_max_age_s:
            reasons.append("odometry_not_fresh")
        if not scan_seen:
            reasons.append("scan_not_seen")
        elif scan_age_s is None or scan_age_s > self.scan_max_age_s:
            reasons.append("scan_not_fresh")
        elif not self.gate.obstacle_interlock.allows_forward():
            reasons.append("obstacle_interlock")
        if not health_seen:
            reasons.append("health_not_seen")
        elif health_age_s is None or health_age_s > self.health_max_age_s:
            reasons.append("health_not_fresh")
        elif not self.gate.health_guard.allows_motion():
            reasons.append("robot_health")
        if not self.gate.link_watchdog.allows_motion():
            reasons.append("link_watchdog")
        if not mode_seen:
            reasons.append("motion_mode_not_seen")
        elif (
            motion_mode_age_s is None or motion_mode_age_s > self.motion_mode_max_age_s
        ):
            reasons.append("motion_mode_not_fresh")
        elif not self.gate.motion_mode_gate.allows_motion():
            reasons.append("motion_mode")
        if pose is None:
            reasons.append("pose_not_seen")
        elif not self.gate.geofence.allows_position(*pose):
            reasons.append("outside_geofence")

        movement_allowed = not reasons
        navigation_reasons = list(reasons)
        mapped = target_mode in {"HARDWARE_MAPPED_LAB", "HARDWARE_FULL_LAB"}
        if mapped:
            if not localization_seen:
                navigation_reasons.append("localization_not_seen")
            elif (
                localization_age_s is None
                or localization_age_s > self.localization_max_age_s
            ):
                navigation_reasons.append("localization_not_fresh")
            elif not self.gate.localization_gate.allows_navigation():
                navigation_reasons.append("localization_quality")
        return {
            "schema": "tfg.go2.live-motion-safety.v1",
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "target_mode": target_mode,
            "movement_allowed": movement_allowed,
            "navigation_allowed": not navigation_reasons,
            "blocking_reasons": reasons,
            "navigation_blocking_reasons": navigation_reasons,
            "inputs_seen": {
                "scan": scan_seen,
                "odom": odom_age_s is not None,
                "health": health_seen,
                "motion_mode": mode_seen,
                "localization": localization_seen,
            },
            "input_age_seconds": {
                "odom": odom_age_s,
                "scan": scan_age_s,
                "health": health_age_s,
                "motion_mode": motion_mode_age_s,
                "localization": localization_age_s,
            },
            "state": self.snapshot(),
        }
