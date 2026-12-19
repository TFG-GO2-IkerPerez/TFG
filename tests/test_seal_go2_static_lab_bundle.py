from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "tools" / "seal_go2_static_lab_bundle.py"
SPEC = importlib.util.spec_from_file_location("seal_go2_static_lab_bundle", SCRIPT)
assert SPEC and SPEC.loader
SEALER = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = SEALER
SPEC.loader.exec_module(SEALER)


def _git(arguments: list[str], cwd: Path) -> None:
    subprocess.run(["git", *arguments], cwd=cwd, check=True, capture_output=True)


def _repository(tmp_path: Path) -> tuple[Path, Path]:
    repo = tmp_path / "repo"
    session = repo / "var" / "go2_lab_capture" / "static-001"
    session.mkdir(parents=True)
    (repo / "deps").mkdir()
    (repo / "deps" / "robot.repos").write_text("repositories: {}\n", encoding="utf-8")
    _git(["init"], repo)
    _git(["config", "user.email", "test@example.invalid"], repo)
    _git(["config", "user.name", "Test"], repo)
    _git(["add", "deps/robot.repos"], repo)
    _git(["commit", "-m", "initial"], repo)
    return repo, session


def _manifest(session: Path) -> dict[str, object]:
    return json.loads((session / "offline_package" / "manifest.json").read_text())


def test_seals_index_without_copying_private_evidence(tmp_path: Path) -> None:
    repo, session = _repository(tmp_path)
    (session / "metadata").mkdir()
    (session / "metadata" / "summary.json").write_text(
        '{"ok": true}\n', encoding="utf-8"
    )
    (session / "telemetry").mkdir()
    (session / "telemetry" / "eno1.pcap").write_bytes(b"pcap")
    (session / "orbital").mkdir()
    (session / "orbital" / "frame.png").write_bytes(b"png")
    (session / "device_serial.txt").write_text("hidden", encoding="utf-8")
    (session / ".env").write_text("API_KEY=not-for-sharing\n", encoding="utf-8")
    (session / "weights.pt").write_bytes(b"model")

    output = SEALER.seal_session(session, repo_root=repo)
    payload = _manifest(session)

    assert output == session / "offline_package"
    assert {entry["path"] for entry in payload["shareable"]} == {
        "metadata/summary.json"
    }
    private_artifacts = payload["private_evidence"]
    assert len(private_artifacts) == 5
    assert all("path" not in entry for entry in private_artifacts)
    assert all(
        entry["artifact_id"].startswith("sha256:") for entry in private_artifacts
    )
    assert payload["package_contract"] == {
        "contains_heavy_models": False,
        "contains_raw_evidence": False,
        "contains_secrets": False,
        "contains_vendor_source": False,
        "shareable_by_default": True,
    }
    assert not any(
        path.is_file()
        for path in output.iterdir()
        if path.name not in {"manifest.json", "README.md"}
    )
    assert "raw laboratory evidence" in (output / "README.md").read_text(
        encoding="utf-8"
    )
    rendered = (output / "manifest.json").read_text(encoding="utf-8")
    assert "device_serial.txt" not in rendered
    assert "not-for-sharing" not in rendered


def test_vendor_provenance_is_exact_local_git_metadata(tmp_path: Path) -> None:
    repo, session = _repository(tmp_path)
    vendor = repo / ".deps" / "unitree" / "unitree_sdk2"
    vendor.mkdir(parents=True)
    (vendor / "README.md").write_text("vendor\n", encoding="utf-8")
    _git(["init"], vendor)
    _git(["config", "user.email", "vendor@example.invalid"], vendor)
    _git(["config", "user.name", "Vendor"], vendor)
    _git(["add", "README.md"], vendor)
    _git(["commit", "-m", "vendor"], vendor)
    _git(
        ["remote", "add", "origin", "https://user:secret@example.invalid/vendor.git"],
        vendor,
    )

    SEALER.seal_session(session, repo_root=repo)
    payload = _manifest(session)
    vendors = {entry["path"]: entry for entry in payload["vendor_artifacts"]}
    sdk = vendors[".deps/unitree/unitree_sdk2"]

    assert payload["git"]["commit"]
    assert sdk["present"] is True
    assert sdk["commit"] == _git_stdout(vendor, "rev-parse", "HEAD")
    assert sdk["included_in_package"] is False
    assert "origin" not in sdk
    assert "secret@example.invalid" not in json.dumps(payload)
    assert vendors["deps/robot.repos"]["sha256"] == SEALER.sha256_file(
        repo / "deps" / "robot.repos"
    )


def test_rejects_vendor_provenance_that_resolves_outside_repository(
    tmp_path: Path,
) -> None:
    repo, session = _repository(tmp_path)
    outside = tmp_path / "outside-vendor"
    outside.mkdir()
    (repo / ".deps").mkdir()
    (repo / ".deps" / "unitree").mkdir()
    (repo / ".deps" / "unitree" / "unitree_sdk2").symlink_to(
        outside, target_is_directory=True
    )

    with pytest.raises(ValueError, match="vendor artifact resolves outside"):
        SEALER.seal_session(session, repo_root=repo)


def _git_stdout(cwd: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", *arguments], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def test_reseal_is_deterministic_and_does_not_index_package_output(
    tmp_path: Path,
) -> None:
    repo, session = _repository(tmp_path)
    (session / "manifest.json").write_text('{"session": "static"}\n', encoding="utf-8")

    output = SEALER.seal_session(session, repo_root=repo)
    first_manifest = (output / "manifest.json").read_text(encoding="utf-8")
    first_readme = (output / "README.md").read_text(encoding="utf-8")
    SEALER.seal_session(session, repo_root=repo)
    payload = _manifest(session)

    paths = {entry["path"] for entry in payload["shareable"]}
    assert "manifest.json" in paths
    assert not any(path.startswith("offline_package/") for path in paths)
    assert not any(
        entry["artifact_id"]
        == SEALER._relative_path_id(Path("offline_package/manifest.json"))
        for entry in payload["private_evidence"]
    )
    assert (output / "manifest.json").read_text(encoding="utf-8") == first_manifest
    assert (output / "README.md").read_text(encoding="utf-8") == first_readme
    assert "generated_at" not in first_manifest


def test_reseal_replaces_manifest_and_readme_as_one_complete_package(
    tmp_path: Path,
) -> None:
    repo, session = _repository(tmp_path)
    source = session / "metadata.json"
    source.write_text('{"version": 1}\n', encoding="utf-8")
    output = SEALER.seal_session(session, repo_root=repo)
    old_manifest = (output / "manifest.json").read_text(encoding="utf-8")
    old_readme = (output / "README.md").read_text(encoding="utf-8")

    source.write_text('{"version": 2}\n', encoding="utf-8")
    SEALER.seal_session(session, repo_root=repo)

    assert (output / "manifest.json").read_text(encoding="utf-8") != old_manifest
    assert (output / "README.md").read_text(encoding="utf-8") != old_readme
    assert _manifest(session)["shareable"][0]["sha256"] == SEALER.sha256_file(source)
    assert not list(session.glob(".offline_package-stage-*"))
    assert not list(session.glob(".offline_package-backup-*"))


def test_failed_publish_restores_the_previous_complete_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, session = _repository(tmp_path)
    source = session / "metadata.json"
    source.write_text('{"version": 1}\n', encoding="utf-8")
    output = SEALER.seal_session(session, repo_root=repo)
    old_manifest = (output / "manifest.json").read_text(encoding="utf-8")
    old_readme = (output / "README.md").read_text(encoding="utf-8")
    source.write_text('{"version": 2}\n', encoding="utf-8")
    original_replace = SEALER.os.replace

    def fail_stage_publish(
        source_path: str | Path, destination_path: str | Path
    ) -> None:
        if (
            Path(source_path).name.startswith(".offline_package-stage-")
            and Path(destination_path) == output
        ):
            raise OSError("injected publish failure")
        original_replace(source_path, destination_path)

    monkeypatch.setattr(SEALER.os, "replace", fail_stage_publish)
    with pytest.raises(OSError, match="injected publish failure"):
        SEALER.seal_session(session, repo_root=repo)

    assert (output / "manifest.json").read_text(encoding="utf-8") == old_manifest
    assert (output / "README.md").read_text(encoding="utf-8") == old_readme
    assert not list(session.glob(".offline_package-stage-*"))
    assert not list(session.glob(".offline_package-backup-*"))


def test_refuses_a_package_containing_unsealed_files(tmp_path: Path) -> None:
    repo, session = _repository(tmp_path)
    package = session / "offline_package"
    package.mkdir()
    (package / "raw.pcap").write_bytes(b"not shareable")

    with pytest.raises(ValueError, match="contains unsealed files"):
        SEALER.seal_session(session, repo_root=repo)


def test_rejects_session_symlinks_and_an_output_symlink(tmp_path: Path) -> None:
    repo, session = _repository(tmp_path)
    outside = tmp_path / "outside.json"
    outside.write_text('{"safe": false}\n', encoding="utf-8")
    (session / "metadata.json").symlink_to(outside)

    with pytest.raises(ValueError, match="symbolic links"):
        SEALER.seal_session(session, repo_root=repo)

    (session / "metadata.json").unlink()
    (session / "offline_package").symlink_to(tmp_path / "outside-package")
    with pytest.raises(ValueError, match="regular directory"):
        SEALER.seal_session(session, repo_root=repo)


def test_private_content_never_discloses_mac_serial_or_personal_metadata(
    tmp_path: Path,
) -> None:
    repo, session = _repository(tmp_path)
    sensitive = session / "metadata" / "capture.json"
    sensitive.parent.mkdir()
    sensitive.write_text(
        '{"mac": "aa:bb:cc:dd:ee:ff", "serial": "robot-123", '
        '"email": "person@example.invalid"}\n',
        encoding="utf-8",
    )

    output = SEALER.seal_session(session, repo_root=repo)
    payload = _manifest(session)
    rendered = (output / "manifest.json").read_text(encoding="utf-8")

    assert payload["shareable"] == []
    assert len(payload["private_evidence"]) == 1
    assert "aa:bb:cc:dd:ee:ff" not in rendered
    assert "robot-123" not in rendered
    assert "person@example.invalid" not in rendered
    assert "metadata/capture.json" not in rendered


def test_rejects_a_file_that_changes_during_hashing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, session = _repository(tmp_path)
    source = session / "metadata.json"
    source.write_text('{"version": 1}\n', encoding="utf-8")
    original_fstat = SEALER.os.fstat
    calls = 0

    def mutate_before_final_fstat(descriptor: int) -> os.stat_result:
        nonlocal calls
        calls += 1
        if calls == 2:
            source.write_text('{"version": 2}\n', encoding="utf-8")
        return original_fstat(descriptor)

    monkeypatch.setattr(SEALER.os, "fstat", mutate_before_final_fstat)
    with pytest.raises(ValueError, match="changed while hashing"):
        SEALER.seal_session(session, repo_root=repo)
    assert not (session / "offline_package").exists()


def test_rejects_non_session_directory(tmp_path: Path) -> None:
    repo, _session = _repository(tmp_path)
    with pytest.raises(ValueError, match="below var/go2_lab_capture"):
        SEALER.seal_session(tmp_path, repo_root=repo)


def test_source_is_offline_and_never_imports_ros_or_network_clients() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    assert "import rclpy" not in source
    assert "import requests" not in source
    assert "import socket" not in source
    assert "ros2 " not in source
    assert "git fetch" not in source
