#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import queue
import time
from dataclasses import dataclass


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Probe host-only de observabilidad Go2."
    )
    parser.add_argument("--mode", choices=("ros", "dds"), required=True)
    parser.add_argument(
        "--interface", default=None, help="Interfaz Ethernet del host para DDS directo."
    )
    parser.add_argument("--domain", type=int, default=0)
    parser.add_argument("--timeout", type=float, default=4.0)
    return parser.parse_args()


def probe_ros(timeout_seconds: float) -> int:
    import rclpy
    from nav_msgs.msg import Odometry
    from rclpy.node import Node
    from sensor_msgs.msg import Imu
    from tf2_msgs.msg import TFMessage

    topics = [
        ("/tf", TFMessage),
        ("/tf_static", TFMessage),
        ("/utlidar/robot_odom", Odometry),
        ("/uslam/localization/odom", Odometry),
        ("/utlidar/imu", Imu),
    ]

    rclpy.init(args=None)
    node = Node("go2_observability_probe_ros")
    hits: dict[str, int] = {}
    subscriptions = []

    for topic_name, msg_type in topics:
        hits[topic_name] = 0
        subscriptions.append(
            node.create_subscription(
                msg_type,
                topic_name,
                lambda _msg, name=topic_name: hits.__setitem__(name, hits[name] + 1),
                10,
            )
        )

    deadline = time.monotonic() + timeout_seconds
    while rclpy.ok() and time.monotonic() < deadline:
        rclpy.spin_once(node, timeout_sec=0.2)

    node.destroy_node()
    rclpy.shutdown()

    report = {
        "mode": "ros",
        "timeout": timeout_seconds,
        "topics": {
            topic: {"messages": count, "visible": count > 0}
            for topic, count in hits.items()
        },
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


@dataclass
class DdsProbe:
    label: str
    typename: object
    topics: tuple[str, ...]


def make_queue(subscriber) -> queue.Queue:
    samples: queue.Queue = queue.Queue(maxsize=1)

    def handler(sample) -> None:
        if samples.empty():
            try:
                samples.put_nowait(sample)
            except queue.Full:
                pass

    subscriber.Init(handler=handler, queueLen=1)
    return samples


def probe_dds(interface: str | None, domain: int, timeout_seconds: float) -> int:
    from unitree_sdk2py.core.channel import ChannelFactoryInitialize, ChannelSubscriber
    from unitree_sdk2py.go2.video.video_client import VideoClient
    from unitree_sdk2py.idl.unitree_go.msg.dds_._Go2FrontVideoData_ import (
        Go2FrontVideoData_,
    )
    from unitree_sdk2py.idl.unitree_go.msg.dds_._LowState_ import LowState_
    from unitree_sdk2py.idl.unitree_go.msg.dds_._SportModeState_ import SportModeState_

    ChannelFactoryInitialize(domain, interface)

    probes = [
        DdsProbe(
            label="sport_mode_state",
            typename=SportModeState_,
            topics=(
                "rt/lf/sportmodestate",
                "rt/sportmodestate",
                "/lf/sportmodestate",
                "/sportmodestate",
            ),
        ),
        DdsProbe(
            label="low_state",
            typename=LowState_,
            topics=("rt/lf/lowstate", "rt/lowstate", "/lf/lowstate", "/lowstate"),
        ),
        DdsProbe(
            label="front_video_dds",
            typename=Go2FrontVideoData_,
            topics=("rt/frontvideostream", "/frontvideostream", "frontvideostream"),
        ),
    ]

    report = {
        "mode": "dds",
        "interface": interface,
        "domain": domain,
        "timeout": timeout_seconds,
        "channels": {},
        "video_rpc": {},
    }

    for probe in probes:
        channel_report = {"visible": False, "topic": None, "topics_tried": []}
        for topic_name in probe.topics:
            subscriber = ChannelSubscriber(topic_name, probe.typename)
            sample_queue = make_queue(subscriber)
            try:
                try:
                    sample_queue.get(timeout=timeout_seconds)
                    channel_report["visible"] = True
                    channel_report["topic"] = topic_name
                    channel_report["topics_tried"].append(topic_name)
                    break
                except queue.Empty:
                    channel_report["topics_tried"].append(topic_name)
            finally:
                subscriber.Close()
        report["channels"][probe.label] = channel_report

    client = VideoClient()
    client.SetTimeout(timeout_seconds)
    client.Init()
    code, data = client.GetImageSample()
    report["video_rpc"] = {
        "code": int(code),
        "bytes": len(bytes(data)) if code == 0 and data else 0,
        "visible": bool(code == 0 and data),
    }

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    args = parse_args()
    if args.mode == "ros":
        return probe_ros(args.timeout)
    return probe_dds(args.interface, args.domain, args.timeout)


if __name__ == "__main__":
    raise SystemExit(main())
