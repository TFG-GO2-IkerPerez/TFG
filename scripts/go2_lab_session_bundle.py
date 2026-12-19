#!/usr/bin/env python3
"""Create a non-actuating evidence bundle for a Go2 laboratory session.

The bundle is deliberately an organizer, not a runtime launcher.  By default it
only creates a private session directory and records local provenance.  The
single optional execution path is the existing ``--live-read-only`` preflight;
it is never combined with a command bridge, network configuration, a camera
bridge, or a motion profile.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ROOT = REPO_ROOT / "var" / "go2_lab_capture"
SCHEMA = "tfg.go2.lab-session-bundle.v1"
SESSION_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{2,80}$")
INTERFACE_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+$")
DIRECTORIES = (
    "preflight",
    "health",
    "telemetry",
    "rosbag",
    "orbital",
    "front",
    "logs",
    "metadata",
)
DEFAULT_ORBITAL_TOPIC = "/tfg/orbital/color/image_raw"
DEFAULT_FRONT_TOPIC = "/go2/front_camera/image_raw"
DEFAULT_YOLOE_WEIGHTS = (
    REPO_ROOT / ".deps" / "perception" / "yoloe-26s-seg-lab-prompts.pt"
)
DEFAULT_YOLOE_REPORT = (
    REPO_ROOT / "var" / "perception" / "yoloe_lab_profile" / "lab-quality-640.json"
)
YOLOE_REPORT_SCHEMA = "tfg.perception.yoloe-lab-profile-report.v1"
VIRTUAL_INTERFACE_PREFIXES = (
    "br-",
    "docker",
    "veth",
    "virbr",
    "tun",
    "tap",
    "wg",
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso_now() -> str:
    return utc_now().isoformat().replace("+00:00", "Z")


def default_session() -> str:
    return "go2-mini-demo-" + utc_now().strftime("%Y%m%dT%H%M%SZ").lower()


def validate_session(value: str) -> str:
    normalized = value.strip()
    if not SESSION_PATTERN.fullmatch(normalized):
        raise ValueError(
            "session must use 3-81 letters, numbers, dot, underscore or hyphen"
        )
    return normalized


def validate_interface(value: str) -> str:
    normalized = value.strip()
    if normalized and not INTERFACE_PATTERN.fullmatch(normalized):
        raise ValueError("interface must not contain spaces, slashes or shell syntax")
    return normalized


def validate_domain(value: int) -> int:
    if not 0 <= value <= 232:
        raise ValueError("domain must be an integer between 0 and 232")
    return value


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def resolve_yolo_observer_artifacts(weights: Path, report: Path) -> dict[str, Any]:
    """Bind local observer artifacts before any ROS command is planned."""

    resolved_weights = weights.expanduser().resolve()
    resolved_report = report.expanduser().resolve()
    result: dict[str, Any] = {
        "ready": False,
        "weights": str(resolved_weights),
        "report": str(resolved_report),
        "weights_sha256": None,
        "report_sha256": None,
        "authority": "observation_only",
        "movement_authority": "none",
    }
    if not resolved_weights.is_file():
        result["reason"] = f"faltan pesos YOLOE locales: {resolved_weights}"
        return result
    if not resolved_report.is_file():
        result["reason"] = f"falta informe YOLOE aceptado: {resolved_report}"
        return result
    try:
        payload = json.loads(resolved_report.read_text(encoding="utf-8"))
        weights_hash = sha256(resolved_weights)
        prepared = payload["prepared_model"]["weights"]
        quality = payload["quality"]
    except (OSError, UnicodeError, json.JSONDecodeError, KeyError, TypeError):
        result["reason"] = "el informe YOLOE local no tiene el contrato esperado"
        return result
    if (
        not isinstance(payload, dict)
        or payload.get("schema") != YOLOE_REPORT_SCHEMA
        or payload.get("ok") is not True
        or payload.get("runtime_valid") is not True
        or payload.get("quality_accepted") is not True
        or not isinstance(prepared, dict)
        or prepared.get("sha256") != weights_hash
        or prepared.get("bytes") != resolved_weights.stat().st_size
        or not isinstance(quality, dict)
        or quality.get("quality_accepted") is not True
        or quality.get("authority") != "observation_only"
        or quality.get("movement_authority") != "none"
    ):
        result["reason"] = "el informe YOLOE no acredita estos pesos como observador 2D"
        return result
    result.update(
        {
            "ready": True,
            "reason": "pesos e informe YOLOE observation-only enlazados localmente",
            "weights_sha256": weights_hash,
            "report_sha256": sha256(resolved_report),
        }
    )
    return result


_SYSFS_NET_ROOT = Path("/sys/class/net")


def wired_interface_candidates(
    sysfs_root: Path = _SYSFS_NET_ROOT,
) -> list[dict[str, Any]]:
    """Inspect local Linux link state without configuring or opening a NIC."""

    candidates: list[dict[str, Any]] = []
    try:
        interfaces = sorted(
            path for path in sysfs_root.iterdir() if path.is_dir() or path.is_symlink()
        )
    except OSError:
        return candidates
    for path in interfaces:
        name = path.name
        if name == "lo" or name.startswith(VIRTUAL_INTERFACE_PREFIXES):
            continue
        try:
            link_type = (path / "type").read_text(encoding="ascii").strip()
            carrier = (path / "carrier").read_text(encoding="ascii").strip()
            operstate = (path / "operstate").read_text(encoding="ascii").strip()
        except OSError:
            continue
        # ARPHRD_ETHER and no wireless directory select wired Ethernet only.
        if link_type != "1" or (path / "wireless").exists():
            continue
        candidates.append(
            {
                "name": name,
                "carrier": carrier == "1",
                "operstate": operstate,
            }
        )
    return candidates


def resolve_interface(
    explicit: str,
    *,
    environment: Mapping[str, str] | None = None,
    candidates: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Select one active wired NIC, never guessing between multiple links."""

    selected_environment = environment if environment is not None else os.environ
    observed = [
        dict(item)
        for item in (
            candidates if candidates is not None else wired_interface_candidates()
        )
    ]
    by_name = {str(item.get("name")): item for item in observed}
    requested = validate_interface(explicit) if explicit else ""
    configured = validate_interface(
        str(selected_environment.get("TFG_GO2_INTERFACE", ""))
    )

    if requested:
        return {
            "selected": requested,
            "source": "cli",
            "candidates": observed,
            "reason": "interfaz indicada explicitamente con --interface",
        }

    configured_candidate = by_name.get(configured)
    if (
        configured
        and configured_candidate
        and bool(configured_candidate.get("carrier"))
    ):
        return {
            "selected": configured,
            "source": "environment_active",
            "candidates": observed,
            "reason": "TFG_GO2_INTERFACE coincide con una Ethernet cableada activa",
        }

    active = [item for item in observed if bool(item.get("carrier"))]
    if len(active) == 1:
        return {
            "selected": str(active[0]["name"]),
            "source": "auto_detected",
            "candidates": observed,
            "reason": "unica Ethernet cableada activa detectada localmente",
        }
    if len(active) > 1:
        return {
            "selected": None,
            "source": "ambiguous",
            "candidates": observed,
            "reason": "hay varias interfaces Ethernet activas; usa --interface IFACE",
        }
    if configured:
        reason = (
            "TFG_GO2_INTERFACE no coincide con una Ethernet activa; conecta el cable "
            "correcto o usa --interface IFACE"
        )
    else:
        reason = "no se detecto una Ethernet cableada activa; conecta el cable del Go2 o usa --interface IFACE"
    return {
        "selected": None,
        "source": "unresolved",
        "candidates": observed,
        "reason": reason,
    }


def atomic_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = (
        json.dumps(payload, ensure_ascii=True, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".partial", dir=path.parent
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, path)
    except Exception:
        Path(temporary_name).unlink(missing_ok=True)
        raise


def atomic_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".partial", dir=path.parent
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, path)
    except Exception:
        Path(temporary_name).unlink(missing_ok=True)
        raise


def git_output(*arguments: str) -> str | None:
    completed = subprocess.run(
        ["git", "-C", str(REPO_ROOT), *arguments],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return completed.stdout.strip() if completed.returncode == 0 else None


def load_manifest(path: Path, session: str) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"existing session manifest is unreadable: {exc}") from exc
    if not isinstance(payload, dict) or payload.get("schema") != SCHEMA:
        raise ValueError("existing session has an incompatible manifest schema")
    if payload.get("session_id") != session:
        raise ValueError("existing session manifest does not match --session")
    return payload


def command_step(
    identifier: str,
    title: str,
    command: list[str] | None,
    *,
    phase: str,
    purpose: str,
    execution: str = "manual_only",
) -> dict[str, Any]:
    return {
        "id": identifier,
        "title": title,
        "phase": phase,
        "purpose": purpose,
        "execution": execution,
        "command": command,
        "shell": shlex.join(command) if command else None,
    }


def blocked_interface_step(
    identifier: str,
    title: str,
    *,
    phase: str,
    purpose: str,
    reason: str,
) -> dict[str, Any]:
    step = command_step(identifier, title, None, phase=phase, purpose=purpose)
    step.update(
        {
            "runnable": False,
            "block_reason": reason,
            "requires_interface": True,
        }
    )
    return step


def build_plan(
    *,
    session_dir: Path,
    session: str,
    revision: int,
    interface: str | None,
    interface_reason: str,
    domain: int,
    orbital_topic: str,
    front_topic: str,
    yolo_observer: Mapping[str, Any],
) -> list[dict[str, Any]]:
    discovery = command_step(
        "verify_wired_interface",
        "Verificar interfaz Ethernet activa",
        ["ip", "-br", "link"],
        phase="observation",
        purpose="Confirma visualmente la Ethernet cableada detectada antes de abrir ROS; no configura la red.",
    )
    if not interface:
        blocked = [
            blocked_interface_step(
                identifier,
                title,
                phase=phase,
                purpose=purpose,
                reason=interface_reason,
            )
            for identifier, title, phase, purpose in (
                (
                    "preflight_read_only",
                    "Preflight de observacion",
                    "observation",
                    "Verifica DDS, telemetria y D455 sin publicar ni habilitar movimiento.",
                ),
                (
                    "prepare_read_only_ros_shell",
                    "Shell ROS/DDS de solo lectura",
                    "observation",
                    "Abre un shell aislado para suscripciones posteriores; no modifica NIC, UFW ni inicia publishers.",
                ),
                (
                    "record_read_only_rosbag",
                    "Rosbag de observabilidad",
                    "observation",
                    "Graba solo topics declarados de observabilidad; detener manualmente con Ctrl-C.",
                ),
                (
                    "capture_orbital_d455",
                    "Captura D455 orbital primaria",
                    "observation",
                    "Captura por suscripcion RGB de la D455; profundidad y CameraInfo quedan en el rosbag.",
                ),
                (
                    "capture_front_diagnostic",
                    "Foto auxiliar de la camara frontal",
                    "observation",
                    "Suscripcion a la camara frontal canonica ya disponible; evidencia visual auxiliar sin bridge ni autoridad espacial.",  # noqa: E501
                ),
                (
                    "voice_read_only",
                    "Voz de solo lectura",
                    "voice_read_only",
                    "Permite consultas de voz sin movimiento; las ordenes espaciales deben quedar bloqueadas.",
                ),
            )
        ]
        return [
            discovery,
            *blocked,
            command_step(
                "offline_analysis",
                "Analisis offline del rosbag",
                [
                    str(REPO_ROOT / "scripts" / "analyze_go2_offline_capture.sh"),
                    "<ROS_BAG_DIRECTORY>",
                    "--output",
                    str(session_dir / "rosbag" / "observability-analysis.json"),
                ],
                phase="offline",
                purpose="Analiza evidencia ya capturada sin ROS, red ni control del robot.",
            ),
        ]

    interface_value = interface
    preflight_session = f"observation-{revision:03d}"
    dds_config = session_dir / "metadata" / "cyclonedds-readonly.xml"
    front_capture = command_step(
        "capture_front_diagnostic",
        "Foto auxiliar de la camara frontal",
        [
            "python3",
            str(REPO_ROOT / "tools" / "capture_ros_image_evidence.py"),
            "--topic",
            front_topic,
            "--output",
            str(session_dir / "front" / "go2-front-camera.png"),
            "--manifest",
            str(session_dir / "front" / "go2-front-camera.json"),
            "--timeout",
            "12",
        ],
        phase="observation",
        purpose="Suscripcion a la camara frontal canonica ya disponible; evidencia visual auxiliar sin bridge ni autoridad espacial.",  # noqa: E501
    )
    front_capture.update(
        {
            "optional": True,
            "prerequisites": [
                "el topic frontal ya existe sin iniciar un bridge nuevo",
                "una muestra read-only confirma header.frame_id no vacio",
            ],
            "skip_when_unavailable": "La camara frontal es auxiliar; no sustituye a la D455 orbital.",
        }
    )
    voice_read_only = command_step(
        "voice_read_only",
        "Voz de solo lectura",
        [
            str(REPO_ROOT / "scripts" / "go2_lab_day.sh"),
            "voice",
            "--interface",
            interface_value,
            "--domain",
            str(domain),
            "--confirm-readonly",
            "--headless",
            "--no-browser",
        ],
        phase="voice_read_only",
        purpose="Permite consultas de voz sin movimiento; las ordenes espaciales deben quedar bloqueadas.",
    )
    voice_read_only.update(
        {
            "prerequisites": [
                "preflight_read_only en PASS para la misma interfaz y dominio",
                "perfil YOLOE observation-only enlazado por pesos e informe firmados",
                "gate report HARDWARE_SAFE_LAB existente, integro y fresco",
                "no hay bridge de comandos Go2 activo",
            ],
            "movement_authority": "none",
        }
    )
    calibration_dry_run = command_step(
        "calibrate_orbital_map_dry_run",
        "Ajuste offline D455 orbital a map",
        [
            str(REPO_ROOT / ".venv" / "bin" / "python"),
            str(REPO_ROOT / "tools" / "prepare_orbital_map_calibration.py"),
            str(session_dir / "orbital" / "orbital-map-correspondences.json"),
            "--output-manifest",
            str(session_dir / "orbital" / "orbital-calibration.json"),
            "--report",
            str(session_dir / "orbital" / "orbital-calibration-report.json"),
            "--dry-run",
        ],
        phase="offline_calibration",
        purpose=(
            "Calcula y audita map_T_camera offline. No abre ROS, no publica TF "
            "y no escribe un manifiesto habilitado."
        ),
    )
    calibration_dry_run.update(
        {
            "prerequisites": [
                "D455 fija en su montaje definitivo",
                "CameraInfo y resolucion operativa congelados por SHA-256",
                "al menos seis correspondencias 3D medidas a alturas variadas",
                "revision de mapa identificada y zona de validez medida",
            ],
            "movement_authority": "none",
            "acceptance_requires_separate_command": True,
        }
    )
    if yolo_observer.get("ready") is True:
        preflight_step = command_step(
            "preflight_read_only",
            "Preflight de observacion",
            [
                str(REPO_ROOT / "scripts" / "go2_lab_micro_demo_preflight.py"),
                "--live-read-only",
                "--interface",
                interface_value,
                "--domain",
                str(domain),
                "--session",
                preflight_session,
                "--evidence-root",
                str(session_dir / "preflight"),
                "--require-observation-ready",
                "--require-yolo-observation-ready",
                "--observation-weights",
                str(yolo_observer["weights"]),
                "--observation-report",
                str(yolo_observer["report"]),
                "--observation-report-sha256",
                str(yolo_observer["report_sha256"]),
            ],
            phase="observation",
            purpose=(
                "Verifica DDS, telemetria, D455 y el observador YOLOE enlazado "
                "sin publicar ni habilitar movimiento."
            ),
            execution="optional_via_--run-preflight_or_manual",
        )
    else:
        preflight_step = blocked_interface_step(
            "preflight_read_only",
            "Preflight de observacion",
            phase="observation",
            purpose="Verifica DDS, telemetria, D455 y el observador YOLOE.",
            reason=str(yolo_observer.get("reason") or "observador YOLOE no preparado"),
        )
        preflight_step["requires_interface"] = False
        preflight_step["requires_yolo_observer"] = True

    return [
        discovery,
        preflight_step,
        command_step(
            "prepare_read_only_ros_shell",
            "Shell ROS/DDS de solo lectura",
            [
                "bash",
                "-lc",
                " && ".join(
                    (
                        f"cd {shlex.quote(str(REPO_ROOT))}",
                        f"export TFG_GO2_INTERFACE={shlex.quote(interface_value)}",
                        f"export ROS_DOMAIN_ID={domain}",
                        "source ./scripts/source_unitree_go2_env.sh",
                        "export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp",
                        "unset ROS_LOCALHOST_ONLY",
                        "python3 ./tools/network/render_cyclonedds_config.py"
                        f" --interface {shlex.quote(interface_value)} --output {shlex.quote(str(dds_config))} --overwrite",  # noqa: E501
                        f"export CYCLONEDDS_URI={shlex.quote(dds_config.as_uri())}",
                        'exec "${SHELL:-bash}" -i',
                    )
                ),
            ],
            phase="observation",
            purpose="Abre un shell aislado para las suscripciones posteriores; no modifica NIC, UFW ni inicia publishers.",  # noqa: E501
        ),
        command_step(
            "record_read_only_rosbag",
            "Rosbag de observabilidad",
            [
                str(REPO_ROOT / "scripts" / "record_go2_lab_observability.sh"),
                "--label",
                session,
                "--interface",
                interface_value,
                "--domain",
                str(domain),
            ],
            phase="observation",
            purpose="Graba solo topics declarados de observabilidad; detener manualmente con Ctrl-C.",
        ),
        command_step(
            "capture_orbital_d455",
            "Captura D455 orbital primaria",
            [
                str(REPO_ROOT / "scripts" / "capture_yolo26_lab_dataset.sh"),
                "--ros-topic",
                orbital_topic,
                "--output",
                str(session_dir / "orbital" / "dataset"),
                "--classes",
                "bottle,ball,box,button,cup,backpack,chair,cone",
                "--fps",
                "2",
                "--duration-seconds",
                "30",
                "--session-id",
                session,
                "--report",
                str(session_dir / "orbital" / "capture-report.json"),
            ],
            phase="observation",
            purpose="Captura por suscripcion RGB de la D455; profundidad y CameraInfo quedan en el rosbag.",
        ),
        front_capture,
        calibration_dry_run,
        voice_read_only,
        command_step(
            "offline_analysis",
            "Analisis offline del rosbag",
            [
                str(REPO_ROOT / "scripts" / "analyze_go2_offline_capture.sh"),
                "<ROS_BAG_DIRECTORY>",
                "--output",
                str(session_dir / "rosbag" / "observability-analysis.json"),
            ],
            phase="offline",
            purpose="Analiza evidencia ya capturada sin ROS, red ni control del robot.",
        ),
    ]


def collect_git_metadata(metadata_dir: Path, stamp: str) -> dict[str, str | None]:
    commit = git_output("rev-parse", "HEAD")
    status = git_output("status", "--short")
    commit_path = metadata_dir / "git-commit.txt"
    status_path = (
        metadata_dir / f"git-status-{stamp.replace(':', '').replace('-', '')}.txt"
    )
    atomic_text(commit_path, (commit or "unavailable") + "\n")
    atomic_text(status_path, (status or "") + "\n")
    return {
        "commit": commit,
        "commit_path": str(commit_path.relative_to(metadata_dir.parent)),
        "status_path": str(status_path.relative_to(metadata_dir.parent)),
    }


def initialize_bundle(args: argparse.Namespace) -> tuple[Path, dict[str, Any], bool]:
    root = args.root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    session_dir = root / args.session
    manifest_path = session_dir / "manifest.json"
    resumed = session_dir.exists()
    if resumed and not args.resume:
        raise ValueError(f"session already exists; use --resume only for {session_dir}")
    if resumed:
        manifest = load_manifest(manifest_path, args.session)
    else:
        session_dir.mkdir(mode=0o750)
        manifest = {}
    for directory in DIRECTORIES:
        (session_dir / directory).mkdir(mode=0o750, exist_ok=True)
    return session_dir, manifest, resumed


def execute_preflight(command: list[str], log_path: Path) -> dict[str, Any]:
    """Run only the existing read-only preflight and preserve its output."""

    completed = subprocess.run(
        command,
        cwd=REPO_ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    atomic_text(log_path, completed.stdout)
    return {
        "state": "PASS" if completed.returncode == 0 else "FAIL",
        "returncode": completed.returncode,
        "command": command,
        "log": str(log_path),
        "activation_effect": "none",
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", default=default_session())
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument(
        "--interface",
        default="",
        help="Ethernet Go2 explicita; si se omite, se selecciona solo una Ethernet cableada activa",
    )
    parser.add_argument(
        "--domain", type=int, default=int(os.getenv("ROS_DOMAIN_ID", "0"))
    )
    parser.add_argument(
        "--orbital-topic",
        default=os.getenv(
            "TFG_PRIMARY_CAMERA_IMAGE_TOPIC",
            DEFAULT_ORBITAL_TOPIC,
        ),
    )
    parser.add_argument(
        "--front-topic",
        default=os.getenv("TFG_GO2_FRONT_CAMERA_TOPIC", DEFAULT_FRONT_TOPIC),
    )
    parser.add_argument(
        "--yolo-weights",
        type=Path,
        default=DEFAULT_YOLOE_WEIGHTS,
        help="pesos exactos del observador YOLOE 2D preparado",
    )
    parser.add_argument(
        "--yolo-report",
        type=Path,
        default=DEFAULT_YOLOE_REPORT,
        help="informe de calidad que enlaza los pesos YOLOE",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="resume only this bundle after validating its manifest",
    )
    parser.add_argument(
        "--plan",
        action="store_true",
        help="print the next manual commands without running them",
    )
    parser.add_argument(
        "--run-preflight",
        action="store_true",
        help="explicitly run only the existing --live-read-only preflight; no other planned command runs",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        args.session = validate_session(args.session)
        args.interface = validate_interface(args.interface)
        args.domain = validate_domain(args.domain)
    except ValueError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 2
    if args.plan and args.run_preflight:
        print(
            "[FAIL] --plan and --run-preflight are mutually exclusive", file=sys.stderr
        )
        return 2
    interface_selection = resolve_interface(args.interface)
    selected_interface = interface_selection["selected"]
    yolo_observer = resolve_yolo_observer_artifacts(
        args.yolo_weights,
        args.yolo_report,
    )
    if args.run_preflight and not selected_interface:
        print(
            "[FAIL] --run-preflight requiere una unica Ethernet activa o --interface IFACE: "
            + str(interface_selection["reason"]),
            file=sys.stderr,
        )
        return 2
    if args.run_preflight and interface_selection["source"] != "cli":
        print(
            "[FAIL] --run-preflight exige confirmar la Ethernet detectada con "
            "--interface IFACE; no se asume que un carrier activo pertenezca al Go2",
            file=sys.stderr,
        )
        return 2
    if args.run_preflight and yolo_observer["ready"] is not True:
        print(
            "[FAIL] --run-preflight exige el observador YOLOE validado: "
            + str(yolo_observer["reason"]),
            file=sys.stderr,
        )
        return 2

    try:
        session_dir, existing, resumed = initialize_bundle(args)
    except ValueError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 2

    revision = int(existing.get("revision", 0)) + 1 if resumed else 1
    created_at = existing.get("created_at") if resumed else iso_now()
    updated_at = iso_now()
    metadata_dir = session_dir / "metadata"
    git_metadata = collect_git_metadata(metadata_dir, updated_at)
    context_path = metadata_dir / f"context-r{revision:03d}.json"
    context = {
        "recorded_at": updated_at,
        "interface": selected_interface,
        "interface_selection": interface_selection,
        "interface_live_preflight_confirmation": (
            "explicit_cli_required"
            if interface_selection["source"] != "cli"
            else "explicit_cli"
        ),
        "ros_domain_id": args.domain,
        "orbital_topic": args.orbital_topic,
        "front_topic": args.front_topic,
        "yolo_observer": yolo_observer,
        "activation_effect": "none",
    }
    atomic_json(context_path, context)
    plan = build_plan(
        session_dir=session_dir,
        session=args.session,
        revision=revision,
        interface=selected_interface,
        interface_reason=str(interface_selection["reason"]),
        domain=args.domain,
        orbital_topic=args.orbital_topic,
        front_topic=args.front_topic,
        yolo_observer=yolo_observer,
    )
    preflight_execution: dict[str, Any] = existing.get("execution", {}).get(
        "preflight",
        {"state": "not_requested"},
    )
    if args.run_preflight:
        preflight = next(step for step in plan if step["id"] == "preflight_read_only")
        preflight_execution = execute_preflight(
            preflight["command"],
            session_dir / "logs" / f"preflight-r{revision:03d}.log",
        )

    manifest: dict[str, Any] = {
        "schema": SCHEMA,
        "session_id": args.session,
        "created_at": created_at,
        "updated_at": updated_at,
        "revision": revision,
        "resumed": resumed,
        "activation_effect": "none",
        "safety": {
            "ros_publishers_created": False,
            "command_bridge_started": False,
            "camera_bridge_started": False,
            "network_configuration_modified": False,
            "ufw_modified": False,
            "real_motion_enabled": False,
            "real_arm": "disabled",
            "orbital_camera": "primary_rgbd_observation",
            "front_camera": "auxiliary_2d_diagnostic_only",
        },
        "context": context,
        "perception_observer": yolo_observer,
        "git": git_metadata,
        "directories": {name: name for name in DIRECTORIES},
        "artifacts": {
            "preflight_report_root": "preflight",
            "health_root": "health",
            "telemetry_root": "telemetry",
            "rosbag_root": "rosbag",
            "orbital_root": "orbital",
            "front_root": "front",
            "logs_root": "logs",
            "metadata_root": "metadata",
        },
        "planned_steps": plan,
        "execution": {"preflight": preflight_execution},
    }
    atomic_json(session_dir / "manifest.json", manifest)
    print(f"[PASS] evidence bundle: {session_dir}")
    print("[INFO] activation=none real_arm=disabled orbital=primary front=auxiliary")
    print(
        "[INFO] interface="
        + (str(selected_interface) if selected_interface else "unresolved")
        + " source="
        + str(interface_selection["source"])
    )
    if args.plan:
        for step in plan:
            print(f"\n# {step['title']} ({step['phase']})")
            if step.get("runnable", True):
                print(step["shell"])
            else:
                print("[BLOCKED] " + str(step["block_reason"]))
                print(
                    "Repite este bundle con --interface IFACE despues de verificar: ip -br link"
                )
    if args.run_preflight and preflight_execution["state"] != "PASS":
        print(
            "[FAIL] read-only preflight did not pass; no other command was executed",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
