"""Verificacion offline de los playbooks de grabacion HRI.

Cada frase declarada en config/hri_playbooks/*.yaml se parsea con el
RuleIntentParser real: si el parser evoluciona y una frase deja de mapear
a su accion esperada, este test falla antes de que el playbook se use en
una demo o grabacion.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from intent_parser import RuleIntentParser

PLAYBOOK_DIR = Path(__file__).resolve().parents[1] / "config" / "hri_playbooks"
PLAYBOOKS = sorted(PLAYBOOK_DIR.glob("*.yaml"))


def _load(path: Path) -> dict:
    with path.open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def test_playbooks_exist() -> None:
    assert PLAYBOOKS, "No hay playbooks en config/hri_playbooks/"


@pytest.mark.parametrize("path", PLAYBOOKS, ids=lambda p: p.stem)
def test_playbook_schema(path: Path) -> None:
    data = _load(path)
    assert data.get("name"), f"{path.name}: falta name"
    assert data.get("description"), f"{path.name}: falta description"
    steps = data.get("steps")
    assert steps, f"{path.name}: sin steps"
    for index, step in enumerate(steps, start=1):
        assert step.get("say"), f"{path.name} paso {index}: falta say"
        assert step.get("expect_action") or step.get("expect_runtime_busy"), (
            f"{path.name} paso {index}: necesita expect_action o expect_runtime_busy"
        )


@pytest.mark.parametrize("path", PLAYBOOKS, ids=lambda p: p.stem)
def test_playbook_phrases_parse_to_expected_actions(path: Path) -> None:
    parser = RuleIntentParser()
    for step in _load(path)["steps"]:
        expected = step.get("expect_action")
        if not expected:
            continue
        command = parser.parse(str(step["say"]))
        assert command.action.value == expected, (
            f"{path.name}: '{step['say']}' -> {command.action.value}, "
            f"esperaba {expected}"
        )


def test_playbook_runner_script_is_executable() -> None:
    runner = Path(__file__).resolve().parents[1] / "scripts" / "run_hri_playbook.sh"
    assert runner.exists()
    source = runner.read_text(encoding="utf-8")
    assert "events-snapshot" in source
    assert "runtime_busy" in source
