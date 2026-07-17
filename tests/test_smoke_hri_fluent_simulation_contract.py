from __future__ import annotations

import subprocess
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SMOKE = REPO_ROOT / "scripts" / "smoke_hri_fluent_simulation.sh"


def test_smoke_hri_fluent_simulation_runs_offline_end_to_end() -> None:
    result = subprocess.run(
        ["bash", str(SMOKE)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert (
        "[PASS] Inventario orbital inmediato sin giro 360 automatico." in result.stdout
    )
    assert (
        "[PASS] Frase natural recuperada y accion segura autoejecutada sin boton."
        in result.stdout
    )
    assert "[PASS] Aclaracion perceptiva sin despacho." in result.stdout
    assert (
        "[PASS] Push seguro de pelota autoejecutado y registrado por el runtime mock."
        in result.stdout
    )
    assert (
        "[PASS] Finalizacion autoritativa recibida por action_state." in result.stdout
    )
    assert (
        "[PASS] Push, pulsacion, agarre y foto encadenados con estados terminales."
        in result.stdout
    )
    assert "[PASS] Segunda orden aceptada despues de completar." in result.stdout
    assert (
        "[PASS] HARDWARE no hereda autoejecucion ni alcanza el runtime."
        in result.stdout
    )
    assert (
        "[PASS] Smoke HRI fluido SIMULATION completo, determinista y offline."
        in result.stdout
    )
