"""Guarda offline la configuracion de la cadena fail-closed Nav2.

Estos tests NO necesitan ROS ni Gazebo: leen los archivos de configuracion y
scripts para que una regresion que rompa la cadena de seguridad
(Nav2 -> collision_monitor -> /cmd_vel_safe -> robot) o el keepout falle en CI
en vez de descubrirse solo levantando el stack. Complementan al smoke en vivo
scripts/smoke_nav2_safety_layers.sh.
"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SDF = REPO / "config" / "gazebo" / "waffle_tfg.model"
MONITOR = REPO / "config" / "nav2" / "collision_monitor_tfg.yaml"
NAV2 = REPO / "config" / "nav2" / "nav2_params_tfg.yaml"
LAUNCH = REPO / "scripts" / "run_voice_nav2_demo.sh"
SMOKE = REPO / "scripts" / "smoke_nav2_safety_layers.sh"
KEEPOUT_YAML = REPO / "config" / "maps" / "tfg_semantic_demo_keepout.yaml"


def test_robot_subscribes_only_to_cmd_vel_safe() -> None:
    sdf = SDF.read_text(encoding="utf-8")
    # El diff_drive de Humble ignora <command_topic>: el remapeo ROS es lo que
    # de verdad redirige su suscripcion a la salida filtrada del monitor.
    assert "<remapping>cmd_vel:=cmd_vel_safe</remapping>" in sdf


def test_collision_monitor_filters_cmd_vel_into_cmd_vel_safe() -> None:
    cfg = MONITOR.read_text(encoding="utf-8")
    assert 'cmd_vel_in_topic: "cmd_vel"' in cfg
    assert 'cmd_vel_out_topic: "cmd_vel_safe"' in cfg
    # Al menos un poligono de parada alimentado por el laser.
    assert "PolygonStop" in cfg
    assert 'observation_sources: ["scan"]' in cfg


def test_both_costmaps_load_keepout_filter() -> None:
    nav2 = NAV2.read_text(encoding="utf-8")
    # El filtro keepout debe estar en local y global costmap (2 ocurrencias).
    assert nav2.count('plugin: "nav2_costmap_2d::KeepoutFilter"') == 2
    assert nav2.count('filters: ["keepout_filter"]') == 2
    assert nav2.count('filter_info_topic: "/costmap_filter_info"') == 2


def test_keepout_mask_yaml_present() -> None:
    assert KEEPOUT_YAML.exists()
    assert "tfg_semantic_demo_keepout.pgm" in KEEPOUT_YAML.read_text(encoding="utf-8")


def test_launcher_wires_and_waits_for_safe_chain() -> None:
    launch = LAUNCH.read_text(encoding="utf-8")
    # Arranca monitor + servidores de keepout bajo un lifecycle manager propio.
    assert "nav2_collision_monitor collision_monitor" in launch
    assert "keepout_mask_server" in launch
    assert "costmap_filter_info_server" in launch
    # Usa el SDF y los params propios del proyecto (no los stock).
    assert 'robot_sdf="$repo_root/config/gazebo/waffle_tfg.model"' in launch
    assert 'nav_params="$repo_root/config/nav2/nav2_params_tfg.yaml"' in launch
    # Espera a que el monitor publique /cmd_vel_safe antes de declarar lista.
    assert "wait_for_topic_publisher /cmd_vel_safe" in launch
    # Valida la suscripcion del robot a la cadena segura, no a /cmd_vel.
    assert "wait_for_safe_cmd_vel_subscription" in launch
    # Lock anti-paralelismo no destructivo.
    assert "pgrep -x gzserver" in launch
    assert "trap - EXIT" in launch


def test_safety_smoke_uses_authoritative_sources() -> None:
    smoke = SMOKE.read_text(encoding="utf-8")
    # lifecycle get (servicio), log de Gazebo y action send_goal: nada que
    # dependa del grafo del daemon ros2 (que retrasa contadores tras reiniciar).
    assert "ros2 lifecycle get" in smoke
    assert "Subscribed to \\[/cmd_vel_safe\\]" in smoke
    assert "Subscribed to \\[/cmd_vel\\]" in smoke
    assert "navigate_to_pose" in smoke
