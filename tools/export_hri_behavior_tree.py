"""Exporta el grafo HRI cerrado a una especificacion Behavior Tree (XML).

El motor de ejecucion sigue siendo el orquestador cerrado del gateway:
este exportador genera una vista auditable/visualizable del contrato
conversacional en formato BehaviorTree.CPP v4, cargable en Groot2 como
documentacion viva del TFG. No introduce ningun ejecutor nuevo.

Uso:
    python tools/export_hri_behavior_tree.py \
        [--graph config/hri/proactive_assistant_graph.json] \
        [--output var/reports/hri_bt/hri_behavior_tree.xml]
"""

from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_GRAPH = REPO_ROOT / "config" / "hri" / "proactive_assistant_graph.json"
DEFAULT_OUTPUT = REPO_ROOT / "var" / "reports" / "hri_bt" / "hri_behavior_tree.xml"


def _sanitize(value: str) -> str:
    cleaned = "".join(ch if ch.isalnum() else "_" for ch in str(value))
    return cleaned.strip("_") or "node"


def build_behavior_tree(graph: dict) -> ET.Element:
    root = ET.Element(
        "root",
        {"BTCPP_format": "4", "main_tree_to_execute": "HriAssistant"},
    )
    tree = ET.SubElement(root, "BehaviorTree", {"ID": "HriAssistant"})
    main = ET.SubElement(tree, "Sequence", {"name": "hri_assistant_root"})

    # 1. Puertas de seguridad globales: si alguna regla bloquea, no se ejecuta.
    safety = ET.SubElement(main, "Sequence", {"name": "global_safety_gates"})
    for index, rule in enumerate(graph.get("global_safety_rules") or [], start=1):
        ET.SubElement(
            safety,
            "Condition",
            {
                "ID": f"SafetyRule_{index:02d}",
                "name": _sanitize(str(rule)[:64]),
                "_description": str(rule),
            },
        )

    # 2. Seleccion de contexto/objeto: un Fallback por clase de objeto con
    #    sus affordances permitidas como acciones hoja.
    objects = ET.SubElement(main, "Fallback", {"name": "object_interaction"})
    for class_name, spec in (graph.get("object_classes") or {}).items():
        branch = ET.SubElement(
            objects,
            "Sequence",
            {"name": f"object_{_sanitize(class_name)}"},
        )
        ET.SubElement(
            branch,
            "Condition",
            {
                "ID": "ObjectDetected",
                "object_class": class_name,
                "risk": str(spec.get("risk", "unknown")),
            },
        )
        actions = ET.SubElement(
            branch, "Fallback", {"name": f"affordances_{_sanitize(class_name)}"}
        )
        for action in spec.get("allowed_actions") or []:
            ET.SubElement(
                actions,
                "Action",
                {"ID": _sanitize(action), "object_class": class_name},
            )

    # 3. Contingencias cerradas: trigger -> respuesta segura.
    contingencies = ET.SubElement(main, "Fallback", {"name": "contingencies"})
    for name, spec in (graph.get("contingencies") or {}).items():
        seq = ET.SubElement(
            contingencies, "Sequence", {"name": f"contingency_{_sanitize(name)}"}
        )
        ET.SubElement(seq, "Condition", {"ID": "ContingencyTriggered", "key": name})
        response = spec.get("response") or spec.get("safe_action") or "report_status"
        ET.SubElement(
            seq,
            "Action",
            {"ID": _sanitize(str(response)[:48]), "contingency": name},
        )

    return root


def export(graph_path: Path, output_path: Path) -> dict:
    graph = json.loads(graph_path.read_text(encoding="utf-8"))
    root = build_behavior_tree(graph)
    ET.indent(root)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    header = (
        "<!-- Especificacion Behavior Tree del grafo HRI cerrado del TFG.\n"
        f"     Generada desde {graph_path.name} (version {graph.get('version')}).\n"
        "     Cargable en Groot2 como documentacion; el motor de ejecucion\n"
        "     sigue siendo el orquestador cerrado del gateway. -->\n"
    )
    xml_text = ET.tostring(root, encoding="unicode")
    output_path.write_text(header + xml_text + "\n", encoding="utf-8")
    return {
        "graph_version": graph.get("version"),
        "object_classes": len(graph.get("object_classes") or {}),
        "contingencies": len(graph.get("contingencies") or {}),
        "output": str(output_path),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", type=Path, default=DEFAULT_GRAPH)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    summary = export(args.graph, args.output)
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
