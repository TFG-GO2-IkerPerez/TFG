"""Focused contract tests for the offline prompted YOLOE laboratory profile."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import prepare_yoloe_lab_profile as profile_tool  # noqa: E402
from prepare_yoloe_lab_profile import (  # noqa: E402
    EXPECTATIONS_SCHEMA,
    PROFILE_SCHEMA,
    ProfileError,
    audit_images,
    bind_quality_expectations,
    evaluate_quality,
    inspect_prepared_model,
    load_profile,
    load_quality_expectations,
    quality_not_evaluated,
)


def _payload() -> dict[str, object]:
    prompts = ["person", "green bottle", "orange ball"]
    return {
        "schema": PROFILE_SCHEMA,
        "profile_id": "test-profile",
        "model_family": "yoloe",
        "model_variant": "yoloe-test",
        "source_weights": ".deps/perception/source.pt",
        "text_encoder": ".deps/perception/mobileclip2_b.ts",
        "prepared_weights": ".deps/perception/prepared.pt",
        "prompt_classes": prompts,
        "canonical_classes": {
            "person": "person",
            "green bottle": "bottle",
            "orange ball": "ball",
        },
        "runtime_constraints": {
            "offline_only": True,
            "read_only": True,
            "movement_authority": "none",
            "requires_spatial_validation_for_navigation": True,
        },
    }


class YOLOEStub:
    names = {0: "person", 1: "green bottle", 2: "orange ball"}


class _ListStub:
    def __init__(self, values: list[float]) -> None:
        self._values = values

    def tolist(self) -> list[float]:
        return self._values


class _BoxesStub:
    cls = _ListStub([1.0])
    conf = _ListStub([0.91])


class _PredictionStub:
    boxes = _BoxesStub()


class _AuditModelStub:
    names = {0: "person", 1: "green bottle", 2: "orange ball"}

    def predict(self, **_kwargs: object) -> list[_PredictionStub]:
        return [_PredictionStub()]


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _expectations_payload(
    image_sha256: str,
    *,
    basename: str | None = "sample.jpg",
    expected_classes: list[str] | None = None,
    forbidden_classes: list[str] | None = None,
    required_classes: list[str] | None = None,
) -> dict[str, object]:
    image: dict[str, object] = {
        "sha256": image_sha256,
        "expected_classes": (
            ["green bottle"] if expected_classes is None else expected_classes
        ),
        "forbidden_classes": (
            ["orange ball"] if forbidden_classes is None else forbidden_classes
        ),
    }
    if basename is not None:
        image["basename"] = basename
    return {
        "schema": EXPECTATIONS_SCHEMA,
        "required_classes": (
            ["green bottle"] if required_classes is None else required_classes
        ),
        "thresholds": {
            "min_presence_recall": 1.0,
            "min_per_class_recall": 1.0,
            "min_required_class_coverage": 1.0,
            "max_false_positive_presence": 0,
            "max_false_positive_rate": 0.0,
        },
        "images": [image],
    }


def _write_expectations(
    tmp_path: Path, payload: dict[str, object], *, name: str = "private.json"
) -> tuple[Path, str]:
    path = tmp_path / name
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def _audit(image_sha256: str, labels: list[str]) -> dict[str, object]:
    return {
        "observations": [
            {
                "image_sha256": image_sha256,
                "detections": [{"label": label, "confidence": 0.9} for label in labels],
            }
        ]
    }


def _prepare_main_runtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Path, Path]:
    profile_payload = _payload()
    profile_path = tmp_path / "profile.json"
    profile_path.write_text(json.dumps(profile_payload), encoding="utf-8")
    for relative in (
        ".deps/perception/source.pt",
        ".deps/perception/mobileclip2_b.ts",
        ".deps/perception/prepared.pt",
    ):
        artifact = tmp_path / relative
        artifact.parent.mkdir(parents=True, exist_ok=True)
        artifact.write_bytes(relative.encode())
    monkeypatch.setattr(profile_tool, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(
        profile_tool,
        "inspect_prepared_model",
        lambda weights, expected_labels: {
            "model_type": "YOLOEStub",
            "labels": list(expected_labels),
            "weights": {
                "path": str(weights),
                "bytes": weights.stat().st_size,
                "sha256": hashlib.sha256(weights.read_bytes()).hexdigest(),
            },
        },
    )
    monkeypatch.setattr(
        profile_tool,
        "_clean_load",
        lambda _profile_path: {
            "schema": profile_tool.SCHEMA,
            "ok": True,
            "runtime_valid": True,
            "quality_accepted": False,
        },
    )
    return profile_path, tmp_path / "report.json"


def test_profile_contract_is_complete_and_read_only(tmp_path: Path) -> None:
    profile_path = tmp_path / "profile.json"
    profile_path.write_text(json.dumps(_payload()), encoding="utf-8")

    profile = load_profile(profile_path)

    assert profile.profile_id == "test-profile"
    assert profile.prompt_classes == ("person", "green bottle", "orange ball")
    assert profile.text_encoder.endswith("mobileclip2_b.ts")
    assert profile.runtime_constraints["movement_authority"] == "none"


def test_repository_profile_has_the_fixed_lab_taxonomy() -> None:
    profile = load_profile(ROOT / "config/perception/yoloe_lab_object_profile.json")

    assert profile.prompt_classes == (
        "person",
        "green bottle",
        "orange ball",
        "blue ball",
        "green ball",
        "cup",
        "backpack",
        "chair",
        "box",
        "red button",
        "cone",
    )
    assert profile.canonical_classes["green bottle"] == "bottle"
    assert profile.canonical_classes["red button"] == "button"
    assert profile.runtime_constraints["read_only"] is True


def test_profile_rejects_missing_canonical_prompt(tmp_path: Path) -> None:
    payload = _payload()
    payload["canonical_classes"] = {"person": "person"}
    profile_path = tmp_path / "profile.json"
    profile_path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ProfileError, match="cover exactly"):
        load_profile(profile_path)


def test_profile_rejects_any_movement_authority(tmp_path: Path) -> None:
    payload = _payload()
    payload["runtime_constraints"] = {
        "offline_only": True,
        "movement_authority": "navigation",
    }
    profile_path = tmp_path / "profile.json"
    profile_path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ProfileError, match="must not grant movement authority"):
        load_profile(profile_path)


def test_inspect_requires_persisted_ordered_yoloe_labels(tmp_path: Path) -> None:
    weights = tmp_path / "prepared.pt"
    weights.write_bytes(b"local-only")

    report = inspect_prepared_model(
        weights,
        ["person", "green bottle", "orange ball"],
        model_factory=lambda _path: YOLOEStub(),
    )

    assert report["model_type"] == "YOLOEStub"
    assert report["labels"] == ["person", "green bottle", "orange ball"]
    assert report["weights"]["sha256"] == hashlib.sha256(b"local-only").hexdigest()


def test_inspect_rejects_a_plain_yolo_or_changed_labels(tmp_path: Path) -> None:
    weights = tmp_path / "prepared.pt"
    weights.write_bytes(b"local-only")

    class PlainYOLO:
        names = {0: "person", 1: "green bottle", 2: "orange ball"}

    with pytest.raises(ProfileError, match="must reload as YOLOE"):
        inspect_prepared_model(
            weights,
            ["person", "green bottle", "orange ball"],
            model_factory=lambda _path: PlainYOLO(),
        )

    class BadYOLOE:
        names = {0: "person", 1: "orange ball", 2: "green bottle"}

    with pytest.raises(ProfileError, match="labels differ"):
        inspect_prepared_model(
            weights,
            ["person", "green bottle", "orange ball"],
            model_factory=lambda _path: BadYOLOE(),
        )


def test_without_expectations_never_accepts_quality() -> None:
    assessment = quality_not_evaluated()

    assert assessment["evaluated"] is False
    assert assessment["quality_accepted"] is False
    assert assessment["authority"] == "observation_only"
    assert assessment["movement_authority"] == "none"


def test_main_reports_runtime_valid_without_promoting_quality(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile_path, report_path = _prepare_main_runtime(tmp_path, monkeypatch)

    result = profile_tool.main(
        ["--profile", str(profile_path), "--report", str(report_path)]
    )
    report = json.loads(report_path.read_text(encoding="utf-8"))

    assert result == 0
    assert report["ok"] is True
    assert report["runtime_valid"] is True
    assert report["quality_accepted"] is False
    assert report["quality"]["evaluated"] is False


def test_main_returns_blocked_when_requested_quality_gates_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile_path, report_path = _prepare_main_runtime(tmp_path, monkeypatch)
    image = tmp_path / "sample.jpg"
    image.write_bytes(b"private-image")
    image_sha256 = _sha256(b"private-image")
    manifest_path, manifest_sha256 = _write_expectations(
        tmp_path, _expectations_payload(image_sha256)
    )
    monkeypatch.setattr(
        profile_tool,
        "audit_images",
        lambda *_args, **_kwargs: _audit(image_sha256, []),
    )

    result = profile_tool.main(
        [
            "--profile",
            str(profile_path),
            "--report",
            str(report_path),
            "--images",
            str(image),
            "--expectations",
            str(manifest_path),
            "--expectations-sha256",
            manifest_sha256,
        ]
    )
    report = json.loads(report_path.read_text(encoding="utf-8"))

    assert result == 2
    assert report["ok"] is False
    assert report["runtime_valid"] is True
    assert report["quality_accepted"] is False
    assert report["quality"]["evaluated"] is True
    assert report["quality"]["gates"]["presence_recall"] is False
    assert str(manifest_path) not in json.dumps(report)
    assert str(image) not in json.dumps(report)


def test_main_accepts_quality_only_after_manifest_gates_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile_path, report_path = _prepare_main_runtime(tmp_path, monkeypatch)
    image = tmp_path / "sample.jpg"
    image.write_bytes(b"private-image")
    image_sha256 = _sha256(b"private-image")
    manifest_path, manifest_sha256 = _write_expectations(
        tmp_path, _expectations_payload(image_sha256)
    )
    monkeypatch.setattr(
        profile_tool,
        "audit_images",
        lambda *_args, **_kwargs: _audit(image_sha256, ["green bottle"]),
    )

    result = profile_tool.main(
        [
            "--profile",
            str(profile_path),
            "--report",
            str(report_path),
            "--images",
            str(image),
            "--expectations",
            str(manifest_path),
            "--expectations-sha256",
            manifest_sha256,
        ]
    )
    report = json.loads(report_path.read_text(encoding="utf-8"))

    assert result == 0
    assert report["runtime_valid"] is True
    assert report["quality_accepted"] is True
    assert report["quality"]["authority"] == "observation_only"
    assert report["quality"]["movement_authority"] == "none"


def test_private_expectations_accept_exact_class_presence(tmp_path: Path) -> None:
    image = tmp_path / "sample.jpg"
    image.write_bytes(b"private-image")
    image_sha256 = _sha256(b"private-image")
    manifest_path, manifest_sha256 = _write_expectations(
        tmp_path, _expectations_payload(image_sha256)
    )

    expectations = load_quality_expectations(
        manifest_path,
        manifest_sha256,
        ["person", "green bottle", "orange ball"],
    )
    bound = bind_quality_expectations(expectations, [image])
    assessment = evaluate_quality(
        _audit(image_sha256, ["green bottle"]), expectations, bound
    )

    assert assessment["quality_accepted"] is True
    assert assessment["metrics"]["presence_recall"] == 1.0
    assert assessment["metrics"]["false_positive_presence"] == 0
    assert assessment["metrics"]["required_class_coverage"] == 1.0
    assert assessment["metrics"]["per_class"]["green bottle"]["accepted"] is True
    assert assessment["movement_authority"] == "none"


def test_quality_rejects_misses_false_positives_and_forbidden_presence(
    tmp_path: Path,
) -> None:
    image = tmp_path / "sample.jpg"
    image.write_bytes(b"private-image")
    image_sha256 = _sha256(b"private-image")
    manifest_path, manifest_sha256 = _write_expectations(
        tmp_path, _expectations_payload(image_sha256)
    )
    expectations = load_quality_expectations(
        manifest_path,
        manifest_sha256,
        ["person", "green bottle", "orange ball"],
    )
    bound = bind_quality_expectations(expectations, [image])

    assessment = evaluate_quality(
        _audit(image_sha256, ["orange ball"]), expectations, bound
    )

    assert assessment["quality_accepted"] is False
    assert assessment["metrics"]["presence_recall"] == 0.0
    assert assessment["metrics"]["false_positive_presence"] == 1
    assert assessment["metrics"]["forbidden_presence"] == 1
    assert set(assessment["rejection_reasons"]) == {
        "presence_recall",
        "per_class_recall",
        "false_positive_presence",
        "false_positive_rate",
        "forbidden_presence",
    }


def test_required_class_coverage_is_a_closed_gate(tmp_path: Path) -> None:
    image = tmp_path / "sample.jpg"
    image.write_bytes(b"private-image")
    image_sha256 = _sha256(b"private-image")
    payload = _expectations_payload(
        image_sha256,
        expected_classes=["green bottle"],
        forbidden_classes=[],
        required_classes=["green bottle", "orange ball"],
    )
    manifest_path, manifest_sha256 = _write_expectations(tmp_path, payload)
    expectations = load_quality_expectations(
        manifest_path,
        manifest_sha256,
        ["person", "green bottle", "orange ball"],
    )
    assessment = evaluate_quality(
        _audit(image_sha256, ["green bottle"]),
        expectations,
        bind_quality_expectations(expectations, [image]),
    )

    assert assessment["quality_accepted"] is False
    assert assessment["metrics"]["required_class_coverage"] == 0.5
    assert assessment["metrics"]["per_class"]["orange ball"]["presence_recall"] is None
    assert assessment["gates"]["required_class_coverage"] is False
    assert assessment["gates"]["per_class_recall"] is False


def test_required_coverage_ignores_non_required_expectations(tmp_path: Path) -> None:
    image = tmp_path / "sample.jpg"
    image.write_bytes(b"private-image")
    image_sha256 = _sha256(b"private-image")
    payload = _expectations_payload(
        image_sha256,
        expected_classes=["person"],
        forbidden_classes=[],
        required_classes=["green bottle"],
    )
    manifest_path, manifest_sha256 = _write_expectations(tmp_path, payload)
    expectations = load_quality_expectations(
        manifest_path,
        manifest_sha256,
        ["person", "green bottle", "orange ball"],
    )

    assessment = evaluate_quality(
        _audit(image_sha256, ["person"]),
        expectations,
        bind_quality_expectations(expectations, [image]),
    )

    assert assessment["metrics"]["required_class_coverage"] == 0.0
    assert assessment["gates"]["required_class_coverage"] is False
    assert assessment["quality_accepted"] is False


def test_per_class_metrics_cover_auxiliary_and_false_positive_classes(
    tmp_path: Path,
) -> None:
    image = tmp_path / "sample.jpg"
    image.write_bytes(b"private-image")
    image_sha256 = _sha256(b"private-image")
    payload = _expectations_payload(
        image_sha256,
        expected_classes=["green bottle", "person"],
        forbidden_classes=[],
        required_classes=["green bottle"],
    )
    manifest_path, manifest_sha256 = _write_expectations(tmp_path, payload)
    expectations = load_quality_expectations(
        manifest_path,
        manifest_sha256,
        ["person", "green bottle", "orange ball"],
    )

    assessment = evaluate_quality(
        _audit(image_sha256, ["green bottle", "orange ball"]),
        expectations,
        bind_quality_expectations(expectations, [image]),
    )

    assert assessment["metrics"]["per_class"]["person"]["presence_recall"] == 0.0
    assert (
        assessment["metrics"]["per_class"]["orange ball"]["false_positive_images"] == 1
    )
    assert assessment["gates"]["per_class_recall"] is False


def test_manifest_thresholds_are_applied_as_declared(tmp_path: Path) -> None:
    image = tmp_path / "sample.jpg"
    image.write_bytes(b"private-image")
    image_sha256 = _sha256(b"private-image")
    payload = _expectations_payload(
        image_sha256,
        forbidden_classes=[],
    )
    payload["thresholds"]["min_presence_recall"] = 0.0  # type: ignore[index]
    payload["thresholds"]["min_per_class_recall"] = 0.0  # type: ignore[index]
    manifest_path, manifest_sha256 = _write_expectations(tmp_path, payload)
    expectations = load_quality_expectations(
        manifest_path,
        manifest_sha256,
        ["green bottle", "orange ball"],
    )

    assessment = evaluate_quality(
        _audit(image_sha256, []),
        expectations,
        bind_quality_expectations(expectations, [image]),
    )

    assert assessment["thresholds"]["min_presence_recall"] == 0.0
    assert assessment["thresholds"]["min_per_class_recall"] == 0.0
    assert assessment["quality_accepted"] is True


def test_manifest_hash_mismatch_fails_closed(tmp_path: Path) -> None:
    manifest_path, _manifest_sha256 = _write_expectations(
        tmp_path, _expectations_payload(_sha256(b"image"))
    )

    with pytest.raises(ProfileError, match="manifest SHA-256 mismatch"):
        load_quality_expectations(
            manifest_path,
            "0" * 64,
            ["green bottle", "orange ball"],
        )


def test_manifest_duplicate_json_keys_fail_closed(tmp_path: Path) -> None:
    manifest_path = tmp_path / "private.json"
    manifest_path.write_text(
        (
            '{"schema":"tfg.perception.yoloe-quality-expectations.v1",'
            '"schema":"tfg.perception.yoloe-quality-expectations.v1",'
            '"required_classes":["green bottle"],"thresholds":{},'
            '"images":[]}'
        ),
        encoding="utf-8",
    )

    with pytest.raises(ProfileError, match="duplicate JSON keys"):
        load_quality_expectations(
            manifest_path,
            hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
            ["green bottle"],
        )


@pytest.mark.parametrize(
    ("mutation", "error"),
    [
        (
            lambda payload: payload.update(
                {"required_classes": ["green bottle", "green bottle"]}
            ),
            "required_classes must not contain duplicates",
        ),
        (
            lambda payload: payload.update({"required_classes": ["unknown"]}),
            "required_classes contains unknown prompt classes",
        ),
        (
            lambda payload: payload["images"][0].update(
                {"expected_classes": ["green bottle", "green bottle"]}
            ),
            "expected_classes must not contain duplicates",
        ),
        (
            lambda payload: payload["images"][0].update(
                {"expected_classes": ["unknown"]}
            ),
            "expected_classes contains unknown prompt classes",
        ),
        (
            lambda payload: payload["images"][0].update(
                {
                    "expected_classes": ["green bottle"],
                    "forbidden_classes": ["green bottle"],
                }
            ),
            "must be disjoint",
        ),
    ],
)
def test_manifest_rejects_unknown_duplicate_or_conflicting_classes(
    tmp_path: Path,
    mutation: object,
    error: str,
) -> None:
    payload = _expectations_payload(_sha256(b"image"))
    mutation(payload)  # type: ignore[operator]
    manifest_path, manifest_sha256 = _write_expectations(tmp_path, payload)

    with pytest.raises(ProfileError, match=error):
        load_quality_expectations(
            manifest_path,
            manifest_sha256,
            ["green bottle", "orange ball"],
        )


def test_manifest_rejects_duplicate_image_selectors(tmp_path: Path) -> None:
    image_sha256 = _sha256(b"image")
    payload = _expectations_payload(image_sha256)
    payload["images"].append(dict(payload["images"][0]))  # type: ignore[union-attr]
    manifest_path, manifest_sha256 = _write_expectations(tmp_path, payload)

    with pytest.raises(ProfileError, match="duplicate SHA-256 selectors"):
        load_quality_expectations(
            manifest_path,
            manifest_sha256,
            ["green bottle", "orange ball"],
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("min_presence_recall", 1.01),
        ("min_per_class_recall", -0.01),
        ("min_required_class_coverage", 2.0),
        ("max_false_positive_presence", -1),
        ("max_false_positive_presence", True),
        ("max_false_positive_rate", "0.1"),
    ],
)
def test_manifest_rejects_invalid_thresholds(
    tmp_path: Path, field: str, value: object
) -> None:
    payload = _expectations_payload(_sha256(b"image"))
    payload["thresholds"][field] = value  # type: ignore[index]
    manifest_path, manifest_sha256 = _write_expectations(tmp_path, payload)

    with pytest.raises(ProfileError, match=field):
        load_quality_expectations(
            manifest_path,
            manifest_sha256,
            ["green bottle", "orange ball"],
        )


def test_image_hash_mismatch_and_uncovered_images_fail_closed(tmp_path: Path) -> None:
    declared_sha256 = _sha256(b"declared")
    payload = _expectations_payload(declared_sha256)
    manifest_path, manifest_sha256 = _write_expectations(tmp_path, payload)
    expectations = load_quality_expectations(
        manifest_path,
        manifest_sha256,
        ["green bottle", "orange ball"],
    )
    changed_image = tmp_path / "sample.jpg"
    changed_image.write_bytes(b"changed")

    with pytest.raises(ProfileError, match="does not match"):
        bind_quality_expectations(expectations, [changed_image])

    matching_image = tmp_path / "other.jpg"
    matching_image.write_bytes(b"declared")
    extra_image = tmp_path / "extra.jpg"
    extra_image.write_bytes(b"extra")
    hash_only_payload = _expectations_payload(declared_sha256, basename=None)
    hash_only_path, hash_only_sha256 = _write_expectations(
        tmp_path, hash_only_payload, name="hash-only.json"
    )
    hash_only = load_quality_expectations(
        hash_only_path,
        hash_only_sha256,
        ["green bottle", "orange ball"],
    )
    with pytest.raises(ProfileError, match="every audit image"):
        bind_quality_expectations(hash_only, [matching_image, extra_image])


def test_quality_report_contains_no_private_paths_or_basenames(tmp_path: Path) -> None:
    private_root = tmp_path / "secret-dataset"
    private_root.mkdir()
    image = private_root / "identifying-name.jpg"
    image.write_bytes(b"private-image")
    image_sha256 = _sha256(b"private-image")
    manifest_path, manifest_sha256 = _write_expectations(
        private_root,
        _expectations_payload(image_sha256, basename="identifying-name.jpg"),
    )
    expectations = load_quality_expectations(
        manifest_path,
        manifest_sha256,
        ["green bottle", "orange ball"],
    )

    assessment = evaluate_quality(
        _audit(image_sha256, ["green bottle"]),
        expectations,
        bind_quality_expectations(expectations, [image]),
    )
    serialized = json.dumps(assessment)

    assert str(private_root) not in serialized
    assert "identifying-name.jpg" not in serialized
    assert "private.json" not in serialized
    assert assessment["metrics"]["per_image"][0]["image_ref"].startswith("sha256:")


def test_image_audit_publishes_hashes_not_private_paths(tmp_path: Path) -> None:
    private_root = tmp_path / "secret-dataset"
    private_root.mkdir()
    image = private_root / "identifying-name.jpg"
    image.write_bytes(b"private-image")
    weights = tmp_path / "prepared.pt"
    weights.write_bytes(b"weights")

    audit = audit_images(
        weights,
        [image],
        device="cpu",
        image_size=640,
        confidence=0.25,
        runs=1,
        model_factory=lambda _path: _AuditModelStub(),
    )
    serialized = json.dumps(audit)

    assert audit["image_count"] == 1
    assert audit["observations"][0]["image_sha256"] == _sha256(b"private-image")
    assert str(private_root) not in serialized
    assert "identifying-name.jpg" not in serialized
