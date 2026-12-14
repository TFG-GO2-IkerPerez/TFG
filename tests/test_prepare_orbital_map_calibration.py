from __future__ import annotations

import hashlib
import importlib.util
import json
import math
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest


ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "prepare_orbital_map_calibration.py"
SPEC = importlib.util.spec_from_file_location("prepare_orbital_map_calibration", TOOL)
assert SPEC and SPEC.loader
calibration = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = calibration
SPEC.loader.exec_module(calibration)


def _rotation_z(angle_rad: float) -> np.ndarray:
    cosine = math.cos(angle_rad)
    sine = math.sin(angle_rad)
    return np.asarray(
        [
            [cosine, -sine, 0.0],
            [sine, cosine, 0.0],
            [0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )


def _camera_points() -> np.ndarray:
    return np.asarray(
        [
            [0.15, -0.22, 0.45],
            [0.83, 0.11, 0.92],
            [-0.41, 0.66, 1.38],
            [0.37, 0.94, 0.31],
            [-0.72, -0.35, 0.78],
            [0.96, -0.63, 1.71],
            [-0.18, 0.27, 2.04],
            [0.55, 0.48, 1.13],
        ],
        dtype=np.float64,
    )


def _payload(
    *,
    map_points: np.ndarray | None = None,
    camera_points: np.ndarray | None = None,
) -> dict[str, object]:
    source = _camera_points() if camera_points is None else camera_points
    rotation = _rotation_z(math.radians(31.0))
    translation = np.asarray([1.2, -0.7, 0.42])
    target = (rotation @ source.T).T + translation if map_points is None else map_points
    return {
        "schema": calibration.INPUT_SCHEMA,
        "camera": {
            "alias": "orbital_d455",
            "frame_id": "orbital_color_optical_frame",
        },
        "image": {
            "width": 1280,
            "height": 720,
            "intrinsics_sha256": "a" * 64,
            "reference_image_sha256": "b" * 64,
        },
        "map": {"frame_id": "map", "revision": "lab-map-r17"},
        "validation": {
            "reprojection_rmse_px": 0.7,
            "valid_polygon_px": [
                [100.0, 80.0],
                [1180.0, 80.0],
                [1180.0, 680.0],
                [100.0, 680.0],
            ],
            "depth_range_m": {"min": 0.35, "max": 8.0},
        },
        "correspondences": [
            {
                "id": f"control-{index + 1}",
                "camera_point_m": camera_point.tolist(),
                "map_point_m": map_point.tolist(),
            }
            for index, (camera_point, map_point) in enumerate(zip(source, target))
        ],
    }


def _write_payload(path: Path, payload: dict[str, object]) -> str:
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_kabsch_recovers_known_rigid_transform() -> None:
    source = _camera_points()
    expected_rotation = _rotation_z(math.radians(31.0))
    expected_translation = np.asarray([1.2, -0.7, 0.42])
    target = (expected_rotation @ source.T).T + expected_translation

    fit = calibration.solve_rigid_transform(source, target)
    quaternion = calibration.rotation_matrix_to_quaternion_xyzw(fit.rotation)

    assert fit.rotation == pytest.approx(expected_rotation, abs=1e-12)
    assert fit.translation == pytest.approx(expected_translation, abs=1e-12)
    assert fit.rmse_m < 1e-12
    assert fit.determinant == pytest.approx(1.0)
    assert np.linalg.norm(quaternion) == pytest.approx(1.0)
    assert quaternion[2] == pytest.approx(math.sin(math.radians(31.0) / 2.0))
    assert quaternion[3] == pytest.approx(math.cos(math.radians(31.0) / 2.0))


def test_small_measurement_noise_passes_and_is_reported(tmp_path: Path) -> None:
    rng = np.random.default_rng(42)
    source = _camera_points()
    rotation = _rotation_z(math.radians(31.0))
    target = (rotation @ source.T).T + np.asarray([1.2, -0.7, 0.42])
    target += rng.normal(0.0, 0.002, target.shape)
    input_path = tmp_path / "private.json"
    digest = _write_payload(
        input_path, _payload(camera_points=source, map_points=target)
    )

    result = calibration.prepare_calibration(
        input_path=input_path,
        output_manifest=tmp_path / "calibration.json",
        report_path=tmp_path / "report.json",
        accept=True,
        expected_input_sha256=digest,
    )

    assert result.manifest_written is True
    assert result.manifest["enabled"] is True
    assert result.report["fit"]["residual_summary"]["rmse_m"] < 0.01
    assert result.report["movement_authority"] == "none"
    quaternion = result.manifest["map"]["map_T_camera"]["rotation_xyzw"]
    assert np.linalg.norm(quaternion) == pytest.approx(1.0)


@pytest.mark.parametrize(
    "points",
    [
        np.asarray([[float(index), 0.0, 0.0] for index in range(8)]),
        np.asarray(
            [
                [0.0, 0.0, 0.0],
                [1.0, 0.0, 0.0],
                [0.0, 1.0, 0.0],
                [1.0, 1.0, 0.0],
                [0.3, 0.4, 0.0],
                [0.7, 0.2, 0.0],
            ]
        ),
    ],
)
def test_degenerate_or_coplanar_correspondences_are_rejected(
    points: np.ndarray,
) -> None:
    with pytest.raises(
        calibration.CalibrationPreparationError,
        match="degenerate or coplanar",
    ):
        calibration.solve_rigid_transform(points, points + 1.0)


def test_reflection_is_rejected() -> None:
    source = _camera_points()
    reflected = source.copy()
    reflected[:, 0] *= -1.0

    with pytest.raises(calibration.CalibrationPreparationError, match="reflection"):
        calibration.solve_rigid_transform(source, reflected)


def test_non_finite_points_are_rejected() -> None:
    source = _camera_points()
    source[2, 1] = float("nan")

    with pytest.raises(calibration.CalibrationPreparationError, match="non-finite"):
        calibration.solve_rigid_transform(source, _camera_points())


def test_outlier_above_threshold_is_rejected() -> None:
    source = _camera_points()
    rotation = _rotation_z(math.radians(31.0))
    target = (rotation @ source.T).T + np.asarray([1.2, -0.7, 0.42])
    target[-1] += np.asarray([0.25, 0.0, 0.0])

    with pytest.raises(
        calibration.CalibrationPreparationError,
        match="RMSE exceeds|outlier",
    ):
        calibration.solve_rigid_transform(source, target)


def test_default_mode_writes_disabled_manifest_compatible_with_schema(
    tmp_path: Path,
) -> None:
    input_path = tmp_path / "private.json"
    _write_payload(input_path, _payload())
    manifest_path = tmp_path / "orbital.json"
    report_path = tmp_path / "report.json"

    result = calibration.prepare_calibration(
        input_path=input_path,
        output_manifest=manifest_path,
        report_path=report_path,
    )

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert result.manifest_written is True
    assert manifest["schema"] == "tfg.perception.orbital_camera_calibration.v1"
    assert manifest["enabled"] is False
    assert report_path.is_file()
    with pytest.raises(
        calibration.OrbitalCalibrationError,
        match="not explicitly enabled",
    ):
        calibration.load_orbital_calibration(manifest_path)


def test_dry_run_writes_report_but_never_manifest(tmp_path: Path) -> None:
    input_path = tmp_path / "private.json"
    _write_payload(input_path, _payload())
    manifest_path = tmp_path / "orbital.json"
    report_path = tmp_path / "report.json"

    result = calibration.prepare_calibration(
        input_path=input_path,
        output_manifest=manifest_path,
        report_path=report_path,
        dry_run=True,
    )

    assert result.manifest_written is False
    assert not manifest_path.exists()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["dry_run"] is True
    assert report["accepted"] is False
    assert report["manifest"]["written"] is False


def test_accept_requires_pinned_input_hash_and_six_points(tmp_path: Path) -> None:
    payload = _payload()
    payload["correspondences"] = payload["correspondences"][:5]
    input_path = tmp_path / "private.json"
    digest = _write_payload(input_path, payload)

    with pytest.raises(
        calibration.CalibrationPreparationError,
        match="at least 6 correspondences",
    ):
        calibration.prepare_calibration(
            input_path=input_path,
            output_manifest=tmp_path / "orbital.json",
            report_path=tmp_path / "report.json",
            accept=True,
            expected_input_sha256=digest,
        )

    with pytest.raises(
        calibration.CalibrationPreparationError,
        match="requires --expect-input-sha256",
    ):
        calibration.prepare_calibration(
            input_path=input_path,
            output_manifest=tmp_path / "orbital.json",
            report_path=tmp_path / "report.json",
            accept=True,
        )


def test_input_manipulation_is_detected_before_acceptance(tmp_path: Path) -> None:
    input_path = tmp_path / "private.json"
    original_digest = _write_payload(input_path, _payload())
    payload = json.loads(input_path.read_text(encoding="utf-8"))
    payload["map"]["revision"] = "tampered-map"
    _write_payload(input_path, payload)
    manifest_path = tmp_path / "orbital.json"

    with pytest.raises(
        calibration.CalibrationPreparationError,
        match="does not match the pinned digest",
    ):
        calibration.prepare_calibration(
            input_path=input_path,
            output_manifest=manifest_path,
            report_path=tmp_path / "report.json",
            accept=True,
            expected_input_sha256=original_digest,
        )

    assert not manifest_path.exists()


def test_public_report_contains_hashes_but_no_points_or_identifiers(
    tmp_path: Path,
) -> None:
    input_path = tmp_path / "private.json"
    digest = _write_payload(input_path, _payload())
    report_path = tmp_path / "public-report.json"

    result = calibration.prepare_calibration(
        input_path=input_path,
        output_manifest=tmp_path / "orbital.json",
        report_path=report_path,
        dry_run=True,
        public_report=True,
    )
    serialized = report_path.read_text(encoding="utf-8")
    report = json.loads(serialized)

    assert report["source"]["input_json_sha256"] == digest
    assert len(report["source"]["correspondence_set_sha256"]) == 64
    assert report["privacy"] == {
        "mode": "public",
        "raw_points_included": False,
        "point_identifiers_included": False,
    }
    assert "residuals" not in report["fit"]
    assert "control-1" not in serialized
    assert "camera_point_m" not in serialized
    assert "map_point_m" not in serialized
    for point in _camera_points().flatten():
        assert str(point) not in serialized
    assert result.report["movement_authority"] == "none"


def test_reprojection_gate_is_fail_closed(tmp_path: Path) -> None:
    payload = _payload()
    payload["validation"]["reprojection_rmse_px"] = 3.5
    input_path = tmp_path / "private.json"
    digest = _write_payload(input_path, payload)

    with pytest.raises(
        calibration.CalibrationPreparationError,
        match="reprojection RMSE exceeds",
    ):
        calibration.prepare_calibration(
            input_path=input_path,
            output_manifest=tmp_path / "orbital.json",
            report_path=tmp_path / "report.json",
            accept=True,
            expected_input_sha256=digest,
        )


def test_artifact_paths_must_be_distinct(tmp_path: Path) -> None:
    input_path = tmp_path / "private.json"
    _write_payload(input_path, _payload())

    with pytest.raises(
        calibration.CalibrationPreparationError,
        match="must use distinct paths",
    ):
        calibration.prepare_calibration(
            input_path=input_path,
            output_manifest=input_path,
            report_path=tmp_path / "report.json",
        )

    with pytest.raises(
        calibration.CalibrationPreparationError,
        match="must use distinct paths",
    ):
        calibration.prepare_calibration(
            input_path=input_path,
            output_manifest=tmp_path / "same.json",
            report_path=tmp_path / "same.json",
        )


def test_manifest_text_limits_follow_json_schema(tmp_path: Path) -> None:
    payload = _payload()
    payload["map"]["revision"] = "x" * 257
    input_path = tmp_path / "private.json"
    _write_payload(input_path, payload)

    with pytest.raises(
        calibration.CalibrationPreparationError,
        match="at most 256 characters",
    ):
        calibration.prepare_calibration(
            input_path=input_path,
            output_manifest=tmp_path / "orbital.json",
            report_path=tmp_path / "report.json",
        )


def test_cli_accept_writes_enabled_manifest_only_with_matching_hash(
    tmp_path: Path,
) -> None:
    input_path = tmp_path / "private.json"
    digest = _write_payload(input_path, _payload())
    manifest_path = tmp_path / "orbital.json"
    report_path = tmp_path / "report.json"
    completed = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            str(input_path),
            "--output-manifest",
            str(manifest_path),
            "--report",
            str(report_path),
            "--accept",
            "--expect-input-sha256",
            digest,
        ],
        cwd=ROOT,
        check=False,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    assert completed.returncode == 0, completed.stderr
    output = json.loads(completed.stdout)
    assert output["manifest_enabled"] is True
    assert output["movement_authority"] == "none"
    loaded = calibration.load_orbital_calibration(manifest_path)
    assert loaded.map_revision == "lab-map-r17"


def test_cli_failure_never_writes_manifest(tmp_path: Path) -> None:
    input_path = tmp_path / "private.json"
    _write_payload(input_path, _payload())
    manifest_path = tmp_path / "orbital.json"
    completed = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            str(input_path),
            "--output-manifest",
            str(manifest_path),
            "--report",
            str(tmp_path / "report.json"),
            "--accept",
            "--expect-input-sha256",
            "0" * 64,
        ],
        cwd=ROOT,
        check=False,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    assert completed.returncode == 2
    assert "does not match the pinned digest" in completed.stderr
    assert not manifest_path.exists()
