from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import yaml


REPO_ROOT = Path(__file__).resolve().parents[1]
VALIDATOR = REPO_ROOT / "tools" / "validate_go2_observability_bag.py"
CONTRACT = REPO_ROOT / "config" / "lab" / "go2_real_adapter_contract.json"
REPLAY = REPO_ROOT / "scripts" / "replay_go2_observability_offline.sh"


def _bag(tmp_path: Path, *topics: tuple[str, str, int]) -> Path:
    bag = tmp_path / "bag"
    bag.mkdir()
    metadata = {
        "rosbag2_bagfile_information": {
            "topics_with_message_count": [
                {
                    "topic_metadata": {"name": name, "type": message_type},
                    "message_count": count,
                }
                for name, message_type, count in topics
            ]
        }
    }
    (bag / "metadata.yaml").write_text(
        yaml.safe_dump(metadata, sort_keys=False), encoding="utf-8"
    )
    return bag


def _validate(bag: Path, tmp_path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(VALIDATOR),
            str(bag),
            "--contract",
            str(CONTRACT),
            "--topics-output",
            str(tmp_path / "topics.txt"),
        ],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )


def test_read_only_go2_bag_is_accepted_with_active_topics_only(tmp_path: Path) -> None:
    bag = _bag(
        tmp_path,
        ("/lf/lowstate", "unitree_go/msg/LowState", 20),
        ("/utlidar/lidar_state", "unitree_go/msg/LidarState", 5),
        ("/utlidar/robot_odom", "nav_msgs/msg/Odometry", 0),
    )

    result = _validate(bag, tmp_path)

    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert report["safe_for_isolated_replay"] is True
    assert report["active_topics"] == ["/lf/lowstate", "/utlidar/lidar_state"]
    assert report["zero_message_topics"] == ["/utlidar/robot_odom"]
    assert (tmp_path / "topics.txt").read_text(encoding="utf-8") == (
        "/lf/lowstate\n/utlidar/lidar_state\n"
    )


def test_go2_bag_with_control_topic_is_rejected(tmp_path: Path) -> None:
    bag = _bag(
        tmp_path,
        ("/lf/lowstate", "unitree_go/msg/LowState", 20),
        ("/tfg/go2/high_level_command", "std_msgs/msg/String", 1),
    )

    result = _validate(bag, tmp_path)

    assert result.returncode == 1
    assert "contiene topics de control" in result.stdout
    assert not (tmp_path / "topics.txt").exists()


def test_go2_bag_with_unexpected_message_type_is_rejected(tmp_path: Path) -> None:
    bag = _bag(
        tmp_path,
        ("/lf/lowstate", "std_msgs/msg/String", 20),
    )

    result = _validate(bag, tmp_path)

    assert result.returncode == 1
    assert "no respeta los tipos contratados" in result.stdout


def test_offline_replay_script_forces_loopback_and_non_actuating_environment() -> None:
    source = REPLAY.read_text(encoding="utf-8")

    assert "unset CYCLONEDDS_URI" in source
    assert "export ROS_LOCALHOST_ONLY=1" in source
    assert "10#$domain_id < 1" in source
    assert "TFG_GO2_ALLOW_SUPERVISED_PUBLISH" in source
    assert "TFG_GO2_BRIDGE_ARMED" in source
    assert "validate_go2_observability_bag.py" in source
    assert 'exec ros2 bag play "${play_args[@]}"' in source
