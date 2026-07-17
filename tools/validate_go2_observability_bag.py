#!/usr/bin/env python3
"""Validate that a Go2 rosbag contains only contracted read-only evidence."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import yaml


STATE_EVIDENCE_TOPICS = {
    "/lowstate",
    "/lf/lowstate",
    "/sportmodestate",
    "/lf/sportmodestate",
    "/utlidar/imu",
    "/utlidar/lidar_state",
    "/utlidar/robot_odom",
    "/uslam/localization/odom",
}


class BagValidationError(ValueError):
    pass


def _metadata_topics(metadata: dict[str, Any]) -> list[dict[str, Any]]:
    information = metadata.get("rosbag2_bagfile_information")
    if not isinstance(information, dict):
        raise BagValidationError(
            "metadata.yaml no contiene rosbag2_bagfile_information."
        )
    raw_topics = information.get("topics_with_message_count")
    if not isinstance(raw_topics, list):
        raise BagValidationError("metadata.yaml no contiene topics_with_message_count.")

    topics: list[dict[str, Any]] = []
    for raw in raw_topics:
        if not isinstance(raw, dict):
            raise BagValidationError(
                "metadata.yaml contiene una entrada de topic invalida."
            )
        topic_metadata = raw.get("topic_metadata")
        if not isinstance(topic_metadata, dict):
            raise BagValidationError("Falta topic_metadata en metadata.yaml.")
        name = str(topic_metadata.get("name") or "").strip()
        message_type = str(topic_metadata.get("type") or "").strip()
        count = raw.get("message_count")
        if not name.startswith("/") or "/msg/" not in message_type:
            raise BagValidationError(
                f"Topic o tipo invalido en metadata.yaml: {name!r}."
            )
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise BagValidationError(f"message_count invalido para {name}.")
        topics.append({"name": name, "type": message_type, "message_count": count})
    if not topics:
        raise BagValidationError("La rosbag no declara topics.")
    if len({item["name"] for item in topics}) != len(topics):
        raise BagValidationError("La rosbag declara topics duplicados.")
    return topics


def validate_bag(bag_path: Path, contract_path: Path) -> dict[str, Any]:
    metadata_path = bag_path / "metadata.yaml"
    if not bag_path.is_dir() or not metadata_path.is_file():
        raise BagValidationError(f"No existe una rosbag2 valida: {bag_path}.")

    contract = json.loads(contract_path.read_text(encoding="utf-8"))
    readonly = contract.get("observed_read_only_topics")
    expected_types = contract.get("observed_read_only_topic_types")
    control = contract.get("control_candidates_for_bridge")
    if not isinstance(readonly, list) or not isinstance(expected_types, dict):
        raise BagValidationError("El contrato Go2 no define la lista blanca tipada.")
    if set(expected_types) != set(readonly):
        raise BagValidationError("La lista blanca y su mapa de tipos no coinciden.")
    control_topics = set(control) if isinstance(control, list) else set()

    metadata = yaml.safe_load(metadata_path.read_text(encoding="utf-8"))
    if not isinstance(metadata, dict):
        raise BagValidationError("metadata.yaml no es un objeto YAML.")
    topics = _metadata_topics(metadata)
    bag_topics = {str(item["name"]) for item in topics}
    forbidden = sorted(bag_topics & control_topics)
    outside_contract = sorted(bag_topics - set(readonly))
    if forbidden:
        raise BagValidationError(
            "La rosbag contiene topics de control: " + ", ".join(forbidden)
        )
    if outside_contract:
        raise BagValidationError(
            "La rosbag contiene topics fuera de la lista blanca: "
            + ", ".join(outside_contract)
        )

    type_mismatches = [
        f"{item['name']}={item['type']} (esperado {expected_types[item['name']]})"
        for item in topics
        if item["type"] != expected_types[item["name"]]
    ]
    if type_mismatches:
        raise BagValidationError(
            "La rosbag no respeta los tipos contratados: " + "; ".join(type_mismatches)
        )

    active_topics = sorted(
        str(item["name"]) for item in topics if int(item["message_count"]) > 0
    )
    message_count = sum(int(item["message_count"]) for item in topics)
    active_state_topics = sorted(set(active_topics) & STATE_EVIDENCE_TOPICS)
    if message_count <= 0 or not active_state_topics:
        raise BagValidationError(
            "La rosbag no contiene muestras de estado Go2 reutilizables."
        )

    return {
        "schema": "tfg.go2.offline_observability_bag.v1",
        "contract_version": str(contract.get("version") or "unknown"),
        "bag_name": bag_path.name,
        "safe_for_isolated_replay": True,
        "message_count": message_count,
        "topic_count": len(topics),
        "active_topic_count": len(active_topics),
        "active_topics": active_topics,
        "active_state_topics": active_state_topics,
        "zero_message_topics": sorted(
            str(item["name"]) for item in topics if int(item["message_count"]) == 0
        ),
        "boundary": {
            "read_only_topics_only": True,
            "contains_control_topics": False,
            "requires_loopback_replay": True,
            "may_authorize_hardware": False,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("bag", type=Path)
    parser.add_argument("--contract", type=Path, required=True)
    parser.add_argument("--topics-output", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()

    try:
        report = validate_bag(args.bag.expanduser().resolve(), args.contract.resolve())
    except (BagValidationError, OSError, json.JSONDecodeError, yaml.YAMLError) as exc:
        print(f"[FAIL] {exc}")
        return 1

    if args.topics_output is not None:
        args.topics_output.parent.mkdir(parents=True, exist_ok=True)
        args.topics_output.write_text(
            "\n".join(report["active_topics"]) + "\n", encoding="utf-8"
        )
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
