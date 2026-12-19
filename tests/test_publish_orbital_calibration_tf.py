from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import os
import subprocess
import sys

from perception_bridge.orbital_calibration import ORBITAL_CALIBRATION_SCHEMA


REPO_ROOT = Path(__file__).resolve().parents[1]
PUBLISHER = REPO_ROOT / "tools/publish_orbital_calibration_tf.py"


def _manifest(
    *, enabled: bool = True, calibrated_at: str | None = None
) -> dict[str, object]:
    return {
        "schema": ORBITAL_CALIBRATION_SCHEMA,
        "enabled": enabled,
        "camera": {
            "alias": "primary_orbital_camera",
            "frame_id": "orbital_color_optical_frame",
        },
        "image": {
            "width": 1280,
            "height": 720,
            "intrinsics_sha256": "a" * 64,
        },
        "map": {
            "frame_id": "map",
            "revision": "lab-map-v1",
            "map_T_camera": {
                "translation_m": [2.0, -1.0, 2.5],
                "rotation_xyzw": [0.0, 0.0, 0.0, 1.0],
            },
        },
        "validation": {
            "calibrated_at": calibrated_at or datetime.now(timezone.utc).isoformat(),
            "reprojection_rmse_px": 0.7,
            "position_rmse_m": 0.04,
            "valid_polygon_px": [[20, 20], [1260, 20], [1260, 700], [20, 700]],
            "depth_range_m": {"min": 0.5, "max": 8.0},
        },
    }


def _write_manifest(tmp_path: Path, **kwargs: object) -> Path:
    path = tmp_path / "orbital_calibration.json"
    path.write_text(json.dumps(_manifest(**kwargs)), encoding="utf-8")
    return path


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    source_root = str(REPO_ROOT / "ros2_ws/src/bridges/perception_bridge")
    environment["PYTHONPATH"] = (
        source_root + os.pathsep + environment.get("PYTHONPATH", "")
    )
    return subprocess.run(
        [sys.executable, str(PUBLISHER), *args],
        cwd=REPO_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )


def test_dry_run_prints_accepted_map_to_camera_transform(tmp_path: Path) -> None:
    manifest = _write_manifest(tmp_path)

    result = _run("--calibration", str(manifest), "--dry-run")

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["parent_frame"] == "map"
    assert payload["child_frame"] == "orbital_color_optical_frame"
    assert payload["translation_m"] == [2.0, -1.0, 2.5]
    assert payload["rotation_xyzw"] == [0.0, 0.0, 0.0, 1.0]


def test_dry_run_rejects_disabled_manifest(tmp_path: Path) -> None:
    manifest = _write_manifest(tmp_path, enabled=False)

    result = _run("--calibration", str(manifest), "--dry-run")

    assert result.returncode != 0
    assert "calibration is not explicitly enabled" in result.stderr


def test_dry_run_rejects_hash_mismatch(tmp_path: Path) -> None:
    manifest = _write_manifest(tmp_path)

    result = _run(
        "--calibration", str(manifest), "--expect-sha256", "b" * 64, "--dry-run"
    )

    assert result.returncode != 0
    assert "does not match --expect-sha256" in result.stderr


def test_dry_run_accepts_matching_hash_pin(tmp_path: Path) -> None:
    manifest = _write_manifest(tmp_path)
    digest = hashlib.sha256(manifest.read_bytes()).hexdigest()

    result = _run(
        "--calibration", str(manifest), "--expect-sha256", digest, "--dry-run"
    )

    assert result.returncode == 0, result.stderr


def test_dry_run_rejects_stale_calibration(tmp_path: Path) -> None:
    old_timestamp = (datetime.now(timezone.utc) - timedelta(days=31)).isoformat()
    manifest = _write_manifest(tmp_path, calibrated_at=old_timestamp)

    result = _run("--calibration", str(manifest), "--max-age-days", "30", "--dry-run")

    assert result.returncode != 0
    assert "older than the allowed 30 days" in result.stderr


def test_dry_run_rejects_non_finite_maximum_age(tmp_path: Path) -> None:
    manifest = _write_manifest(tmp_path)

    result = _run("--calibration", str(manifest), "--max-age-days", "nan", "--dry-run")

    assert result.returncode != 0
    assert "finite value greater than zero" in result.stderr
