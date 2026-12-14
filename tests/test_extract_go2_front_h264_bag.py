from __future__ import annotations

import ast
import hashlib
import json
import shutil
import sqlite3
import struct
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))

from extract_go2_front_h264_bag import (  # noqa: E402
    CDR_LE_REPRESENTATION_ID,
    DECLARED_THREE_ARRAY_IDL,
    MANIFEST_SCHEMA,
    OBSERVED_WIRE_SCHEMA,
    ExtractionError,
    SerializedSample,
    export_first_frame_png,
    extract_samples,
    is_three_array_idl_blob,
    main,
    parse_observed_blob,
)

TOOL = TOOLS / "extract_go2_front_h264_bag.py"


def observed_blob(
    *,
    time_frame: int = 100,
    quality: int = 720,
    payload: bytes = b"\x00\x00\x00\x01\x67\x64\x00\x1f",
    encapsulation_id: bytes = CDR_LE_REPRESENTATION_ID,
    options_high: int = 0,
    trailing_padding: bytes | None = None,
    payload_len: int | None = None,
    trailing: bytes = b"",
) -> bytes:
    length = len(payload) if payload_len is None else payload_len
    body = struct.pack("<QII", time_frame, quality, length) + payload
    if trailing_padding is None:
        trailing_padding = b"\x00" * (-(4 + len(body)) % 4)
    return (
        encapsulation_id
        + bytes((options_high, len(trailing_padding)))
        + body
        + trailing_padding
        + trailing
    )


def three_array_idl_blob(
    *,
    time_frame: int = 100,
    video720p: bytes = b"\xff\xd8\xff\xdb",
    video360p: bytes = b"\xff\xd8\xff\xc0",
    video180p: bytes = b"\xff\xd8\xff\xd9",
) -> bytes:
    body = bytearray(struct.pack("<Q", time_frame))
    for payload in (video720p, video360p, video180p):
        absolute_size = 4 + len(body)
        body.extend(b"\x00" * (-absolute_size % 4))
        body.extend(struct.pack("<I", len(payload)))
        body.extend(payload)
    padding = b"\x00" * (-(4 + len(body)) % 4)
    return CDR_LE_REPRESENTATION_ID + bytes((0, len(padding))) + bytes(body) + padding


def test_parse_valid_observed_blob_accepts_three_and_four_byte_start_codes() -> None:
    first = parse_observed_blob(observed_blob())
    second = parse_observed_blob(
        observed_blob(
            time_frame=101,
            quality=360,
            payload=b"\x00\x00\x01\x65\x88\x84",
        )
    )

    assert first.time_frame == 100
    assert first.quality == 720
    assert first.nal_start_code_bytes == 4
    assert first.first_nal_unit_type == 7
    assert second.quality == 360
    assert second.nal_start_code_bytes == 3
    assert second.first_nal_unit_type == 5


@pytest.mark.parametrize(
    ("blob", "message"),
    [
        (observed_blob(encapsulation_id=b"\x00\x00"), "encapsulation"),
        (observed_blob(encapsulation_id=b"\x00\x07"), "encapsulation"),
        (observed_blob(options_high=1), "CDR options"),
        (
            observed_blob(
                payload=b"\x00\x00\x00\x01\x67\x64\x00",
                trailing_padding=b"\x01",
            ),
            "padding must contain",
        ),
        (observed_blob(quality=180), "unsupported quality"),
        (observed_blob(quality=1080), "unsupported quality"),
        (observed_blob(payload_len=999, trailing_padding=b"\x00"), "truncated"),
        (observed_blob(trailing=b"\x00"), "trailing bytes"),
        (observed_blob(payload=b"\x00\x00\x00\x02\x67"), "Annex-B"),
        (observed_blob(payload=b"\x00\x00\x00\x01"), "not followed"),
        (observed_blob(payload=b"\x00\x00\x00\x01\x80"), "forbidden_zero_bit"),
        (observed_blob(payload=b"\x00\x00\x00\x01\x00"), "unit type is zero"),
    ],
)
def test_parse_rejects_invalid_wire_contract(blob: bytes, message: str) -> None:
    with pytest.raises(ExtractionError, match=message):
        parse_observed_blob(blob)


def test_parse_enforces_limits_before_trusting_declared_length() -> None:
    with pytest.raises(ExtractionError, match="size limit"):
        parse_observed_blob(observed_blob(payload=b"x" * 65), max_payload_bytes=64)
    with pytest.raises(ExtractionError, match="greater than zero"):
        parse_observed_blob(observed_blob(payload=b"", payload_len=0))


def test_three_array_vendor_idl_is_recognized_and_never_accepted() -> None:
    blob = three_array_idl_blob()

    assert is_three_array_idl_blob(blob) is True
    with pytest.raises(ExtractionError):
        parse_observed_blob(blob)


def test_three_array_idl_cannot_masquerade_as_observed_variant() -> None:
    # The first sequence length deliberately equals an allowed quality. Its data
    # begins with a plausible payload length and Annex-B bytes, but the remaining
    # two arrays make the exact vendor schema detectable.
    first_array = struct.pack("<I", 716) + b"\x00\x00\x00\x01\x67" + b"\x55" * (720 - 9)
    blob = three_array_idl_blob(
        video720p=first_array,
        video360p=b"jpeg360",
        video180p=b"jpeg180",
    )

    assert is_three_array_idl_blob(blob) is True
    with pytest.raises(ExtractionError, match="three-array IDL"):
        parse_observed_blob(blob)


def test_extract_samples_writes_stream_and_evidence_manifest(tmp_path: Path) -> None:
    first_payload = b"\x00\x00\x00\x01\x67\x64\x00\x1f"
    second_payload = b"\x00\x00\x01\x65\x88\x84"
    blobs = [
        SerializedSample(
            observed_blob(time_frame=100, quality=720, payload=first_payload),
            bag_timestamp_ns=1_000,
            source="bag_0.db3:messages/1",
        ),
        SerializedSample(
            observed_blob(time_frame=110, quality=360, payload=second_payload),
            bag_timestamp_ns=2_000,
            source="bag_0.db3:messages/2",
        ),
    ]
    output = tmp_path / "front.h264"
    manifest = tmp_path / "front.manifest.json"

    report = extract_samples(
        blobs,
        output_h264=output,
        manifest_path=manifest,
        source_descriptor={"kind": "synthetic_test"},
    )

    expected_stream = first_payload
    assert output.read_bytes() == expected_stream
    assert json.loads(manifest.read_text(encoding="utf-8")) == report
    assert report["schema"] == MANIFEST_SCHEMA
    assert report["diagnostic_only"] is True
    assert report["movement_authority"] == "none"
    assert report["wire_contract"]["schema_observed"] == OBSERVED_WIRE_SCHEMA
    assert report["wire_contract"]["schema_inferred"] is True
    assert report["wire_contract"]["selected_quality"] == 720
    assert report["wire_contract"]["declared_three_array_idl"] == (
        DECLARED_THREE_ARRAY_IDL
    )
    assert report["wire_contract"]["declared_three_array_idl_accepted"] is False
    assert report["counts"] == {
        "serialized_messages_validated": 2,
        "frames_extracted": 1,
        "frames_skipped_quality": 1,
        "payload_bytes": len(expected_stream),
        "quality_observed": {"360": 1, "720": 1},
        "quality_extracted": {"360": 0, "720": 1},
    }
    assert report["time_frame"] == {
        "first_observed": 100,
        "last_observed": 110,
        "first_extracted": 100,
        "last_extracted": 100,
        "monotonic_non_decreasing": True,
        "strictly_increasing": True,
        "duplicate_timestamp_other_quality_count": 0,
    }
    assert (
        report["hashes"]["h264_sha256"] == hashlib.sha256(expected_stream).hexdigest()
    )
    assert len(report["frames"]) == 1
    assert report["frames"][0]["bag_timestamp_ns"] == 1_000
    assert (
        report["frames"][0]["payload_sha256"]
        == hashlib.sha256(first_payload).hexdigest()
    )


@pytest.mark.parametrize(
    ("blobs", "message"),
    [
        (
            [observed_blob(time_frame=100), observed_blob(time_frame=100)],
            "duplicate time_frame/quality",
        ),
        (
            [observed_blob(time_frame=100), observed_blob(time_frame=99)],
            "lower than previous",
        ),
    ],
)
def test_extract_rejects_non_monotonic_time_and_leaves_no_outputs(
    tmp_path: Path, blobs: list[bytes], message: str
) -> None:
    output = tmp_path / "front.h264"
    manifest = tmp_path / "front.json"

    with pytest.raises(ExtractionError, match=message):
        extract_samples(
            blobs,
            output_h264=output,
            manifest_path=manifest,
        )

    assert not output.exists()
    assert not manifest.exists()
    assert not list(tmp_path.glob(".*.tmp"))


def test_same_time_frame_is_valid_for_distinct_quality_streams(tmp_path: Path) -> None:
    report = extract_samples(
        [
            observed_blob(time_frame=100, quality=360),
            observed_blob(time_frame=100, quality=720),
            observed_blob(time_frame=101, quality=360),
        ],
        output_h264=tmp_path / "front.h264",
        manifest_path=tmp_path / "front.json",
    )

    assert report["time_frame"] == {
        "first_observed": 100,
        "last_observed": 101,
        "first_extracted": 100,
        "last_extracted": 100,
        "monotonic_non_decreasing": True,
        "strictly_increasing": False,
        "duplicate_timestamp_other_quality_count": 1,
    }


def _create_sqlite_bag(
    path: Path,
    blobs: list[bytes],
    *,
    serialization_format: str = "cdr",
    topic: str = "/frontvideostream",
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    try:
        connection.executescript(
            """
            CREATE TABLE topics(
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                type TEXT NOT NULL,
                serialization_format TEXT NOT NULL,
                offered_qos_profiles TEXT NOT NULL
            );
            CREATE TABLE messages(
                id INTEGER PRIMARY KEY,
                topic_id INTEGER NOT NULL,
                timestamp INTEGER NOT NULL,
                data BLOB NOT NULL
            );
            """
        )
        connection.execute(
            "INSERT INTO topics VALUES(1, ?, ?, ?, '')",
            (
                topic,
                "unitree_go/msg/Go2FrontVideoData",
                serialization_format,
            ),
        )
        for index, blob in enumerate(blobs, start=1):
            connection.execute(
                "INSERT INTO messages VALUES(?, 1, ?, ?)",
                (index, index * 1_000, blob),
            )
        connection.commit()
    finally:
        connection.close()


def test_cli_reads_rosbag2_sqlite_without_ros_runtime(tmp_path: Path) -> None:
    bag = tmp_path / "bag"
    _create_sqlite_bag(
        bag / "segment_0.db3",
        [observed_blob(time_frame=10), observed_blob(time_frame=20)],
    )
    output = tmp_path / "stream.h264"
    manifest = tmp_path / "manifest.json"

    result = main(
        [
            str(bag),
            "--input-format",
            "rosbag2",
            "--output",
            str(output),
            "--manifest",
            str(manifest),
        ]
    )

    report = json.loads(manifest.read_text(encoding="utf-8"))
    assert result == 0
    assert report["source"]["kind"] == "rosbag2_sqlite3"
    assert report["source"]["topic"] == "/frontvideostream"
    assert report["source"]["topic_records"][0]["serialization_format"] == "cdr"
    assert report["source"]["topic_records"][0]["declared_type"] == (
        "unitree_go/msg/Go2FrontVideoData"
    )
    assert report["counts"]["frames_extracted"] == 2
    assert output.is_file()


def test_rosbag_reader_rejects_non_cdr_and_missing_topic(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bag = tmp_path / "bag"
    _create_sqlite_bag(
        bag / "segment_0.db3",
        [observed_blob()],
        serialization_format="cdr2",
    )

    assert main([str(bag), "--output", str(tmp_path / "bad.h264")]) == 2
    assert "unsupported serialization" in capsys.readouterr().err

    other_bag = tmp_path / "other"
    _create_sqlite_bag(
        other_bag / "segment_0.db3",
        [observed_blob()],
        topic="/different_topic",
    )
    assert main([str(other_bag), "--output", str(tmp_path / "none.h264")]) == 2
    assert "absent" in capsys.readouterr().err


def test_cli_supports_a_single_raw_blob_and_refuses_overwrite(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "frame.cdr"
    source.write_bytes(observed_blob())
    output = tmp_path / "frame.h264"

    assert main([str(source), "--output", str(output)]) == 0
    assert output.read_bytes().startswith(b"\x00\x00\x00\x01")
    assert main([str(source), "--output", str(output)]) == 2
    assert "refusing to overwrite" in capsys.readouterr().err


def test_first_frame_export_invokes_ffmpeg_without_shell(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h264 = tmp_path / "input with spaces.h264"
    png = tmp_path / "output with spaces.png"
    h264.write_bytes(b"\x00\x00\x00\x01\x67")
    observed: dict[str, object] = {}

    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        observed["command"] = command
        observed["kwargs"] = kwargs
        png.write_bytes(b"\x89PNG\r\n\x1a\n")
        return subprocess.CompletedProcess(command, 0, b"", b"")

    monkeypatch.setattr(shutil, "which", lambda _binary: "/usr/bin/ffmpeg")
    monkeypatch.setattr(subprocess, "run", fake_run)

    export_first_frame_png(h264, png, timeout_seconds=3.0)

    assert observed["command"] == [
        "/usr/bin/ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "h264",
        "-i",
        str(h264),
        "-frames:v",
        "1",
        "-c:v",
        "png",
        "-f",
        "image2",
        str(png),
    ]
    kwargs = observed["kwargs"]
    assert isinstance(kwargs, dict)
    assert kwargs["stdin"] is subprocess.DEVNULL
    assert kwargs["timeout"] == 3.0
    assert "shell" not in kwargs


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is unavailable")
def test_ffmpeg_option_exports_a_real_first_frame_offline(tmp_path: Path) -> None:
    elementary_stream = tmp_path / "generated.h264"
    generated = subprocess.run(
        [
            shutil.which("ffmpeg") or "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=32x32:r=1:d=1",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-f",
            "h264",
            "-y",
            str(elementary_stream),
        ],
        check=False,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=20,
    )
    if generated.returncode != 0:
        pytest.skip("ffmpeg does not provide the libx264 test encoder")

    output = tmp_path / "extracted.h264"
    manifest = tmp_path / "manifest.json"
    png = tmp_path / "first.png"
    extract_samples(
        [observed_blob(payload=elementary_stream.read_bytes())],
        output_h264=output,
        manifest_path=manifest,
        first_frame_png=png,
    )

    assert png.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    report = json.loads(manifest.read_text(encoding="utf-8"))
    assert (
        report["outputs"]["first_frame_png"]["sha256"]
        == hashlib.sha256(png.read_bytes()).hexdigest()
    )


def test_tool_has_no_network_or_ros_live_dependencies() -> None:
    tree = ast.parse(TOOL.read_text(encoding="utf-8"))
    imports = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
    }

    assert not any(
        module.startswith(
            (
                "rclpy",
                "rosbag2_py",
                "socket",
                "requests",
                "urllib.request",
                "unitree_sdk2py",
            )
        )
        for module in imports
    )
    source = TOOL.read_text(encoding="utf-8")
    assert "diagnostic_only" in source
    assert '"movement_authority": "none"' in source
