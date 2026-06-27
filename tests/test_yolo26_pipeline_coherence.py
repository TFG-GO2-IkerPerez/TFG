"""Anti-drift de la taxonomia de clases en TODO el pipeline de percepcion.

Hay cinco fuentes que deben coincidir o anidar correctamente (config YOLO, orden
canonico de preparacion, objetos de simulacion, affordances del bridge y umbrales
de aceptacion). Si una deriva respecto a otra, este test falla en CI en vez de
romper en runtime o en hardware. Offline: sin ROS, sin Ultralytics, sin red.
"""

from __future__ import annotations

from pathlib import Path

import yaml
from mock_hw.sim_catalog import DISCOVERY_BASES, INTERACTABLE_OBJECTS
from perception_bridge.contracts import CLASS_AFFORDANCES, affordances_for_class
from prepare_yolo26_lab_dataset import CANONICAL_CLASSES
from yolo26_acceptance_gate import load_acceptance_thresholds

REPO = Path(__file__).resolve().parents[1]
PIPELINE_CONFIG = REPO / "config" / "perception" / "yolo26_lab_dataset.yaml"


def _sim_object_classes() -> set[str]:
    classes = {str(item["object_class"]) for item in INTERACTABLE_OBJECTS.values()}
    classes |= {str(base["object_class"]) for base in DISCOVERY_BASES.values()}
    return classes


def test_config_classes_match_canonical_order() -> None:
    payload = yaml.safe_load(PIPELINE_CONFIG.read_text(encoding="utf-8"))
    assert tuple(payload["classes"]) == CANONICAL_CLASSES


def test_acceptance_thresholds_cover_exactly_canonical_classes() -> None:
    payload = yaml.safe_load(PIPELINE_CONFIG.read_text(encoding="utf-8"))
    thresholds = load_acceptance_thresholds(payload)
    assert set(thresholds) == set(CANONICAL_CLASSES)
    # Cada umbral usa metricas reconocidas por la puerta.
    allowed_metrics = {"precision", "recall", "f1", "map50", "map50_95"}
    for class_name, metrics in thresholds.items():
        assert metrics, class_name
        assert set(metrics) <= allowed_metrics, (class_name, metrics)
        assert all(0.0 <= float(v) <= 1.0 for v in metrics.values()), class_name


def test_sim_objects_are_trainable_yolo_classes() -> None:
    # Todo objeto que la simulacion coloca debe ser una clase entrenable del
    # detector real; si no, el sim-to-real no podria reconocerlo.
    sim_classes = _sim_object_classes()
    assert sim_classes <= set(CANONICAL_CLASSES), sim_classes - set(CANONICAL_CLASSES)


def test_bridge_affordances_cover_sim_object_classes() -> None:
    # Cada clase de objeto simulado debe tener affordances definidas (no caer al
    # default por accidente), para que el HRI sepa que ofrecer.
    for object_class in _sim_object_classes():
        assert object_class in CLASS_AFFORDANCES, object_class


def test_affordances_are_conservative_for_non_manipulable_classes() -> None:
    # Mobiliario/baliza nunca anuncian manipulacion fisica.
    for read_only in ("chair", "cone", "box"):
        affordances = affordances_for_class(read_only)
        assert "push_object" not in affordances, read_only
        assert "press_button" not in affordances, read_only
        assert "grasp_object" not in affordances, read_only


def test_person_class_is_social_sim_entity_without_contact_affordances() -> None:
    # person esta en YOLO y en lab_discovery para ensayar interaccion social.
    # Politica (decision del owner): se puede APROXIMAR a una persona a distancia
    # social, pero NUNCA hacer contacto fisico (empujar/agarrar/pulsar).
    assert "person" in CANONICAL_CLASSES
    assert "person" in _sim_object_classes()
    affordances = affordances_for_class("person")
    assert "approach" in affordances
    assert "push_object" not in affordances
    assert "grasp_object" not in affordances
    assert "press_button" not in affordances
    assert "conversation" in affordances
