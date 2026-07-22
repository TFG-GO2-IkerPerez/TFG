from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RVIZ_CONFIG = ROOT / "config/rviz/voice_nav2_sim_demo.rviz"


def test_rviz_uses_profile_neutral_go2_simulation_label() -> None:
    config = RVIZ_CONFIG.read_text(encoding="utf-8")

    assert "Name: Go2 visual / Robot simulado" in config
    assert "TurtleBot" not in config
