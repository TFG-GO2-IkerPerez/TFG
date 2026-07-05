import os
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "scripts" / "run_yolo26_perception.sh"
EXPORTER = ROOT / "scripts" / "export_yolo26_perception.sh"


def test_motion_capable_hardware_profiles_require_accepted_manifest() -> None:
    content = RUNNER.read_text(encoding="utf-8")

    assert "TFG_YOLO26_DEPLOYMENT_MANIFEST" in content
    # HARDWARE_ARM_LAB mueve el brazo D1 real y es vision-dependiente: debe estar
    # en la puerta de verificacion junto a micro/mapped/full.
    assert (
        "HARDWARE_MICRO_LAB|HARDWARE_MAPPED_LAB|HARDWARE_ARM_LAB|HARDWARE_FULL_LAB"
        in content
    )
    assert 'export_yolo26_lab.py" verify' in content
    assert "exit 5" in content
    assert "Bundle YOLO26 aceptado y hash verificado" in content


def test_unrecognized_hardware_profile_fails_closed_without_manifest() -> None:
    # Cualquier perfil HARDWARE_* no contemplado nunca lanza con pesos sin verificar.
    content = RUNNER.read_text(encoding="utf-8")
    assert 'profile" == HARDWARE_*' in content
    assert "no marcado read-only" in content


def test_safe_lab_unaccepted_model_is_explicitly_read_only() -> None:
    content = RUNNER.read_text(encoding="utf-8")

    assert 'profile" == HARDWARE_SAFE_LAB' in content
    assert "solo observacion/calibracion read-only" in content
    assert "No habilites micro-movimiento o navegacion" in content


def test_export_wrapper_requires_evaluation_acceptance_and_local_output() -> None:
    content = EXPORTER.read_text(encoding="utf-8")

    assert "set -Eeuo pipefail" in content
    assert "export_yolo26_lab.py" in content
    assert '--evaluation-report "$evaluation"' in content
    assert '--acceptance-report "$acceptance"' in content
    assert '--output "$output"' in content
    assert '--formats "${formats[@]}"' in content


def test_mapped_profile_fails_before_ros_when_manifest_is_missing(
    tmp_path: Path,
) -> None:
    if os.name == "nt":
        import pytest

        pytest.skip("runtime shell contract is exercised on Ubuntu")
    weights = tmp_path / "unverified.pt"
    weights.write_bytes(b"unverified")
    env = dict(os.environ)
    env.update(
        {
            "TFG_TARGET_MODE": "HARDWARE_MAPPED_LAB",
            "TFG_PERCEPTION_BACKEND": "yolo26",
            "TFG_YOLO26_WEIGHTS": str(weights),
            "TFG_YOLO26_DEPLOYMENT_MANIFEST": str(tmp_path / "missing.json"),
            "TFG_YOLO26_VENV": str(tmp_path / "missing-venv"),
        }
    )

    result = subprocess.run(
        ["bash", str(RUNNER)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )

    assert result.returncode == 5
    assert "Falta manifiesto YOLO26 aceptado" in result.stderr
    assert "source_ros_env.sh" not in result.stderr
