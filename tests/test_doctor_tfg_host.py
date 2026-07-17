from __future__ import annotations

from pathlib import Path

import doctor_tfg_host


def _prepare_repo(tmp_path: Path) -> Path:
    repo_root = tmp_path / "repo"
    (repo_root / "compose").mkdir(parents=True)
    (repo_root / "compose" / "compose.yaml").write_text(
        "services: {}\n", encoding="utf-8"
    )
    (repo_root / ".env.example").write_text(
        "ROS_DOMAIN_ID=0\nRMW_IMPLEMENTATION=rmw_cyclonedds_cpp\nCYCLONEDDS_URI=\n",
        encoding="utf-8",
    )
    return repo_root


def _patch_linux_paths(monkeypatch, tmp_path: Path) -> None:
    real_path = Path
    os_release = tmp_path / "os-release"
    proc_version = tmp_path / "proc-version"
    os_release.write_text(
        'ID=ubuntu\nVERSION_ID="22.04"\nPRETTY_NAME="Ubuntu 22.04.5 LTS"\n',
        encoding="utf-8",
    )
    proc_version.write_text("Linux version 6.8.0-generic", encoding="utf-8")

    def fake_path(raw: str | Path) -> Path:
        raw_text = str(raw)
        if raw_text == "/etc/os-release":
            return os_release
        if raw_text == "/proc/version":
            return proc_version
        return real_path(raw)

    monkeypatch.setattr(doctor_tfg_host, "Path", fake_path)


class _DiskUsage:
    free = 64 * 1024**3


def _patch_stable_host_resources(monkeypatch) -> None:
    monkeypatch.setattr(doctor_tfg_host.shutil, "disk_usage", lambda _: _DiskUsage())


def _fake_run_command(command: list[str], **_: object) -> dict[str, object]:
    if command[:3] == ["docker", "version", "--format"]:
        return {"ok": True, "stdout": '{"Server":{"Version":"ok"}}', "stderr": ""}
    if command[:3] == ["docker", "compose", "version"]:
        return {"ok": True, "stdout": "Docker Compose version", "stderr": ""}
    if command[:3] == ["id", "-nG"]:
        return {"ok": True, "stdout": "tfgold docker", "stderr": ""}
    if command[:2] == ["ip", "route"]:
        return {
            "ok": True,
            "stdout": "default via 192.168.1.1 dev wlp3s0",
            "stderr": "",
        }
    if command[:3] == ["ip", "-brief", "address"]:
        return {
            "ok": True,
            "stdout": "lo UNKNOWN 127.0.0.1/8\nwlp3s0 UP 192.168.1.68/24\ndocker0 DOWN 172.17.0.1/16",
            "stderr": "",
        }
    return {"ok": True, "stdout": "", "stderr": ""}


def test_collect_doctor_report_treats_native_host_as_pass_and_skips_gateway(
    tmp_path: Path,
    monkeypatch,
) -> None:
    repo_root = _prepare_repo(tmp_path)
    monkeypatch.delenv("CYCLONEDDS_URI", raising=False)

    monkeypatch.setattr(doctor_tfg_host, "repo_root", lambda: repo_root)
    monkeypatch.setattr(doctor_tfg_host, "command_exists", lambda name: True)
    monkeypatch.setattr(doctor_tfg_host, "run_command", _fake_run_command)
    _patch_linux_paths(monkeypatch, tmp_path)
    _patch_stable_host_resources(monkeypatch)
    monkeypatch.setattr(
        doctor_tfg_host,
        "http_get_json",
        lambda url: {"ok": False, "error": "connection refused", "url": url},
    )

    report = doctor_tfg_host.collect_doctor_report("ubuntu", "http://127.0.0.1:8000")
    checks = {item["name"]: item for item in report["checks"]}

    assert report["overall_status"] == "PASS"
    assert checks["wsl_runtime"]["status"] == "PASS"
    assert checks["wsl_runtime"]["detail"] == "Native Linux host"
    assert checks["gateway_health"]["status"] == "SKIP"
    assert checks["cyclonedds_uri"]["status"] == "PASS"


def test_collect_doctor_report_can_require_gateway_and_cyclonedds_uri(
    tmp_path: Path,
    monkeypatch,
) -> None:
    repo_root = _prepare_repo(tmp_path)
    monkeypatch.delenv("CYCLONEDDS_URI", raising=False)

    monkeypatch.setattr(doctor_tfg_host, "repo_root", lambda: repo_root)
    monkeypatch.setattr(doctor_tfg_host, "command_exists", lambda name: True)
    monkeypatch.setattr(doctor_tfg_host, "run_command", _fake_run_command)
    _patch_linux_paths(monkeypatch, tmp_path)
    _patch_stable_host_resources(monkeypatch)
    monkeypatch.setattr(
        doctor_tfg_host,
        "http_get_json",
        lambda url: {"ok": False, "error": "connection refused", "url": url},
    )

    report = doctor_tfg_host.collect_doctor_report(
        "ubuntu",
        "http://127.0.0.1:8000",
        require_gateway=True,
        require_cyclonedds_uri=True,
    )
    checks = {item["name"]: item for item in report["checks"]}

    assert report["overall_status"] == "WARN"
    assert checks["gateway_health"]["status"] == "WARN"
    assert checks["cyclonedds_uri"]["status"] == "WARN"
