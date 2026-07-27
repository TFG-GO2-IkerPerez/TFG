import subprocess
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]


def _read(relative_path: str) -> str:
    return (REPO_ROOT / relative_path).read_text(encoding="utf-8")


def _compact_shell(source: str) -> str:
    return " ".join(source.replace("\\\n", " ").split())


def test_cleanup_help_flags_are_side_effect_free(tmp_path: Path) -> None:
    for relative_path in (
        "scripts/clean_repo.sh",
        "scripts/prune_tfg_docker_artifacts.sh",
    ):
        result = subprocess.run(
            ["bash", str(REPO_ROOT / relative_path), "--help"],
            cwd=tmp_path,
            text=True,
            capture_output=True,
            timeout=5,
            check=False,
        )

        assert result.returncode == 0
        assert "Uso:" in result.stdout
        assert not result.stderr


def test_go2_camera_bootstrap_help_is_side_effect_free(tmp_path: Path) -> None:
    script = REPO_ROOT / "scripts/bootstrap_go2_camera_host.sh"
    marker = REPO_ROOT / "var/bootstrap_logs/bootstrap_deps.attempt1.log"
    marker_mtime = marker.stat().st_mtime_ns if marker.exists() else None

    result = subprocess.run(
        ["bash", str(script), "--help"],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        timeout=5,
        check=False,
    )

    assert result.returncode == 0
    assert "Uso:" in result.stdout
    assert "sin modificar el entorno" in result.stdout
    assert not result.stderr
    assert (marker.stat().st_mtime_ns if marker.exists() else None) == marker_mtime


def test_go2_lab_day_accepts_standard_help_flag(tmp_path: Path) -> None:
    script = REPO_ROOT / "scripts/go2_lab_day.sh"

    result = subprocess.run(
        ["bash", str(script), "--help"],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        timeout=5,
        check=False,
    )

    assert result.returncode == 0
    assert "Comandos:" in result.stdout
    assert "Este lanzador no habilita movimiento real" in result.stdout
    assert not result.stderr


def test_go2_static_readiness_rejects_invalid_domain_before_ros_setup(
    tmp_path: Path,
) -> None:
    script = REPO_ROOT / "scripts/go2_lab_static_readiness.sh"

    result = subprocess.run(
        ["bash", str(script), "--domain", "233", "--no-ping", "--no-probe"],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        timeout=5,
        check=False,
    )

    assert result.returncode == 2
    assert "ROS_DOMAIN_ID debe ser un entero entre 0 y 232: 233" in result.stderr
    assert "Go2 static readiness" not in result.stdout


def test_rosbag_info_help_offers_safe_operational_next_steps(tmp_path: Path) -> None:
    script = REPO_ROOT / "scripts/rosbag_info.sh"

    result = subprocess.run(
        ["bash", str(script), "--help"],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        timeout=5,
        check=False,
    )

    assert result.returncode == 0
    assert "sin reproducirla ni publicar ROS" in result.stdout
    assert "ROS_DOMAIN_ID aislado" in result.stdout
    assert "no lo reproduzcas contra un Go2 real" in result.stdout
    assert not result.stderr


def test_go2_lab_day_defaults_to_non_mutating_preflight_and_exports_domain() -> None:
    content = _read("scripts/go2_lab_day.sh")

    assert 'open_ufw="no"' in content
    assert 'export ROS_DOMAIN_ID="$domain_id"' in content
    assert "--open-ufw requiere --configure" in content
    preflight_body = content.split("run_preflight() {", 1)[1].split(
        "run_static_readiness", 1
    )[0]
    assert "args+=(--configure)" in preflight_body
    assert "args+=(--open-ufw)" in preflight_body
    static_body = content.split("run_static_readiness() {", 1)[1].split(
        "run_record_readonly", 1
    )[0]
    assert static_body.index("run_preflight") < static_body.index(
        "args+=(--no-preflight)"
    )


def test_go2_voice_precreates_writable_compose_bind_mounts() -> None:
    content = _read("scripts/run_go2_lab_safe_voice.sh")
    compose_position = content.index("docker compose")

    for directory in (
        "var/tts",
        "var/voice_nav2_demo",
        ".deps/asr",
        ".deps/piper",
    ):
        position = content.index(f'"$repo_root/{directory}"')
        assert "mkdir -p" in content[position - 260 : position]
        assert position < compose_position


def test_runtime_and_smokes_use_bounded_ros2_daemon_reset() -> None:
    scripts = (
        "scripts/run_voice_nav2_demo.sh",
        "scripts/smoke_voice_nav2_motion.sh",
        "scripts/smoke_voice_nav2_contract.sh",
        "scripts/smoke_voice_nav2_stress.sh",
        "scripts/smoke_nav2_safety_layers.sh",
        "scripts/doctor_gazebo_factory_service.sh",
    )

    for script in scripts:
        content = _read(script)
        assert 'source "$repo_root/scripts/lib/ros2_cli_daemon.sh"' in content, script
        assert "tfg_reset_ros2_cli_daemon" in content, script
        assert "ros2 daemon start" not in content, script
        assert "ros2 daemon stop" not in content, script


def test_simulation_clients_reuse_the_active_runtime_dds_contract() -> None:
    launcher = _read("scripts/run_voice_nav2_demo.sh")
    helper = _read("scripts/source_active_simulation_env.sh")

    assert 'runtime_env="$log_dir/runtime.env"' in launcher
    assert "TFG_SIM_ROS_LOCALHOST_ONLY:-1" in launcher
    assert "TFG_SIM_CYCLONEDDS_URI=%q" in launcher
    assert 'export ROS_LOCALHOST_ONLY="1"' in launcher
    assert "La simulacion no acepta configuraciones DDS externas" in launcher
    assert "TFG_ACTIVE_SIMULATION_ENV" in helper
    assert "var/voice_nav2_demo/latest/runtime.env" in helper
    for script in (
        "scripts/smoke_nav2_safety_layers.sh",
        "scripts/smoke_voice_nav2_motion.sh",
        "scripts/smoke_voice_nav2_contract.sh",
        "scripts/smoke_voice_nav2_action_catalog.sh",
        "scripts/smoke_voice_nav2_stress.sh",
        "scripts/smoke_hri_action_lifecycle.sh",
        "scripts/smoke_hri_guided_routes.sh",
    ):
        assert "source_active_simulation_env.sh" in _read(script), script


def test_voice_nav2_contract_checks_public_destination_labels() -> None:
    content = _read("scripts/smoke_voice_nav2_contract.sh")

    assert '"Estacion 23 - Inspeccion critica"' in content
    assert '"Zona Segura / Inicio"' in content
    assert '"inspection_station"' not in content
    assert '"safe_zone"' not in content


def test_simulation_launcher_uses_a_writable_host_snapshot_directory() -> None:
    launcher = _read("scripts/run_voice_nav2_demo.sh")
    launch_position = launcher.index("voice_nav2_sim_demo.launch.py")

    assignment = 'snapshot_dir="$repo_root/var/sim_snapshots"'
    assert assignment in launcher
    assignment_position = launcher.index(assignment)
    mkdir_position = launcher.index('"$snapshot_dir"', assignment_position)
    export_position = launcher.index(
        'export TFG_SIM_SNAPSHOT_DIR="$snapshot_dir"', mkdir_position
    )
    runtime_env_position = launcher.index(
        "printf 'export TFG_SIM_SNAPSHOT_DIR=%q\\n'", export_position
    )

    assert assignment_position < mkdir_position < export_position
    assert export_position < runtime_env_position < launch_position


def test_voice_nav2_precreates_host_bind_mounts() -> None:
    content = _read("scripts/run_voice_nav2_demo.sh")
    compose_position = content.index("docker compose")

    for directory in ("var/tts", ".deps/asr", ".deps/piper"):
        position = content.index(f'"$repo_root/{directory}"')
        assert "mkdir -p" in content[position - 240 : position]
        assert position < compose_position


def test_stop_script_bounds_ros2_daemon_cleanup() -> None:
    content = _read("scripts/stop_voice_nav2_demo.sh")

    assert 'source "$repo_root/scripts/lib/ros2_cli_daemon.sh"' in content
    assert "tfg_stop_ros2_cli_daemon" in content
    assert "protect_ancestor_chain" in content
    assert "is_safe_owned_pid" in content
    assert "process_has_repo_marker" in content
    assert 'grep -Fxq "TFG_REPO_ROOT=$repo_root"' in content
    assert "is_safe_repo_runtime_pid" in content
    assert '"(^|[ /])gzclient([ ]|$)"' in content
    assert '"(^|[ /])voice_orchestrator([ ]|$)"' in content
    assert "controller_server|lifecycle_manager|map_server|planner_server" in content
    assert "stat -c '%u'" in content
    assert 'kill -"$signal_name" -- "-$pid"' in content
    assert "pkill -TERM -f" not in content
    assert "pkill -KILL -f" not in content
    assert 'process_group="$(ps -o pgid=' in content
    assert "group_has_live_owned_members" in content
    assert "$2 !~ /^Z/" in content
    assert "group_reap_deadline" in content
    assert "group_reap_deadline=$((SECONDS + process_shutdown_timeout))" in content
    assert "group_reap_deadline=$((SECONDS + 2))" not in content
    reused_warning = content.index("ya no coincide con $name")
    next_block = content.index("fi", reused_warning)
    assert 'cleanup_failed="yes"' not in content[reused_warning:next_block]

    supervisor = _read("ros2_ws/src/apps/control_center/control_center/supervisor.py")
    assert "_simulation_residual_process_ids" in supervisor
    assert 'item == b"TFG_TARGET_MODE=SIMULATION"' in supervisor
    assert "pkill -TERM -f" not in supervisor
    assert "pkill -KILL -f" not in supervisor


def test_ros2_daemon_helper_has_timeouts_and_stale_process_fallback() -> None:
    content = _read("scripts/lib/ros2_cli_daemon.sh")

    assert "timeout --kill-after=1s 5 ros2 daemon stop" in content
    assert "timeout --kill-after=1s 12 ros2 daemon start" in content
    assert "[r]os2cli.daemon.daemonize" in content


def test_desktop_ros_status_uses_direct_cli() -> None:
    content = _read("scripts/install_v2_visualizacion_desktop.sh")

    assert "tfg_reset_ros2_cli_daemon" in content


def test_desktop_emergency_stop_is_mode_aware_and_truthful() -> None:
    installer = _read("scripts/install_v2_visualizacion_desktop.sh")
    stop_script = _read("scripts/tfg_emergency_stop.sh")

    assert "./scripts/tfg_emergency_stop.sh" in installer
    assert "V2 05 PARADA SOFTWARE.desktop" in installer
    assert "V2 05 PARADA EXTREMA.desktop" not in installer
    assert "/api/control/emergency-stop" in stop_script
    assert "/api/emergency-stop" in stop_script
    assert "sdk_stop_dispatched" in stop_script
    assert "priority_stop_dispatched" in stop_script
    assert "bridge_command_id" in stop_script
    assert "physical_stop_confirmed" in stop_script
    assert "El software no acredita inmovilidad fisica" in stop_script
    assert '[[ "$mode" == HARDWARE*' in stop_script
    assert "local_shutdown_completed" in stop_script
    assert "scripts/emergency_stop_sim.sh" in stop_script
    assert "gpu-reset" not in stop_script


def test_control_center_desktop_launcher_is_canonical_entrypoint() -> None:
    content = _read("scripts/install_v2_visualizacion_desktop.sh")
    desktop_launcher = _read("scripts/tfg_control_center_desktop.sh")
    start = content.find('write_script "00-centro-control.sh"')
    end = content.find('write_script "00-lanzar-demo-voz-nav2.sh"', start)
    assert start != -1 and end != -1
    launcher = content[start:end]

    assert 'TFG_DESKTOP_REPO_ROOT="${TFG_REPO_ROOT:-' in content
    assert "tfg_control_center_desktop.sh" in launcher
    assert "Reinstala los iconos desde el checkout actual." in launcher
    assert 'cd "$HOME/TFG/TFG"' not in content
    assert "./scripts/tfg_control_center.sh" in desktop_launcher
    assert "/demo" not in launcher
    assert "run_voice_nav2_demo.sh" not in launcher
    assert 'read -rp "Pulsa Enter para cerrar esta terminal..."' in desktop_launcher
    assert "discover_gnome_session_environment" in desktop_launcher
    assert "wayland_display_is_safe" in desktop_launcher
    assert "gnome-terminal --wait" in desktop_launcher
    assert (
        'write_entry "V2 00 Centro de Control.desktop" "V2 00 Centro de Control"'
        in content
    )
    assert 'gio set "$desktop_target" metadata::trusted true' in content


def test_control_center_launcher_exposes_guarded_dev_reload() -> None:
    content = _read("scripts/tfg_control_center.sh")

    assert "--dev-reload" in content
    assert 'scenario="${TFG_SIM_SCENARIO:-lab_discovery}"' in content
    assert 'dev_reload="no"' in content
    assert 'dev_reload="yes"' in content
    assert "control_center.app:create_app" in content
    assert "--factory" in content
    assert '--reload-dir "$repo_root/ros2_ws/src/apps/control_center"' in content
    assert "127.0.0.1|localhost|::1)" in content
    assert "solo puede enlazarse a loopback" in content
    assert '[[ "$dev_reload" == "yes" && "$start_simulation" == "yes" ]]' in content
    assert "no se combina con --start-simulation" in content
    assert "trap cleanup EXIT" in content
    assert "handle_termination" in content
    assert "trap 'handle_termination TERM 143' TERM" in content
    assert 'url_host="[$host]"' in content
    assert "stop_existing_control_center || {" in content
    assert 'setsid "$python_bin" "${uvicorn_args[@]}"' in content
    assert "acquire_instance_lock" in content
    assert "flock -n" in content
    assert 'kill -TERM -- "-$server_pid"' in content


def test_hri_offline_release_includes_hri_resource_gates() -> None:
    content = _read("scripts/validate_hri_offline_release.sh")

    assert 'run_external_check "asr_readiness"' in content
    assert "smoke_asr_readiness.sh" in content
    assert 'run_external_check "semantic_local_model"' in content
    assert "smoke_semantic_local_model_config.sh" in content
    assert 'run_external_check "semantic_interpreter_contract"' in content
    assert "smoke_semantic_interpreter_contract.sh" in content
    assert 'run_external_check "semantic_gemini_config"' in content
    assert "smoke_semantic_gemini_config.sh" in content
    assert 'run_external_check "gpu_watchdog"' in content
    assert "smoke_gpu_watchdog.sh" in content
    assert 'run_external_check "perception_inventory_endpoint"' in content
    assert "smoke_perception_inventory.sh" in content


def test_v2_desktop_installer_exposes_semantic_benchmark() -> None:
    content = _read("scripts/install_v2_visualizacion_desktop.sh")

    assert 'write_script "26-benchmark-comprension-hri.sh"' in content
    assert "./scripts/benchmark_semantic_interpreters.sh" in content
    assert "TFG_SEMANTIC_BENCHMARK_BACKEND:-rules" in content
    assert 'write_entry "V2 26 Benchmark comprension HRI.desktop"' in content


def test_desktop_scenario_picker_defaults_to_discovery() -> None:
    content = _read("scripts/install_v2_visualizacion_desktop.sh")

    assert "Seleccion [1-7, default 5]" in content
    assert 'case "${choice:-5}"' in content
    assert "lab_discovery   - laboratorio abierto con objetos descubiertos" in content
    assert "lab_office      - oficina realista con mobiliario y HRI" in content


def test_v2_desktop_launcher_smoke_tracks_main_entries() -> None:
    content = _read("scripts/smoke_v2_desktop_launchers.sh")

    assert '"V2 00 Centro de Control.desktop|00-centro-control.sh"' in content
    assert (
        '"V2 26 Benchmark comprension HRI.desktop|26-benchmark-comprension-hri.sh"'
        in content
    )
    assert "contains_stale_path" in content
    assert "desktop-file-validate" in content
    assert ".install-manifest.sha256" in content
    assert "sha256sum --quiet -c" in content
    assert (
        "go2_lab_static_readiness.sh --no-preflight --no-open-ufw --no-ping --no-probe"
        in content
    )
    assert "./scripts/smoke_v2_desktop_launchers.sh --install" in content


def test_graphical_control_center_smoke_forces_single_host_ros() -> None:
    content = _read("scripts/smoke_tfg_control_center_graphical.sh")

    assert 'post_json "runtime-config"' in content
    assert '"ros_localhost_only":"1"' in content
    assert '"rmw_implementation":"rmw_cyclonedds_cpp"' in content
    assert '"target_mode":"SIMULATION"' in content
    assert "Runtime ROS local aislado configurado para smoke grafico" in content
    assert "TFG_CONTROL_CENTER_GRAPHICAL_STOP_TIMEOUT" in content
    assert "wait_no_visual_residuals" in content
    assert 'fuser -k "${port}/tcp"' not in content
    assert '"$repo_root/scripts/stop_voice_nav2_demo.sh"' in content
    assert '"$log_dir/fallback_stop.log"' in content


def test_control_center_smoke_validates_startup_milestone_events() -> None:
    content = _read("scripts/smoke_tfg_control_center.sh")

    assert 'id="release-summary"' in content
    assert 'id="go2-readiness-summary"' in content
    assert 'd["release_gate"]["schema"]' in content
    assert 'd["go2_readiness"]["schema"]' in content
    assert "tfg.control_center.hri_offline_release.v2" in content
    assert "tfg.control_center.go2_static_readiness.v1" in content
    assert "$api_base/resources" in content
    assert "resources.json" in content
    assert "tfg.control_center.resources.v1" in content
    assert "gpu_reset_allowed" in content
    assert "terminate_owned_processes_only" in content
    assert "cloud_required" in content
    assert "Recursos GPU/RAM OK" in content
    assert "$api_base/events?last_id=0" in content
    assert "control_events.sse" in content
    assert "Paquetes ROS preparados." in content
    assert "Gazebo listo para insertar el robot." in content
    assert "Cadena de seguridad /cmd_vel_safe lista." in content
    assert "Nav2 operativo y pose inicial publicada." in content
    assert "Voice Gateway arrancando en red local." in content
    assert "Demo lista." in content
    assert "Eventos de arranque OK" in content


def test_control_center_smoke_cleanup_uses_canonical_runtime_stop() -> None:
    content = _read("scripts/smoke_tfg_control_center.sh")
    cleanup_start = content.index("cleanup() {")
    cleanup_end = content.index("\n}\ntrap cleanup EXIT", cleanup_start)
    cleanup = content[cleanup_start:cleanup_end]

    assert 'curl -fsS -X POST "$api_base/stop"' in cleanup
    assert '"$repo_root/scripts/stop_voice_nav2_demo.sh"' in cleanup
    assert '"$log_dir/fallback_stop.log"' in cleanup
    assert "pkill -TERM -f" not in cleanup


def test_control_center_launcher_loads_local_env_for_optional_backends() -> None:
    content = _read("scripts/tfg_control_center.sh")

    assert 'if [[ -f "$repo_root/.env" ]]; then' in content
    assert 'source "$repo_root/.env"' in content
    assert "control_center.app:create_app" in content
    assert "CYCLONEDDS_URI configurado (valor omitido por seguridad)." in content
    assert 'echo "[PASS] CYCLONEDDS_URI=${CYCLONEDDS_URI}"' not in content


def test_runtime_launchers_apply_promoted_semantic_env_after_user_env() -> None:
    for script in (
        "scripts/tfg_control_center.sh",
        "scripts/run_voice_nav2_demo.sh",
        "scripts/run_go2_lab_safe_voice.sh",
    ):
        content = _read(script)
        user_env = content.index('source "$repo_root/.env"')
        promoted_env = content.index(
            'source "$repo_root/scripts/source_prepared_semantic_env.sh"'
        )
        autostart = content.index("TFG_SEMANTIC_LOCAL_AUTOSTART:-0")

        assert user_env < promoted_env < autostart, script


def test_simulation_force_clean_precedes_local_semantic_model_autostart() -> None:
    content = _read("scripts/run_voice_nav2_demo.sh")

    force_clean = content.index(
        'if [[ "$force_clean" == "yes" && -z "$release_owned_processes_file" ]]; then'
    )
    cleanup = content.index('"$repo_root/scripts/stop_voice_nav2_demo.sh"', force_clean)
    autostart = content.index('if [[ "${TFG_SEMANTIC_LOCAL_AUTOSTART:-0}"')

    assert force_clean < cleanup < autostart


def test_simulation_launcher_can_stop_only_its_compose_project_before_rebuild() -> None:
    content = _read("scripts/run_voice_nav2_demo.sh")

    assert "--stop-compose-project)" in content
    assert "local -a build_args=(--release-only)" in content
    assert "build_args+=(--stop-compose-project)" in content
    assert '"${build_args[@]}"' in content


def test_runtime_launchers_apply_prepared_asr_env_after_user_env() -> None:
    for script in (
        "scripts/tfg_control_center.sh",
        "scripts/run_voice_nav2_demo.sh",
        "scripts/run_go2_lab_safe_voice.sh",
    ):
        content = _read(script)
        user_env = content.index('source "$repo_root/.env"')
        prepared_asr = content.index(
            'source "$repo_root/scripts/source_prepared_asr_env.sh"'
        )
        promoted_semantic = content.index(
            'source "$repo_root/scripts/source_prepared_semantic_env.sh"'
        )

        assert user_env < prepared_asr < promoted_semantic, script

    for script in (
        "scripts/run_voice_nav2_demo.sh",
        "scripts/run_go2_lab_safe_voice.sh",
    ):
        assert "cargando el modelo preparado; no se descarga en runtime" in _read(
            script
        )


def test_simulation_launcher_neutralizes_hardware_flags_after_user_env() -> None:
    content = _read("scripts/run_voice_nav2_demo.sh")
    user_env = content.index('source "$repo_root/.env"')
    simulation_mode = content.index("force_simulation_safety_env\n", user_env)
    backend_selection = content.index('case "$backend" in')

    assert user_env < simulation_mode < backend_selection
    assert 'export TFG_GO2_REAL_MOTION_ENABLE="0"' in content
    assert 'export TFG_GO2_REAL_NAV_ENABLE="0"' in content
    assert 'export TFG_GO2_REAL_ARM_ENABLE="0"' in content
    assert 'export TFG_GO2_REAL_FULL_ENABLE="0"' in content
    assert 'export TFG_GO2_ALLOW_SUPERVISED_PUBLISH="0"' in content
    assert 'export TFG_GO2_BRIDGE_ARMED="0"' in content


def test_semantic_gemini_smoke_is_offline_and_non_actuating() -> None:
    content = _read("scripts/smoke_semantic_gemini_config.sh")

    assert 'semantic_interpreter_backend="cloud_gemini"' in content
    assert 'api_key=""' in content
    assert "test-key-never-used" in content
    assert "fake_urlopen" in content
    assert "generativelanguage.googleapis.com/v1beta/interactions" in content
    assert "response_format" in content
    assert "application/json" in content
    assert 'may_publish_ros"] is not False' in content
    assert 'may_call_task_manager"] is not False' in content
    assert "fallback sin clave" in content


def test_semantic_gemini_live_smoke_limits_itself_to_one_model() -> None:
    content = _read("scripts/smoke_semantic_gemini_live.sh")

    assert "semantic_interpreter_gemini_models=(model,)" in content
    assert "--require-cloud" in content
    assert 'semantic_interpreter_local_endpoint=""' in content
    assert "may_publish_ros" in content
    assert "may_call_task_manager" in content


def test_perception_inventory_smoke_validates_endpoint_and_motion_gate() -> None:
    content = _read("scripts/smoke_perception_inventory.sh")

    assert 'client.get("/api/perception/inventory")' in content
    assert 'client.get("/api/environment")' in content
    assert '"source": "lidar_fusion"' in content
    assert '"source": "camera_2d"' in content
    assert "motion_target_ready" in content
    assert "spatial_validation" in content
    assert "scan_ready" in content
    assert "canonical inventory+health: lidar ready, visual-only blocked" in content


def test_action_catalog_uses_authoritative_orbital_inventory_for_object_action() -> (
    None
):
    content = _read("scripts/smoke_voice_nav2_action_catalog.sh")
    compact = _compact_shell(content)

    fixture = content.index("require_catalog_perception_object()")
    fixture_call = content.index("require_catalog_perception_object\n")
    visual_action = compact.index(
        'submit_expected "find_visual_target" '
        '"robot, busca la pelota naranja" completed 120'
    )

    assert fixture < fixture_call
    assert visual_action > compact.index("require_catalog_perception_object")
    assert 'item.get("object_class") == "ball"' in content
    assert 'item.get("color") == "orange"' in content
    assert 'target.get("motion_target_ready") is True' in content
    assert 'target.get("validated") is True' in content
    assert '"simulated_orbital_camera_ground_truth"' in content
    assert '"ros2",\n        "topic",\n        "pub"' not in content


def test_action_catalog_starts_exploration_from_orbital_inventory() -> None:
    content = _read("scripts/smoke_voice_nav2_action_catalog.sh")

    assert "wait_status_contains 'Punto 32 - Checkpoint conocido'" in content
    assert 'wait_status_contains \'"location_name": "checkpoint_32"\'' not in content
    assert 'wait_status_contains \'"route_name": "exploration"\'' in content
    assert 'wait_status_contains \'"scan_state": "orbital_live"\'' in content
    assert 'wait_status_contains \'"primary_camera": "external_orbital"\'' in content
    assert (
        "wait_status_contains '\"base_rotation_required_for_inventory\": false'"
        in content
    )
    assert 'wait_status_contains \'"route_name": "orbital_refresh"\'' not in content


def test_action_catalog_releases_payload_and_restores_safe_start() -> None:
    content = _read("scripts/smoke_voice_nav2_action_catalog.sh")
    compact = _compact_shell(content)

    pick = compact.index(
        'submit_expected "pick_marker_object" '
        '"robot, recoge la muestra del marcador aruco 23" completed 120'
    )
    held = compact.index('wait_status_contains \'"held_object": "sample_23"\' 90')
    release = compact.index(
        'submit_expected "gripper_open" "robot, abre pinza" completed 60'
    )
    released = compact.index("wait_status_contains '\"held_object\": null' 45")
    home = compact.index(
        'submit_expected "return_home" "robot, vuelve a casa" completed 120'
    )
    safe = compact.index(
        'wait_odom_near "$safe_zone_x" "$safe_zone_y" 0.45 120',
        home,
    )

    assert pick < held < release < released < home < safe


def test_action_catalog_serializes_physical_navigation_before_recovery() -> None:
    content = _read("scripts/smoke_voice_nav2_action_catalog.sh")
    compact = _compact_shell(content)

    assert "/api/runtime/events-snapshot?last_id=" in content
    assert 'state.get("can_accept_normal_command") is not True' in content
    for command in (
        'submit_expected "move_forward" "robot, avanza medio metro" completed 60',
        'submit_expected "move_backward" "robot, retrocede medio metro" completed 60',
        'submit_expected "turn_left" "robot, gira izquierda 45 grados" completed 60',
        'submit_expected "turn_right" "robot, gira derecha 45 grados" completed 60',
        'submit_expected "go_to_pose" "robot, ve al punto 32" completed 120',
        'submit_expected "return_home" "robot, vuelve al origen" completed 120',
        'submit_expected "go_to_charging_station" "robot, ve a la estacion de carga" completed 120',
        'submit_expected "inspect_hazard_zone" "robot, inspecciona el vertido peligroso" completed 120',
        'submit_expected "find_visual_target" "robot, busca la pelota naranja" completed 120',
        'submit_expected "approach_marker" "robot, acercate al marcador aruco 23" completed 120',
        'submit_expected "inspect_marker" "robot, inspecciona el marcador aruco 23" completed 120',
        'submit_expected "pick_marker_object" "robot, recoge la muestra del marcador aruco 23" completed 120',
        'submit_expected "take_snapshot" "robot, captura camara externa" completed 60',
        'submit_expected "arm_ready" "robot, prepara brazo" completed 60',
        'submit_expected "gripper_open" "robot, abre pinza" completed 60',
        'submit_expected "gripper_close" "robot, cierra pinza" completed 60',
        'submit_expected "arm_stow" "robot, recoge brazo" completed 60',
    ):
        assert command in compact

    point = compact.index(
        'submit_expected "go_to_pose" "robot, ve al punto 32" completed 120'
    )
    home = compact.index(
        'submit_expected "return_home" "robot, vuelve al origen" completed 120',
        point,
    )
    assert point < home


def test_action_catalog_only_preempts_deliberate_route_handoffs_and_stops() -> None:
    content = _read("scripts/smoke_voice_nav2_action_catalog.sh")
    compact = _compact_shell(content)

    assert '"allow_preempt": os.environ["ALLOW_PREEMPT"] == "1"' in content
    assert (
        'submit_expected "patrol_route" '
        '"robot, patrulla la ruta de inspeccion" started 30'
    ) in compact
    assert (
        'submit_expected "patrol_hazardous_zones" '
        '"robot, patrulla las zonas peligrosas" started 30 1'
    ) in compact
    assert (
        'submit_expected "explore_environment" '
        '"robot, explora el laboratorio" started 30 1'
    ) in compact
    assert (
        compact.count(
            'submit_expected "emergency_abort_to_safe_zone" '
            '"robot, aborta emergencia a zona segura" completed 120 1'
        )
        == 2
    )
    assert 'submit_expected "stop" "robot para" none 30 1' in compact


def test_action_catalog_binds_wait_to_a_fresh_action_id() -> None:
    content = _read("scripts/smoke_voice_nav2_action_catalog.sh")

    bind = content.index("if action_id is None:")
    reject_missing_id = content.index("if not candidate_id or candidate_id", bind)
    assign = content.index("action_id = candidate_id", reject_missing_id)
    exact_match = content.index("if candidate_id != action_id:", assign)
    assert bind < reject_missing_id < assign < exact_match
    assert "if phase in terminal or not candidate_id" not in content
    assert "Synchronous" in content


def test_action_catalog_canonicalizes_start_before_relative_motion() -> None:
    content = _read("scripts/smoke_voice_nav2_action_catalog.sh")
    compact = _compact_shell(content)

    reset = compact.index(
        'submit_expected "return_home" "robot, vuelve al origen" completed 120'
    )
    safe = compact.index(
        'wait_odom_near "$safe_zone_x" "$safe_zone_y" 0.45 120',
        reset,
    )
    forward = compact.index(
        'submit_expected "move_forward" "robot, avanza medio metro" completed 60'
    )
    assert reset < safe < forward


def test_motion_smoke_waits_for_terminal_runtime_before_returning() -> None:
    content = _read("scripts/smoke_voice_nav2_motion.sh")

    assert "/api/runtime/events-snapshot?last_id=" in content
    assert 'state.get("action") != actual_action' in content
    assert '"move_backward",' in content
    assert '"turn_left",' in content
    assert '"turn_right",' in content
    assert '"allow_preempt": False' in content
    assert "if action_id is None:" in content
    assert "if candidate_id != action_id:" in content
    assert 'phase != "completed"' in content
    assert 'state.get("can_accept_normal_command") is True' in content


def test_navigation_smokes_read_safe_zone_from_shared_catalog() -> None:
    for path in (
        "scripts/smoke_voice_nav2_action_catalog.sh",
        "scripts/smoke_voice_nav2_contract.sh",
        "scripts/smoke_voice_nav2_stress.sh",
        "scripts/smoke_nav2_safety_layers.sh",
    ):
        content = _read(path)
        assert 'source "$repo_root/scripts/lib/simulation_catalog.sh"' in content
        assert 'tfg_sim_station_xy "$repo_root" safe_zone' in content
        assert "wait_odom_near 0.6 0.6" not in content


def test_stop_script_reads_proc_cmdline_without_redirection_race() -> None:
    content = _read("scripts/stop_voice_nav2_demo.sh")

    assert 'cat "/proc/$pid/cmdline" 2>/dev/null | tr' in content
    assert "tr '\\0' ' ' <\"/proc/$pid/cmdline\"" not in content


def test_v2_desktop_installer_creates_desktop_root() -> None:
    content = _read("scripts/install_v2_visualizacion_desktop.sh")

    assert 'mkdir -p "$bin_dir" "$app_dir" "$desktop_root"' in content


def test_v2_go2_launchers_reuse_prepared_host_interface() -> None:
    content = _read("scripts/install_v2_visualizacion_desktop.sh")

    assert (
        'run_go2_lab_safe_voice.sh --backend "${TFG_GO2_LAB_VOICE_BACKEND:-whisper}" '
        "--interface" not in content
    )
    assert "go2_lab_static_readiness.sh --interface" not in content


def test_go2_lab_static_readiness_wrapper_forwards_safe_audit_flags() -> None:
    content = _read("scripts/go2_lab_day.sh")

    for option in ("--no-preflight", "--no-open-ufw", "--no-ping", "--no-probe"):
        assert f"args+=({option})" in content
    assert 'static_preflight="no"' in content
    session_start = content.index("  session)")
    session = content[session_start : content.index("  stop)", session_start)]
    assert 'static_require_pass="yes"' in session
    assert "--require-telemetry" in _read("scripts/run_go2_lab_safe_voice.sh")


def test_static_readiness_requires_clean_pass_when_requested() -> None:
    content = _read("scripts/go2_lab_static_readiness.sh")

    assert 'require_pass="no"' in content
    assert "--require-pass" in content
    assert 'require_pass="yes"' in content
    assert '"$require_pass" == "yes" && "$status" != "PASS"' in content
    assert 'mktemp -d "$evidence_root/static_readiness_${timestamp}_XXXXXX"' in content


def test_static_readiness_defaults_to_non_mutating_audit() -> None:
    content = _read("scripts/go2_lab_static_readiness.sh")

    assert 'run_preflight="no"' in content
    assert 'open_ufw="no"' in content
    assert "--configure" in content
    assert 'run_preflight="yes"' in content
    assert 'info "Preflight omitido: auditoria sin cambios de red del host."' in content
    assert 'info "Ping robot omitido por opcion de auditoria."' in content
    assert 'info "Probe especializado omitido por opcion de auditoria."' in content
    assert 'info "Canal candidato de control visible' in content
    assert 'warn "Canal candidato de control visible' not in content


def test_v2_static_readiness_launcher_is_network_non_mutating() -> None:
    content = _read("scripts/install_v2_visualizacion_desktop.sh")
    start = content.index('write_script "21-go2-static-readiness.sh"')
    end = content.index('write_script "22-elegir-escenario-simulacion.sh"', start)
    launcher = content[start:end]

    for option in ("--no-preflight", "--no-open-ufw", "--no-ping", "--no-probe"):
        assert option in launcher


def test_compose_defaults_real_robot_capabilities_to_safe_values() -> None:
    content = _read("compose/compose.yaml")

    for assignment in (
        "TFG_GO2_REAL_NAV_ENABLE: ${TFG_GO2_REAL_NAV_ENABLE:-0}",
        "TFG_GO2_REAL_ARM_ENABLE: ${TFG_GO2_REAL_ARM_ENABLE:-0}",
        "TFG_GO2_REAL_FULL_ENABLE: ${TFG_GO2_REAL_FULL_ENABLE:-0}",
        "TFG_GO2_COMMAND_TRANSPORT: ${TFG_GO2_COMMAND_TRANSPORT:-audit_log}",
        "TFG_GO2_ALLOW_SUPERVISED_PUBLISH: ${TFG_GO2_ALLOW_SUPERVISED_PUBLISH:-0}",
    ):
        assert assignment in content


def test_compose_propagates_semantic_release_activation() -> None:
    content = _read("compose/compose.yaml")

    for assignment in (
        "TFG_SEMANTIC_RELEASE_TIER: ${TFG_SEMANTIC_RELEASE_TIER:-unpromoted}",
        "TFG_SEMANTIC_STRICT_PROMOTION: ${TFG_SEMANTIC_STRICT_PROMOTION:-0}",
    ):
        assert assignment in content


def test_hw_compose_profile_is_fail_closed_and_d1_stays_disconnected() -> None:
    content = _read("compose/compose.yaml")

    service_boundaries = {
        "ros-hw-stack:": "\n  voice-gateway-hw:",
        "voice-gateway-hw:": "\n  voice-gateway-release:",
    }
    for service, boundary in service_boundaries.items():
        start = content.index(f"  {service}")
        end = content.index(boundary, start)
        section = content[start:] if end == -1 else content[start:end]
        assert 'profiles: ["hw"]' in section
        assert "TFG_TARGET_MODE: HARDWARE_SAFE_LAB" in section
        assert 'VOICE_GATEWAY_SIMULATION_AUTO_EXECUTE_DIALOGUE: "0"' in section
        assert 'TFG_D1_HARDWARE_ARM_CAPABILITY_ENABLE: "0"' in section


def test_hw_launcher_overrides_unsafe_environment_flags() -> None:
    content = _read("scripts/run_hw_stack.sh")

    assert 'export TFG_TARGET_MODE="HARDWARE_SAFE_LAB"' in content
    assert 'export VOICE_GATEWAY_SIMULATION_AUTO_EXECUTE_DIALOGUE="0"' in content
    assert 'export TFG_D1_HARDWARE_ARM_CAPABILITY_ENABLE="0"' in content


def test_control_center_imports_only_prepared_go2_interface() -> None:
    content = _read("scripts/tfg_control_center.sh")

    assert 'go2_lab_env="${TFG_ROS_LAB_ENV:-$HOME/.config/tfg/ros_lab.env}"' in content
    assert 'source "$go2_lab_env"' in content
    assert 'export TFG_GO2_INTERFACE="$prepared_go2_interface"' in content
    assert "Pulling the complete real-robot DDS" in content


def test_go2_safe_voice_honors_no_browser_without_disabling_rviz() -> None:
    content = _read("scripts/run_go2_lab_safe_voice.sh")

    assert 'if [[ "$open_browser" == "yes" ]]; then' in content
    assert 'xdg-open "http://127.0.0.1:${port}/demo"' in content
    assert "cargando el modelo preparado; no se descarga en runtime" in content


def test_simulation_runner_opens_only_the_canonical_control_center() -> None:
    content = _read("scripts/run_voice_nav2_demo.sh")

    assert (
        'control_center_url="${TFG_CONTROL_CENTER_URL:-http://127.0.0.1:8010/control}"'
        in content
    )
    assert 'curl -fsS --max-time 2 "$control_center_url"' in content
    assert 'xdg-open "$control_center_url"' in content
    assert 'xdg-open "http://127.0.0.1:${port}/demo"' not in content
    assert "/demo no se abre automaticamente" in content


def test_advanced_simulation_desktop_entry_routes_through_control_center() -> None:
    content = _read("scripts/install_v2_visualizacion_desktop.sh")
    start = content.find('write_script "00-lanzar-demo-voz-nav2.sh"')
    end = content.find('write_script "01-abrir-panel-voz.sh"', start)
    assert start != -1 and end != -1
    launcher = content[start:end]

    assert "./scripts/tfg_control_center.sh --host 127.0.0.1 --port 8010" in launcher
    assert "--start-simulation --backend whisper" in launcher
    assert "./scripts/run_voice_nav2_demo.sh" not in launcher


def test_desktop_launchers_use_single_main_category() -> None:
    for script in (
        "scripts/install_v2_visualizacion_desktop.sh",
        "scripts/install_ubuntu_desktop_launchers.sh",
    ):
        content = _read(script)
        assert "Categories=Science;Robotics;" in content
        assert "Categories=Development;Science;Robotics;" not in content


def test_gateway_release_build_refreshes_stale_runtime_dependencies() -> None:
    build_script = _read("scripts/build_docker_stack.sh")
    fingerprint_helper = _read("scripts/lib/docker_source_fingerprint.sh")
    dev_dockerfile = _read("docker/dev/Dockerfile")

    assert "tfg_gateway_dependency_fingerprint" in fingerprint_helper
    assert '"requirements-dev.txt"' in fingerprint_helper
    assert '"requirements-asr-gpu.txt"' in fingerprint_helper
    assert "io.tfg.dependencies-fingerprint" in dev_dockerfile
    assert "installed_dependency_fingerprint" in build_script
    assert "release_only=0" in build_script
