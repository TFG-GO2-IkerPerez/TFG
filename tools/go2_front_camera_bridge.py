#!/usr/bin/env python3
from __future__ import annotations

import argparse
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
    frame_id: str
    timeout: float
    rpc_timeout: float
    dds_probe_timeout: float
    once: bool
    snapshot: Path | None
    self_test: bool


class FrontCameraPublisher:
    def __init__(self, ros_topic: str, frame_id: str) -> None:
        rclpy.init(args=None)
        self.node = Node("go2_front_camera_bridge")
        self.publisher = self.node.create_publisher(Image, ros_topic, 10)
        self.frame_id = frame_id
        self.ros_topic = ros_topic
        self.frames_published = 0

    def publish(self, frame: np.ndarray, source: str, quality: str) -> None:
        msg = build_image_message(frame, self.frame_id)
        msg.header.stamp = self.node.get_clock().now().to_msg()
        try:
            self.publisher.publish(msg)
        except Exception as exc:
            if "context is invalid" in str(exc):
                raise KeyboardInterrupt from exc
            raise
        self.frames_published += 1
        if self.frames_published == 1:
            self.node.get_logger().info(
                f"Primera imagen publicada en {self.ros_topic} desde {source} ({quality}p)"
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
        description="Bridge host-only de la camara frontal Go2 a sensor_msgs/msg/Image."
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
        default="/frontvideostream",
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
        default="/go2/front_camera/image_raw",
        help="Topico ROS2 local donde se publica la imagen. Default: /go2/front_camera/image_raw",
    )
    parser.add_argument(
        "--frame-id",
        default="go2_front_camera",
        help="frame_id del mensaje ROS. Default: go2_front_camera",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=15.0,
        help="Timeout maximo para obtener la primera imagen. 0 desactiva timeout. Default: 15",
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
    return BridgeArgs(
        interface=ns.interface,
        domain=ns.domain,
        mode=ns.mode,
        source_topic=ns.source_topic,
        dds_topics=tuple(ns.dds_topics) if ns.dds_topics else DEFAULT_DDS_TOPICS,
        quality=ns.quality,
        ros_topic=ns.ros_topic,
        frame_id=ns.frame_id,
        timeout=ns.timeout,
        rpc_timeout=ns.rpc_timeout,
        dds_probe_timeout=ns.dds_probe_timeout,
        once=ns.once,
        snapshot=ns.snapshot,
        self_test=ns.self_test,
    )


def decode_jpeg(payload: bytes) -> np.ndarray:
    image_data = np.frombuffer(payload, dtype=np.uint8)
    frame = cv2.imdecode(image_data, cv2.IMREAD_COLOR)
    if frame is None:
        raise BridgeError("OpenCV no pudo decodificar el frame JPEG.")
    return frame


def build_image_message(frame: np.ndarray, frame_id: str) -> Image:
    msg = Image()
    msg.header.frame_id = frame_id
    msg.height = int(frame.shape[0])
    msg.width = int(frame.shape[1])
    msg.encoding = "bgr8"
    msg.is_bigendian = 0
    msg.step = int(frame.shape[1] * frame.shape[2])
    msg.data = frame.tobytes()
    return msg


def select_packet_payload(
    packet: object, preferred_quality: str
) -> tuple[str, bytes]:
    qualities = [preferred_quality] + [
        q for q in ("720", "360", "180") if q != preferred_quality
    ]
    for quality in qualities:
        field_name = QUALITY_FIELDS[quality]
        payload = getattr(packet, field_name, None)
        if payload is not None and len(payload) > 0:
            return quality, bytes(payload)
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

    qos = QoSProfile(
        history=HistoryPolicy.KEEP_LAST,
        depth=1,
        reliability=ReliabilityPolicy.RELIABLE,
        durability=DurabilityPolicy.VOLATILE,
    )
    received_frames = 0
    callback_error: Exception | None = None

    def callback(packet: Go2FrontVideoData) -> None:
        nonlocal received_frames, callback_error
        try:
            quality, payload = select_packet_payload(packet, args.quality)
            frame = decode_jpeg(payload)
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
    decoded = decode_jpeg(encoded.tobytes())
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

    while True:
        code, data = client.GetImageSample()
        if code == 0 and data:
            frame = decode_jpeg(bytes(data))
            publisher.publish(frame, "rpc", args.quality)
            if args.snapshot:
                save_snapshot(frame, args.snapshot)
            if args.once:
                return True
            continue

        if code != last_code:
            print(f"[INFO] RPC video client devolvio code={code}")
            last_code = code

        if deadline is not None and time.monotonic() >= deadline:
            raise BridgeError(
                "No se recibio imagen por RPC dentro del timeout. "
                "Prueba --mode dds o revisa la red Go2."
            )
        time.sleep(0.25)


def dds_packet_queue(subscriber: object) -> queue.Queue[object]:
    samples: queue.Queue[object] = queue.Queue(maxsize=4)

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

    for topic in args.dds_topics:
        print(f"[INFO] Probando DDS directo en {topic}")
        subscriber = ChannelSubscriber(topic, Go2FrontVideoData_)
        samples = dds_packet_queue(subscriber)
        try:
            try:
                packet = samples.get(timeout=args.dds_probe_timeout)
            except queue.Empty:
                print(
                    f"[WARN] Sin frames DDS en {topic} durante {args.dds_probe_timeout}s"
                )
                continue

            quality, payload = select_packet_payload(packet, args.quality)
            frame = decode_jpeg(payload)
            publisher.publish(frame, f"dds:{topic}", quality)
            if args.snapshot:
                save_snapshot(frame, args.snapshot)
            if args.once:
                return True

            while True:
                packet = samples.get()
                quality, payload = select_packet_payload(packet, args.quality)
                frame = decode_jpeg(payload)
                publisher.publish(frame, f"dds:{topic}", quality)
        finally:
            subscriber.Close()

    raise BridgeError(
        "No se recibieron frames en ninguno de los topicos DDS candidatos."
    )


def run_bridge(args: BridgeArgs) -> int:
    if args.self_test:
        return run_self_test()

    publisher = FrontCameraPublisher(args.ros_topic, args.frame_id)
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
