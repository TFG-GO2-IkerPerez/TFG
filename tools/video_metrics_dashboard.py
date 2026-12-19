#!/usr/bin/env python3
"""Read-only ROS and host dashboard used by the TFG OBS production profile."""

from __future__ import annotations

import argparse
from collections import deque
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import signal
import subprocess
import threading
import time
from typing import Any
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

import cv2
import numpy as np

try:
    import rclpy
    from gazebo_msgs.msg import PerformanceMetrics
    from rclpy.node import Node
    from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy
    from sensor_msgs.msg import Image
except ImportError:  # pragma: no cover - exercised by --once outside ROS hosts.
    rclpy = None
    PerformanceMetrics = Any
    Node = object
    Image = Any


REPO_ROOT = Path(__file__).resolve().parents[1]
CONTROL_STATE_URL = "http://127.0.0.1:8010/api/control/state"
GATEWAY_HEALTH_URL = "http://127.0.0.1:8000/api/health"
GATEWAY_INVENTORY_URL = "http://127.0.0.1:8000/api/perception/inventory"
CAMERA_TOPICS = {
    "annotated": "/tfg/perception/yolo_inference/annotated",
    "orbital": "/tfg/sim/orbital/image_raw",
    "front": "/tfg/sim/go2_front/image_raw",
}
CAMERA_LABELS = {
    "annotated": "YOLO - observacion 2D",
    "orbital": "Camara orbital",
    "front": "Camara frontal Go2",
}


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _json_get(url: str, timeout: float = 0.7) -> dict[str, Any]:
    request = Request(url, headers={"Accept": "application/json"})
    try:
        with urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (OSError, URLError, ValueError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _nested(mapping: dict[str, Any], *keys: str, default: Any = None) -> Any:
    current: Any = mapping
    for key in keys:
        if not isinstance(current, dict):
            return default
        current = current.get(key)
    return default if current is None else current


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _frame_to_bgr(message: Image) -> np.ndarray | None:
    """Convert common ROS Image encodings without introducing cv_bridge."""

    height = int(message.height)
    width = int(message.width)
    if height <= 0 or width <= 0:
        return None
    encoding = str(message.encoding).lower()
    channels_by_encoding = {
        "bgr8": 3,
        "rgb8": 3,
        "bgra8": 4,
        "rgba8": 4,
        "mono8": 1,
    }
    channels = channels_by_encoding.get(encoding)
    if channels is None:
        return None
    row_bytes = int(message.step)
    expected_row = width * channels
    if row_bytes < expected_row:
        return None
    raw = np.frombuffer(message.data, dtype=np.uint8)
    if raw.size < height * row_bytes:
        return None
    rows = raw[: height * row_bytes].reshape(height, row_bytes)
    image = rows[:, :expected_row].reshape(height, width, channels)
    if encoding == "rgb8":
        return cv2.cvtColor(image, cv2.COLOR_RGB2BGR)
    if encoding == "rgba8":
        return cv2.cvtColor(image, cv2.COLOR_RGBA2BGR)
    if encoding == "bgra8":
        return cv2.cvtColor(image, cv2.COLOR_BGRA2BGR)
    if encoding == "mono8":
        return cv2.cvtColor(image.reshape(height, width), cv2.COLOR_GRAY2BGR)
    return image.copy()


def _gpu_snapshot() -> dict[str, Any]:
    command = [
        "nvidia-smi",
        "--query-gpu=utilization.gpu,memory.used,memory.total,"
        "temperature.gpu,power.draw",
        "--format=csv,noheader,nounits",
    ]
    try:
        output = subprocess.check_output(
            command,
            text=True,
            timeout=1.5,
            stderr=subprocess.DEVNULL,
        ).strip()
        fields = [field.strip() for field in output.split(",")]
        if len(fields) != 5:
            return {}
        return {
            "utilization_percent": _safe_float(fields[0]),
            "memory_used_mib": _safe_float(fields[1]),
            "memory_total_mib": _safe_float(fields[2]),
            "temperature_c": _safe_float(fields[3]),
            "power_w": _safe_float(fields[4]),
        }
    except (OSError, subprocess.SubprocessError):
        return {}


def _process_snapshot() -> dict[str, Any]:
    try:
        output = subprocess.check_output(
            [
                "ps",
                "-C",
                "gzserver,gzclient,rviz2,obs",
                "-o",
                "comm=,%cpu=,%mem=",
            ],
            text=True,
            timeout=1.5,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    result: dict[str, dict[str, float]] = {}
    for line in output.splitlines():
        fields = line.split()
        if len(fields) != 3:
            continue
        name, cpu, memory = fields
        entry = result.setdefault(name, {"cpu_percent": 0.0, "memory_percent": 0.0})
        entry["cpu_percent"] += _safe_float(cpu)
        entry["memory_percent"] += _safe_float(memory)
    return result


@dataclass
class SharedTelemetry:
    lock: threading.RLock = field(default_factory=threading.RLock)
    frames: dict[str, deque[float]] = field(
        default_factory=lambda: {name: deque(maxlen=120) for name in CAMERA_TOPICS}
    )
    latest_jpeg: dict[str, bytes] = field(default_factory=dict)
    last_encoded_at: dict[str, float] = field(default_factory=dict)
    real_time_factor: float | None = None
    control_state: dict[str, Any] = field(default_factory=dict)
    gateway_health: dict[str, Any] = field(default_factory=dict)
    inventory: dict[str, Any] = field(default_factory=dict)
    gpu: dict[str, Any] = field(default_factory=dict)
    processes: dict[str, Any] = field(default_factory=dict)
    last_poll_at: float = 0.0
    ros_error: str | None = None

    def record_frame(self, name: str, message: Image) -> None:
        now = time.monotonic()
        with self.lock:
            self.frames[name].append(now)
            previous_encode = self.last_encoded_at.get(name, 0.0)
        # Ten encoded frames per second are sufficient for OBS diagnostics and
        # avoid duplicating the cost of the perception pipeline.
        if now - previous_encode < 0.095:
            return
        image = _frame_to_bgr(message)
        if image is None:
            return
        ok, encoded = cv2.imencode(
            ".jpg",
            image,
            [int(cv2.IMWRITE_JPEG_QUALITY), 88],
        )
        if not ok:
            return
        with self.lock:
            self.latest_jpeg[name] = encoded.tobytes()
            self.last_encoded_at[name] = now

    def fps(self, name: str, now: float | None = None) -> float:
        current = time.monotonic() if now is None else now
        with self.lock:
            timestamps = list(self.frames.get(name, ()))
        recent = [stamp for stamp in timestamps if current - stamp <= 3.0]
        if len(recent) < 2:
            return 0.0
        return (len(recent) - 1) / max(recent[-1] - recent[0], 1e-6)

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            control = dict(self.control_state)
            health = dict(self.gateway_health)
            inventory_response = dict(self.inventory)
            gpu = dict(self.gpu)
            processes = dict(self.processes)
            rtf = self.real_time_factor
            poll_age = (
                max(0.0, time.monotonic() - self.last_poll_at)
                if self.last_poll_at
                else None
            )
            ros_error = self.ros_error

        runtime = (
            control.get("runtime") if isinstance(control.get("runtime"), dict) else {}
        )
        if not runtime:
            runtime = control
        action = _nested(health, "runtime_action_state", default={})
        perception = _nested(health, "perception_health", default={})
        inventory = _nested(inventory_response, "inventory", default={})
        semantic = _nested(health, "semantic_interpreter", default={})
        local_model = _nested(semantic, "local_model", default={})
        cloud = _nested(semantic, "cloud", default={})
        scenario = (
            runtime.get("scenario")
            or _nested(action, "extra", "scenario")
            or perception.get("scenario")
            or inventory.get("scenario")
            or "sin escenario"
        )
        operation = (
            runtime.get("operation")
            or runtime.get("status")
            or control.get("operation")
            or "desconocido"
        )
        detections = inventory.get("detections")
        if not isinstance(detections, list):
            detections = []
        labels = [
            str(item.get("natural_label") or item.get("label") or item.get("name"))
            for item in detections
            if isinstance(item, dict)
        ]
        return {
            "schema": "tfg.video.telemetry.v1",
            "updated_at": _now_iso(),
            "poll_age_seconds": round(poll_age, 3) if poll_age is not None else None,
            "runtime": {
                "operation": operation,
                "scenario": scenario,
                "gateway_available": bool(health),
                "target_mode": health.get("target_mode") or "SIMULATION",
            },
            "hri": {
                "phase": action.get("phase") or "idle",
                "action": action.get("action") or "none",
                "target": action.get("target") or "system",
                "message": action.get("public_message")
                or action.get("message")
                or "Sin tarea activa.",
                "can_accept_command": bool(
                    action.get("can_accept_normal_command", True)
                ),
            },
            "semantic": {
                "rules_ready": bool(semantic.get("rules_ready")),
                "local_ready": bool(local_model.get("ready")),
                "local_model": local_model.get("model") or "no configurado",
                "cloud_ready": bool(cloud.get("ready")),
                "cloud_provider": cloud.get("provider") or "no configurado",
            },
            "perception": {
                "state": perception.get("state") or "sin datos",
                "source": perception.get("source") or "sin fuente",
                "detection_count": int(
                    inventory.get("detection_count")
                    or perception.get("detection_count")
                    or 0
                ),
                "motion_target_ready": bool(
                    perception.get("motion_target_ready", False)
                ),
                "labels": labels,
            },
            "video": {
                name: {
                    "topic": topic,
                    "fps": round(self.fps(name), 2),
                    "available": name in self.latest_jpeg,
                }
                for name, topic in CAMERA_TOPICS.items()
            },
            "gazebo": {
                "real_time_factor": round(rtf, 3) if rtf is not None else None,
            },
            "gpu": gpu,
            "processes": processes,
            "authority": {
                "yolo": "observacion_2d_sin_autoridad_de_movimiento",
                "spatial": "manifiesto_geometrico_del_escenario",
                "execution": "grafo_hri_safety_taskmanager_ros2",
            },
            "ros": {
                "connected": ros_error is None and rclpy is not None,
                "error": ros_error,
            },
        }


class TelemetryNode(Node):
    def __init__(self, shared: SharedTelemetry) -> None:
        super().__init__("tfg_video_telemetry_observer")
        self._shared = shared
        qos = QoSProfile(
            reliability=ReliabilityPolicy.BEST_EFFORT,
            durability=DurabilityPolicy.VOLATILE,
            history=HistoryPolicy.KEEP_LAST,
            depth=3,
        )
        for name, topic in CAMERA_TOPICS.items():
            self.create_subscription(
                Image,
                topic,
                lambda message, camera=name: self._shared.record_frame(camera, message),
                qos,
            )
        self.create_subscription(
            PerformanceMetrics,
            "/performance_metrics",
            self._on_performance,
            qos,
        )

    def _on_performance(self, message: PerformanceMetrics) -> None:
        with self._shared.lock:
            self._shared.real_time_factor = _safe_float(message.real_time_factor)


class TelemetryCollector:
    def __init__(self) -> None:
        self.shared = SharedTelemetry()
        self.stop_event = threading.Event()
        self._threads: list[threading.Thread] = []

    def start(self) -> None:
        self._threads = [
            threading.Thread(
                target=self._poll_loop, name="video-host-poll", daemon=True
            ),
            threading.Thread(
                target=self._ros_loop, name="video-ros-observer", daemon=True
            ),
        ]
        for thread in self._threads:
            thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        for thread in self._threads:
            thread.join(timeout=2.0)

    def _poll_loop(self) -> None:
        process_poll_at = 0.0
        while not self.stop_event.is_set():
            control = _json_get(CONTROL_STATE_URL)
            health = _json_get(GATEWAY_HEALTH_URL)
            inventory = _json_get(GATEWAY_INVENTORY_URL)
            gpu = _gpu_snapshot()
            now = time.monotonic()
            processes: dict[str, Any] | None = None
            if now - process_poll_at >= 2.0:
                processes = _process_snapshot()
                process_poll_at = now
            with self.shared.lock:
                self.shared.control_state = control
                self.shared.gateway_health = health
                self.shared.inventory = inventory
                self.shared.gpu = gpu
                if processes is not None:
                    self.shared.processes = processes
                self.shared.last_poll_at = now
            self.stop_event.wait(0.5)

    def _ros_loop(self) -> None:
        if rclpy is None:
            with self.shared.lock:
                self.shared.ros_error = "rclpy no disponible"
            return
        node: TelemetryNode | None = None
        try:
            rclpy.init(args=None)
            node = TelemetryNode(self.shared)
            while not self.stop_event.is_set() and rclpy.ok():
                rclpy.spin_once(node, timeout_sec=0.2)
        except Exception as exc:  # noqa: BLE001 - expose bounded observer failure.
            with self.shared.lock:
                self.shared.ros_error = f"{type(exc).__name__}: {exc}"
        finally:
            if node is not None:
                node.destroy_node()
            if rclpy.ok():
                rclpy.shutdown()


BASE_CSS = """
:root {
  color-scheme: dark;
  --bg: #101315;
  --surface: #1a2024;
  --surface-2: #232b30;
  --line: #3b464d;
  --text: #f3f6f7;
  --muted: #aeb9bf;
  --green: #55d68a;
  --cyan: #56c7e8;
  --amber: #f0b44c;
  --red: #ef6464;
}
* { box-sizing: border-box; }
html, body { width: 100%; height: 100%; margin: 0; overflow: hidden; }
body {
  background: var(--bg);
  color: var(--text);
  font-family: Inter, "DejaVu Sans", Arial, sans-serif;
  letter-spacing: 0;
}
.page { width: 100%; height: 100%; padding: 44px 50px; }
.eyebrow { color: var(--cyan); font-size: 24px; font-weight: 700; }
h1 { margin: 10px 0 8px; font-size: 58px; line-height: 1.05; }
.subtitle { margin: 0; color: var(--muted); font-size: 27px; line-height: 1.35; }
.status-row { display: grid; grid-template-columns: repeat(4, 1fr); gap: 18px; margin-top: 36px; }
.metric {
  min-height: 148px;
  border: 1px solid var(--line);
  border-radius: 6px;
  background: var(--surface);
  padding: 20px 22px;
}
.metric .label { color: var(--muted); font-size: 19px; }
.metric .value { margin-top: 8px; font-size: 38px; font-weight: 750; line-height: 1.05; }
.metric .detail { margin-top: 10px; color: var(--muted); font-size: 17px; }
.grid { display: grid; grid-template-columns: 1.25fr 1fr; gap: 20px; margin-top: 20px; height: calc(100% - 272px); }
.panel {
  border: 1px solid var(--line);
  border-radius: 6px;
  background: var(--surface);
  padding: 24px;
  min-height: 0;
}
.panel h2 { margin: 0 0 17px; font-size: 25px; }
.line { display: flex; justify-content: space-between; gap: 20px; padding: 12px 0; border-top: 1px solid #303a40; font-size: 20px; }
.line:first-of-type { border-top: 0; }
.line span:first-child { color: var(--muted); }
.line strong { text-align: right; }
.ok { color: var(--green); }
.warn { color: var(--amber); }
.bad { color: var(--red); }
.objects { margin-top: 17px; color: var(--text); font-size: 18px; line-height: 1.45; }
.authority {
  margin-top: 18px;
  border-left: 5px solid var(--amber);
  background: var(--surface-2);
  padding: 17px 20px;
  font-size: 18px;
  line-height: 1.45;
}
.camera-page { width: 100%; height: 100%; background: #090b0c; position: relative; }
.camera-page img { width: 100%; height: 100%; object-fit: contain; display: block; }
.camera-title {
  position: absolute; left: 26px; top: 24px;
  background: rgba(12, 16, 18, .90);
  border-left: 5px solid var(--cyan);
  padding: 13px 18px;
  font-size: 24px; font-weight: 700;
}
.camera-fps {
  position: absolute; right: 26px; top: 24px;
  background: rgba(12, 16, 18, .90);
  padding: 13px 18px;
  font-size: 20px; color: var(--green);
}
.hero { display: flex; height: 100%; align-items: center; padding: 0 150px; }
.hero-content { max-width: 1900px; }
.hero .kicker { color: var(--cyan); font-size: 30px; font-weight: 750; }
.hero h1 { font-size: 104px; margin: 20px 0 24px; }
.hero p { font-size: 34px; max-width: 1450px; color: var(--muted); line-height: 1.45; }
.hero .rule { width: 240px; height: 8px; background: var(--green); margin-top: 48px; }
.emergency { background: #291315; }
.emergency .kicker, .emergency h1 { color: #ff9292; }
.emergency .rule { background: var(--red); }
.limits { background: #111619; }
.limits .rule { background: var(--amber); }
"""


def _dashboard_html() -> str:
    return f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>{BASE_CSS}</style><title>TFG Metricas En Vivo</title></head>
<body><main class="page">
  <div class="eyebrow">TFG GO2-D1 · TELEMETRIA EN VIVO</div>
  <h1 id="scenario">Esperando simulacion</h1>
  <p class="subtitle" id="updated">Observador de solo lectura</p>
  <section class="status-row">
    <div class="metric"><div class="label">Runtime</div><div class="value" id="runtime">-</div><div class="detail" id="mode">SIMULATION</div></div>
    <div class="metric"><div class="label">Accion HRI</div><div class="value" id="action">idle</div><div class="detail" id="phase">Sin tarea</div></div>
    <div class="metric"><div class="label">Percepcion</div><div class="value" id="detections">0 objetos</div><div class="detail" id="perception">Sin datos</div></div>
    <div class="metric"><div class="label">Gazebo</div><div class="value" id="rtf">- RTF</div><div class="detail" id="gpu-brief">GPU sin datos</div></div>
  </section>
  <section class="grid">
    <article class="panel">
      <h2>Flujo de interaccion</h2>
      <div class="line"><span>Mensaje</span><strong id="message">Sin tarea activa</strong></div>
      <div class="line"><span>Reglas</span><strong id="rules">-</strong></div>
      <div class="line"><span>Modelo local</span><strong id="local">-</strong></div>
      <div class="line"><span>Gemini</span><strong id="cloud">-</strong></div>
      <div class="objects" id="objects">Inventario pendiente.</div>
      <div class="authority"><strong>Frontera de autoridad:</strong> YOLO aporta observacion 2D. En simulacion, el manifiesto geometrico localiza. Grafo HRI, SafetySupervisor y TaskManager deciden y ROS 2 ejecuta.</div>
    </article>
    <article class="panel">
      <h2>Captura y recursos</h2>
      <div class="line"><span>YOLO anotado</span><strong id="fps-yolo">0 FPS</strong></div>
      <div class="line"><span>Camara orbital</span><strong id="fps-orbital">0 FPS</strong></div>
      <div class="line"><span>Camara frontal</span><strong id="fps-front">0 FPS</strong></div>
      <div class="line"><span>GPU</span><strong id="gpu">-</strong></div>
      <div class="line"><span>VRAM</span><strong id="vram">-</strong></div>
      <div class="line"><span>Temperatura / potencia</span><strong id="thermal">-</strong></div>
    </article>
  </section>
</main>
<script>
const text = (id, value) => document.getElementById(id).textContent = value;
const yes = value => value ? "preparado" : "no disponible";
async function refresh() {{
  try {{
    const response = await fetch("/api/metrics", {{cache: "no-store"}});
    const data = await response.json();
    text("scenario", data.runtime.scenario);
    text("updated", "Actualizado " + data.updated_at + " · observador de solo lectura");
    text("runtime", data.runtime.operation);
    text("mode", data.runtime.target_mode);
    text("action", data.hri.action);
    text("phase", data.hri.phase + " · " + data.hri.target);
    text("detections", data.perception.detection_count + " objetos");
    text("perception", data.perception.state + " · " + (data.perception.motion_target_ready ? "metas listas" : "sin meta autorizada"));
    const rtf = data.gazebo.real_time_factor;
    text("rtf", (rtf === null ? "-" : rtf.toFixed(2)) + " RTF");
    text("message", data.hri.message);
    text("rules", yes(data.semantic.rules_ready));
    text("local", yes(data.semantic.local_ready));
    text("cloud", yes(data.semantic.cloud_ready));
    text("objects", data.perception.labels.length ? "Inventario: " + data.perception.labels.join(" · ") : "Inventario sin objetos.");
    text("fps-yolo", data.video.annotated.fps.toFixed(1) + " FPS");
    text("fps-orbital", data.video.orbital.fps.toFixed(1) + " FPS");
    text("fps-front", data.video.front.fps.toFixed(1) + " FPS");
    const gpu = data.gpu || {{}};
    text("gpu", (gpu.utilization_percent ?? 0).toFixed(0) + " %");
    text("gpu-brief", "GPU " + (gpu.utilization_percent ?? 0).toFixed(0) + " %");
    text("vram", (gpu.memory_used_mib ?? 0).toFixed(0) + " / " + (gpu.memory_total_mib ?? 0).toFixed(0) + " MiB");
    text("thermal", (gpu.temperature_c ?? 0).toFixed(0) + " C · " + (gpu.power_w ?? 0).toFixed(1) + " W");
  }} catch (error) {{
    text("updated", "Telemetria temporalmente no disponible");
  }}
}}
refresh(); setInterval(refresh, 500);
</script></body></html>"""


def _camera_html(
    name: str,
    *,
    zoom: float = 1.0,
    focus_x: float = 50.0,
    focus_y: float = 50.0,
) -> str:
    label = CAMERA_LABELS[name]
    return f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>{BASE_CSS}
.camera-page {{ overflow: hidden; }}
.camera-page img {{
  transform: scale({zoom:.3f});
  transform-origin: {focus_x:.2f}% {focus_y:.2f}%;
}}
</style><title>TFG {label}</title></head>
<body><main class="camera-page">
  <img id="feed" alt="{label}">
  <div class="camera-title">{label}</div>
  <div class="camera-fps" id="fps">esperando imagen</div>
</main>
<script>
const image = document.getElementById("feed");
function frame() {{ image.src = "/camera/{name}.jpg?t=" + Date.now(); }}
async function metrics() {{
  try {{
    const r = await fetch("/api/metrics", {{cache:"no-store"}});
    const d = await r.json();
    document.getElementById("fps").textContent = d.video.{name}.fps.toFixed(1) + " FPS";
  }} catch (_) {{}}
}}
frame(); metrics(); setInterval(frame, 110); setInterval(metrics, 500);
</script></body></html>"""


def _compact_html() -> str:
    return f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>{BASE_CSS}
.compact {{ width:100%; height:100%; padding:30px; background:var(--bg); }}
.compact .eyebrow {{ font-size:22px; }}
.compact h1 {{ font-size:44px; margin:8px 0 24px; }}
.compact .metric {{ min-height:0; padding:18px 20px; margin-bottom:14px; }}
.compact .metric .label {{ font-size:21px; }}
.compact .metric .value {{ font-size:34px; }}
.compact .objects {{ font-size:22px; line-height:1.5; margin:22px 0; }}
.compact .authority {{ font-size:20px; line-height:1.45; }}
</style><title>TFG Metricas Compactas</title></head>
<body><main class="compact">
  <div class="eyebrow">TELEMETRIA EN VIVO</div>
  <h1 id="scenario">Esperando</h1>
  <div class="metric"><div class="label">Runtime · accion</div><div class="value" id="runtime">-</div></div>
  <div class="metric"><div class="label">Percepcion</div><div class="value" id="perception">-</div></div>
  <div class="metric"><div class="label">Captura</div><div class="value" id="video">-</div></div>
  <div class="metric"><div class="label">Simulacion</div><div class="value" id="rtf">-</div></div>
  <div class="metric"><div class="label">GPU · VRAM</div><div class="value" id="gpu">-</div></div>
  <div class="objects" id="objects">Inventario pendiente.</div>
  <div class="authority"><strong>Autoridad:</strong> YOLO observa. La geometria localiza. HRI y seguridad deciden.</div>
</main>
<script>
const text = (id, value) => document.getElementById(id).textContent = value;
async function refresh() {{
  try {{
    const r = await fetch("/api/metrics", {{cache:"no-store"}});
    const d = await r.json();
    text("scenario", d.runtime.scenario);
    text("runtime", d.runtime.operation + " · " + d.hri.phase);
    text("perception", d.perception.detection_count + " objetos · " + d.perception.state);
    text("video", d.video.annotated.fps.toFixed(1) + " FPS YOLO");
    text("rtf", (d.gazebo.real_time_factor ?? 0).toFixed(2) + " RTF");
    text("gpu", (d.gpu.utilization_percent ?? 0).toFixed(0) + "% · " + (d.gpu.memory_used_mib ?? 0).toFixed(0) + " MiB");
    text("objects", d.perception.labels.length ? d.perception.labels.join(" · ") : "Inventario sin objetos.");
  }} catch (_) {{}}
}}
refresh(); setInterval(refresh, 500);
</script></body></html>"""


def _hero_html(kind: str) -> str:
    variants = {
        "title": (
            "INTERACCION HUMANO-ROBOT",
            "Go2-D1: voz, contexto y ejecucion ROS 2",
            "La interpretacion probabilistica propone. El sistema determinista conserva la autoridad.",
            "",
        ),
        "limits": (
            "FRONTERAS DE EVIDENCIA",
            "Comprender no significa autorizar movimiento",
            "YOLO observa en 2D. La localizacion espacial, el grafo HRI, la seguridad y el estado terminal validan cada consecuencia.",
            "limits",
        ),
        "emergency": (
            "CONTROL DE GRABACION",
            "Toma detenida",
            "La simulacion permanece en estado controlado. Reanuda solo despues de comprobar runtime, audio y escena.",
            "emergency",
        ),
    }
    kicker, title, subtitle, extra = variants[kind]
    return f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>{BASE_CSS}</style><title>TFG {title}</title></head>
<body class="{extra}"><main class="hero"><section class="hero-content">
  <div class="kicker">{kicker}</div>
  <h1>{title}</h1>
  <p>{subtitle}</p><div class="rule"></div>
</section></main></body></html>"""


def _studio_yolo_html() -> str:
    return f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>{BASE_CSS}
.studio {{ display:grid; width:100%; height:100%; grid-template-columns:2fr 1fr; grid-template-rows:1fr 1fr; gap:10px; padding:10px; }}
.studio iframe {{ width:100%; height:100%; border:1px solid var(--line); background:#090b0c; }}
.studio .main {{ grid-row:1 / 3; }}
</style><title>TFG YOLO Studio</title></head><body>
<main class="studio">
  <iframe class="main" src="/view/annotated"></iframe>
  <iframe src="/view/orbital"></iframe>
  <iframe src="/dashboard"></iframe>
</main></body></html>"""


class DashboardHandler(BaseHTTPRequestHandler):
    server_version = "TFGVideoDashboard/1.0"

    @property
    def shared(self) -> SharedTelemetry:
        return self.server.shared  # type: ignore[attr-defined]

    def log_message(self, _format: str, *_args: Any) -> None:
        return

    def _send(
        self,
        payload: bytes,
        content_type: str,
        status: HTTPStatus = HTTPStatus.OK,
    ) -> None:
        self.send_response(status.value)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API.
        parsed_url = urlsplit(self.path)
        path = parsed_url.path
        if path in {"/", "/dashboard"}:
            self._send(_dashboard_html().encode(), "text/html; charset=utf-8")
            return
        if path == "/compact":
            self._send(_compact_html().encode(), "text/html; charset=utf-8")
            return
        if path == "/api/metrics":
            self._send(
                json.dumps(self.shared.snapshot(), ensure_ascii=True).encode(),
                "application/json; charset=utf-8",
            )
            return
        if path.startswith("/view/"):
            name = path.removeprefix("/view/")
            if name in CAMERA_TOPICS:
                query = parse_qs(parsed_url.query)

                def bounded(
                    name: str, default: float, low: float, high: float
                ) -> float:
                    try:
                        value = float(query.get(name, [str(default)])[0])
                    except (TypeError, ValueError):
                        value = default
                    return max(low, min(high, value))

                self._send(
                    _camera_html(
                        name,
                        zoom=bounded("zoom", 1.0, 1.0, 2.5),
                        focus_x=bounded("focus_x", 50.0, 0.0, 100.0),
                        focus_y=bounded("focus_y", 50.0, 0.0, 100.0),
                    ).encode(),
                    "text/html; charset=utf-8",
                )
                return
        if path.startswith("/camera/") and path.endswith(".jpg"):
            name = path.removeprefix("/camera/").removesuffix(".jpg")
            with self.shared.lock:
                payload = self.shared.latest_jpeg.get(name)
            if payload:
                self._send(payload, "image/jpeg")
            else:
                self._send(
                    b"imagen no disponible",
                    "text/plain; charset=utf-8",
                    HTTPStatus.SERVICE_UNAVAILABLE,
                )
            return
        if path in {"/title", "/limits", "/emergency"}:
            self._send(
                _hero_html(path.removeprefix("/")).encode(),
                "text/html; charset=utf-8",
            )
            return
        if path == "/studio/yolo":
            self._send(_studio_yolo_html().encode(), "text/html; charset=utf-8")
            return
        if path == "/health":
            self._send(b'{"status":"ok","authority":"read_only"}', "application/json")
            return
        self._send(
            b"not found",
            "text/plain; charset=utf-8",
            HTTPStatus.NOT_FOUND,
        )


class DashboardServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self,
        address: tuple[str, int],
        handler: type[BaseHTTPRequestHandler],
        shared: SharedTelemetry,
    ) -> None:
        super().__init__(address, handler)
        self.shared = shared


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--once",
        action="store_true",
        help="Imprime una instantanea JSON sin levantar el servidor.",
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    if args.once:
        shared = SharedTelemetry(
            control_state=_json_get(CONTROL_STATE_URL),
            gateway_health=_json_get(GATEWAY_HEALTH_URL),
            inventory=_json_get(GATEWAY_INVENTORY_URL),
            gpu=_gpu_snapshot(),
            processes=_process_snapshot(),
            last_poll_at=time.monotonic(),
        )
        print(json.dumps(shared.snapshot(), ensure_ascii=False, indent=2))
        return 0

    collector = TelemetryCollector()
    collector.start()
    server = DashboardServer((args.host, args.port), DashboardHandler, collector.shared)
    stop_requested = threading.Event()

    def stop_handler(_signum: int, _frame: Any) -> None:
        stop_requested.set()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, stop_handler)
    signal.signal(signal.SIGTERM, stop_handler)
    print(
        f"TFG video dashboard read-only en http://{args.host}:{args.port}",
        flush=True,
    )
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        server.server_close()
        collector.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
