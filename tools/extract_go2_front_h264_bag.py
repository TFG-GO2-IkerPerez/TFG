#!/usr/bin/env python3
"""Extract the observed Go2 front-camera H.264 wire variant offline.

The real bag observed in the laboratory does not match the vendor ROS IDL
(`uint64 time_frame` followed by three byte sequences).  Its serialized payload
is instead treated as an inferred wire contract:

    CDR_LE(options=trailing padding count) + uint64 time_frame
    + uint32 quality + uint32 payload_len + Annex-B H.264 + zero padding

This tool is intentionally offline.  It reads raw blobs or rosbag2 SQLite files
directly and never imports ROS client libraries, opens a network socket, or
publishes anything.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator, Sequence

MANIFEST_SCHEMA = "tfg.go2.front-h264-extraction.v1"
OBSERVED_WIRE_SCHEMA = (
    "cdr_le+uint64_time_frame+uint32_quality+"
    "uint32_payload_len+annex_b_h264+zero_padding"
)
DECLARED_THREE_ARRAY_IDL = (
    "uint64 time_frame; uint8[] video720p; " "uint8[] video360p; uint8[] video180p"
)
CDR_LE_REPRESENTATION_ID = b"\x00\x01"
FIXED_HEADER_SIZE = 20
ALLOWED_QUALITIES = frozenset({360, 720})
DEFAULT_MAX_PAYLOAD_BYTES = 16 * 1024 * 1024
DEFAULT_MAX_FRAMES = 1_000_000
DEFAULT_FFMPEG_TIMEOUT_SECONDS = 30.0


class ExtractionError(ValueError):
    """Raised when input does not satisfy the strict observed wire contract."""


@dataclass(frozen=True)
class ParsedFrame:
    """One validated frame from the observed wire variant."""

    time_frame: int
    quality: int
    payload: bytes
    nal_start_code_bytes: int
    first_nal_unit_type: int


@dataclass(frozen=True)
class SerializedSample:
    """Serialized CDR blob plus optional rosbag provenance."""

    data: bytes
    bag_timestamp_ns: int | None = None
    source: str | None = None


def sha256_file(path: Path) -> str:
    """Return a lowercase SHA-256 digest for a file."""

    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _annex_b_start_code_size(payload: bytes) -> int:
    if payload.startswith(b"\x00\x00\x00\x01"):
        return 4
    if payload.startswith(b"\x00\x00\x01"):
        return 3
    return 0


def _aligned_offset(offset: int, alignment: int) -> int:
    return offset + (-offset % alignment)


def is_three_array_idl_blob(
    blob: bytes | bytearray | memoryview,
    *,
    max_payload_bytes: int = DEFAULT_MAX_PAYLOAD_BYTES,
) -> bool:
    """Return whether *blob* is the vendor IDL layout with three byte arrays.

    Detection is structural and exact: CDR_LE, ``uint64``, three length-prefixed
    byte sequences, valid inter-field/final padding, and no trailing bytes.
    This schema is recognized only so it can be rejected explicitly.
    """

    data = bytes(blob)
    if (
        len(data) < 12
        or data[:2] != CDR_LE_REPRESENTATION_ID
        or data[2] != 0
        or data[3] > 3
    ):
        return False

    trailing_padding = data[3]
    logical_end = len(data) - trailing_padding
    if logical_end < 12 or any(data[logical_end:]):
        return False

    offset = 12
    non_empty_arrays = 0
    for index in range(3):
        aligned = _aligned_offset(offset, 4)
        if any(data[offset:aligned]) or aligned + 4 > logical_end:
            return False
        length = struct.unpack_from("<I", data, aligned)[0]
        if length > max_payload_bytes:
            return False
        offset = aligned + 4
        end = offset + length
        if end > logical_end:
            return False
        non_empty_arrays += int(length > 0)
        offset = end
        if index < 2:
            aligned = _aligned_offset(offset, 4)
            if any(data[offset:aligned]):
                return False
            offset = aligned
    expected_padding = (-logical_end) % 4
    return (
        non_empty_arrays > 0
        and offset == logical_end
        and trailing_padding == expected_padding
    )


def parse_observed_blob(
    blob: bytes | bytearray | memoryview,
    *,
    max_payload_bytes: int = DEFAULT_MAX_PAYLOAD_BYTES,
) -> ParsedFrame:
    """Parse one strict CDR_LE observed-variant blob.

    The function rejects the official three-array IDL, big-endian/other CDR
    encapsulations/options, invalid padding, unsupported qualities, inconsistent
    lengths, trailing bytes, and non-Annex-B payloads.
    """

    if max_payload_bytes <= 0:
        raise ValueError("max_payload_bytes must be positive")
    data = bytes(blob)
    if len(data) > FIXED_HEADER_SIZE + max_payload_bytes + 3:
        raise ExtractionError("serialized blob exceeds the configured size limit")
    if len(data) < FIXED_HEADER_SIZE:
        raise ExtractionError(
            f"serialized blob is truncated: {len(data)} < {FIXED_HEADER_SIZE}"
        )
    if data[:2] != CDR_LE_REPRESENTATION_ID:
        raise ExtractionError(
            "invalid CDR encapsulation: expected little-endian CDR id 00 01"
        )
    if data[2] != 0 or data[3] > 3:
        raise ExtractionError(
            "invalid CDR options: expected 00 followed by a padding count from 0 to 3"
        )
    if is_three_array_idl_blob(data, max_payload_bytes=max_payload_bytes):
        raise ExtractionError(
            "vendor three-array IDL detected; it is not the observed H.264 variant"
        )

    time_frame, quality, payload_len = struct.unpack_from("<QII", data, 4)
    if quality not in ALLOWED_QUALITIES:
        raise ExtractionError(
            f"unsupported quality {quality}; expected one of "
            f"{sorted(ALLOWED_QUALITIES)}"
        )
    if payload_len == 0:
        raise ExtractionError("payload_len must be greater than zero")
    if payload_len > max_payload_bytes:
        raise ExtractionError(
            f"payload_len {payload_len} exceeds limit {max_payload_bytes}"
        )
    unpadded_size = FIXED_HEADER_SIZE + payload_len
    expected_padding = (-unpadded_size) % 4
    declared_padding = data[3]
    if declared_padding != expected_padding:
        raise ExtractionError(
            f"CDR padding count {declared_padding} does not match "
            f"required padding {expected_padding}"
        )
    expected_size = unpadded_size + declared_padding
    if len(data) != expected_size:
        relation = "truncated" if len(data) < expected_size else "has trailing bytes"
        raise ExtractionError(
            f"serialized blob {relation}: got {len(data)}, expected {expected_size}"
        )

    if declared_padding and any(data[-declared_padding:]):
        raise ExtractionError("CDR trailing padding must contain only zero bytes")
    payload = data[FIXED_HEADER_SIZE:unpadded_size]
    start_code_size = _annex_b_start_code_size(payload)
    if start_code_size == 0:
        raise ExtractionError("H.264 payload does not begin with an Annex-B start code")
    if len(payload) == start_code_size:
        raise ExtractionError("Annex-B start code is not followed by a NAL unit")
    nal_header = payload[start_code_size]
    if nal_header & 0x80:
        raise ExtractionError("first H.264 NAL has forbidden_zero_bit set")
    nal_unit_type = nal_header & 0x1F
    if nal_unit_type == 0:
        raise ExtractionError("first H.264 NAL unit type is zero")

    return ParsedFrame(
        time_frame=time_frame,
        quality=quality,
        payload=payload,
        nal_start_code_bytes=start_code_size,
        first_nal_unit_type=nal_unit_type,
    )


def _natural_key(path: Path) -> tuple[object, ...]:
    return tuple(
        int(part) if part.isdigit() else part.lower()
        for part in re.split(r"(\d+)", path.name)
    )


def discover_rosbag2_sqlite_files(path: Path) -> list[Path]:
    """Resolve a rosbag2 directory, metadata file, or ``.db3`` file."""

    resolved = path.expanduser().resolve()
    if resolved.name == "metadata.yaml":
        resolved = resolved.parent
    if resolved.is_file():
        if resolved.suffix != ".db3":
            raise ExtractionError(f"not a rosbag2 SQLite file: {resolved}")
        return [resolved]
    if not resolved.is_dir():
        raise ExtractionError(f"input path does not exist: {resolved}")
    files = sorted(resolved.glob("*.db3"), key=_natural_key)
    if not files:
        raise ExtractionError(f"no .db3 files found in rosbag2 directory: {resolved}")
    return files


def _open_sqlite_read_only(path: Path) -> sqlite3.Connection:
    uri = f"{path.resolve().as_uri()}?mode=ro&immutable=1"
    try:
        connection = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        raise ExtractionError(
            f"cannot open rosbag2 SQLite file read-only: {path}"
        ) from exc
    connection.row_factory = sqlite3.Row
    return connection


def iter_rosbag2_samples(
    path: Path,
    *,
    topic: str = "/frontvideostream",
) -> tuple[Iterator[SerializedSample], dict[str, Any]]:
    """Return an offline iterator over serialized messages from SQLite bags."""

    if not topic.startswith("/") or topic == "/":
        raise ValueError("topic must be an absolute ROS topic")
    files = discover_rosbag2_sqlite_files(path)
    topic_records: list[dict[str, Any]] = []

    for db_path in files:
        with _open_sqlite_read_only(db_path) as connection:
            try:
                rows = connection.execute(
                    "SELECT id, name, type, serialization_format "
                    "FROM topics WHERE name = ? ORDER BY id",
                    (topic,),
                ).fetchall()
            except sqlite3.Error as exc:
                raise ExtractionError(
                    f"invalid rosbag2 SQLite schema in {db_path.name}"
                ) from exc
        if len(rows) > 1:
            raise ExtractionError(
                f"topic {topic!r} is declared more than once in {db_path.name}"
            )
        if rows:
            row = rows[0]
            if row["serialization_format"] != "cdr":
                raise ExtractionError(
                    f"topic {topic!r} uses unsupported serialization "
                    f"{row['serialization_format']!r}"
                )
            topic_records.append(
                {
                    "database": db_path.name,
                    "topic_id": int(row["id"]),
                    "topic": str(row["name"]),
                    "declared_type": str(row["type"]),
                    "serialization_format": str(row["serialization_format"]),
                }
            )

    if not topic_records:
        raise ExtractionError(f"topic {topic!r} is absent from the rosbag2 input")

    def generate() -> Iterator[SerializedSample]:
        for db_path in files:
            matching = [
                record for record in topic_records if record["database"] == db_path.name
            ]
            if not matching:
                continue
            topic_id = int(matching[0]["topic_id"])
            with _open_sqlite_read_only(db_path) as connection:
                try:
                    cursor = connection.execute(
                        "SELECT id, timestamp, data FROM messages "
                        "WHERE topic_id = ? ORDER BY timestamp, id",
                        (topic_id,),
                    )
                    for row in cursor:
                        yield SerializedSample(
                            data=bytes(row["data"]),
                            bag_timestamp_ns=int(row["timestamp"]),
                            source=f"{db_path.name}:messages/{int(row['id'])}",
                        )
                except sqlite3.Error as exc:
                    raise ExtractionError(
                        f"cannot read messages from {db_path.name}"
                    ) from exc

    descriptor = {
        "kind": "rosbag2_sqlite3",
        "path": str(path.expanduser().resolve()),
        "databases": [item.name for item in files],
        "topic": topic,
        "topic_records": topic_records,
    }
    return generate(), descriptor


def _coerce_sample(
    value: bytes | bytearray | memoryview | SerializedSample,
) -> SerializedSample:
    if isinstance(value, SerializedSample):
        return value
    if isinstance(value, (bytes, bytearray, memoryview)):
        return SerializedSample(data=bytes(value))
    raise TypeError(f"unsupported serialized sample type: {type(value).__name__}")


def _temporary_path(target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=target.parent
    )
    os.close(descriptor)
    return Path(name)


def _validate_output_paths(
    output_h264: Path,
    manifest_path: Path,
    first_frame_png: Path | None,
    *,
    overwrite: bool,
) -> tuple[Path, Path, Path | None]:
    h264 = output_h264.expanduser().resolve()
    manifest = manifest_path.expanduser().resolve()
    png = first_frame_png.expanduser().resolve() if first_frame_png else None
    if h264.suffix.lower() != ".h264":
        raise ExtractionError("output stream path must end in .h264")
    if manifest.suffix.lower() != ".json":
        raise ExtractionError("manifest path must end in .json")
    if png is not None and png.suffix.lower() != ".png":
        raise ExtractionError("first-frame path must end in .png")
    paths = [h264, manifest, *([png] if png else [])]
    if len(paths) != len(set(paths)):
        raise ExtractionError("output, manifest, and PNG paths must be distinct")
    if not overwrite:
        existing = [str(path) for path in paths if path.exists()]
        if existing:
            raise FileExistsError(f"refusing to overwrite existing output: {existing}")
    return h264, manifest, png


def export_first_frame_png(
    h264_path: Path,
    png_path: Path,
    *,
    ffmpeg_binary: str = "ffmpeg",
    timeout_seconds: float = DEFAULT_FFMPEG_TIMEOUT_SECONDS,
) -> None:
    """Decode the first frame with an offline, bounded ffmpeg subprocess."""

    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be positive")
    executable = shutil.which(ffmpeg_binary)
    if executable is None:
        raise ExtractionError(f"ffmpeg executable not found: {ffmpeg_binary}")
    command = [
        executable,
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "h264",
        "-i",
        str(h264_path),
        "-frames:v",
        "1",
        "-c:v",
        "png",
        "-f",
        "image2",
        str(png_path),
    ]
    try:
        result = subprocess.run(
            command,
            check=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        raise ExtractionError(
            f"ffmpeg exceeded the {timeout_seconds:g}s offline decode timeout"
        ) from exc
    if result.returncode != 0 or not png_path.is_file() or png_path.stat().st_size == 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise ExtractionError(f"ffmpeg could not export the first frame: {detail}")


def extract_samples(
    samples: Iterable[bytes | bytearray | memoryview | SerializedSample],
    *,
    output_h264: Path,
    manifest_path: Path,
    source_descriptor: dict[str, Any] | None = None,
    first_frame_png: Path | None = None,
    overwrite: bool = False,
    quality: int = 720,
    max_payload_bytes: int = DEFAULT_MAX_PAYLOAD_BYTES,
    max_frames: int = DEFAULT_MAX_FRAMES,
    ffmpeg_binary: str = "ffmpeg",
    ffmpeg_timeout_seconds: float = DEFAULT_FFMPEG_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Validate and extract serialized samples to an H.264 stream and manifest."""

    if max_frames <= 0:
        raise ValueError("max_frames must be positive")
    if quality not in ALLOWED_QUALITIES:
        raise ValueError(f"quality must be one of {sorted(ALLOWED_QUALITIES)}")
    h264, manifest, png = _validate_output_paths(
        output_h264, manifest_path, first_frame_png, overwrite=overwrite
    )
    h264_tmp = _temporary_path(h264)
    manifest_tmp = _temporary_path(manifest)
    png_tmp = _temporary_path(png) if png else None

    source_hash = hashlib.sha256()
    output_hash = hashlib.sha256()
    observed_quality_counts = {str(value): 0 for value in sorted(ALLOWED_QUALITIES)}
    extracted_quality_counts = {str(value): 0 for value in sorted(ALLOWED_QUALITIES)}
    frame_records: list[dict[str, Any]] = []
    observed_frame_count = 0
    total_payload_bytes = 0
    previous_time_frame: int | None = None
    qualities_at_previous_time: set[int] = set()
    duplicate_time_frames = 0
    first_observed_time_frame: int | None = None
    last_observed_time_frame: int | None = None

    try:
        with h264_tmp.open("wb") as stream:
            for index, raw_sample in enumerate(samples):
                if index >= max_frames:
                    raise ExtractionError(f"frame count exceeds limit {max_frames}")
                sample = _coerce_sample(raw_sample)
                blob = sample.data
                source_hash.update(struct.pack("<Q", len(blob)))
                source_hash.update(blob)
                try:
                    frame = parse_observed_blob(
                        blob, max_payload_bytes=max_payload_bytes
                    )
                except ExtractionError as exc:
                    location = sample.source or f"sample {index}"
                    raise ExtractionError(f"{location}: {exc}") from exc
                if (
                    previous_time_frame is not None
                    and frame.time_frame < previous_time_frame
                ):
                    raise ExtractionError(
                        f"{sample.source or f'sample {index}'}: time_frame "
                        f"{frame.time_frame} is lower than previous value "
                        f"{previous_time_frame}"
                    )
                if previous_time_frame == frame.time_frame:
                    if frame.quality in qualities_at_previous_time:
                        raise ExtractionError(
                            f"{sample.source or f'sample {index}'}: duplicate "
                            f"time_frame/quality pair "
                            f"({frame.time_frame}, {frame.quality})"
                        )
                    duplicate_time_frames += 1
                    qualities_at_previous_time.add(frame.quality)
                else:
                    qualities_at_previous_time = {frame.quality}
                previous_time_frame = frame.time_frame
                first_observed_time_frame = (
                    frame.time_frame
                    if first_observed_time_frame is None
                    else first_observed_time_frame
                )
                last_observed_time_frame = frame.time_frame
                observed_frame_count += 1
                observed_quality_counts[str(frame.quality)] += 1
                if frame.quality != quality:
                    continue

                stream.write(frame.payload)
                output_hash.update(frame.payload)
                total_payload_bytes += len(frame.payload)
                extracted_quality_counts[str(frame.quality)] += 1
                frame_records.append(
                    {
                        "index": len(frame_records),
                        "source_index": index,
                        "time_frame": frame.time_frame,
                        "bag_timestamp_ns": sample.bag_timestamp_ns,
                        "quality": frame.quality,
                        "payload_bytes": len(frame.payload),
                        "payload_sha256": hashlib.sha256(frame.payload).hexdigest(),
                        "cdr_trailing_padding_bytes": blob[3],
                        "nal_start_code_bytes": frame.nal_start_code_bytes,
                        "first_nal_unit_type": frame.first_nal_unit_type,
                    }
                )
            stream.flush()
            os.fsync(stream.fileno())

        if not frame_records:
            raise ExtractionError(
                f"input contains no frames for selected quality {quality}"
            )
        if png is not None and png_tmp is not None:
            export_first_frame_png(
                h264_tmp,
                png_tmp,
                ffmpeg_binary=ffmpeg_binary,
                timeout_seconds=ffmpeg_timeout_seconds,
            )

        descriptor = dict(source_descriptor or {"kind": "serialized_blobs"})
        report: dict[str, Any] = {
            "schema": MANIFEST_SCHEMA,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "diagnostic_only": True,
            "movement_authority": "none",
            "source": descriptor,
            "wire_contract": {
                "schema_observed": OBSERVED_WIRE_SCHEMA,
                "schema_inferred": True,
                "inference_basis": "real_rosbag2_wire_observation",
                "cdr_encapsulation": "CDR_LE_0x0001",
                "endianness": "little",
                "allowed_quality_values": sorted(ALLOWED_QUALITIES),
                "selected_quality": quality,
                "declared_three_array_idl": DECLARED_THREE_ARRAY_IDL,
                "declared_three_array_idl_accepted": False,
            },
            "counts": {
                "serialized_messages_validated": observed_frame_count,
                "frames_extracted": len(frame_records),
                "frames_skipped_quality": observed_frame_count - len(frame_records),
                "payload_bytes": total_payload_bytes,
                "quality_observed": observed_quality_counts,
                "quality_extracted": extracted_quality_counts,
            },
            "time_frame": {
                "first_observed": first_observed_time_frame,
                "last_observed": last_observed_time_frame,
                "first_extracted": frame_records[0]["time_frame"],
                "last_extracted": frame_records[-1]["time_frame"],
                "monotonic_non_decreasing": True,
                "strictly_increasing": duplicate_time_frames == 0,
                "duplicate_timestamp_other_quality_count": duplicate_time_frames,
            },
            "hashes": {
                "serialized_message_stream_sha256": source_hash.hexdigest(),
                "serialized_message_stream_construction": (
                    "sha256(concat(uint64_le(blob_len), blob))"
                ),
                "h264_sha256": output_hash.hexdigest(),
            },
            "outputs": {
                "h264": {
                    "path": str(h264),
                    "bytes": total_payload_bytes,
                    "sha256": output_hash.hexdigest(),
                },
                "first_frame_png": None,
            },
            "frames": frame_records,
        }
        if png is not None and png_tmp is not None:
            png_hash = sha256_file(png_tmp)
            report["hashes"]["first_frame_png_sha256"] = png_hash
            report["outputs"]["first_frame_png"] = {
                "path": str(png),
                "bytes": png_tmp.stat().st_size,
                "sha256": png_hash,
                "decoder": "ffmpeg_offline_first_frame",
            }

        with manifest_tmp.open("w", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2, ensure_ascii=True, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())

        if png is not None and png_tmp is not None:
            os.replace(png_tmp, png)
            png_tmp = None
        os.replace(h264_tmp, h264)
        h264_tmp = None
        os.replace(manifest_tmp, manifest)
        manifest_tmp = None
        return report
    finally:
        for temporary in (h264_tmp, manifest_tmp, png_tmp):
            if temporary is not None:
                temporary.unlink(missing_ok=True)


def _load_input(
    path: Path,
    *,
    input_format: str,
    topic: str,
) -> tuple[Iterable[SerializedSample], dict[str, Any]]:
    resolved = path.expanduser().resolve()
    selected_format = input_format
    if input_format == "auto":
        if (
            resolved.is_dir()
            or resolved.suffix == ".db3"
            or resolved.name == "metadata.yaml"
        ):
            selected_format = "rosbag2"
        else:
            selected_format = "blob"
    if selected_format == "rosbag2":
        return iter_rosbag2_samples(resolved, topic=topic)
    if selected_format == "blob":
        if not resolved.is_file():
            raise ExtractionError(f"raw blob input is not a file: {resolved}")
        blob = resolved.read_bytes()
        return [SerializedSample(blob, source=resolved.name)], {
            "kind": "raw_cdr_blob",
            "path": str(resolved),
            "bytes": len(blob),
            "sha256": hashlib.sha256(blob).hexdigest(),
        }
    raise ValueError(f"unsupported input format: {input_format}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Offline extractor for the observed Go2 front H.264 CDR variant. "
            "It never connects to ROS or the robot."
        )
    )
    parser.add_argument(
        "input", type=Path, help="Rosbag2 directory/.db3 or raw CDR blob"
    )
    parser.add_argument("--output", required=True, type=Path, help="Output .h264 path")
    parser.add_argument(
        "--manifest",
        type=Path,
        help="Output JSON manifest (default: <output>.manifest.json)",
    )
    parser.add_argument(
        "--input-format",
        choices=("auto", "rosbag2", "blob"),
        default="auto",
    )
    parser.add_argument("--topic", default="/frontvideostream")
    parser.add_argument(
        "--quality",
        type=int,
        choices=sorted(ALLOWED_QUALITIES),
        default=720,
        help="Extract one independent H.264 quality stream (default: 720)",
    )
    parser.add_argument(
        "--first-frame-png",
        type=Path,
        help="Optionally decode the first frame to PNG with bounded offline ffmpeg",
    )
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument(
        "--ffmpeg-timeout-seconds",
        type=float,
        default=DEFAULT_FFMPEG_TIMEOUT_SECONDS,
    )
    parser.add_argument(
        "--max-payload-bytes", type=int, default=DEFAULT_MAX_PAYLOAD_BYTES
    )
    parser.add_argument("--max-frames", type=int, default=DEFAULT_MAX_FRAMES)
    parser.add_argument("--overwrite", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    output = args.output.expanduser().resolve()
    manifest = (
        args.manifest.expanduser().resolve()
        if args.manifest
        else output.with_suffix(output.suffix + ".manifest.json")
    )
    try:
        samples, source = _load_input(
            args.input,
            input_format=args.input_format,
            topic=args.topic,
        )
        report = extract_samples(
            samples,
            output_h264=output,
            manifest_path=manifest,
            source_descriptor=source,
            first_frame_png=args.first_frame_png,
            overwrite=args.overwrite,
            quality=args.quality,
            max_payload_bytes=args.max_payload_bytes,
            max_frames=args.max_frames,
            ffmpeg_binary=args.ffmpeg,
            ffmpeg_timeout_seconds=args.ffmpeg_timeout_seconds,
        )
    except (ExtractionError, OSError, ValueError) as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 2

    print(
        json.dumps(
            {
                "status": "PASS",
                "frames_extracted": report["counts"]["frames_extracted"],
                "output": report["outputs"]["h264"]["path"],
                "manifest": str(manifest),
                "diagnostic_only": True,
                "movement_authority": "none",
            },
            ensure_ascii=True,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
