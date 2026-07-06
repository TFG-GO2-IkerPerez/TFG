from __future__ import annotations

import os
import pathlib
import shutil
import subprocess
import sys


REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
COMPOSE_FILE = REPO_ROOT / "compose" / "compose.yaml"
PACKAGE_PATHS = [
    REPO_ROOT / "ros2_ws" / "src" / "core" / "intent_parser",
    REPO_ROOT / "ros2_ws" / "src" / "core" / "safety_supervisor",
    REPO_ROOT / "ros2_ws" / "src" / "mocks" / "mock_hw",
    REPO_ROOT / "ros2_ws" / "src" / "core" / "task_manager",
    REPO_ROOT / "ros2_ws" / "src" / "apps" / "voice_gateway",
]


def run(command: list[str], *, env: dict[str, str] | None = None) -> None:
    print("+", " ".join(command))
    subprocess.run(command, cwd=REPO_ROOT, env=env, check=True)


def docker_cli_available() -> bool:
    return shutil.which("docker") is not None


def docker_daemon_available(env: dict[str, str]) -> bool:
    try:
        result = subprocess.run(
            ["docker", "info"],
            cwd=REPO_ROOT,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=8,
        )
    except subprocess.TimeoutExpired:
        return False
    return result.returncode == 0


def docker_checks_required(env: dict[str, str]) -> bool:
    return env.get("TFG_PRE_PUSH_REQUIRE_DOCKER", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def require_docker_daemon(env: dict[str, str]) -> None:
    if docker_daemon_available(env):
        return
    raise SystemExit(
        "Docker no tiene daemon Linux disponible. Arranca Docker Desktop o Docker Engine "
        "antes de ejecutar el hook pre-push o cualquier smoke de contenedores."
    )


def note_docker_skip(reason: str) -> None:
    print(
        "Docker runtime checks omitidos en pre-push local: "
        f"{reason}. La validacion completa de contenedores queda en GitHub Actions/PR "
        "o en un entorno local con daemon disponible."
    )


def build_env() -> dict[str, str]:
    env = os.environ.copy()
    joined_paths = os.pathsep.join(str(path) for path in PACKAGE_PATHS)
    if env.get("PYTHONPATH"):
        env["PYTHONPATH"] = joined_paths + os.pathsep + env["PYTHONPATH"]
    else:
        env["PYTHONPATH"] = joined_paths
    env.setdefault("TFG_REPO_ROOT", str(REPO_ROOT))
    env.setdefault("TFG_COLCON_BUILD_BASE", "/opt/tfg_ws/build")
    env.setdefault("TFG_COLCON_INSTALL_BASE", "/opt/tfg_ws/install")
    env.setdefault("TFG_COLCON_LOG_BASE", "/opt/tfg_ws/log")
    env.setdefault(
        "VOICE_GATEWAY_ACTIVITY_ROOT", str(REPO_ROOT / "var" / "voice_gateway_activity")
    )
    env.setdefault("VOICE_GATEWAY_TRANSCRIBER", "mock")
    env.setdefault("VOICE_GATEWAY_USE_ROS_ORCHESTRATOR", "1")
    return env


def ensure_dev_image(env: dict[str, str]) -> None:
    require_docker_daemon(env)
    inspect_result = subprocess.run(
        ["docker", "image", "inspect", "tfg/robot-app-dev:local"],
        cwd=REPO_ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if inspect_result.returncode != 0:
        if os.name == "nt":
            run(
                [
                    "powershell",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(REPO_ROOT / "scripts" / "build_docker_stack.ps1"),
                ],
                env=env,
            )
        else:
            run([str(REPO_ROOT / "scripts" / "build_docker_stack.sh")], env=env)


def main() -> int:
    env = build_env()
    repo_venv_python = (
        REPO_ROOT
        / ".venv"
        / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    )
    python = (str(repo_venv_python) if repo_venv_python.exists() else None) or (
        sys.executable
        or shutil.which("python3")
        or shutil.which("python")
        or shutil.which("py")
    )
    if python is None:
        raise SystemExit("No se encontro Python para ejecutar el hook pre-push.")

    python_cmd = [python] if pathlib.Path(python).name != "py" else [python, "-3"]
    run(python_cmd + ["-m", "pytest", "-q"], env=env)

    files_to_compile = [
        *REPO_ROOT.glob("ros2_ws/src/**/*.py"),
        *REPO_ROOT.glob("scripts/*.py"),
        *REPO_ROOT.glob("tests/*.py"),
        *REPO_ROOT.glob("tools/*.py"),
    ]
    run(
        python_cmd + ["-m", "py_compile", *[str(path) for path in files_to_compile]],
        env=env,
    )

    if not docker_cli_available():
        if docker_checks_required(env):
            raise SystemExit(
                "No se encontro el CLI de Docker y TFG_PRE_PUSH_REQUIRE_DOCKER=1 exige "
                "la validacion local de contenedores."
            )
        note_docker_skip("no se encontro el CLI de Docker")
        return 0

    run(
        [
            "docker",
            "compose",
            "-f",
            str(COMPOSE_FILE),
            "--profile",
            "dev",
            "--profile",
            "sim",
            "--profile",
            "voice",
            "config",
            "--quiet",
        ],
        env=env,
    )
    run(
        [
            "docker",
            "compose",
            "-f",
            str(COMPOSE_FILE),
            "--profile",
            "hw",
            "config",
            "--quiet",
        ],
        env=env,
    )

    if not docker_daemon_available(env):
        if docker_checks_required(env):
            require_docker_daemon(env)
        note_docker_skip("no hay daemon Linux de Docker activo")
        return 0

    ensure_dev_image(env)
    run(
        [
            "docker",
            "compose",
            "-f",
            str(COMPOSE_FILE),
            "run",
            "--pull",
            "never",
            "--rm",
            "dev-shell",
            "bash",
            "-lc",
            "rm -rf ${TFG_COLCON_BUILD_BASE}/* ${TFG_COLCON_INSTALL_BASE}/* ${TFG_COLCON_LOG_BASE}/* && "
            "source /opt/ros/humble/setup.bash && "
            "cd /workspace/ros2_ws && "
            "colcon --log-base ${TFG_COLCON_LOG_BASE} build --symlink-install --build-base ${TFG_COLCON_BUILD_BASE} "
            "--install-base ${TFG_COLCON_INSTALL_BASE} --packages-up-to bringup",
        ],
        env=env,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
