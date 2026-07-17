from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import verify_yolo26_prepared_runtime as verifier


class _FakeModel:
    def __init__(self, weights: str) -> None:
        self.weights = weights
        self.calls: list[dict[str, object]] = []

    def predict(self, **kwargs: object) -> list[SimpleNamespace]:
        self.calls.append(kwargs)
        return [SimpleNamespace(boxes=[], orig_shape=(64, 64))]


def _write_environment(
    tmp_path: Path, *, system_packages: bool = False
) -> dict[str, Path]:
    venv = tmp_path / "venv"
    venv.mkdir()
    (venv / "pyvenv.cfg").write_text(
        "include-system-site-packages = "
        + ("true" if system_packages else "false")
        + "\n",
        encoding="utf-8",
    )
    weights = tmp_path / "yolo26n.pt"
    weights.write_bytes(b"pinned-yolo26-weights")
    lock = tmp_path / "perception-env-lock.json"
    lock.write_text(
        json.dumps(
            {
                "schema": "tfg.yolo26.python-env-lock.v1",
                "requested_numpy_spec": "numpy==1.26.4",
                "resolved": {"ultralytics": "8.4.92", "numpy": "1.26.4"},
                "venv": {"system_site_packages": False},
            }
        ),
        encoding="utf-8",
    )
    return {"venv": venv, "weights": weights, "lock": lock}


def _versions(name: str) -> str:
    return {
        "ultralytics": "8.4.92",
        "torch": "2.13.0",
        "numpy": "1.26.4",
        "opencv-python": "5.0.0.93",
    }[name]


def test_verifier_runs_one_cpu_only_acceptance_inference(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _write_environment(tmp_path)
    models: list[_FakeModel] = []

    def model_factory(weights: str) -> _FakeModel:
        model = _FakeModel(weights)
        models.append(model)
        return model

    monkeypatch.setattr(verifier, "_package_version", _versions)
    report = verifier.verify_prepared_runtime(
        venv_root=paths["venv"],
        weights=paths["weights"],
        lock_path=paths["lock"],
        expected_ultralytics="8.4.92",
        image_size=64,
        model_factory=model_factory,
        image_factory=lambda size: (size, size, 3),
    )

    assert report["ok"] is True
    assert report["execution"]["device"] == "cpu"
    assert report["execution"]["detections"] == 0
    assert report["environment"]["system_site_packages"] is False
    assert len(report["weights"]["sha256"]) == 64
    assert models[0].calls == [
        {
            "source": (64, 64, 3),
            "imgsz": 64,
            "device": "cpu",
            "verbose": False,
        }
    ]


def test_verifier_rejects_system_site_packages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _write_environment(tmp_path, system_packages=True)
    monkeypatch.setattr(verifier, "_package_version", _versions)

    with pytest.raises(verifier.VerificationError, match="must not inherit"):
        verifier.verify_prepared_runtime(
            venv_root=paths["venv"],
            weights=paths["weights"],
            lock_path=paths["lock"],
            expected_ultralytics="8.4.92",
            image_size=64,
            model_factory=_FakeModel,
            image_factory=lambda size: (size, size, 3),
        )


def test_verifier_rejects_a_version_not_attested_by_the_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _write_environment(tmp_path)
    payload = json.loads(paths["lock"].read_text(encoding="utf-8"))
    payload["resolved"]["ultralytics"] = "8.4.91"
    paths["lock"].write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(verifier, "_package_version", _versions)

    with pytest.raises(verifier.VerificationError, match="lock does not match"):
        verifier.verify_prepared_runtime(
            venv_root=paths["venv"],
            weights=paths["weights"],
            lock_path=paths["lock"],
            expected_ultralytics="8.4.92",
            image_size=64,
            model_factory=_FakeModel,
            image_factory=lambda size: (size, size, 3),
        )
