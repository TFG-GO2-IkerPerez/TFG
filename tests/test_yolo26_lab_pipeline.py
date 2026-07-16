"""Offline contract tests for the YOLO26 laboratory pipeline."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from evaluate_yolo26_lab import (
    EvaluationError,
    build_evaluation_plan,
    evaluate_model,
    main as evaluate_main,
)
from prepare_yolo26_lab_dataset import (
    CANONICAL_CLASSES,
    DatasetPreparationError,
    load_pipeline_config,
    prepare_dataset,
)
from train_yolo26_lab import (
    TrainingError,
    build_training_plan,
    execute_training,
    main as train_main,
)

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "perception" / "yolo26_lab_dataset.yaml"


def _write_source_dataset(root: Path) -> Path:
    source = root / "source"
    source.mkdir(parents=True)
    dataset_yaml = source / "data.yaml"
    dataset_yaml.write_text(
        yaml.safe_dump(
            {
                "path": ".",
                "train": "images/train",
                "val": "images/val",
                "test": "images/test",
                "names": ["person", "sports ball", "cup", "car"],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    for split in ("train", "val", "test"):
        image_dir = source / "images" / split
        label_dir = source / "labels" / split
        image_dir.mkdir(parents=True)
        label_dir.mkdir(parents=True)
        (image_dir / f"{split}.jpg").write_bytes(f"image-{split}".encode("ascii"))
        (label_dir / f"{split}.txt").write_text(
            "0 0.50 0.50 0.20 0.40\n"
            "1 0.25 0.25 0.10 0.10\n"
            "2 0.75 0.70 0.15 0.20\n"
            "3 0.40 0.40 0.20 0.20\n",
            encoding="utf-8",
        )
    return dataset_yaml


def _prepare(tmp_path: Path, name: str = "prepared") -> tuple[Path, dict[str, object]]:
    source_yaml = _write_source_dataset(tmp_path / name)
    output = tmp_path / name / "output"
    report = prepare_dataset(CONFIG, source_yaml, output)
    return output / "dataset.yaml", report


def test_config_has_canonical_classes_mapping_and_person_governance() -> None:
    config = load_pipeline_config(CONFIG)

    assert tuple(config["classes"]) == CANONICAL_CLASSES
    assert config["source_aliases"]["sports ball"] == "ball"
    assert config["governance"]["person"]["consent_required_for_collection"] is True
    assert config["governance"]["person"]["minimize_background_and_bystanders"] is True
    assert "no publica comandos ROS" in config["governance"]["person"]["runtime_scope"]


def test_prepare_remaps_filters_and_hashes_dataset_deterministically(
    tmp_path: Path,
) -> None:
    source_yaml = _write_source_dataset(tmp_path)
    output_a = tmp_path / "prepared-a"
    output_b = tmp_path / "prepared-b"

    report_a = prepare_dataset(CONFIG, source_yaml, output_a)
    report_b = prepare_dataset(CONFIG, source_yaml, output_b)

    assert report_a["hashes"]["dataset_sha256"] == report_b["hashes"]["dataset_sha256"]
    assert (
        report_a["hashes"]["source_content_sha256"]
        == report_b["hashes"]["source_content_sha256"]
    )
    assert report_a["seed"] == 260619
    assert report_a["classes"] == list(CANONICAL_CLASSES)
    for split in ("train", "val", "test"):
        labels = (output_a / "labels" / split / f"{split}.txt").read_text(
            encoding="utf-8"
        )
        assert [line.split()[0] for line in labels.splitlines()] == ["0", "5", "2"]
        counts = report_a["splits"][split]["annotations_by_class"]
        assert counts["person"] == 1
        assert counts["ball"] == 1
        assert counts["cup"] == 1
        assert "car" not in counts
    manifest = json.loads(
        (output_a / "dataset_manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["person_data_governance"]["consent_required_for_collection"] is True
    assert manifest["reproduce"]["command"][0]


def test_prepare_rejects_remote_sources_and_nonempty_output(tmp_path: Path) -> None:
    remote_yaml = tmp_path / "remote.yaml"
    remote_yaml.write_text(
        "path: https://example.invalid/dataset\n"
        "train: images/train\nval: images/val\ntest: images/test\n"
        "names: [person]\n",
        encoding="utf-8",
    )
    with pytest.raises(DatasetPreparationError, match="remote"):
        prepare_dataset(CONFIG, remote_yaml, tmp_path / "output")

    source_yaml = _write_source_dataset(tmp_path / "local")
    occupied = tmp_path / "occupied"
    occupied.mkdir()
    (occupied / "keep.txt").write_text("do not delete", encoding="utf-8")
    with pytest.raises(DatasetPreparationError, match="empty"):
        prepare_dataset(CONFIG, source_yaml, occupied)
    assert (occupied / "keep.txt").read_text(encoding="utf-8") == "do not delete"


class _FakeTrainingModel:
    def __init__(self, weights: str) -> None:
        self.weights = weights
        self.options: dict[str, object] | None = None

    def train(self, **options: object) -> SimpleNamespace:
        self.options = options
        save_dir = Path(str(options["project"])) / str(options["name"])
        (save_dir / "weights").mkdir(parents=True)
        (save_dir / "weights" / "best.pt").write_bytes(b"trained")
        (save_dir / "weights" / "last.pt").write_bytes(b"final-checkpoint")
        return SimpleNamespace(save_dir=save_dir)


def test_training_plan_is_local_hashed_seeded_and_deterministic(tmp_path: Path) -> None:
    dataset_yaml, prepared = _prepare(tmp_path)
    weights = tmp_path / "yolo26n.pt"
    weights.write_bytes(b"local-yolo26-weights")
    output = tmp_path / "runs"

    plan = build_training_plan(CONFIG, dataset_yaml, weights, output, device="cpu")

    assert plan["hashes"]["dataset_sha256"] == prepared["hashes"]["dataset_sha256"]
    assert plan["hashes"]["weights_sha256"]
    assert plan["options"]["seed"] == 260619
    assert plan["options"]["deterministic"] is True
    assert plan["options"]["resume"] is False
    assert plan["options"]["pretrained"] is False
    assert plan["options"]["amp"] is False
    assert plan["options"]["plots"] is False
    assert plan["reproduce"]["command"][0]
    assert Path(plan["inputs"]["weights"]).is_absolute()

    models: list[_FakeTrainingModel] = []

    def factory(path: str) -> _FakeTrainingModel:
        model = _FakeTrainingModel(path)
        models.append(model)
        return model

    report = execute_training(plan, model_factory=factory)

    assert report["ok"] is True
    assert report["artifacts"]["best"]["path"].endswith("best.pt")
    assert report["artifacts"]["last"]["path"].endswith("last.pt")
    assert report["artifacts"]["best"]["bytes"] > 0
    assert len(str(report["artifacts"]["last"]["sha256"])) == 64
    assert models[0].weights == str(weights.resolve())
    assert models[0].options["seed"] == 260619


def test_training_rejects_dataset_modified_after_preparation(tmp_path: Path) -> None:
    dataset_yaml, _ = _prepare(tmp_path)
    weights = tmp_path / "weights.pt"
    weights.write_bytes(b"weights")
    label = dataset_yaml.parent / "labels" / "train" / "train.txt"
    label.write_text(
        label.read_text(encoding="utf-8") + "0 0.1 0.1 0.1 0.1\n", encoding="utf-8"
    )

    with pytest.raises(TrainingError, match="does not match"):
        build_training_plan(CONFIG, dataset_yaml, weights, tmp_path / "runs")


def test_training_dry_run_never_loads_a_model(tmp_path: Path) -> None:
    dataset_yaml, _ = _prepare(tmp_path)
    weights = tmp_path / "weights.pt"
    weights.write_bytes(b"weights")
    report_path = tmp_path / "training-plan.json"

    def forbidden_factory(_path: str) -> object:
        raise AssertionError("dry-run must not load Ultralytics")

    exit_code = train_main(
        [
            "--config",
            str(CONFIG),
            "--dataset-yaml",
            str(dataset_yaml),
            "--weights",
            str(weights),
            "--output",
            str(tmp_path / "runs"),
            "--dry-run",
            "--report",
            str(report_path),
        ],
        model_factory=forbidden_factory,
    )

    assert exit_code == 0
    assert json.loads(report_path.read_text(encoding="utf-8"))["mode"] == "plan"


def test_training_rejects_model_names_and_urls(tmp_path: Path) -> None:
    dataset_yaml, _ = _prepare(tmp_path)
    with pytest.raises(TrainingError, match="does not exist"):
        build_training_plan(CONFIG, dataset_yaml, Path("yolo26n.pt"), tmp_path / "runs")
    with pytest.raises(TrainingError, match="local"):
        build_training_plan(
            CONFIG,
            dataset_yaml,
            Path("https:/example.invalid/yolo26n.pt"),
            tmp_path / "runs",
        )


class _FakeMetrics:
    box = SimpleNamespace(map=0.51, map50=0.79, mp=0.82, mr=0.76)
    confusion_matrix = SimpleNamespace(
        matrix=[[float(row == column) for column in range(10)] for row in range(10)]
    )


class _FakeEvaluationModel:
    def __init__(self, weights: str) -> None:
        self.weights = weights
        self.validation_options: dict[str, object] | None = None

    def val(self, **options: object) -> _FakeMetrics:
        self.validation_options = options
        return _FakeMetrics()


def test_evaluation_reports_quality_confusion_and_honest_device_latency(
    tmp_path: Path,
) -> None:
    dataset_yaml, _ = _prepare(tmp_path)
    weights = tmp_path / "best.pt"
    weights.write_bytes(b"trained-weights")
    plan = build_evaluation_plan(CONFIG, dataset_yaml, weights)
    model = _FakeEvaluationModel(str(weights))

    def benchmark_runner(
        _model: object, _images: object, **options: object
    ) -> dict[str, object]:
        if options["device"] != "cpu":
            raise RuntimeError("CUDA unavailable in offline test")
        return {
            "latency_ms_p50": 12.0,
            "latency_ms_p95": 18.0,
            "latency_ms_mean": 13.5,
            "fps": 74.0,
        }

    report = evaluate_model(
        plan,
        model_factory=lambda _path: model,
        benchmark_runner=benchmark_runner,
    )

    assert report["quality"]["map50_95"] == pytest.approx(0.51)
    assert report["quality"]["precision"] == pytest.approx(0.82)
    assert report["quality"]["recall"] == pytest.approx(0.76)
    assert len(report["quality"]["confusion_matrix"]) == 10
    assert report["quality"]["confusion_matrix_labels"][-1] == "background"
    assert report["latency"]["cpu"]["status"] == "measured"
    assert report["latency"]["gpu"]["status"] == "unavailable"
    assert "CUDA unavailable" in report["latency"]["gpu"]["error"]
    assert report["hashes"]["config_sha256"]
    assert report["hashes"]["dataset_manifest_sha256"]
    assert report["hashes"]["dataset_sha256"]
    assert report["hashes"]["weights_sha256"]


def test_evaluation_rejects_inputs_changed_after_plan_creation(tmp_path: Path) -> None:
    dataset_yaml, _ = _prepare(tmp_path)
    weights = tmp_path / "best.pt"
    weights.write_bytes(b"weights")
    plan = build_evaluation_plan(CONFIG, dataset_yaml, weights)
    weights.write_bytes(b"changed-weights")

    with pytest.raises(EvaluationError, match="weights changed"):
        evaluate_model(plan, model_factory=lambda _path: object())


def test_evaluation_dry_run_never_loads_a_model(tmp_path: Path) -> None:
    dataset_yaml, _ = _prepare(tmp_path)
    weights = tmp_path / "best.pt"
    weights.write_bytes(b"weights")
    report_path = tmp_path / "evaluation-plan.json"

    exit_code = evaluate_main(
        [
            "--config",
            str(CONFIG),
            "--dataset-yaml",
            str(dataset_yaml),
            "--weights",
            str(weights),
            "--dry-run",
            "--report",
            str(report_path),
        ],
        model_factory=lambda _path: (_ for _ in ()).throw(
            AssertionError("dry-run must not load Ultralytics")
        ),
    )

    assert exit_code == 0
    payload = json.loads(report_path.read_text(encoding="utf-8"))
    assert payload["mode"] == "plan"
    assert payload["benchmark"]["devices"] == ["cpu", "0"]
    assert payload["reproduce"]["command"][0]


def test_evaluation_requires_cpu_and_gpu_candidates(tmp_path: Path) -> None:
    dataset_yaml, _ = _prepare(tmp_path)
    weights = tmp_path / "best.pt"
    weights.write_bytes(b"weights")
    with pytest.raises(EvaluationError, match="GPU"):
        build_evaluation_plan(CONFIG, dataset_yaml, weights, devices=["cpu"])
    with pytest.raises(EvaluationError, match="cpu"):
        build_evaluation_plan(CONFIG, dataset_yaml, weights, devices=["0"])
