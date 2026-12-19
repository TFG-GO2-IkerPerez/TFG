#!/usr/bin/env bash
set -euo pipefail

# Live, read-mostly verification for an already-running local Gazebo simulation.
# This script never starts/stops ROS, Gazebo, Nav2, or any hardware process.

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
runtime_env="${TFG_ACTIVE_SIMULATION_ENV:-$repo_root/var/voice_nav2_demo/latest/runtime.env}"
port="${VOICE_GATEWAY_PORT:-8000}"
live_timeout_s="${TFG_VISIBLE_INTERACTIONS_TIMEOUT_S:-300}"
expected_scenario="${TFG_VISIBLE_INTERACTIONS_EXPECTED_SCENARIO:-}"

fail() {
  printf '[FAIL] %s\n' "$*" >&2
  exit 1
}

[[ "$live_timeout_s" =~ ^[1-9][0-9]*$ ]] || \
  fail 'TFG_VISIBLE_INTERACTIONS_TIMEOUT_S debe ser un entero positivo.'
[[ -f "$runtime_env" ]] || \
  fail "No existe el entorno de la simulacion activa: $runtime_env"

set +u
# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"
export TFG_ACTIVE_SIMULATION_ENV="$runtime_env"
# shellcheck disable=SC1091
source "$repo_root/scripts/source_active_simulation_env.sh"
set -u

[[ "${ROS_DOMAIN_ID:-}" == "42" ]] || \
  fail "ROS_DOMAIN_ID debe ser 42; se recibio ${ROS_DOMAIN_ID:-<vacio>}."
[[ "${ROS_LOCALHOST_ONLY:-}" == "1" ]] || \
  fail 'ROS_LOCALHOST_ONLY debe permanecer en 1.'
[[ "${CYCLONEDDS_URI:-}" == file://* ]] || \
  fail 'CYCLONEDDS_URI debe proceder del runtime local de la simulacion.'
[[ -f "${CYCLONEDDS_URI#file://}" ]] || \
  fail 'El perfil CycloneDDS publicado por el runtime no existe.'
[[ "${CYCLONEDDS_URI##*/}" == "cyclonedds-local.xml" ]] || \
  fail 'CYCLONEDDS_URI debe apuntar al cyclonedds-local.xml del runtime.'

for real_flag in \
  TFG_GO2_REAL_MOTION_ENABLE \
  TFG_GO2_REAL_NAV_ENABLE \
  TFG_GO2_REAL_ARM_ENABLE \
  TFG_GO2_REAL_FULL_ENABLE; do
  [[ "${!real_flag:-0}" != "1" ]] || \
    fail "$real_flag=1 no esta permitido por este smoke solo SIMULATION."
done

for interface in \
  /tfg/sim/get_entity_state \
  /tfg/hri/action_state \
  /tfg/sim_demo/snapshot_event; do
  timeout --foreground --kill-after=2s 12 \
    ros2 interface show "$(
      case "$interface" in
        /tfg/sim/get_entity_state) printf '%s' 'gazebo_msgs/srv/GetEntityState' ;;
        *) printf '%s' 'std_msgs/msg/String' ;;
      esac
    )" >/dev/null || fail "No esta disponible la interfaz ROS esperada: $interface"
done

timeout --foreground --kill-after=2s 12 \
  ros2 service type /tfg/sim/get_entity_state | \
  grep -Fx 'gazebo_msgs/srv/GetEntityState' >/dev/null || \
  fail '/tfg/sim/get_entity_state no expone gazebo_msgs/srv/GetEntityState.'
timeout --foreground --kill-after=2s 12 \
  ros2 topic type /tfg/hri/action_state | \
  grep -Fx 'std_msgs/msg/String' >/dev/null || \
  fail '/tfg/hri/action_state no expone std_msgs/msg/String.'
timeout --foreground --kill-after=2s 12 \
  ros2 topic type /tfg/sim_demo/snapshot_event | \
  grep -Fx 'std_msgs/msg/String' >/dev/null || \
  fail '/tfg/sim_demo/snapshot_event no expone std_msgs/msg/String.'

printf '[TFG] Smoke vivo de interacciones visibles sobre simulacion ya arrancada\n'
printf '[TFG] Gateway: http://127.0.0.1:%s | ROS_DOMAIN_ID=%s\n' "$port" "$ROS_DOMAIN_ID"

if ! TFG_REPO_ROOT="$repo_root" VOICE_GATEWAY_PORT="$port" \
  TFG_VISIBLE_INTERACTIONS_EXPECTED_SCENARIO="$expected_scenario" \
  timeout --foreground --kill-after=8s "$live_timeout_s" python3 - <<'PY'
from __future__ import annotations

import json
import math
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable

import rclpy
from gazebo_msgs.srv import GetEntityState
from nav_msgs.msg import Odometry
from rclpy.node import Node
from std_msgs.msg import String


BASE = f"http://127.0.0.1:{os.environ['VOICE_GATEWAY_PORT']}"
EXPECTED_SCENARIO = os.environ.get("TFG_VISIBLE_INTERACTIONS_EXPECTED_SCENARIO", "").strip()
ROBOT_PROFILE = os.environ.get("TFG_SIM_ROBOT_PROFILE", "").strip()
ROBOT_ENTITY = os.environ.get("TFG_SIM_GAZEBO_MODEL_NAME", "tfg_go2").strip()
TERMINAL = {"completed", "failed", "blocked", "canceled", "emergency_stopped"}
POLL_S = 0.10


def fail(message: str) -> None:
    raise SystemExit(f"[FAIL] {message}")


def require(condition: bool, message: str) -> None:
    if not condition:
        fail(message)


def request_json(path: str, payload: dict[str, object] | None = None) -> dict[str, Any]:
    try:
        if payload is None:
            with urllib.request.urlopen(BASE + path, timeout=5) as response:
                body = json.loads(response.read().decode("utf-8"))
        else:
            request = urllib.request.Request(
                BASE + path,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(request, timeout=20) as response:
                body = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError, urllib.error.URLError) as exc:
        fail(f"HTTP {path} no disponible: {exc}")
    require(isinstance(body, dict), f"HTTP {path} no devolvio un objeto JSON.")
    return body


@dataclass(frozen=True)
class Pose:
    x: float
    y: float
    z: float
    roll: float
    pitch: float
    yaw: float


class LiveRosProbe(Node):
    def __init__(self) -> None:
        super().__init__("smoke_visible_interactions_live")
        self._odom: Odometry | None = None
        self.snapshot_events: list[dict[str, Any]] = []
        self.create_subscription(Odometry, "/odom", self._on_odom, 10)
        self.create_subscription(String, "/tfg/sim_demo/snapshot_event", self._on_snapshot, 10)
        self._get_entity = self.create_client(
            GetEntityState, "/tfg/sim/get_entity_state"
        )

    def _on_odom(self, message: Odometry) -> None:
        self._odom = message

    def _on_snapshot(self, message: String) -> None:
        try:
            payload = json.loads(message.data)
        except (TypeError, ValueError):
            return
        if isinstance(payload, dict):
            self.snapshot_events.append(payload)

    def spin_until(self, predicate: Callable[[], bool], timeout_s: float) -> bool:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            rclpy.spin_once(self, timeout_sec=min(0.1, deadline - time.monotonic()))
            if predicate():
                return True
        return predicate()

    def wait_ready(self) -> None:
        require(
            self._get_entity.wait_for_service(timeout_sec=10.0),
            "/tfg/sim/get_entity_state no esta disponible.",
        )
        require(
            self.spin_until(lambda: self._odom is not None, 10.0),
            "/odom no publico una pose para verificar el yaw.",
        )

    def yaw(self) -> float:
        require(self._odom is not None, "No hay odometria disponible.")
        q = self._odom.pose.pose.orientation
        return math.atan2(
            2.0 * (q.w * q.z + q.x * q.y),
            1.0 - 2.0 * (q.y * q.y + q.z * q.z),
        )

    def odometry_is_finite(self) -> bool:
        require(self._odom is not None, "No hay odometria disponible.")
        pose = self._odom.pose.pose
        twist = self._odom.twist.twist
        return all(
            math.isfinite(value)
            for value in (
                pose.position.x,
                pose.position.y,
                pose.position.z,
                pose.orientation.x,
                pose.orientation.y,
                pose.orientation.z,
                pose.orientation.w,
                twist.linear.x,
                twist.linear.y,
                twist.linear.z,
                twist.angular.x,
                twist.angular.y,
                twist.angular.z,
            )
        )

    def pose(self, entity: str) -> Pose:
        request = GetEntityState.Request()
        request.name = entity
        request.reference_frame = "world"
        future = self._get_entity.call_async(request)
        require(
            self.spin_until(future.done, 5.0),
            f"Timeout leyendo pose Gazebo de {entity}.",
        )
        response = future.result()
        require(response is not None and response.success, f"Gazebo no devolvio {entity}.")
        entity_pose = response.state.pose
        point = entity_pose.position
        q = entity_pose.orientation
        roll = math.atan2(
            2.0 * (q.w * q.x + q.y * q.z),
            1.0 - 2.0 * (q.x * q.x + q.y * q.y),
        )
        sin_pitch = 2.0 * (q.w * q.y - q.z * q.x)
        pitch = (
            math.copysign(math.pi / 2.0, sin_pitch)
            if abs(sin_pitch) >= 1.0
            else math.asin(sin_pitch)
        )
        yaw = math.atan2(
            2.0 * (q.w * q.z + q.x * q.y),
            1.0 - 2.0 * (q.y * q.y + q.z * q.z),
        )
        return Pose(
            float(point.x),
            float(point.y),
            float(point.z),
            roll,
            pitch,
            yaw,
        )


def yaw_distance(first: float, second: float) -> float:
    return abs(math.atan2(math.sin(second - first), math.cos(second - first)))


def action_state() -> dict[str, Any]:
    state = request_json("/api/runtime/action-state").get("state")
    require(isinstance(state, dict), "El gateway no publico action_state.")
    return state


def wait_for_terminal(
    probe: LiveRosProbe,
    *,
    expected_action: str,
    previous_action_id: str,
    timeout_s: float,
    on_state: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    seen_new_action = False
    last_state: dict[str, Any] = {}
    while time.monotonic() < deadline:
        rclpy.spin_once(probe, timeout_sec=0.0)
        state = action_state()
        action_id = str(state.get("action_id") or "")
        action = str(state.get("action") or "")
        phase = str(state.get("phase") or "idle")
        if action_id and action_id != previous_action_id:
            seen_new_action = True
        if seen_new_action and action == expected_action:
            if on_state is not None:
                on_state(state)
            if phase in TERMINAL:
                require(
                    phase == "completed",
                    f"{expected_action} termino como {phase}: {state}",
                )
                require(
                    state.get("can_accept_normal_command") is True,
                    f"{expected_action} completo sin liberar una nueva orden: {state}",
                )
                return state
        last_state = state
        time.sleep(POLL_S)
    fail(
        f"Timeout esperando completed de {expected_action}; "
        f"nuevo_action={seen_new_action} ultimo={last_state}"
    )


def submit_and_complete(
    probe: LiveRosProbe,
    *,
    text: str,
    expected_action: str,
    timeout_s: float = 120.0,
    on_state: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    before = action_state()
    require(
        before.get("can_accept_normal_command") is True,
        f"Hay una accion activa; el smoke no la preempta: {before}",
    )
    previous_action_id = str(before.get("action_id") or "")
    result = request_json(
        "/api/text-command",
        {
            "text": text,
            "auto_confirm": True,
            "allow_preempt": False,
            "source": "smoke_simulation_visible_interactions_live",
        },
    )
    command = result.get("command") or {}
    outcome = result.get("outcome") or {}
    require(
        isinstance(command, dict) and command.get("action") == expected_action,
        f"La orden {text!r} no resolvio {expected_action}: {result}",
    )
    require(
        isinstance(outcome, dict) and outcome.get("executed") is True,
        f"El gateway no despacho {expected_action}: {result}",
    )
    terminal = wait_for_terminal(
        probe,
        expected_action=expected_action,
        previous_action_id=previous_action_id,
        timeout_s=timeout_s,
        on_state=on_state,
    )
    print(f"[PASS] {expected_action} completado por API/ROS.", flush=True)
    return terminal


def main() -> None:
    health = request_json("/api/health")
    require(health.get("status") == "ok", f"Gateway no saludable: {health}")
    contract = request_json("/api/runtime-contract")
    require(contract.get("target_mode") == "SIMULATION", f"Modo no seguro: {contract}")
    require(contract.get("deployment_profile") == "SIMULATION", f"Perfil no simulado: {contract}")
    require(contract.get("real_motion_enabled") is False, f"Movimiento real habilitado: {contract}")
    require(
        contract.get("runtime_strategy") == "MockHardwareRuntime/GazeboNav2Runtime",
        f"Runtime no corresponde a Gazebo simulado: {contract}",
    )
    action_contract = request_json("/api/action-contract")
    require(
        action_contract.get("target_mode") == "SIMULATION",
        f"El contrato de acciones no es SIMULATION: {action_contract}",
    )
    semantic = health.get("semantic_interpreter") or {}
    require(
        semantic.get("offline_usable") is True
        and semantic.get("recovery_order") == ["rules", "local_model", "cloud_gemini"],
        f"La cascada semantica local-first no esta lista: {semantic}",
    )
    local_model = semantic.get("local_model") or {}
    if local_model.get("configured") is True:
        require(
            local_model.get("reachable") is True and local_model.get("loaded") is True,
            f"El modelo local preparado no esta cargado: {local_model}",
        )

    rclpy.init()
    probe = LiveRosProbe()
    try:
        probe.wait_ready()
        require(
            probe.odometry_is_finite(),
            "La odometria contiene NaN o infinitos; la simulacion no es estable.",
        )
        if ROBOT_PROFILE == "go2_visual":
            robot_pose = probe.pose(ROBOT_ENTITY)
            require(
                all(
                    math.isfinite(value)
                    for value in (
                        robot_pose.x,
                        robot_pose.y,
                        robot_pose.z,
                        robot_pose.roll,
                        robot_pose.pitch,
                        robot_pose.yaw,
                    )
                ),
                f"La pose Gazebo de {ROBOT_ENTITY} no es finita: {robot_pose}",
            )
            maximum_tilt = math.radians(3.0)
            require(
                abs(robot_pose.roll) <= maximum_tilt
                and abs(robot_pose.pitch) <= maximum_tilt,
                f"{ROBOT_ENTITY} no reposa nivelado: "
                f"roll={math.degrees(robot_pose.roll):.2f} deg, "
                f"pitch={math.degrees(robot_pose.pitch):.2f} deg.",
            )
            print(
                f"[PASS] {ROBOT_ENTITY} nivelado: "
                f"roll={math.degrees(robot_pose.roll):.2f} deg, "
                f"pitch={math.degrees(robot_pose.pitch):.2f} deg; odometria finita.",
                flush=True,
            )
        inventory = request_json("/api/perception/inventory").get("inventory")
        require(isinstance(inventory, dict), "No hay inventario orbital disponible.")
        require(
            not EXPECTED_SCENARIO or inventory.get("scenario") == EXPECTED_SCENARIO,
            f"El inventario pertenece a otro escenario: esperado={EXPECTED_SCENARIO!r} "
            f"recibido={inventory.get('scenario')!r}.",
        )
        perception_health = health.get("perception_health") or {}
        camera = inventory.get("camera") or perception_health.get("camera") or {}
        detections = inventory.get("detections") or []
        ids = {
            str(item.get("object_id"))
            for item in detections
            if isinstance(item, dict)
        }
        require(
            camera.get("primary") == "external_orbital"
            and camera.get("base_rotation_required") is False,
            f"El inventario no acredita camara orbital sin giro: {inventory}",
        )
        require(
            inventory.get("source") == "simulated_orbital_camera_ground_truth"
            or perception_health.get("source")
            == "simulated_orbital_camera_ground_truth",
            f"La fuente no acredita ground truth orbital: {inventory}",
        )
        require(
            {"ball_orange", "button_red", "bottle_green"} <= ids,
            f"Inventario orbital incompleto para las interacciones: {sorted(ids)}",
        )
        yaw_before = probe.yaw()
        probe.spin_until(lambda: False, 1.0)
        yaw_after = probe.yaw()
        require(
            yaw_distance(yaw_before, yaw_after) <= 0.03,
            f"El inventario orbital altero yaw: {yaw_before:.4f} -> {yaw_after:.4f}",
        )
        print("[PASS] Inventario orbital disponible sin cambio de yaw.", flush=True)

        submit_and_complete(
            probe,
            text="robot, acercate a la pelota naranja",
            expected_action="find_visual_target",
        )
        print("[PASS] Acercamiento Nav2 completado.", flush=True)

        ball_before = probe.pose("tfg_object_ball_orange")
        submit_and_complete(
            probe,
            text="robot, empuja la pelota naranja",
            expected_action="push_object",
        )
        ball_after = probe.pose("tfg_object_ball_orange")
        require(
            math.hypot(ball_after.x - ball_before.x, ball_after.y - ball_before.y) > 0.06,
            f"push_object no cambio la pose Gazebo: {ball_before} -> {ball_after}",
        )
        print("[PASS] Push cambio la pose Gazebo del objeto.", flush=True)

        plunger_before = probe.pose("tfg_object_button_red_plunger")
        maximum_plunger_delta = 0.0

        def sample_plunger(state: dict[str, Any]) -> None:
            nonlocal maximum_plunger_delta
            if state.get("phase") not in {"interacting", "completed"}:
                return
            current = probe.pose("tfg_object_button_red_plunger")
            maximum_plunger_delta = max(
                maximum_plunger_delta,
                math.dist(
                    (current.x, current.y, current.z),
                    (plunger_before.x, plunger_before.y, plunger_before.z),
                ),
            )

        submit_and_complete(
            probe,
            text="robot, pulsa el boton rojo",
            expected_action="press_button",
            on_state=sample_plunger,
        )
        require(
            maximum_plunger_delta > 0.005,
            "press_button completo sin observar el desplazamiento transitorio del plunger.",
        )
        print("[PASS] Press observo desplazamiento transitorio del plunger.", flush=True)

        bottle_before = probe.pose("tfg_object_bottle_green")
        submit_and_complete(
            probe,
            text="robot, coge la botella verde",
            expected_action="grasp_object",
        )
        bottle_held = probe.pose("tfg_object_bottle_green")
        require(
            bottle_held.z - bottle_before.z > 0.12,
            f"grasp_object no elevo el objeto Gazebo: {bottle_before} -> {bottle_held}",
        )
        print("[PASS] Grasp elevo el objeto en Gazebo.", flush=True)

        submit_and_complete(
            probe,
            text="robot, abre la pinza",
            expected_action="gripper_open",
        )
        bottle_released = probe.pose("tfg_object_bottle_green")
        require(
            bottle_held.z - bottle_released.z > 0.12
            and bottle_released.z <= bottle_before.z + 0.04,
            f"gripper_open no bajo el objeto: {bottle_held} -> {bottle_released}",
        )
        print("[PASS] Gripper open bajo el objeto en Gazebo.", flush=True)

        snapshot_count = len(probe.snapshot_events)
        submit_and_complete(
            probe,
            text="robot, captura camara externa",
            expected_action="take_snapshot",
        )
        require(
            probe.spin_until(lambda: len(probe.snapshot_events) > snapshot_count, 8.0),
            "take_snapshot no publico nueva evidencia en /tfg/sim_demo/snapshot_event.",
        )
        snapshot = probe.snapshot_events[-1]
        require(
            snapshot.get("camera") == "external"
            and snapshot.get("source") == "gazebo_orbital_camera"
            and bool(snapshot.get("path"))
            and int(snapshot.get("width") or 0) > 0
            and int(snapshot.get("height") or 0) > 0,
            f"La captura no contiene evidencia orbital real: {snapshot}",
        )
        print("[PASS] Snapshot orbital creo evidencia real.", flush=True)

        submit_and_complete(
            probe,
            text="robot, estado",
            expected_action="report_status",
            timeout_s=30.0,
        )
        print("[PASS] Segunda orden aceptada tras completed.", flush=True)
        print("[PASS] Smoke vivo de interacciones visibles SIMULATION completo.", flush=True)
    finally:
        probe.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
PY
then
  fail "El smoke vivo fallo o alcanzo el timeout de ${live_timeout_s}s."
fi
