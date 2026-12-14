from __future__ import annotations

import ast
import importlib.util
from pathlib import Path
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_obs_window_selection_and_capture_contract() -> None:
    module = _load(
        "configure_obs_production",
        ROOT / "tools" / "configure_obs_production.py",
    )
    windows = [
        module.Window(100, "rviz2.rviz2", "voice_nav2_sim_demo.rviz - RViz"),
        module.Window(101, "rviz2.rviz2", "video_safety.rviz - RViz"),
        module.Window(200, "gazebo.gazebo", "Gazebo"),
    ]

    safety = module.select_window(
        windows,
        class_fragment="rviz2.rviz2",
        title_fragment="video_safety.rviz",
    )
    assert safety is not None
    assert safety.window_id == 101
    assert safety.capture_window == "101\nvideo_safety.rviz - RViz\nrviz2"
    assert (
        module.select_window(windows, class_fragment="gazebo.gazebo").window_id == 200
    )


def test_obs_layouts_cover_recording_canvas() -> None:
    module = _load(
        "configure_obs_production_layouts",
        ROOT / "tools" / "configure_obs_production.py",
    )
    layouts = module._scene_layouts("TFG | RViz Seguridad")

    assert set(layouts) == set(module.SCENES)
    for scene, placements in layouts.items():
        assert placements, scene
        for placement in placements:
            assert placement.x >= 0
            assert placement.y >= 0
            assert placement.width > 0
            assert placement.height > 0
            assert placement.x + placement.width <= module.CANVAS_WIDTH
            assert placement.y + placement.height <= module.CANVAS_HEIGHT


def test_dashboard_declares_read_only_authority_boundary() -> None:
    pytest.importorskip("cv2")
    module = _load(
        "video_metrics_dashboard",
        ROOT / "tools" / "video_metrics_dashboard.py",
    )
    shared = module.SharedTelemetry(last_poll_at=1.0)
    snapshot = shared.snapshot()

    assert snapshot["authority"]["yolo"] == "observacion_2d_sin_autoridad_de_movimiento"
    assert snapshot["authority"]["execution"] == "grafo_hri_safety_taskmanager_ros2"
    assert "YOLO aporta observacion 2D" in module._dashboard_html()


def test_broll_director_references_only_managed_obs_scenes() -> None:
    obs = _load(
        "configure_obs_production_broll_contract",
        ROOT / "tools" / "configure_obs_production.py",
    )
    source = (ROOT / "tools" / "record_tfg_broll_suite.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    referenced = {
        node.args[0].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "SceneBeat"
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
    }

    assert referenced
    assert referenced <= set(obs.SCENES)
