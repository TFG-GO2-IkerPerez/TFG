from __future__ import annotations

import os
import subprocess
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
GUARD = REPO_ROOT / "scripts" / "lib" / "nvidia_runtime_guard.sh"


def run_guard(*, loaded: str, installed: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.update(
        {
            "TFG_NVIDIA_GUARD_LOADED_VERSION": loaded,
            "TFG_NVIDIA_GUARD_INSTALLED_VERSION": installed,
            "TFG_NVIDIA_GUARD_SKIP_SMI": "1",
        }
    )
    return subprocess.run(
        [
            "bash",
            "-c",
            'source "$1"; tfg_require_consistent_nvidia_runtime',
            "nvidia-runtime-guard-test",
            str(GUARD),
        ],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )


def test_nvidia_runtime_guard_accepts_matching_versions() -> None:
    result = run_guard(loaded="595.84", installed="595.84")

    assert result.returncode == 0
    assert result.stderr == ""


def test_nvidia_runtime_guard_rejects_loaded_module_mismatch() -> None:
    result = run_guard(loaded="595.71.05", installed="595.84")

    assert result.returncode == 1
    assert "modulo cargado 595.71.05" in result.stderr
    assert "modulo instalado 595.84" in result.stderr
    assert "Reinicia Ubuntu" in result.stderr
