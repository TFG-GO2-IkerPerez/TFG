#!/usr/bin/env python3
"""Bounded, offline summary of captured Go2 SportModeState RTPS samples.

The pcap path only invokes ``tshark`` to read RTPS DATA payloads.  It never
opens a socket, creates a ROS node, subscribes to DDS, or publishes anything.
For fixture-driven tests, ``--hex-fixture`` accepts one hex payload per line or
``<capture_time_seconds> <hex_payload>`` per line.  Comments start with ``#``.
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence


SCHEMA = "tfg.go2.sport_mode_capture_summary.v1"
STATIONARY_THRESHOLDS = {
    "max_linear_speed_m_s": 0.05,
    "max_abs_yaw_speed_rad_s": 0.10,
    "max_gyro_norm_rad_s": 0.10,
    "gravity_m_s2": 9.81,
    "max_abs_acceleration_from_gravity_m_s2": 0.75,
    "min_evaluated_samples": 1,
    "min_stationary_fraction": 0.95,
}


class AnalyzerError(RuntimeError):
    """Raised for a bounded analyzer input or dependency failure."""


class DependencyError(AnalyzerError):
    """Raised when a required offline dependency is unavailable."""


@dataclass(frozen=True)
class PayloadSample:
    timestamp_s: float | None
    payload: bytes


Decoder = Callable[[bytes], object]


def _load_message_type() -> type:
    """Load the official Unitree SDK2 Python DDS type lazily."""
    try:
        from unitree_sdk2py.idl.unitree_go.msg.dds_._SportModeState_ import (
            SportModeState_,
        )
    except ModuleNotFoundError as exc:
        raise DependencyError(
            "SportModeState decoding requires the installed Unitree SDK2 Python "
            "package and Cyclone DDS Python bindings "
            "(unitree_sdk2py/cyclonedds)."
        ) from exc
    except ImportError as exc:
        raise DependencyError(
            "The installed Unitree SDK2 SportModeState DDS type could not be "
            "imported; source the SDK environment before running this analyzer."
        ) from exc
    return SportModeState_


def _decode_payload(payload: bytes, message_type: type) -> object:
    """Decode either a tshark RTPS body or a complete CDR-encapsulated sample."""
    has_header_first = len(payload) >= 4 and payload[:2] == b"\x00\x01"
    attempts = (has_header_first, not has_header_first)
    last_error: Exception | None = None
    for has_header in attempts:
        try:
            return message_type.deserialize(payload, has_header=has_header)
        except Exception as exc:
            last_error = exc
    raise ValueError("invalid SportModeState CDR payload") from last_error


def _run_tshark(input_path: Path, *, field: str) -> tuple[list[PayloadSample], int]:
    tshark = shutil.which("tshark")
    if tshark is None:
        raise DependencyError(
            "pcap analysis requires tshark on PATH; install Wireshark/tshark "
            "or use --hex-fixture for offline fixtures."
        )

    command = [
        tshark,
        "-r",
        str(input_path),
        "-2",
        "-Y",
        field,
        "-T",
        "fields",
        "-E",
        "separator=\t",
        "-E",
        "occurrence=f",
        "-e",
        "frame.time_epoch",
        "-e",
        "rtps.reassembled.data",
        "-e",
        field,
    ]
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise AnalyzerError(
            f"tshark could not read the pcap (exit {result.returncode})"
        )

    payloads: list[PayloadSample] = []
    malformed = 0
    for line in result.stdout.splitlines():
        columns = line.split("\t")
        if len(columns) < 3:
            malformed += 1
            continue
        timestamp = _parse_timestamp(columns[0])
        encoded = columns[1] or columns[2]
        if not encoded:
            malformed += 1
            continue
        try:
            payload = bytes.fromhex(encoded)
        except ValueError:
            malformed += 1
            continue
        payloads.append(PayloadSample(timestamp, payload))
    return payloads, malformed


def extract_pcap_payloads(input_path: Path) -> tuple[list[PayloadSample], int]:
    """Extract RTPS serialized DATA payloads without returning packet metadata."""
    # Wireshark 4.x exposes the serialized DATA bytes as rtps.issueData.  The
    # second spelling keeps the tool usable with older tshark builds.
    payloads, malformed = _run_tshark(input_path, field="rtps.issueData")
    if payloads or malformed:
        return payloads, malformed
    return _run_tshark(input_path, field="rtps.data.serialize_data")


def _parse_timestamp(value: str) -> float | None:
    if not value:
        return None
    try:
        timestamp = float(value)
    except ValueError:
        return None
    return timestamp if math.isfinite(timestamp) else None


def load_hex_fixture(path: Path) -> tuple[list[PayloadSample], int]:
    """Read raw hex payload fixtures, optionally prefixed by capture time."""
    payloads: list[PayloadSample] = []
    malformed = 0
    try:
        lines = path.read_text(encoding="ascii").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise AnalyzerError("could not read the hex fixture") from exc

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = stripped.split()
        timestamp: float | None = None
        encoded = parts[0]
        if len(parts) == 2:
            timestamp = _parse_timestamp(parts[0])
            encoded = parts[1]
            if timestamp is None:
                malformed += 1
                continue
        elif len(parts) != 1:
            malformed += 1
            continue
        encoded = encoded.removeprefix("0x")
        try:
            payloads.append(PayloadSample(timestamp, bytes.fromhex(encoded)))
        except ValueError:
            malformed += 1
    return payloads, malformed


def _round(value: float) -> float:
    return round(float(value), 6)


def _number(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _vector(message: object, field: str, dimensions: int) -> list[float | None]:
    value = getattr(message, field, None)
    try:
        values = list(value)
    except TypeError:
        values = []
    return [
        _number(values[index]) if index < len(values) else None
        for index in range(dimensions)
    ]


def _vector_stats(
    rows: Iterable[Sequence[float | None]], dimensions: int
) -> dict[str, object]:
    materialized = [list(row) for row in rows]
    values_by_component: list[list[float]] = []
    finite_samples = 0
    for row in materialized:
        finite_row = len(row) == dimensions and all(
            value is not None and math.isfinite(value) for value in row
        )
        finite_samples += int(finite_row)
    for index in range(dimensions):
        values_by_component.append(
            [
                float(row[index])
                for row in materialized
                if len(row) == dimensions
                and row[index] is not None
                and math.isfinite(row[index])
            ]
        )

    def component_stat(values: list[float], kind: str) -> float | None:
        if not values:
            return None
        if kind == "min":
            return _round(min(values))
        if kind == "max":
            return _round(max(values))
        if kind == "mean":
            return _round(sum(values) / len(values))
        return _round(math.sqrt(sum(value * value for value in values) / len(values)))

    return {
        "sample_count": len(materialized),
        "finite_sample_count": finite_samples,
        "finite_value_count": sum(len(values) for values in values_by_component),
        "min": [component_stat(values, "min") for values in values_by_component],
        "max": [component_stat(values, "max") for values in values_by_component],
        "mean": [component_stat(values, "mean") for values in values_by_component],
        "rms": [component_stat(values, "rms") for values in values_by_component],
    }


def _scalar_stats(values: Iterable[float | None]) -> dict[str, object]:
    return _vector_stats(([value] for value in values), 1)


def _stationary(records: list[tuple[float | None, object]]) -> dict[str, object]:
    evaluated = 0
    within = 0
    for _, message in records:
        velocity = _vector(message, "velocity", 3)
        gyro = _vector(getattr(message, "imu_state", object()), "gyroscope", 3)
        acceleration = _vector(
            getattr(message, "imu_state", object()), "accelerometer", 3
        )
        yaw_speed = _number(getattr(message, "yaw_speed", None))
        values = velocity + gyro + acceleration + [yaw_speed]
        if any(value is None for value in values):
            continue
        evaluated += 1
        linear_speed = math.sqrt(sum(value * value for value in velocity))
        gyro_norm = math.sqrt(sum(value * value for value in gyro))
        acceleration_norm = math.sqrt(sum(value * value for value in acceleration))
        sample_within = (
            linear_speed <= STATIONARY_THRESHOLDS["max_linear_speed_m_s"]
            and abs(yaw_speed) <= STATIONARY_THRESHOLDS["max_abs_yaw_speed_rad_s"]
            and gyro_norm <= STATIONARY_THRESHOLDS["max_gyro_norm_rad_s"]
            and abs(acceleration_norm - STATIONARY_THRESHOLDS["gravity_m_s2"])
            <= STATIONARY_THRESHOLDS["max_abs_acceleration_from_gravity_m_s2"]
        )
        within += int(sample_within)

    fraction = _round(within / evaluated) if evaluated else None
    enough_data = evaluated >= STATIONARY_THRESHOLDS["min_evaluated_samples"]
    is_stationary = (
        None
        if not enough_data
        else fraction >= STATIONARY_THRESHOLDS["min_stationary_fraction"]
    )
    return {
        "assessment": (
            "insufficient_data"
            if is_stationary is None
            else "stationary" if is_stationary else "not_stationary"
        ),
        "is_stationary": is_stationary,
        "evaluated_sample_count": evaluated,
        "within_threshold_sample_count": within,
        "within_threshold_fraction": fraction,
        "thresholds": STATIONARY_THRESHOLDS,
    }


def summarize_payloads(
    payloads: Iterable[PayloadSample],
    *,
    source_kind: str,
    initial_malformed_count: int = 0,
    decoder: Decoder | None = None,
) -> dict[str, object]:
    """Decode and summarize samples; ``decoder`` is injectable for unit tests."""
    if decoder is None:
        message_type = _load_message_type()

        def decode_payload(payload: bytes) -> object:
            return _decode_payload(payload, message_type)

        decoder = decode_payload

    records: list[tuple[float | None, object]] = []
    malformed = initial_malformed_count
    extracted = 0
    for sample in payloads:
        extracted += 1
        try:
            records.append((sample.timestamp_s, decoder(sample.payload)))
        except Exception:
            malformed += 1

    messages = [message for _, message in records]
    imu_states = [getattr(message, "imu_state", object()) for message in messages]
    times = sorted(
        timestamp
        for timestamp, _ in records
        if timestamp is not None and math.isfinite(timestamp)
    )
    span = _round(times[-1] - times[0]) if len(times) >= 2 else None
    timestamp_sample_count = len(times)
    rate = (
        _round((timestamp_sample_count - 1) / span)
        if span and timestamp_sample_count >= 2
        else None
    )

    summary: dict[str, object] = {
        "schema": SCHEMA,
        "source_kind": source_kind,
        "read_only": True,
        "network_access": "none",
        "ros_publish": "never",
        "extracted_payload_count": extracted,
        "sample_count": len(messages),
        "malformed_count": malformed,
        "timing": {
            "timestamp_sample_count": timestamp_sample_count,
            "first_timestamp_s": _round(times[0]) if times else None,
            "last_timestamp_s": _round(times[-1]) if times else None,
            "span_s": span,
            "sample_rate_hz": rate,
            "rate_definition": "(timestamped_samples - 1) / timestamp_span_s",
        },
        "mode_set": sorted(
            {
                int(value)
                for value in (
                    _number(getattr(message, "mode", None)) for message in messages
                )
                if value is not None
            }
        ),
        "gait_type_set": sorted(
            {
                int(value)
                for value in (
                    _number(getattr(message, "gait_type", None)) for message in messages
                )
                if value is not None
            }
        ),
        "stats": {
            "imu": {
                "quaternion": _vector_stats(
                    (_vector(state, "quaternion", 4) for state in imu_states), 4
                ),
                "gyroscope_rad_s": _vector_stats(
                    (_vector(state, "gyroscope", 3) for state in imu_states), 3
                ),
                "accelerometer_m_s2": _vector_stats(
                    (_vector(state, "accelerometer", 3) for state in imu_states), 3
                ),
                "rpy_rad": _vector_stats(
                    (_vector(state, "rpy", 3) for state in imu_states), 3
                ),
            },
            "pose": {
                "position_m": _vector_stats(
                    (_vector(message, "position", 3) for message in messages), 3
                ),
                "body_height_m": _scalar_stats(
                    _number(getattr(message, "body_height", None))
                    for message in messages
                ),
            },
            "velocity": {
                "linear_m_s": _vector_stats(
                    (_vector(message, "velocity", 3) for message in messages), 3
                ),
                "yaw_speed_rad_s": _scalar_stats(
                    _number(getattr(message, "yaw_speed", None)) for message in messages
                ),
            },
        },
        "stationary": _stationary(records),
    }
    return summary


def analyze_pcap(path: Path) -> dict[str, object]:
    if not path.is_file():
        raise AnalyzerError("pcap input does not exist or is not a regular file")
    payloads, malformed = extract_pcap_payloads(path)
    return summarize_payloads(
        payloads,
        source_kind="pcap",
        initial_malformed_count=malformed,
    )


def analyze_hex_fixture(path: Path) -> dict[str, object]:
    payloads, malformed = load_hex_fixture(path)
    return summarize_payloads(
        payloads,
        source_kind="hex_fixture",
        initial_malformed_count=malformed,
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Offline, read-only Go2 SportModeState pcap analyzer"
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--pcap", type=Path, help="captured pcap input")
    group.add_argument(
        "--hex-fixture",
        type=Path,
        help="ASCII fixture: HEX or '<timestamp_seconds> HEX' per line",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        summary = (
            analyze_pcap(args.pcap)
            if args.pcap is not None
            else analyze_hex_fixture(args.hex_fixture)
        )
    except AnalyzerError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(summary, ensure_ascii=True, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
