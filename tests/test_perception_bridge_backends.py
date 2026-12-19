"""Backends de percepcion: mock determinista y normalizacion YOLO26 con fakes.

No instala Ultralytics ni descarga pesos ni usa red.
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest
from perception_bridge.backends.base import DetectorBackend, PerceptionConfigError
from perception_bridge.backends.mock import MockDetectorBackend
from perception_bridge.backends.ultralytics_yolo26 import (
    DEFAULT_MODEL,
    UltralyticsYolo26Backend,
    Yolo26Config,
    canonical_label_parts,
    results_to_detections,
)


def test_mock_backend_is_ready_and_deterministic() -> None:
    backend = MockDetectorBackend()
    assert isinstance(backend, DetectorBackend)
    assert backend.is_ready() is True
    a = MockDetectorBackend()
    b = MockDetectorBackend()
    # Mismo guion -> mismas detecciones frame a frame (reproducible).
    for _ in range(3):
        da = [d.to_dict() for d in a.detect(None)]
        db = [d.to_dict() for d in b.detect(None)]
        assert da == db
    # Copia defensiva: mutar la lista devuelta no afecta al siguiente frame.
    backend.reset()
    out = backend.detect(None)
    out.clear()
    backend.reset()
    assert backend.detect(None), "el guion interno no debe vaciarse"


# --- Fakes duck-typed estilo Ultralytics Results (sin instalar ultralytics) ---


@dataclass
class _FakeBox:
    xyxy: list
    conf: list
    cls: list


class _FakeResult:
    def __init__(self, boxes, names):
        self.boxes = boxes
        self.names = names


def test_results_to_detections_accepts_sequence_names_and_preserves_native_track_id() -> (
    None
):
    result = _FakeResult(
        boxes=[
            _FakeBox(
                xyxy=[[10.0, 20.0, 60.0, 120.0]],
                conf=[0.91],
                cls=[0],
            )
        ],
        names=["sports ball"],
    )
    result.boxes[0].id = [42]

    detections = results_to_detections([result])

    assert detections[0].object_class == "ball"
    assert detections[0].track_id == 42


def test_results_to_detections_skips_malformed_boxes_and_applies_a_deterministic_cap() -> (
    None
):
    result = _FakeResult(
        boxes=[
            _FakeBox(xyxy=[[10.0, 0.0, 20.0, 10.0]], conf=[0.4], cls=[0]),
            _FakeBox(xyxy=[[20.0, 0.0, 10.0, 10.0]], conf=[0.99], cls=[0]),
            _FakeBox(xyxy=[[0.0, 0.0, 10.0, 10.0]], conf=[0.9], cls=[1]),
            _FakeBox(xyxy=[[30.0, 0.0, 40.0, 10.0]], conf=[0.8], cls=[2]),
        ],
        names={0: "broken", 1: "bottle", 2: "cup"},
    )

    detections = results_to_detections([result], max_detections=1)

    assert [(item.object_class, item.confidence) for item in detections] == [
        ("bottle", 0.9)
    ]
    with pytest.raises(ValueError, match="max_detections"):
        results_to_detections([result], max_detections=0)


def test_results_to_detections_normalizes_fake_results() -> None:
    result = _FakeResult(
        boxes=[
            _FakeBox(xyxy=[[10.0, 20.0, 60.0, 120.0]], conf=[0.91], cls=[0]),
            _FakeBox(xyxy=[[200.0, 50.0, 240.0, 180.0]], conf=[0.4], cls=[1]),
        ],
        names={0: "ball", 1: "bottle"},
    )
    detections = results_to_detections([result], min_confidence=0.5)
    # El segundo (0.4) cae por debajo del umbral.
    assert len(detections) == 1
    det = detections[0]
    assert det.object_class == "ball"
    assert det.confidence == 0.91
    assert det.bbox.to_dict() == {
        "x_min": 10.0,
        "y_min": 20.0,
        "x_max": 60.0,
        "y_max": 120.0,
    }


def test_results_to_detections_handles_flat_and_scalar_shapes() -> None:
    # Algunos wrappers entregan escalares/planos en vez de [[...]].
    result = _FakeResult(
        boxes=[_FakeBox(xyxy=[5.0, 5.0, 15.0, 25.0], conf=0.77, cls=2)],
        names={2: "box"},
    )
    detections = results_to_detections([result], color_map={"box": "blue"})
    assert detections[0].object_class == "box"
    assert detections[0].color == "blue"
    assert detections[0].confidence == 0.77


def test_results_to_detections_uses_class_map_override() -> None:
    result = _FakeResult(
        boxes=[_FakeBox(xyxy=[[0, 0, 1, 1]], conf=[0.9], cls=[7])],
        names={7: "ignored"},
    )
    detections = results_to_detections([result], class_map={7: "cone"})
    assert detections[0].object_class == "cone"


def test_results_to_detections_normalizes_detector_class_aliases() -> None:
    result = _FakeResult(
        boxes=[
            _FakeBox(xyxy=[[0, 0, 20, 20]], conf=[0.9], cls=[0]),
            _FakeBox(xyxy=[[30, 0, 50, 20]], conf=[0.8], cls=[1]),
        ],
        names={0: "sports ball", 1: "bag"},
    )

    detections = results_to_detections([result])

    assert [item.object_class for item in detections] == ["ball", "backpack"]


def test_colored_open_vocabulary_labels_preserve_class_and_color() -> None:
    result = _FakeResult(
        boxes=[
            _FakeBox(xyxy=[[0, 0, 20, 20]], conf=[0.9], cls=[0]),
            _FakeBox(xyxy=[[30, 0, 50, 20]], conf=[0.8], cls=[1]),
        ],
        names={0: "orange ball", 1: "green_bottle"},
    )

    detections = results_to_detections([result])

    assert [(item.object_class, item.color) for item in detections] == [
        ("ball", "orange"),
        ("bottle", "green"),
    ]
    assert canonical_label_parts("blue ball") == ("ball", "blue")
    assert canonical_label_parts("orange") == ("orange", None)
    assert canonical_label_parts("mouse") == ("mouse", None)


def test_yolo26_config_rejects_unsupported_model() -> None:
    with pytest.raises(PerceptionConfigError):
        Yolo26Config(model="yolov3")
    assert Yolo26Config().model == DEFAULT_MODEL == "yolo26n"
    assert Yolo26Config(model="yoloe26s_lab").model == "yoloe26s_lab"
    with pytest.raises(PerceptionConfigError, match="max_detections"):
        Yolo26Config(max_detections=0)
    for imgsz in (256, 641, 2080, True):
        with pytest.raises(PerceptionConfigError, match="imgsz"):
            Yolo26Config(imgsz=imgsz)  # type: ignore[arg-type]
    for confidence in (-0.1, 1.1, float("nan"), float("inf")):
        with pytest.raises(PerceptionConfigError, match="confidence"):
            Yolo26Config(confidence=confidence)
    for iou in (-0.1, 1.1, float("nan"), float("inf")):
        with pytest.raises(PerceptionConfigError, match="iou"):
            Yolo26Config(iou=iou)
    for max_fps in (0.0, float("nan"), float("inf")):
        with pytest.raises(PerceptionConfigError, match="max_fps"):
            Yolo26Config(max_fps=max_fps)
    for max_detections in (True, 1.5):
        with pytest.raises(PerceptionConfigError, match="max_detections"):
            Yolo26Config(max_detections=max_detections)  # type: ignore[arg-type]


def test_ultralytics_backend_fails_clearly_without_package() -> None:
    # Ultralytics NO esta instalado en el entorno de test/Windows: load() debe
    # fallar con un PerceptionConfigError claro, nunca intentar descargar pesos.
    backend = UltralyticsYolo26Backend()
    assert backend.is_ready() is False
    with pytest.raises(PerceptionConfigError):
        backend.load()
    # detect() sin cargar tambien falla claro.
    with pytest.raises(PerceptionConfigError):
        backend.detect(object())


def test_ultralytics_backend_passes_explicit_inference_size() -> None:
    class _PredictModel:
        def __init__(self) -> None:
            self.kwargs = {}

        def predict(self, _image, **kwargs):
            self.kwargs = kwargs
            return []

    backend = UltralyticsYolo26Backend(Yolo26Config(imgsz=960, max_detections=7))
    model = _PredictModel()
    backend._model = model

    assert backend.detect(object()) == []
    assert model.kwargs["imgsz"] == 960
    assert model.kwargs["max_det"] == 7
    assert backend.identity() == {
        "model_profile": "yolo26n",
        "weights_filename": None,
        "weights_sha256": None,
        "device": "cpu",
        "image_size": 960,
    }
