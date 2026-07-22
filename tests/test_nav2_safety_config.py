"""Guarda offline la configuracion de la cadena fail-closed Nav2.

Estos tests NO necesitan ROS ni Gazebo: leen los archivos de configuracion y
scripts para que una regresion que rompa la cadena de seguridad
(Nav2 -> collision_monitor -> /cmd_vel_safe -> robot) o el keepout falle en CI
en vez de descubrirse solo levantando el stack. Complementan al smoke en vivo
scripts/smoke_nav2_safety_layers.sh.
"""

from __future__ import annotations

from pathlib import Path

from mock_hw.sim_catalog import (
    SAFE_ZONE_FALLBACKS,
    SEMANTIC_OBSTACLES,
    next_recovery_goal,
    point_inside_geofence,
)

REPO = Path(__file__).resolve().parents[1]
SDF = (
    REPO
    / "ros2_ws"
    / "src"
    / "bringup"
    / "robot_bringup"
    / "models"
    / "tfg_go2"
    / "model.sdf"
)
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
    assert (
        'robot_sdf="$repo_root/ros2_ws/src/bringup/robot_bringup/models/'
        'tfg_go2/model.sdf"' in launch
    )
    # El perfil TurtleBot se conserva como recuperacion explicita, no como default.
    assert 'robot_sdf="$repo_root/config/gazebo/waffle_tfg.model"' in launch
    assert 'nav_params="$repo_root/config/nav2/nav2_params_tfg.yaml"' in launch
    # Espera a que el monitor publique /cmd_vel_safe antes de declarar lista.
    assert "wait_for_topic_publisher /cmd_vel_safe" in launch
    # Valida la suscripcion del robot a la cadena segura, no a /cmd_vel.
    assert "wait_for_safe_cmd_vel_subscription" in launch
    # Lock anti-paralelismo no destructivo.
    assert "pgrep -x gzserver" in launch
    assert "trap - EXIT" in launch


def test_launcher_spawns_at_the_shared_safe_zone_by_default() -> None:
    launch = LAUNCH.read_text(encoding="utf-8")
    safe_zone = SAFE_ZONE_FALLBACKS[0]

    assert f'robot_x="${{TFG_SIM_ROBOT_X:-{safe_zone["x_m"]}}}"' in launch
    assert f'robot_y="${{TFG_SIM_ROBOT_Y:-{safe_zone["y_m"]}}}"' in launch
    assert f'robot_yaw="${{TFG_SIM_ROBOT_YAW:-{safe_zone["yaw_deg"]}}}"' in launch


def test_nav2_tuned_for_traversability_without_breaking_recovery() -> None:
    # Menos inflation abre corredores estrechos; mas tolerancia/tiempo de progreso
    # evita abortar en el mapa semantico. El BT de recovery por defecto NO se anula.
    nav2 = NAV2.read_text(encoding="utf-8")
    assert nav2.count("inflation_radius: 0.38") == 2
    assert "tolerance: 0.7" in nav2
    assert "movement_time_allowance: 35.0" in nav2
    assert "required_movement_radius: 0.12" in nav2
    # El recovery de Nav2 sigue configurado (no se ha desmantelado al tunear).
    assert "recovery" in nav2


def _point_rect_clearance(x: float, y: float, obs: dict) -> float:
    half_x = float(obs["sx"]) / 2.0
    half_y = float(obs["sy"]) / 2.0
    dx = max(abs(x - float(obs["x_m"])) - half_x, 0.0)
    dy = max(abs(y - float(obs["y_m"])) - half_y, 0.0)
    return (dx**2 + dy**2) ** 0.5


def test_safe_zone_fallbacks_are_open_and_inside_geofence() -> None:
    # Garantia geometrica: cada punto de repliegue esta dentro del geofence y a
    # >0.5 m de cada obstaculo (alcanzabilidad real = validacion en lab).
    assert SAFE_ZONE_FALLBACKS, "debe haber puntos de repliegue"
    for goal in SAFE_ZONE_FALLBACKS:
        x, y = float(goal["x_m"]), float(goal["y_m"])
        assert point_inside_geofence(x, y), goal
        for obs in SEMANTIC_OBSTACLES:
            assert _point_rect_clearance(x, y, obs) > 0.5, (goal, obs["short_label"])


def test_next_recovery_goal_never_leaves_abort_blocked() -> None:
    fbs = SAFE_ZONE_FALLBACKS
    # Exito (status 4): no hay recuperacion pendiente.
    assert next_recovery_goal(4, fbs) == (None, list(fbs))
    # Fallo con puntos restantes: devuelve el siguiente y conserva el resto.
    goal, rest = next_recovery_goal(6, fbs)
    assert goal == fbs[0] and rest == fbs[1:]
    # Fallo sin puntos: None (el runtime para seguro, nunca cuelga en 'failed').
    assert next_recovery_goal(6, []) == (None, [])


def test_safety_smoke_uses_authoritative_sources() -> None:
    smoke = SMOKE.read_text(encoding="utf-8")
    # lifecycle get (servicio), log de Gazebo y action send_goal: nada que
    # dependa del grafo del daemon ros2 (que retrasa contadores tras reiniciar).
    assert "ros2 lifecycle get" in smoke
    assert "Subscribed to \\[/cmd_vel_safe\\]" in smoke
    assert "Subscribed to \\[/cmd_vel\\]" in smoke
    assert "navigate_to_pose" in smoke
