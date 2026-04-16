from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "tools"
    / "network"
    / "render_cyclonedds_config.py"
)
SPEC = importlib.util.spec_from_file_location("render_cyclonedds_config", MODULE_PATH)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_render_config_replaces_interface_name() -> None:
    rendered = MODULE.render_config(interface_name="wlp2s0")

    assert 'name="wlp2s0"' in rendered
    assert 'name="wlan0"' not in rendered


def test_write_config_creates_file_and_uri(tmp_path: Path) -> None:
    output_path = tmp_path / "cyclonedds.xml"

    written_path = MODULE.write_config(
        interface_name="wlp2s0",
        output_path=output_path,
    )

    assert written_path == output_path.resolve()
    assert written_path.read_text(encoding="utf-8").startswith(
        '<?xml version="1.0" encoding="UTF-8"?>'
    )
    assert MODULE.build_cyclonedds_uri(written_path).startswith("file:///")


def test_validate_interface_name_rejects_shell_metacharacters() -> None:
    with pytest.raises(ValueError):
        MODULE.validate_interface_name("wlan0;rm -rf /")


def test_write_config_refuses_to_overwrite_by_default(tmp_path: Path) -> None:
    output_path = tmp_path / "cyclonedds.xml"
    output_path.write_text("existing", encoding="utf-8")

    with pytest.raises(FileExistsError):
        MODULE.write_config(
            interface_name="wlp2s0",
            output_path=output_path,
        )
