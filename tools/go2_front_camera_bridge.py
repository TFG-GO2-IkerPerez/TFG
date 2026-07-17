#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import queue
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import cv2
import numpy as np
import rclpy
from rclpy.node import Node
from rclpy.qos import (
    DurabilityPolicy,
    HistoryPolicy,
    QoSProfile,
    ReliabilityPolicy,
)
from sensor_msgs.msg import Image
from std_msgs.msg import String


QUALITY_FIELDS = {
    "720": "video720p",
    "360": "video360p",
    "180": "video180p",
}

DEFAULT_DDS_TOPICS = (
    "rt/frontvideostream",
    "/frontvideostream",
    "frontvideostream",
)

CANONICAL_RELAY_SOURCE_TOPIC = "/frontvideostream"
CANONICAL_RELAY_IMAGE_TOPIC = "/go2/front_camera/image_raw"
DIRECT_IMAGE_TOPIC = "/go2/front_camera/image_direct"
CANONICAL_VIDEO_ROUTE = (
    "driver/producer -> /frontvideostream -> go2_front_video_relay "
    "-> /go2/front_camera/image_raw"
)


@dataclass(frozen=True)
class FrameLimits:
    max_payload_bytes: int
    max_width: int
    max_height: int
    max_frame_pixels: int

    def __post_init__(self) -> None:
        if not 0 < self.max_payload_bytes <= 32 * 1024 * 1024:
            raise BridgeError("--max-payload-bytes debe estar entre 1 y 33554432.")
        if not 0 < self.max_width <= 4096 or not 0 < self.max_height <= 4096:
            raise BridgeError("--max-width y --max-height deben estar entre 1 y 4096.")
        if not 0 < self.max_frame_pixels <= 16 * 1024 * 1024:
            raise BridgeError("--max-frame-pixels debe estar entre 1 y 16777216.")


class BridgeError(RuntimeError):
    pass


@dataclass
class BridgeArgs:
    interface: str | None
    domain: int
    mode: str
    source_topic: str
    dds_topics: tuple[str, ...]
    quality: str
    ros_topic: str
    health_topic: str
    frame_id: str
    limits: FrameLimits
    timeout: float
    frame_timeout: float
    rpc_timeout: float
    dds_probe_timeout: float
    dds_reconnect_backoff: float
    dds_max_reconnects: int
    once: bool
    snapshot: Path | None
    self_test: bool


class FrontCameraPublisher:
    def __init__(self, ros_topic: str, health_topic: str, frame_id: str) -> None:
        rclpy.init(args=None)
        self.node = Node("go2_front_camera_bridge")
        self.publisher = self.node.create_publisher(
            Image, ros_topic, self._sensor_qos()
        )
        self.health_publisher = self.node.create_publisher(
            String, health_topic, self._health_qos()
        )
        self.frame_id = frame_id
        self.ros_topic = ros_topic
        self.health_topic = health_topic
        self.frames_published = 0
        self.source_messages = 0
        self.last_source_at: float | None = None
        self.last_image_at: float | None = None

    @staticmethod
    def _sensor_qos() -> QoSProfile:
        return QoSProfile(
            history=HistoryPolicy.KEEP_LAST,
            depth=1,
            reliability=ReliabilityPolicy.BEST_EFFORT,
            durability=DurabilityPolicy.VOLATILE,
        )

    @staticmethod
    def _health_qos() -> QoSProfile:
        return QoSProfile(
            history=HistoryPolicy.KEEP_LAST,
            depth=1,
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.TRANSIENT_LOCAL,
        )

    def observe_source(self) -> None:
        self.source_messages += 1
        self.last_source_at = time.monotonic()

    def publish_health(self, status: str, *, source: str, detail: str = "") -> None:
        now = time.monotonic()
        source_age_ms = (
            -1
            if self.last_source_at is None
            else int((now - self.last_source_at) * 1000)
        )
        image_age_ms = (
            -1 if self.last_image_at is None else int((now - self.last_image_at) * 1000)
        )
        message = String()
        message.data = json.dumps(
            {
                "status": status,
                "source": source,
                "image_topic": self.ros_topic,
                "timestamp_basis": "host_relay_receive_time_no_camera_capture_timestamp",
                "source_age_ms": source_age_ms,
                "image_age_ms": image_age_ms,
                "source_messages": self.source_messages,
                "frames_published": self.frames_published,
                "detail": detail,
            },
            separators=(",", ":"),
        )
        self.health_publisher.publish(message)

    def image_is_stale(self, frame_timeout: float) -> bool:
        return (
            self.last_image_at is not None
            and time.monotonic() - self.last_image_at > frame_timeout
        )

    def publish(self, frame: np.ndarray, source: str, quality: str) -> None:
        msg = build_image_message(frame, self.frame_id)
        # Go2 payloads used by this tool do not carry capture time.
        msg.header.stamp = self.node.get_clock().now().to_msg()
        try:
            self.publisher.publish(msg)
        except Exception as exc:
            if "context is invalid" in str(exc):
                raise KeyboardInterrupt from exc
            raise
        self.frames_published += 1
        self.last_image_at = time.monotonic()
        self.publish_health("ok", source=source)
        if self.frames_published == 1:
            self.node.get_logger().info(
                "Primera imagen publicada en "
                f"{self.ros_topic} desde {source} ({quality}p, stamp de recepcion)"
            )
        elif self.frames_published % 30 == 0:
            self.node.get_logger().info(
                f"Imagenes publicadas: {self.frames_published} en {self.ros_topic}"
            )

    def close(self) -> None:
        try:
            self.node.destroy_node()
        finally:
            if rclpy.ok():
                try:
                    rclpy.shutdown()
                except Exception:
                    pass


def parse_args(argv: Sequence[str]) -> BridgeArgs:
    parser = argparse.ArgumentParser(
        description=(
            "Bridge directo de diagnostico Go2 a sensor_msgs/msg/Image. "
            f"La ruta canonica de laboratorio es: {CANONICAL_VIDEO_ROUTE}."
        )
    )
    parser.add_argument(
        "--interface", help="Interfaz Ethernet del host, por ejemplo enp2s0."
    )
    parser.add_argument(
        "--domain", type=int, default=0, help="ROS_DOMAIN_ID / DDS domain. Default: 0"
    )
    parser.add_argument(
        "--mode",
        choices=("auto", "ros", "rpc", "dds"),
        default="auto",
        help="auto intenta ROS, luego RPC y luego DDS directo. Default: auto",
    )
    parser.add_argument(
        "--source-topic",
        default=CANONICAL_RELAY_SOURCE_TOPIC,
        help="Topico ROS2 fuente con unitree_go/msg/Go2FrontVideoData. Default: /frontvideostream",
    )
    parser.add_argument(
        "--dds-topic",
        dest="dds_topics",
        action="append",
        default=[],
        help="Topico DDS candidato para Go2FrontVideoData_. Repetible.",
    )
    parser.add_argument(
        "--quality",
        choices=("720", "360", "180"),
        default="360",
        help="Calidad preferida. Default: 360",
    )
    parser.add_argument(
        "--ros-topic",
        default=DIRECT_IMAGE_TOPIC,
        help=(
            "Topico de salida del bridge directo. No usa el topic canonico del relay. "
            f"Default: {DIRECT_IMAGE_TOPIC}"
        ),
    )
    parser.add_argument(
        "--health-topic",
        default="/go2/front_camera/direct_health",
        help="Topico String retenido con salud del bridge directo.",
    )
    parser.add_argument(
        "--frame-id",
        default="",
        help="frame_id opcional; no se inventa calibracion ni TF. Default: vacio",
    )
    parser.add_argument(
        "--max-payload-bytes",
        type=int,
        default=4 * 1024 * 1024,
        help="Limite duro de bytes JPEG por frame. Default: 4194304",
    )
    parser.add_argument(
        "--max-width", type=int, default=1920, help="Ancho JPEG maximo. Default: 1920"
    )
    parser.add_argument(
        "--max-height", type=int, default=1080, help="Alto JPEG maximo. Default: 1080"
    )
    parser.add_argument(
        "--max-frame-pixels",
        type=int,
        default=1920 * 1080,
        help="Limite duro de pixeles JPEG. Default: 2073600",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=15.0,
        help="Timeout maximo para obtener la primera imagen. 0 desactiva timeout. Default: 15",
    )
    parser.add_argument(
        "--frame-timeout",
        type=float,
        default=5.0,
        help="Watchdog tras la primera imagen; reconecta/falla si caduca. Default: 5",
    )
    parser.add_argument(
        "--rpc-timeout",
        type=float,
        default=3.0,
        help="Timeout interno del cliente RPC de video. Default: 3",
    )
    parser.add_argument(
        "--dds-probe-timeout",
        type=float,
        default=4.0,
        help="Timeout por topico DDS candidato. Default: 4",
    )
    parser.add_argument(
        "--dds-reconnect-backoff",
        type=float,
        default=1.0,
        help="Espera entre reconexiones DDS. Default: 1",
    )
    parser.add_argument(
        "--dds-max-reconnects",
        type=int,
        default=3,
        help="Reconexiones DDS maximas despues de un watchdog. Default: 3",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Publica o guarda la primera imagen y termina.",
    )
    parser.add_argument(
        "--snapshot", type=Path, help="Ruta donde guardar una captura JPG/PNG."
    )
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Valida imports y pipeline local sin acceder al robot.",
    )
    ns = parser.parse_args(argv)
    limits = FrameLimits(
        max_payload_bytes=ns.max_payload_bytes,
        max_width=ns.max_width,
        max_height=ns.max_height,
        max_frame_pixels=ns.max_frame_pixels,
    )
    if ns.timeout < 0:
        raise BridgeError("--timeout no puede ser negativo.")
    if ns.frame_timeout <= 0:
        raise BridgeError("--frame-timeout debe ser mayor que cero.")
    if ns.rpc_timeout <= 0 or ns.dds_probe_timeout <= 0:
        raise BridgeError("Los timeouts RPC y DDS deben ser mayores que cero.")
    if ns.dds_reconnect_backoff < 0 or ns.dds_max_reconnects < 0:
        raise BridgeError("Los parametros de reconexion DDS no pueden ser negativos.")
    return BridgeArgs(
        interface=ns.interface,
        domain=ns.domain,
        mode=ns.mode,
        source_topic=ns.source_topic,
        dds_topics=tuple(ns.dds_topics) if ns.dds_topics else DEFAULT_DDS_TOPICS,
        quality=ns.quality,
        ros_topic=ns.ros_topic,
        health_topic=ns.health_topic,
        frame_id=ns.frame_id,
        limits=limits,
        timeout=ns.timeout,
        frame_timeout=ns.frame_timeout,
        rpc_timeout=ns.rpc_timeout,
        dds_probe_timeout=ns.dds_probe_timeout,
        dds_reconnect_backoff=ns.dds_reconnect_backoff,
        dds_max_reconnects=ns.dds_max_reconnects,
        once=ns.once,
        snapshot=ns.snapshot,
        self_test=ns.self_test,
    )


def _is_jpeg_start_of_frame(marker: int) -> bool:
    return marker in {
        0xC0,
        0xC1,
        0xC2,
        0xC3,
        0xC5,
        0xC6,
        0xC7,
        0xC9,
        0xCA,
        0xCB,
        0xCD,
        0xCE,
        0xCF,
    }


def read_jpeg_dimensions(payload: bytes) -> tuple[int, int]:
    if len(payload) < 4 or payload[:2] != b"\xff\xd8":
        raise BridgeError("El payload no tiene una cabecera JPEG valida.")

    cursor = 2
    while cursor < len(payload):
        while cursor < len(payload) and payload[cursor] != 0xFF:
            cursor += 1
        while cursor < len(payload) and payload[cursor] == 0xFF:
            cursor += 1
        if cursor >= len(payload):
            break

        marker = payload[cursor]
        cursor += 1
        if marker in {0x00, 0xD8, 0xD9, 0x01} or 0xD0 <= marker <= 0xD7:
            continue
        if marker == 0xDA:
            break
        if cursor + 1 >= len(payload):
            break

        segment_size = (payload[cursor] << 8) | payload[cursor + 1]
        if segment_size < 2 or segment_size > len(payload) - cursor:
            break
        if _is_jpeg_start_of_frame(marker):
            if segment_size < 8:
                break
            height = (payload[cursor + 3] << 8) | payload[cursor + 4]
            width = (payload[cursor + 5] << 8) | payload[cursor + 6]
            if width > 0 and height > 0:
                return width, height
            break
        cursor += segment_size

    raise BridgeError("No se encontraron dimensiones JPEG validas en el payload.")


def _validate_dimensions(width: int, height: int, limits: FrameLimits) -> None:
    if width > limits.max_width or height > limits.max_height:
        raise BridgeError(
            "Las dimensiones JPEG exceden el limite "
            f"{limits.max_width}x{limits.max_height}: {width}x{height}."
        )
    if width * height > limits.max_frame_pixels:
        raise BridgeError(
            f"El frame JPEG excede {limits.max_frame_pixels} pixeles: {width * height}."
        )


def decode_jpeg(payload: bytes, limits: FrameLimits) -> np.ndarray:
    if len(payload) > limits.max_payload_bytes:
        raise BridgeError(
            f"El payload JPEG excede {limits.max_payload_bytes} bytes: {len(payload)}."
        )
    header_width, header_height = read_jpeg_dimensions(payload)
    _validate_dimensions(header_width, header_height, limits)
    image_data = np.frombuffer(payload, dtype=np.uint8)
    frame = cv2.imdecode(image_data, cv2.IMREAD_COLOR)
    if frame is None:
        raise BridgeError("OpenCV no pudo decodificar el frame JPEG.")
    if frame.ndim != 3 or frame.shape[2] != 3:
        raise BridgeError("OpenCV no devolvio una imagen BGR8 de tres canales.")
    if frame.shape[1] != header_width or frame.shape[0] != header_height:
        raise BridgeError(
            "Las dimensiones decodificadas no coinciden con la cabecera JPEG."
        )
    _validate_dimensions(frame.shape[1], frame.shape[0], limits)
    return frame


def build_image_message(frame: np.ndarray, frame_id: str) -> Image:
    if frame.ndim != 3 or frame.shape[2] != 3:
        raise BridgeError("Solo se pueden publicar imagenes BGR8 de tres canales.")
    frame = np.ascontiguousarray(frame)
    msg = Image()
    msg.header.frame_id = frame_id
    msg.height = int(frame.shape[0])
    msg.width = int(frame.shape[1])
    msg.encoding = "bgr8"
    msg.is_bigendian = 0
    msg.step = int(frame.strides[0])
    msg.data = frame.tobytes()
    return msg


def select_packet_payload(
    packet: object, preferred_quality: str, limits: FrameLimits
) -> tuple[str, bytes]:
    qualities = [preferred_quality] + [
        q for q in ("720", "360", "180") if q != preferred_quality
    ]
    oversized: list[str] = []
    for quality in qualities:
        field_name = QUALITY_FIELDS[quality]
        payload = getattr(packet, field_name, None)
        if payload is not None and len(payload) > 0:
            if len(payload) > limits.max_payload_bytes:
                oversized.append(f"{quality}p={len(payload)}")
                continue
            return quality, bytes(payload)
    if oversized:
        raise BridgeError(
            "Los payloads disponibles exceden --max-payload-bytes: "
            + ", ".join(oversized)
        )
    raise BridgeError(
        "El paquete de video no contiene datos en ninguna calidad disponible."
    )


def save_snapshot(frame: np.ndarray, snapshot_path: Path) -> None:
    snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(snapshot_path), frame):
        raise BridgeError(f"No se pudo guardar la captura en {snapshot_path}.")
    print(f"[PASS] Captura guardada en {snapshot_path}")


def run_ros_topic(publisher: FrontCameraPublisher, args: BridgeArgs) -> bool:
    try:
        from unitree_go.msg import Go2FrontVideoData
    except ImportError as exc:
        raise BridgeError(
            "No se pudo importar unitree_go.msg.Go2FrontVideoData. "
            "Carga source_unitree_go2_env.sh antes del bridge."
        ) from exc

    qos = publisher._sensor_qos()
    received_frames = 0
    callback_error: Exception | None = None

    def callback(packet: Go2FrontVideoData) -> None:
        nonlocal received_frames, callback_error
        try:
            publisher.observe_source()
            quality, payload = select_packet_payload(packet, args.quality, args.limits)
            frame = decode_jpeg(payload, args.limits)
            publisher.publish(frame, f"ros:{args.source_topic}", quality)
            if args.snapshot and received_frames == 0:
                save_snapshot(frame, args.snapshot)
            received_frames += 1
        except Exception as exc:  # pragma: no cover - defensive path
            callback_error = exc

    subscription = publisher.node.create_subscription(
        Go2FrontVideoData,
        args.source_topic,
        callback,
        qos,
    )
    deadline = None if args.timeout <= 0 else time.monotonic() + args.timeout

    try:
        while rclpy.ok():
            rclpy.spin_once(publisher.node, timeout_sec=0.5)

            if callback_error is not None:
                raise BridgeError(
                    f"Error procesando frame ROS2 en {args.source_topic}: {callback_error}"
                ) from callback_error

            if args.once and received_frames > 0:
                return True

            if received_frames > 0 and publisher.image_is_stale(args.frame_timeout):
                publisher.publish_health(
                    "stale",
                    source=f"ros:{args.source_topic}",
                    detail="watchdog sin imagen ROS2 nueva",
                )
                raise BridgeError(
                    f"Watchdog ROS2 sin imagen nueva en {args.source_topic}."
                )

            if deadline is not None and time.monotonic() >= deadline:
                raise BridgeError(
                    f"No se recibio imagen ROS2 en {args.source_topic} dentro del timeout."
                )
    finally:
        publisher.node.destroy_subscription(subscription)


def run_self_test() -> int:
    test_image = np.zeros((240, 320, 3), dtype=np.uint8)
    test_image[:, :, 1] = 180
    ok, encoded = cv2.imencode(".jpg", test_image)
    if not ok:
        raise BridgeError("OpenCV no pudo codificar la imagen de prueba.")
    decoded = decode_jpeg(
        encoded.tobytes(),
        FrameLimits(
            max_payload_bytes=4 * 1024 * 1024,
            max_width=1920,
            max_height=1080,
            max_frame_pixels=1920 * 1080,
        ),
    )
    msg = build_image_message(decoded, "go2_front_camera")
    if msg.width != 320 or msg.height != 240 or msg.encoding != "bgr8":
        raise BridgeError(
            "El mensaje ROS generado en self-test no tiene el formato esperado."
        )
    print("[PASS] Self-test del bridge Go2 completado.")
    return 0


def init_channel_factory(domain: int, interface: str | None) -> None:
    from unitree_sdk2py.core.channel import ChannelFactoryInitialize

    ChannelFactoryInitialize(domain, interface)


def run_rpc(publisher: FrontCameraPublisher, args: BridgeArgs) -> bool:
    from unitree_sdk2py.go2.video.video_client import VideoClient

    init_channel_factory(args.domain, args.interface)
    client = VideoClient()
    client.SetTimeout(args.rpc_timeout)
    client.Init()
    deadline = None if args.timeout <= 0 else time.monotonic() + args.timeout
    last_code = None
    received_frames = 0

    while True:
        code, data = client.GetImageSample()
        if code == 0 and data:
            publisher.observe_source()
            frame = decode_jpeg(bytes(data), args.limits)
            publisher.publish(frame, "rpc", args.quality)
            received_frames += 1
            if args.snapshot:
                save_snapshot(frame, args.snapshot)
            if args.once:
                return True
            continue

        if code != last_code:
            print(f"[INFO] RPC video client devolvio code={code}")
            last_code = code

        if received_frames > 0 and publisher.image_is_stale(args.frame_timeout):
            publisher.publish_health(
                "stale", source="rpc", detail="watchdog sin imagen RPC nueva"
            )
            raise BridgeError("Watchdog RPC sin imagen nueva.")

        if deadline is not None and time.monotonic() >= deadline:
            raise BridgeError(
                "No se recibio imagen por RPC dentro del timeout. "
                "Prueba --mode dds o revisa la red Go2."
            )
        time.sleep(0.25)


def dds_packet_queue(subscriber: object) -> queue.Queue[object]:
    # Keep only the newest payload. Video must not accumulate stale JPEG frames.
    samples: queue.Queue[object] = queue.Queue(maxsize=1)

    def handler(sample: object) -> None:
        try:
            samples.put_nowait(sample)
        except queue.Full:
            try:
                samples.get_nowait()
            except queue.Empty:
                pass
            try:
                samples.put_nowait(sample)
            except queue.Full:
                pass

    subscriber.Init(handler=handler, queueLen=1)
    return samples


def run_dds(publisher: FrontCameraPublisher, args: BridgeArgs) -> bool:
    from unitree_sdk2py.core.channel import ChannelSubscriber
    from unitree_sdk2py.idl.unitree_go.msg.dds_._Go2FrontVideoData_ import (
        Go2FrontVideoData_,
    )

    init_channel_factory(args.domain, args.interface)

    first_frame_deadline = (
        None if args.timeout <= 0 else time.monotonic() + args.timeout
    )
    reconnects = 0
    received_frames = 0

    while reconnects <= args.dds_max_reconnects:
        for topic in args.dds_topics:
            print(f"[INFO] Probando DDS directo en {topic} (intento {reconnects + 1})")
            subscriber = ChannelSubscriber(topic, Go2FrontVideoData_)
            samples = dds_packet_queue(subscriber)
            try:
                while True:
                    if received_frames == 0:
                        if first_frame_deadline is None:
                            wait_timeout = args.dds_probe_timeout
                        else:
                            remaining = first_frame_deadline - time.monotonic()
                            if remaining <= 0:
                                raise BridgeError(
                                    "No se recibio la primera imagen DDS dentro del timeout."
                                )
                            wait_timeout = min(args.dds_probe_timeout, remaining)
                    else:
                        wait_timeout = args.frame_timeout

                    try:
                        packet = samples.get(timeout=wait_timeout)
                    except queue.Empty:
                        if received_frames == 0:
                            print(
                                f"[WARN] Sin frames DDS en {topic} durante {wait_timeout:.1f}s"
                            )
                        else:
                            publisher.publish_health(
                                "stale",
                                source=f"dds:{topic}",
                                detail="watchdog DDS agotado; se reconecta el subscriber",
                            )
                            print(
                                f"[WARN] Watchdog DDS agotado en {topic}; se reconecta"
                            )
                        break

                    publisher.observe_source()
                    quality, payload = select_packet_payload(
                        packet, args.quality, args.limits
                    )
                    frame = decode_jpeg(payload, args.limits)
                    publisher.publish(frame, f"dds:{topic}", quality)
                    received_frames += 1
                    if args.snapshot and received_frames == 1:
                        save_snapshot(frame, args.snapshot)
                    if args.once:
                        return True
            finally:
                subscriber.Close()

        if received_frames == 0 and first_frame_deadline is not None:
            if time.monotonic() >= first_frame_deadline:
                raise BridgeError(
                    "No se recibieron frames en ninguno de los topicos DDS candidatos."
                )
        if reconnects == args.dds_max_reconnects:
            break
        reconnects += 1
        if args.dds_reconnect_backoff:
            time.sleep(args.dds_reconnect_backoff)

    raise BridgeError(
        "DDS no recupero un flujo de video dentro del limite de reconexiones."
    )


def run_bridge(args: BridgeArgs) -> int:
    if args.self_test:
        return run_self_test()

    if args.ros_topic == CANONICAL_RELAY_IMAGE_TOPIC:
        raise BridgeError(
            "El bridge directo no puede publicar en /go2/front_camera/image_raw; "
            "esa salida pertenece al relay canonico. Usa --ros-topic distinto."
        )
    publisher = FrontCameraPublisher(args.ros_topic, args.health_topic, args.frame_id)
    try:
        if args.mode == "ros":
            run_ros_topic(publisher, args)
            return 0
        if args.mode == "rpc":
            run_rpc(publisher, args)
            return 0
        if args.mode == "dds":
            run_dds(publisher, args)
            return 0

        try:
            run_ros_topic(publisher, args)
            return 0
        except BridgeError as ros_error:
            print(f"[WARN] ROS2 video no disponible: {ros_error}")

        try:
            run_rpc(publisher, args)
            return 0
        except BridgeError as rpc_error:
            print(f"[WARN] RPC no disponible: {rpc_error}")

        run_dds(publisher, args)
        return 0
    finally:
        publisher.close()


def main(argv: Sequence[str]) -> int:
    args = parse_args(argv)
    try:
        return run_bridge(args)
    except KeyboardInterrupt:
        print("[INFO] Bridge Go2 detenido por el usuario.")
        return 130
    except BridgeError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
