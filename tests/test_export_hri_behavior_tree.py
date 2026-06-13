"""El exportador BT debe reflejar fielmente el grafo HRI cerrado."""

from __future__ import annotations

import importlib.util
import json
import xml.etree.ElementTree as ET
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
GRAPH_PATH = REPO_ROOT / "config" / "hri" / "proactive_assistant_graph.json"

spec = importlib.util.spec_from_file_location(
    "export_hri_behavior_tree", REPO_ROOT / "tools" / "export_hri_behavior_tree.py"
)
exporter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(exporter)


def test_export_covers_whole_graph(tmp_path: Path) -> None:
    output = tmp_path / "bt.xml"
    summary = exporter.export(GRAPH_PATH, output)
    graph = json.loads(GRAPH_PATH.read_text(encoding="utf-8"))

    root = ET.parse(output).getroot()
    assert root.get("BTCPP_format") == "4"
    assert root.get("main_tree_to_execute") == "HriAssistant"

    object_branches = root.findall(".//Fallback[@name='object_interaction']/Sequence")
    assert (
        len(object_branches)
        == len(graph["object_classes"])
        == summary["object_classes"]
    )

    for class_name, class_spec in graph["object_classes"].items():
        actions = root.findall(f".//Action[@object_class='{class_name}']")
        assert len(actions) == len(class_spec.get("allowed_actions") or []), class_name

    contingency_nodes = root.findall(".//Condition[@ID='ContingencyTriggered']")
    assert (
        len(contingency_nodes)
        == len(graph["contingencies"])
        == summary["contingencies"]
    )

    safety_nodes = root.findall(".//Sequence[@name='global_safety_gates']/Condition")
    assert len(safety_nodes) == len(graph["global_safety_rules"])
