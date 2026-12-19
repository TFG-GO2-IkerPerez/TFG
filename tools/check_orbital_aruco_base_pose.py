#!/usr/bin/env python3
"""Fail-closed, read-only preflight for the orbital ArUco base-pose candidate.

The tool validates a measured private marker-panel configuration offline.  With
``--live-read-only`` it additionally reads the health topic and observes the
candidate TF through ``tf2_echo``.  It never starts the ArUco node, publishes
to ROS, contacts the Go2 SDK, or changes task or motion permissions.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from typing import Any, Mapping, Sequence


REPO_ROOT = Path(__file__).resolve().parents[1]
BRIDGE_ROOT = REPO_ROOT / "ros2_ws" / "src" / "bridges" / "perception_bridge"
if str(BRIDGE_ROOT) not in sys.path:
    sys.path.insert(0, str(BRIDGE_ROOT))

from perception_bridge.orbital_aruco_base_pose_node import (  # noqa: E402
    ORBITAL_BASE_POSE_HEALTH_TOPIC,
    load_orbital_aruco_panel_config,
    validate_output_base_frame,
)
from perception_bridge.yolo26_perception_node import (  # noqa: E402
    orbital_base_pose_health_reason,
)


REPORT_SCHEMA = "tfg.perception.orbital_aruco_preflight.v1"


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def parse_json_payload(raw: str) -> Mapping[str, object]:
    """Parse direct or YAML-quoted String payloads from ``ros2 topic echo``."""

    try:
        value: object = json.loads(raw.strip())
        if isinstance(value, str):
            value = json.loads(value)
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise ValueError("health topic did not contain a JSON object") from exc
    if not isinstance(value, Mapping):
        raise ValueError("health topic did not contain a JSON object")
    return value


def validate_health_payload(
    raw: str,
    *,
    expected_base_frame: str,
    max_age_s: float,
) -> Mapping[str, object]:
    """Validate one freshly received read-only health record."""

    payload = parse_json_payload(raw)
    reason = orbital_base_pose_health_reason(
        payload,
        expected_base_frame=expected_base_frame,
        received_age_s=0.0,
        max_age_s=max_age_s,
    )
    if reason is not None:
        raise ValueError(reason)
    return payload


def run_read_only(
    command: Sequence[str], *, timeout_s: float
) -> subprocess.CompletedProcess[str]:
    """Run a bounded observation command without stdin or shell interpretation."""

    process = subprocess.Popen(
        list(command),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        stdout, stderr = process.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired as exc:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            stdout, stderr = process.communicate(timeout=1.0)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            stdout, stderr = process.communicate()
        raise subprocess.TimeoutExpired(
            list(command),
            timeout_s,
            output=stdout or exc.stdout,
            stderr=stderr or exc.stderr,
        ) from exc
    return subprocess.CompletedProcess(
        list(command), process.returncode, stdout, stderr
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="valida solo el JSON privado del panel; no requiere ROS",
    )
    mode.add_argument(
        "--live-read-only",
        action="store_true",
        help="consulta health y TF sin publicar ni iniciar procesos ROS",
    )
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--health-topic", default=ORBITAL_BASE_POSE_HEALTH_TOPIC)
    parser.add_argument("--map-frame", default=None)
    parser.add_argument("--max-age", type=float, default=0.75)
    parser.add_argument("--timeout", type=float, default=3.0)
    parser.add_argument(
        "--evidence-dir",
        type=Path,
        default=None,
        help="directorio privado de salida; por defecto var/go2_lab_capture/...",
    )
    return parser


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def report_path(args: argparse.Namespace) -> Path:
    if args.evidence_dir is not None:
        return args.evidence_dir.expanduser().resolve()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return REPO_ROOT / "var" / "go2_lab_capture" / f"orbital_aruco_preflight_{stamp}"


def check_tf(
    *,
    map_frame: str,
    base_frame: str,
    timeout_s: float,
) -> tuple[bool, str, str]:
    """Observe the dynamic candidate TF without altering any ROS state."""

    try:
        result = run_read_only(
            ["ros2", "run", "tf2_ros", "tf2_echo", map_frame, base_frame],
            timeout_s=timeout_s,
        )
    except subprocess.TimeoutExpired as exc:
        output = f"{exc.stdout or ''}\n{exc.stderr or ''}".strip()
    except OSError as exc:
        return False, "", f"could not observe candidate TF: {exc}"
    else:
        output = f"{result.stdout}\n{result.stderr}".strip()
    available = "Translation:" in output and "Rotation:" in output
    reason = (
        "fresh candidate TF observed" if available else "candidate TF was not observed"
    )
    return available, output, reason


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.max_age <= 0.0 or args.timeout <= 0.0:
        raise SystemExit("--max-age y --timeout deben ser positivos")

    evidence_dir = report_path(args)
    evidence_dir.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {
        "schema": REPORT_SCHEMA,
        "created_at": utc_now(),
        "mode": "live_read_only" if args.live_read_only else "dry_run",
        "movement_authority": "none",
        "status": "FAIL",
        "checks": {},
    }
    try:
        panel = load_orbital_aruco_panel_config(args.config)
        base_frame = validate_output_base_frame(panel.base_frame)
        map_frame = str(args.map_frame or panel.map_frame).strip()
        if map_frame != panel.map_frame:
            raise ValueError("--map-frame must match the accepted panel map frame")
        report["panel"] = {
            "map_frame": map_frame,
            "camera_frame": panel.camera_frame,
            "candidate_base_frame": base_frame,
            "marker_ids": [marker.marker_id for marker in panel.markers],
        }
        report["checks"]["panel"] = "PASS"
        if args.dry_run:
            report["status"] = "PASS"
            report["checks"]["health"] = "SKIPPED"
            report["checks"]["tf"] = "SKIPPED"
        else:
            health = run_read_only(
                [
                    "ros2",
                    "topic",
                    "echo",
                    "--no-daemon",
                    "--once",
                    "--field",
                    "data",
                    args.health_topic,
                    "std_msgs/msg/String",
                ],
                timeout_s=args.timeout,
            )
            write_text(evidence_dir / "orbital_base_pose_health.txt", health.stdout)
            if health.returncode != 0:
                raise ValueError("health topic did not return a sample before timeout")
            health_payload = validate_health_payload(
                health.stdout,
                expected_base_frame=base_frame,
                max_age_s=args.max_age,
            )
            report["health"] = dict(health_payload)
            report["checks"]["health"] = "PASS"
            tf_available, tf_output, tf_reason = check_tf(
                map_frame=map_frame,
                base_frame=base_frame,
                timeout_s=args.timeout,
            )
            write_text(evidence_dir / "orbital_base_pose_tf.txt", tf_output)
            report["checks"]["tf"] = "PASS" if tf_available else "FAIL"
            report["tf_reason"] = tf_reason
            if not tf_available:
                raise ValueError(tf_reason)
            report["status"] = "PASS"
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        report["reason"] = str(exc)

    write_text(
        evidence_dir / "report.json",
        json.dumps(report, indent=2, sort_keys=True) + "\n",
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
