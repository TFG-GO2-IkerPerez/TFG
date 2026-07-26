from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from intent_parser import CommandAction, HighLevelCommand
from intent_parser.reference_catalog import station_pose


class MockHardwareRuntime:
    def __init__(self, log_path: Path | None = None) -> None:
        self.log_path = log_path
        self.base_state = {
            "x_m": 0.0,
            "y_m": 0.0,
            "heading_deg": 0.0,
            "moving": False,
            "last_nav_goal": None,
            "near_marker_id": None,
        }
        self.arm_state = {"pose": "stowed", "gripper_open": True}
        self.vision_state = {
            "front_snapshots": 0,
            "external_snapshots": 0,
            "last_marker_id": None,
            "last_inspection": None,
        }
        self.execution_log: list[dict[str, object]] = []

    def execute(self, command: HighLevelCommand) -> dict[str, object]:
        timestamp = datetime.now(timezone.utc).isoformat()

        if command.action == CommandAction.MOVE_FORWARD:
            self.base_state["x_m"] += float(command.parameters.get("distance_m", 0.0))
            self.base_state["moving"] = True
        elif command.action == CommandAction.MOVE_BACKWARD:
            self.base_state["x_m"] -= float(command.parameters.get("distance_m", 0.0))
            self.base_state["moving"] = True
        elif command.action == CommandAction.TURN_LEFT:
            self.base_state["heading_deg"] += float(
                command.parameters.get("degrees", 0.0)
            )
            self.base_state["moving"] = True
        elif command.action == CommandAction.TURN_RIGHT:
            self.base_state["heading_deg"] -= float(
                command.parameters.get("degrees", 0.0)
            )
            self.base_state["moving"] = True
        elif command.action == CommandAction.GO_TO_POSE:
            goal = {
                "x_m": float(command.parameters.get("x_m", 0.0)),
                "y_m": float(command.parameters.get("y_m", 0.0)),
                "yaw_deg": float(command.parameters.get("yaw_deg", 0.0)),
            }
            self.base_state["x_m"] = goal["x_m"]
            self.base_state["y_m"] = goal["y_m"]
            self.base_state["heading_deg"] = goal["yaw_deg"]
            self.base_state["moving"] = False
            self.base_state["last_nav_goal"] = goal
        elif command.action == CommandAction.RETURN_HOME:
            home = station_pose("safe_zone")
            self.base_state["x_m"] = home["x_m"]
            self.base_state["y_m"] = home["y_m"]
            self.base_state["heading_deg"] = home["yaw_deg"]
            self.base_state["moving"] = False
            self.base_state["last_nav_goal"] = home
        elif command.action == CommandAction.APPROACH_MARKER:
            marker_id = command.parameters.get("marker_id")
            self.base_state["near_marker_id"] = marker_id
            self.base_state["moving"] = False
            self.vision_state["last_marker_id"] = marker_id
        elif command.action == CommandAction.PATROL_ROUTE:
            self.base_state["moving"] = False
            self.base_state["last_nav_goal"] = {
                "route_name": command.parameters.get("route_name", "inspection")
            }
        elif command.action == CommandAction.PATROL_HAZARDOUS_ZONES:
            self.base_state["moving"] = False
            self.base_state["last_nav_goal"] = {
                "route_name": command.parameters.get("route_name", "hazardous"),
                "dwell_time_s": command.parameters.get("dwell_time_s", 2.0),
            }
            self.vision_state["last_inspection"] = "hazardous_zones_patrol_mock"
        elif command.action == CommandAction.EXPLORE_ENVIRONMENT:
            self.base_state["moving"] = False
            self.base_state["last_nav_goal"] = {
                "route_name": command.parameters.get("route_name", "exploration"),
                "mode": command.parameters.get("mode", "scripted_frontier_mock"),
            }
            self.vision_state["last_inspection"] = "exploration_route_mock"
        elif command.action == CommandAction.GUIDED_DEMO_ROUTE:
            self.base_state["moving"] = False
            self.base_state["last_nav_goal"] = {
                "route_name": command.parameters.get("route_name", "guided_objects"),
                "interactive": True,
            }
            self.vision_state["last_inspection"] = "guided_route_waiting_mock"
        elif command.action == CommandAction.CONTINUE_GUIDED_ROUTE:
            self.base_state["moving"] = False
            self.vision_state["last_inspection"] = "guided_route_continue_mock"
        elif command.action == CommandAction.EMERGENCY_ABORT_TO_SAFE_ZONE:
            safe_zone = station_pose("safe_zone")
            self.base_state.update(
                {
                    "x_m": safe_zone["x_m"],
                    "y_m": safe_zone["y_m"],
                    "heading_deg": safe_zone["yaw_deg"],
                    "moving": False,
                    "last_nav_goal": {"location_name": "safe_zone", **safe_zone},
                }
            )
        elif command.action == CommandAction.GO_TO_CHARGING_STATION:
            charging_station = station_pose("charging_station")
            self.base_state.update(
                {
                    "x_m": charging_station["x_m"],
                    "y_m": charging_station["y_m"],
                    "heading_deg": charging_station["yaw_deg"],
                    "moving": False,
                    "last_nav_goal": {
                        "location_name": "charging_station",
                        **charging_station,
                    },
                }
            )
        elif command.action == CommandAction.STOP:
            self.base_state["moving"] = False
        elif command.action == CommandAction.ARM_READY:
            self.arm_state["pose"] = "ready"
        elif command.action == CommandAction.ARM_STOW:
            self.arm_state["pose"] = "stowed"
        elif command.action == CommandAction.GRIPPER_OPEN:
            self.arm_state["gripper_open"] = True
        elif command.action == CommandAction.GRIPPER_CLOSE:
            self.arm_state["gripper_open"] = False
        elif command.action == CommandAction.INSPECT:
            self.arm_state["pose"] = "inspection"
            self.base_state["moving"] = False
            self.vision_state["last_inspection"] = command.parameters.get(
                "target_name", "front_area"
            )
        elif command.action == CommandAction.INSPECT_MARKER:
            marker_id = command.parameters.get("marker_id")
            self.arm_state["pose"] = "inspection"
            self.base_state["moving"] = False
            self.vision_state["last_marker_id"] = marker_id
            self.vision_state["last_inspection"] = f"marker:{marker_id}"
        elif command.action == CommandAction.INSPECT_HAZARD_ZONE:
            self.arm_state["pose"] = "inspection"
            self.base_state["moving"] = False
            self.base_state["last_nav_goal"] = {
                "location_name": command.parameters.get("location_name", "hazard_dump")
            }
            self.vision_state["last_inspection"] = "hazard_dump_mock"
        elif command.action == CommandAction.FIND_VISUAL_TARGET:
            self.arm_state["pose"] = "inspection"
            self.base_state["moving"] = False
            self.base_state["last_nav_goal"] = {
                "location_name": command.parameters.get("target_name", "yellow_target")
            }
            self.vision_state["last_inspection"] = "visual_target_mock"
            self.vision_state["last_marker_id"] = command.parameters.get(
                "color", "yellow"
            )
        elif command.action == CommandAction.PICK_MARKER_OBJECT:
            marker_id = command.parameters.get("marker_id")
            self.arm_state["pose"] = "pick"
            self.arm_state["gripper_open"] = False
            self.base_state["near_marker_id"] = marker_id
            self.vision_state["last_marker_id"] = marker_id
            self.vision_state["last_inspection"] = f"picked_mock_marker:{marker_id}"
        elif command.action == CommandAction.PUSH_OBJECT:
            self.base_state["moving"] = False
            self.vision_state["last_inspection"] = (
                f"pushed_mock:{command.parameters.get('target_name', 'object')}"
            )
        elif command.action == CommandAction.GRASP_OBJECT:
            self.arm_state["pose"] = "grasp"
            self.arm_state["gripper_open"] = False
            self.arm_state["held_object"] = command.parameters.get("target_name")
            self.vision_state["last_inspection"] = (
                f"grasped_mock:{command.parameters.get('target_name', 'object')}"
            )
        elif command.action == CommandAction.PRESS_BUTTON:
            self.arm_state["pose"] = "press"
            self.vision_state["last_inspection"] = (
                f"pressed_mock:{command.parameters.get('target_name', 'button')}"
            )
        elif command.action == CommandAction.TAKE_SNAPSHOT:
            camera = str(command.parameters.get("camera", "front"))
            if camera == "external":
                self.vision_state["external_snapshots"] += 1
            else:
                self.vision_state["front_snapshots"] += 1
        elif command.action in {CommandAction.REPORT_STATUS, CommandAction.STATUS}:
            self.base_state["moving"] = False

        record = {
            "timestamp": timestamp,
            "action": command.action.value,
            "target": command.target.value,
            "parameters": deepcopy(command.parameters),
            "base_state": deepcopy(self.base_state),
            "arm_state": deepcopy(self.arm_state),
            "vision_state": deepcopy(self.vision_state),
            "adapter_hint": self._adapter_hint(command),
        }
        self.execution_log.append(record)
        self._persist(record)
        return record

    def snapshot(self) -> dict[str, object]:
        return {
            "base_state": deepcopy(self.base_state),
            "arm_state": deepcopy(self.arm_state),
            "vision_state": deepcopy(self.vision_state),
            "executions": deepcopy(self.execution_log[-20:]),
        }

    def _persist(self, record: dict[str, object]) -> None:
        if not self.log_path:
            return
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    def _adapter_hint(self, command: HighLevelCommand) -> str:
        if command.action == CommandAction.GO_TO_POSE:
            return "nav2/NavigateToPose"
        if command.action == CommandAction.RETURN_HOME:
            return "nav2/NavigateToPose(home)"
        if command.action == CommandAction.APPROACH_MARKER:
            return "aruco_pose -> nav2/NavigateToPose"
        if command.action == CommandAction.PATROL_ROUTE:
            return "nav2/NavigateThroughPoses"
        if command.action == CommandAction.PATROL_HAZARDOUS_ZONES:
            return "nav2/sequential_NavigateToPose(hazardous_zones)"
        if command.action == CommandAction.EXPLORE_ENVIRONMENT:
            return "nav2/sequential_NavigateToPose(scripted_exploration)"
        if command.action == CommandAction.GUIDED_DEMO_ROUTE:
            return "nav2/guided_waypoints(wait_for_user_choice)"
        if command.action == CommandAction.CONTINUE_GUIDED_ROUTE:
            return "nav2/guided_waypoints(next)"
        if command.action == CommandAction.EMERGENCY_ABORT_TO_SAFE_ZONE:
            return "nav2/preempt_to_safe_zone"
        if command.action == CommandAction.GO_TO_CHARGING_STATION:
            return "nav2/NavigateToPose(charging_station)"
        if command.action == CommandAction.INSPECT_HAZARD_ZONE:
            return "nav2 + camera/mock_hazard_inspection"
        if command.action == CommandAction.FIND_VISUAL_TARGET:
            return "camera/color_target_mock -> nav2/NavigateToPose"
        if command.action == CommandAction.INSPECT_MARKER:
            return "aruco_pose -> d1_basic_grasp_or_inspect"
        if command.action == CommandAction.PICK_MARKER_OBJECT:
            return "aruco_pose -> moveit/basic_pick_mock"
        if command.action == CommandAction.PUSH_OBJECT:
            return "bounded_contact_mock/object_state_update"
        if command.action == CommandAction.GRASP_OBJECT:
            return "moveit/d1_grasp_mock"
        if command.action == CommandAction.PRESS_BUTTON:
            return "moveit/d1_press_mock"
        if command.action == CommandAction.TAKE_SNAPSHOT:
            return "camera/image_raw -> snapshot"
        if command.target.value == "arm":
            return "moveit/basic_arm_action"
        return "mock_runtime"
