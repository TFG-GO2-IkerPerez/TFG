from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Sequence

try:  # pragma: no cover - ROS integration only
    import rclpy
    from geometry_msgs.msg import PoseStamped
    from nav2_msgs.action import NavigateToPose
    from nav_msgs.msg import OccupancyGrid
    from rclpy.action import ActionClient
    from rclpy.node import Node
except ImportError:  # pragma: no cover - allows local unit tests without ROS
    rclpy = None
    PoseStamped = object  # type: ignore[assignment]
    NavigateToPose = object  # type: ignore[assignment]
    OccupancyGrid = object  # type: ignore[assignment]
    ActionClient = object  # type: ignore[assignment]
    Node = object  # type: ignore[assignment]


@dataclass(frozen=True)
class Frontier:
    centroid_x_m: float
    centroid_y_m: float
    cell_count: int


def _neighbors(index: int, *, width: int, height: int) -> Iterable[int]:
    row, col = divmod(index, width)
    for d_row, d_col in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        n_row = row + d_row
        n_col = col + d_col
        if 0 <= n_row < height and 0 <= n_col < width:
            yield n_row * width + n_col


def find_frontiers(
    cells: Sequence[int],
    *,
    width: int,
    height: int,
    resolution_m: float,
    origin_x_m: float,
    origin_y_m: float,
    min_cells: int = 3,
) -> list[Frontier]:
    """Return frontier clusters between known free cells and unknown cells.

    OccupancyGrid convention is used: -1 unknown, 0 free, >0 occupied.
    """

    if width <= 0 or height <= 0:
        raise ValueError("width and height must be positive")
    if len(cells) != width * height:
        raise ValueError("cell array length does not match map dimensions")

    frontier_cells = {
        index
        for index, value in enumerate(cells)
        if value == 0
        and any(
            cells[n_index] == -1
            for n_index in _neighbors(index, width=width, height=height)
        )
    }
    clusters: list[list[int]] = []
    while frontier_cells:
        seed = frontier_cells.pop()
        cluster = [seed]
        stack = [seed]
        while stack:
            current = stack.pop()
            for n_index in _neighbors(current, width=width, height=height):
                if n_index in frontier_cells:
                    frontier_cells.remove(n_index)
                    cluster.append(n_index)
                    stack.append(n_index)
        if len(cluster) >= min_cells:
            clusters.append(cluster)

    frontiers: list[Frontier] = []
    for cluster in clusters:
        xs: list[float] = []
        ys: list[float] = []
        for index in cluster:
            row, col = divmod(index, width)
            xs.append(origin_x_m + (col + 0.5) * resolution_m)
            ys.append(origin_y_m + (row + 0.5) * resolution_m)
        frontiers.append(
            Frontier(
                centroid_x_m=sum(xs) / len(xs),
                centroid_y_m=sum(ys) / len(ys),
                cell_count=len(cluster),
            )
        )
    return sorted(frontiers, key=lambda item: item.cell_count, reverse=True)


def choose_frontier(
    frontiers: Sequence[Frontier], *, robot_x_m: float, robot_y_m: float
) -> Frontier | None:
    if not frontiers:
        return None
    return min(
        frontiers,
        key=lambda frontier: (
            math.hypot(
                frontier.centroid_x_m - robot_x_m, frontier.centroid_y_m - robot_y_m
            )
            / max(frontier.cell_count, 1)
        ),
    )


class ActiveExplorationNode(Node):  # pragma: no cover - exercised in ROS only
    def __init__(self) -> None:
        super().__init__("active_exploration_node")
        self.robot_x_m = 0.0
        self.robot_y_m = 0.0
        self.goal_in_flight = False
        self.min_frontier_cells = int(
            self.declare_parameter("min_frontier_cells", 5).value
        )
        self.map_sub = self.create_subscription(OccupancyGrid, "/map", self._on_map, 10)
        self.nav_client = ActionClient(self, NavigateToPose, "/navigate_to_pose")

    def _on_map(self, msg: OccupancyGrid) -> None:
        if self.goal_in_flight:
            return
        frontiers = find_frontiers(
            list(msg.data),
            width=msg.info.width,
            height=msg.info.height,
            resolution_m=msg.info.resolution,
            origin_x_m=msg.info.origin.position.x,
            origin_y_m=msg.info.origin.position.y,
            min_cells=self.min_frontier_cells,
        )
        target = choose_frontier(
            frontiers, robot_x_m=self.robot_x_m, robot_y_m=self.robot_y_m
        )
        if target is None:
            self.get_logger().info("No hay fronteras suficientes para explorar.")
            return
        if not self.nav_client.wait_for_server(timeout_sec=0.2):
            self.get_logger().warn("Nav2 no esta disponible para exploracion activa.")
            return

        goal = NavigateToPose.Goal()
        goal.pose = PoseStamped()
        goal.pose.header.frame_id = "map"
        goal.pose.header.stamp = self.get_clock().now().to_msg()
        goal.pose.pose.position.x = target.centroid_x_m
        goal.pose.pose.position.y = target.centroid_y_m
        goal.pose.pose.orientation.w = 1.0
        self.goal_in_flight = True
        future = self.nav_client.send_goal_async(goal)
        future.add_done_callback(lambda _: setattr(self, "goal_in_flight", False))
        self.get_logger().info(
            f"Frontier enviada a Nav2: ({target.centroid_x_m:.2f}, {target.centroid_y_m:.2f})"
        )


def main() -> None:  # pragma: no cover - ROS integration only
    if rclpy is None:
        raise RuntimeError("rclpy no esta disponible; ejecuta dentro del entorno ROS2.")
    rclpy.init()
    node = ActiveExplorationNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
