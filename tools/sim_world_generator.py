from __future__ import annotations

import argparse
import importlib.util
import json
import math
import sys
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable
from xml.etree import ElementTree as ET

REPO_ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = (
    REPO_ROOT / "ros2_ws" / "src" / "mocks" / "mock_hw" / "mock_hw" / "sim_catalog.py"
)
spec = importlib.util.spec_from_file_location("tfg_sim_catalog", CATALOG_PATH)
if spec is None or spec.loader is None:
    raise RuntimeError(f"No se pudo cargar catalogo semantico: {CATALOG_PATH}")
sim_catalog = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sim_catalog)

GEOFENCE_BOUNDS = sim_catalog.GEOFENCE_BOUNDS
INTERACTABLE_OBJECTS = sim_catalog.INTERACTABLE_OBJECTS
SEMANTIC_OBSTACLES = sim_catalog.SEMANTIC_OBSTACLES
SCENARIOS = sim_catalog.SCENARIOS
STATIONS = sim_catalog.STATIONS
scenario_visual_catalog = sim_catalog.scenario_visual_catalog

OBJECT_ENTITY_PREFIX = "tfg_object_"


@dataclass(frozen=True)
class OccupancyRect:
    x_m: float
    y_m: float
    sx_m: float
    sy_m: float


class WorldElementFactory(ABC):
    @abstractmethod
    def append_to(self, model: ET.Element) -> None:
        """Append this element to an SDF model."""

    def occupancy_rectangles(self) -> Iterable[OccupancyRect]:
        return ()


class StationFactory(WorldElementFactory):
    DIGIT_SEGMENTS = {
        "0": "abcdef",
        "1": "bc",
        "2": "abdeg",
        "3": "abcdg",
        "4": "bcfg",
        "5": "acdfg",
        "6": "acdefg",
        "7": "abc",
        "8": "abcdefg",
        "9": "abcdfg",
    }

    def __init__(self, name: str, station: dict[str, object]) -> None:
        self.name = name
        self.station = station

    def append_to(self, model: ET.Element) -> None:
        link = ET.SubElement(model, "link", {"name": self.name})
        yaw = float(self.station.get("yaw_deg", 0.0)) * 3.141592653589793 / 180.0
        ET.SubElement(link, "pose").text = (
            f"{self.station['x_m']} {self.station['y_m']} 0 0 0 {yaw:.6f}"
        )
        zone_type = str(self.station.get("zone_type", "station"))
        self._add_zone_decal(link, zone_type)
        marker_id = self.station.get("marker_id")
        if marker_id is not None:
            self._add_public_marker(link, str(marker_id))

        fixture = self._fixture()
        if fixture is None:
            return
        self._add_fixture_collision(link, fixture)
        if zone_type == "inspection":
            self._add_box(
                link,
                "inspection_mast",
                self._fixture_pose(z_m=0.27),
                "0.09 0.09 0.50",
            )
            self._add_colored_box(
                link,
                "aruco_border",
                self._fixture_pose(z_m=0.52, pitch=1.570796),
                "0.46 0.035 0.46",
                (0.96, 0.96, 0.96),
            )
            self._add_colored_box(
                link,
                "aruco_marker",
                self._fixture_pose(x_m=-0.020, z_m=0.52, pitch=1.570796),
                "0.20 0.042 0.20",
                (0.04, 0.04, 0.05),
            )
        elif zone_type == "pickup":
            self._add_cylinder(
                link,
                "pickup_pedestal",
                radius=0.11,
                height=0.22,
                x_m=self._fixture_x(),
                y_m=self._fixture_y(),
            )
            self._add_colored_cylinder(
                link,
                "pickup_tray",
                self._fixture_pose(z_m=0.24),
                radius=0.23,
                height=0.04,
                color=self._station_color(),
            )
            self._add_colored_box(
                link,
                "sample_box",
                self._fixture_pose(z_m=0.285),
                "0.20 0.16 0.05",
                (0.82, 0.86, 0.88),
            )
            self._add_colored_cylinder(
                link,
                "sample_vial",
                self._fixture_pose(z_m=0.36),
                radius=0.045,
                height=0.14,
                color=(0.72, 0.92, 0.96),
            )
            self._add_colored_cylinder(
                link,
                "sample_vial_cap",
                self._fixture_pose(z_m=0.445),
                radius=0.052,
                height=0.03,
                color=(0.10, 0.34, 0.52),
            )
            self._add_colored_box(
                link,
                "sample_vial_label",
                self._fixture_pose(y_m=-0.046, z_m=0.365),
                "0.055 0.008 0.050",
                (0.96, 0.96, 0.94),
            )
        elif zone_type == "charging":
            self._add_box(
                link,
                "charger_body",
                self._fixture_pose(z_m=0.22),
                "0.14 0.34 0.44",
            )
            self._add_colored_box(
                link,
                "charger_face",
                self._fixture_pose(x_m=-0.075, z_m=0.25),
                "0.015 0.22 0.25",
                (0.05, 0.07, 0.09),
            )
            self._add_colored_box(
                link,
                "charger_contacts",
                self._fixture_pose(x_m=-0.087, z_m=0.15),
                "0.018 0.12 0.05",
                (0.95, 0.78, 0.12),
            )
        elif zone_type == "hazard":
            self._add_box(
                link,
                "hazard_container",
                self._fixture_pose(z_m=0.18, yaw=0.2),
                "0.34 0.24 0.3",
            )
            self._add_colored_box(
                link,
                "hazard_lid",
                self._fixture_pose(z_m=0.35, yaw=0.2),
                "0.37 0.27 0.045",
                (0.15, 0.15, 0.17),
            )
            self._add_colored_box(
                link,
                "hazard_stripe",
                self._fixture_pose(x_m=-0.18, y_m=0.125, z_m=0.18, yaw=0.2),
                "0.18 0.012 0.18",
                (1.0, 0.78, 0.04),
            )
        elif zone_type == "obstacle_course":
            self._add_box(
                link,
                "course_bar_left",
                self._fixture_pose(x_m=-0.18, z_m=0.10),
                "0.10 0.34 0.20",
            )
            self._add_box(
                link,
                "course_bar_right",
                self._fixture_pose(x_m=0.18, z_m=0.10),
                "0.10 0.34 0.20",
            )
            self._add_colored_box(
                link,
                "course_gate",
                self._fixture_pose(z_m=0.24),
                "0.46 0.06 0.08",
                (0.96, 0.96, 0.96),
            )
        elif zone_type == "known_checkpoint":
            self._add_cylinder(
                link,
                "checkpoint_post",
                radius=0.055,
                height=0.42,
                x_m=self._fixture_x(),
                y_m=self._fixture_y(),
            )
            self._add_colored_box(
                link,
                "checkpoint_flag",
                self._fixture_pose(z_m=0.42),
                "0.28 0.035 0.16",
                (0.96, 0.96, 0.96),
            )
        elif zone_type == "visual_target":
            self._add_cylinder(
                link,
                "target_stand",
                radius=0.055,
                height=0.30,
                x_m=self._fixture_x(),
                y_m=self._fixture_y(),
            )
            self._add_colored_cylinder(
                link,
                "yellow_target_disc",
                self._fixture_pose(z_m=0.36),
                radius=0.16,
                height=0.035,
                color=(1.0, 0.88, 0.02),
            )

    def occupancy_rectangles(self) -> Iterable[OccupancyRect]:
        fixture = self._fixture()
        if fixture is None:
            return ()
        yaw = math.radians(float(self.station.get("yaw_deg", 0.0)))
        cos_yaw = math.cos(yaw)
        sin_yaw = math.sin(yaw)
        offset_x = float(fixture["offset_x_m"])
        offset_y = float(fixture["offset_y_m"])
        sx = float(fixture["sx"])
        sy = float(fixture["sy"])
        return (
            OccupancyRect(
                x_m=float(self.station["x_m"])
                + cos_yaw * offset_x
                - sin_yaw * offset_y,
                y_m=float(self.station["y_m"])
                + sin_yaw * offset_x
                + cos_yaw * offset_y,
                sx_m=abs(cos_yaw) * sx + abs(sin_yaw) * sy,
                sy_m=abs(sin_yaw) * sx + abs(cos_yaw) * sy,
            ),
        )

    def _fixture(self) -> dict[str, object] | None:
        fixture = self.station.get("fixture")
        return fixture if isinstance(fixture, dict) else None

    def _fixture_x(self) -> float:
        fixture = self._fixture()
        return float(fixture["offset_x_m"]) if fixture is not None else 0.0

    def _fixture_y(self) -> float:
        fixture = self._fixture()
        return float(fixture["offset_y_m"]) if fixture is not None else 0.0

    def _fixture_pose(
        self,
        *,
        x_m: float = 0.0,
        y_m: float = 0.0,
        z_m: float = 0.0,
        roll: float = 0.0,
        pitch: float = 0.0,
        yaw: float = 0.0,
    ) -> str:
        return (
            f"{self._fixture_x() + x_m:.3f} {self._fixture_y() + y_m:.3f} "
            f"{z_m:.3f} {roll:.6f} {pitch:.6f} {yaw:.6f}"
        )

    def _add_fixture_collision(
        self, link: ET.Element, fixture: dict[str, object]
    ) -> None:
        sx = float(fixture["sx"])
        sy = float(fixture["sy"])
        height = float(fixture["height_m"])
        collision = ET.SubElement(link, "collision", {"name": "physical_fixture"})
        ET.SubElement(collision, "pose").text = self._fixture_pose(z_m=height / 2)
        geometry = ET.SubElement(collision, "geometry")
        box = ET.SubElement(geometry, "box")
        ET.SubElement(box, "size").text = f"{sx:.3f} {sy:.3f} {height:.3f}"

    def _add_zone_decal(self, link: ET.Element, zone_type: str) -> None:
        radius = 0.42 if zone_type == "safe" else 0.36
        self._add_colored_cylinder(
            link,
            "zone_floor_decal",
            "0 0 0.006 0 0 0",
            radius=radius,
            height=0.012,
            color=self._station_color(),
        )
        self._add_colored_cylinder(
            link,
            "zone_floor_center",
            "0 0 0.013 0 0 0",
            radius=max(radius - 0.055, 0.1),
            height=0.004,
            color=(0.88, 0.90, 0.92),
        )

    def _add_public_marker(self, link: ET.Element, marker_id: str) -> None:
        self._add_colored_box(
            link,
            f"marker_{marker_id}_border",
            "0 0 0.019 0 0 0",
            "0.48 0.34 0.008",
            (0.04, 0.05, 0.06),
        )
        self._add_colored_box(
            link,
            f"marker_{marker_id}_plate",
            "0 0 0.025 0 0 0",
            "0.44 0.30 0.008",
            (0.96, 0.97, 0.98),
        )
        for index, (corner_x, corner_y) in enumerate(
            ((-0.18, -0.11), (-0.18, 0.11), (0.18, -0.11), (0.18, 0.11)),
            start=1,
        ):
            self._add_colored_box(
                link,
                f"marker_{marker_id}_corner_{index}",
                f"{corner_x:.3f} {corner_y:.3f} 0.032 0 0 0",
                "0.045 0.045 0.006",
                (0.04, 0.05, 0.06),
            )

        digit_spacing = 0.135
        first_x = -digit_spacing * (len(marker_id) - 1) / 2
        horizontal = {
            "a": (0.0, 0.080, 0.075, 0.018),
            "d": (0.0, -0.080, 0.075, 0.018),
            "g": (0.0, 0.0, 0.075, 0.018),
        }
        vertical = {
            "b": (0.045, 0.040, 0.018, 0.070),
            "c": (0.045, -0.040, 0.018, 0.070),
            "e": (-0.045, -0.040, 0.018, 0.070),
            "f": (-0.045, 0.040, 0.018, 0.070),
        }
        segment_geometry = {**horizontal, **vertical}
        for digit_index, digit in enumerate(marker_id):
            digit_x = first_x + digit_index * digit_spacing
            for segment in self.DIGIT_SEGMENTS[digit]:
                dx, dy, sx, sy = segment_geometry[segment]
                self._add_colored_box(
                    link,
                    f"marker_{marker_id}_digit_{digit_index}_{segment}",
                    f"{digit_x + dx:.3f} {dy:.3f} 0.033 0 0 0",
                    f"{sx:.3f} {sy:.3f} 0.008",
                    (0.04, 0.05, 0.06),
                )

    def _station_color(self) -> tuple[float, float, float]:
        color = self.station.get("color", (0.5, 0.5, 0.5))
        return tuple(float(component) for component in color[:3])  # type: ignore[index]

    def _add_cylinder(
        self,
        link: ET.Element,
        name: str,
        *,
        radius: float,
        height: float,
        x_m: float = 0.0,
        y_m: float = 0.0,
    ) -> None:
        visual = ET.SubElement(link, "visual", {"name": name})
        ET.SubElement(visual, "pose").text = (
            f"{x_m:.3f} {y_m:.3f} {height / 2:.3f} 0 0 0"
        )
        geometry = ET.SubElement(visual, "geometry")
        cylinder = ET.SubElement(geometry, "cylinder")
        ET.SubElement(cylinder, "radius").text = f"{radius:.3f}"
        ET.SubElement(cylinder, "length").text = f"{height:.3f}"
        self._add_material(visual, self._station_color())

    def _add_box(self, link: ET.Element, name: str, pose: str, size: str) -> None:
        self._add_colored_box(link, name, pose, size, self._station_color())

    def _add_colored_box(
        self,
        link: ET.Element,
        name: str,
        pose: str,
        size: str,
        color: tuple[float, float, float],
    ) -> None:
        visual = ET.SubElement(link, "visual", {"name": name})
        ET.SubElement(visual, "pose").text = pose
        geometry = ET.SubElement(visual, "geometry")
        box = ET.SubElement(geometry, "box")
        ET.SubElement(box, "size").text = size
        self._add_material(visual, color)

    def _add_colored_cylinder(
        self,
        link: ET.Element,
        name: str,
        pose: str,
        *,
        radius: float,
        height: float,
        color: tuple[float, float, float],
    ) -> None:
        visual = ET.SubElement(link, "visual", {"name": name})
        ET.SubElement(visual, "pose").text = pose
        geometry = ET.SubElement(visual, "geometry")
        cylinder = ET.SubElement(geometry, "cylinder")
        ET.SubElement(cylinder, "radius").text = f"{radius:.3f}"
        ET.SubElement(cylinder, "length").text = f"{height:.3f}"
        self._add_material(visual, color)

    @staticmethod
    def _add_material(visual: ET.Element, color: tuple[float, float, float]) -> None:
        r, g, b = color
        material = ET.SubElement(visual, "material")
        ET.SubElement(material, "ambient").text = f"{r:.3f} {g:.3f} {b:.3f} 1"
        ET.SubElement(material, "diffuse").text = f"{r:.3f} {g:.3f} {b:.3f} 1"


class InteractableObjectFactory(WorldElementFactory):
    def __init__(self, name: str, item: dict[str, object]) -> None:
        self.name = name
        self.item = item

    def append_to(self, model: ET.Element) -> None:
        link = ET.SubElement(model, "link", {"name": f"interactable_{self.name}"})
        yaw = float(self.item.get("yaw_deg", 0.0)) * 3.141592653589793 / 180.0
        ET.SubElement(link, "pose").text = (
            f"{self.item['x_m']} {self.item['y_m']} 0 0 0 {yaw:.6f}"
        )
        sx, sy, sz = (float(value) for value in self.item["collision"])  # type: ignore[index]
        collision = ET.SubElement(link, "collision", {"name": "collision"})
        ET.SubElement(collision, "pose").text = f"0 0 {sz / 2:.3f} 0 0 0"
        geometry = ET.SubElement(collision, "geometry")
        box = ET.SubElement(geometry, "box")
        ET.SubElement(box, "size").text = f"{sx:.3f} {sy:.3f} {sz:.3f}"
        object_class = str(self.item["object_class"])
        color = tuple(float(value) for value in self.item["color"])  # type: ignore[arg-type]
        if object_class == "bottle":
            self._add_cylinder(link, "body", (0.0, 0.0, 0.1), 0.055, 0.18, color)
            self._add_sphere(link, "shoulder", (0.0, 0.0, 0.185), 0.055, color)
            self._add_cylinder(
                link, "label_band", (0.0, 0.0, 0.13), 0.058, 0.035, (0.94, 0.94, 0.91)
            )
            self._add_cylinder(link, "neck", (0.0, 0.0, 0.225), 0.025, 0.08, color)
            self._add_cylinder(
                link, "cap", (0.0, 0.0, 0.274), 0.03, 0.024, (0.02, 0.22, 0.08)
            )
        elif object_class == "ball":
            self._add_sphere(link, "ball", (0.0, 0.0, 0.1), 0.1, color)
            self._add_cylinder(
                link, "equator_seam", (0.0, 0.0, 0.1), 0.102, 0.012, (0.18, 0.10, 0.04)
            )
        elif object_class == "box":
            self._add_box(link, "body", (0.0, 0.0, 0.105), (0.22, 0.18, 0.19), color)
            self._add_box(
                link,
                "lid",
                (0.0, 0.0, 0.212),
                (0.23, 0.19, 0.024),
                (0.16, 0.48, 0.95),
            )
            self._add_box(
                link,
                "packing_tape",
                (0.0, 0.0, 0.226),
                (0.07, 0.195, 0.008),
                (0.92, 0.74, 0.18),
            )
            self._add_box(
                link,
                "shipping_label",
                (0.112, 0.0, 0.13),
                (0.008, 0.09, 0.07),
                (0.96, 0.96, 0.94),
            )
        elif object_class == "button":
            # The plunger protrudes from local +Y. The catalog yaw points that
            # face toward the laboratory interior and the approach goal.
            self._add_box(
                link,
                "base",
                (0.0, 0.0, 0.04),
                (0.32, 0.26, 0.08),
                (0.22, 0.24, 0.28),
            )
            self._add_box(
                link,
                "panel_bezel",
                (0.0, -0.064, 0.23),
                (0.31, 0.075, 0.43),
                (0.12, 0.14, 0.17),
            )
            self._add_box(
                link,
                "panel",
                (0.0, -0.060, 0.23),
                (0.28, 0.07, 0.4),
                (0.5, 0.54, 0.6),
            )
            self._add_sphere(
                link,
                "status_light",
                (-0.085, -0.019, 0.34),
                0.018,
                (0.10, 0.95, 0.32),
            )
            self._add_box(
                link,
                "instruction_plate",
                (0.075, -0.019, 0.34),
                (0.085, 0.008, 0.045),
                (0.94, 0.95, 0.96),
            )
            # El embolo se genera como entidad cinemática independiente para que
            # su recorrido sea visible en Gazebo y en la cámara orbital.
        elif object_class == "cone":
            # Cono de baliza: base cuadrada + cilindros menguantes + banda blanca
            # reflectante. Geometria minimalista pero inequivocamente un cono.
            white = (0.95, 0.95, 0.95)
            self._add_box(link, "base", (0.0, 0.0, 0.02), (0.3, 0.3, 0.04), color)
            self._add_cylinder(link, "tier_low", (0.0, 0.0, 0.1), 0.125, 0.12, color)
            self._add_cylinder(link, "band", (0.0, 0.0, 0.185), 0.1, 0.05, white)
            self._add_cylinder(link, "tier_mid", (0.0, 0.0, 0.245), 0.08, 0.1, color)
            self._add_cylinder(link, "tip", (0.0, 0.0, 0.33), 0.04, 0.08, color)
        elif object_class == "backpack":
            # Mochila portable: cuerpo + bolsillo frontal + tapa + dos tirantes +
            # asa superior. Reconocible y con colisiones cubiertas por la caja unica.
            strap = (0.1, 0.1, 0.12)
            self._add_box(link, "body", (0.0, 0.0, 0.24), (0.3, 0.18, 0.42), color)
            self._add_box(link, "pocket", (0.0, 0.12, 0.18), (0.24, 0.08, 0.22), color)
            self._add_box(link, "lid", (0.0, 0.02, 0.45), (0.3, 0.2, 0.06), color)
            self._add_box(
                link, "strap_left", (-0.1, -0.11, 0.26), (0.05, 0.04, 0.34), strap
            )
            self._add_box(
                link, "strap_right", (0.1, -0.11, 0.26), (0.05, 0.04, 0.34), strap
            )
            self._add_box(
                link,
                "zipper",
                (0.0, 0.225, 0.25),
                (0.025, 0.012, 0.32),
                (0.92, 0.72, 0.16),
            )
            self._add_cylinder(
                link, "handle", (0.0, -0.02, 0.5), 0.03, 0.12, strap, roll=1.570796
            )
        elif object_class == "chair":
            # Silla simple: asiento + respaldo + cuatro patas finas. La colision unica
            # es conservadora (caja completa), el robot no debe meterse bajo el asiento.
            leg = (0.28, 0.29, 0.32)
            self._add_box(link, "seat", (0.0, 0.0, 0.44), (0.4, 0.4, 0.05), color)
            self._add_box(link, "back", (0.0, -0.175, 0.66), (0.4, 0.05, 0.4), color)
            self._add_box(
                link, "back_crossbar", (0.0, -0.15, 0.56), (0.36, 0.07, 0.05), leg
            )
            for lx, ly, leg_name in (
                (-0.17, -0.17, "leg_bl"),
                (0.17, -0.17, "leg_br"),
                (-0.17, 0.17, "leg_fl"),
                (0.17, 0.17, "leg_fr"),
            ):
                self._add_cylinder(link, leg_name, (lx, ly, 0.21), 0.022, 0.42, leg)
        elif object_class == "cup":
            # Taza reconocible: vaso cilindrico, borde superior y asa lateral. El
            # contacto se trata como fragil en HRI; aqui solo se visualiza y colisiona.
            rim = (0.96, 0.96, 0.96)
            handle = (0.7, 0.04, 0.04)
            self._add_cylinder(link, "body", (0.0, 0.0, 0.095), 0.07, 0.17, color)
            self._add_cylinder(link, "rim", (0.0, 0.0, 0.185), 0.078, 0.025, rim)
            self._add_cylinder(
                link, "handle_outer", (0.125, 0.0, 0.105), 0.019, 0.11, handle
            )
            self._add_cylinder(
                link,
                "handle_top",
                (0.075, 0.0, 0.16),
                0.019,
                0.10,
                handle,
                pitch=1.570796,
            )
            self._add_cylinder(
                link,
                "handle_bottom",
                (0.075, 0.0, 0.05),
                0.019,
                0.10,
                handle,
                pitch=1.570796,
            )
        elif object_class == "person":
            # Figura humana abstracta para validar percepcion y politicas sociales.
            # No representa una meta de aproximacion fisica.
            skin = (0.92, 0.74, 0.58)
            dark = (0.05, 0.05, 0.08)
            self._add_box(link, "torso", (0.0, 0.0, 0.95), (0.34, 0.20, 0.78), color)
            self._add_cylinder(link, "neck", (0.0, 0.0, 1.32), 0.045, 0.10, skin)
            self._add_sphere(link, "head", (0.0, 0.0, 1.43), 0.13, skin)
            self._add_sphere(link, "hair", (0.0, -0.01, 1.51), 0.132, dark)
            self._add_cylinder(link, "leg_left", (-0.09, 0.0, 0.43), 0.035, 0.78, dark)
            self._add_cylinder(link, "leg_right", (0.09, 0.0, 0.43), 0.035, 0.78, dark)
            self._add_cylinder(link, "arm_left", (-0.23, 0.0, 0.95), 0.028, 0.58, color)
            self._add_cylinder(link, "arm_right", (0.23, 0.0, 0.95), 0.028, 0.58, color)
            self._add_sphere(link, "hand_left", (-0.23, 0.0, 0.66), 0.042, skin)
            self._add_sphere(link, "hand_right", (0.23, 0.0, 0.66), 0.042, skin)
        else:
            raise ValueError(f"Unsupported interactable object class: {object_class}")

    def _add_box(
        self,
        link: ET.Element,
        name: str,
        pose: tuple[float, float, float],
        size: tuple[float, float, float],
        color: tuple[float, float, float],
    ) -> None:
        visual = self._visual(link, name, pose)
        geometry = ET.SubElement(visual, "geometry")
        box = ET.SubElement(geometry, "box")
        ET.SubElement(box, "size").text = " ".join(str(value) for value in size)
        self._add_material(visual, color)

    def _add_cylinder(
        self,
        link: ET.Element,
        name: str,
        pose: tuple[float, float, float],
        radius: float,
        length: float,
        color: tuple[float, float, float],
        *,
        roll: float = 0.0,
        pitch: float = 0.0,
        yaw: float = 0.0,
    ) -> None:
        visual = self._visual(link, name, pose, roll=roll, pitch=pitch, yaw=yaw)
        geometry = ET.SubElement(visual, "geometry")
        cylinder = ET.SubElement(geometry, "cylinder")
        ET.SubElement(cylinder, "radius").text = str(radius)
        ET.SubElement(cylinder, "length").text = str(length)
        self._add_material(visual, color)

    def _add_sphere(
        self,
        link: ET.Element,
        name: str,
        pose: tuple[float, float, float],
        radius: float,
        color: tuple[float, float, float],
    ) -> None:
        visual = self._visual(link, name, pose)
        geometry = ET.SubElement(visual, "geometry")
        sphere = ET.SubElement(geometry, "sphere")
        ET.SubElement(sphere, "radius").text = str(radius)
        self._add_material(visual, color)

    @staticmethod
    def _visual(
        link: ET.Element,
        name: str,
        pose: tuple[float, float, float],
        *,
        roll: float = 0.0,
        pitch: float = 0.0,
        yaw: float = 0.0,
    ) -> ET.Element:
        visual = ET.SubElement(link, "visual", {"name": name})
        ET.SubElement(visual, "pose").text = (
            f"{pose[0]} {pose[1]} {pose[2]} {roll} {pitch} {yaw}"
        )
        return visual

    @staticmethod
    def _add_material(visual: ET.Element, color: tuple[float, float, float]) -> None:
        r, g, b = color
        material = ET.SubElement(visual, "material")
        ET.SubElement(material, "ambient").text = f"{r:.3f} {g:.3f} {b:.3f} 1"
        ET.SubElement(material, "diffuse").text = f"{r:.3f} {g:.3f} {b:.3f} 1"


class BoundaryFactory(WorldElementFactory):
    """Physical wall perimeter sharing the same coordinates as the software geofence."""

    WALL_THICKNESS_M = 0.10
    WALL_HEIGHT_M = 0.38

    def __init__(self) -> None:
        min_x = float(GEOFENCE_BOUNDS["min_x"])
        min_y = float(GEOFENCE_BOUNDS["min_y"])
        max_x = float(GEOFENCE_BOUNDS["max_x"])
        max_y = float(GEOFENCE_BOUNDS["max_y"])
        width = max_x - min_x + self.WALL_THICKNESS_M
        height = max_y - min_y + self.WALL_THICKNESS_M
        cx = (min_x + max_x) / 2
        cy = (min_y + max_y) / 2
        self.walls = (
            ("south", cx, min_y, width, self.WALL_THICKNESS_M),
            ("north", cx, max_y, width, self.WALL_THICKNESS_M),
            ("west", min_x, cy, self.WALL_THICKNESS_M, height),
            ("east", max_x, cy, self.WALL_THICKNESS_M, height),
        )

    def append_to(self, model: ET.Element) -> None:
        for name, x_m, y_m, sx_m, sy_m in self.walls:
            link = ET.SubElement(model, "link", {"name": f"boundary_{name}"})
            size = f"{sx_m:.3f} {sy_m:.3f} {self.WALL_HEIGHT_M:.3f}"
            pose = f"{x_m:.3f} {y_m:.3f} {self.WALL_HEIGHT_M / 2:.3f} 0 0 0"
            collision = ET.SubElement(link, "collision", {"name": "collision"})
            ET.SubElement(collision, "pose").text = pose
            self._box_geometry(collision, size)
            visual = ET.SubElement(link, "visual", {"name": "visual"})
            ET.SubElement(visual, "pose").text = pose
            self._box_geometry(visual, size)
            material = ET.SubElement(visual, "material")
            ET.SubElement(material, "ambient").text = "0.100 0.140 0.170 1"
            ET.SubElement(material, "diffuse").text = "0.100 0.140 0.170 1"

    def occupancy_rectangles(self) -> Iterable[OccupancyRect]:
        for _, x_m, y_m, sx_m, sy_m in self.walls:
            yield OccupancyRect(x_m, y_m, sx_m, sy_m)

    @staticmethod
    def _box_geometry(parent: ET.Element, size: str) -> None:
        geometry = ET.SubElement(parent, "geometry")
        box = ET.SubElement(geometry, "box")
        ET.SubElement(box, "size").text = size


class ObstacleFactory(WorldElementFactory):
    def __init__(self, index: int, obstacle: dict[str, object]) -> None:
        self.index = index
        self.obstacle = obstacle

    def append_to(self, model: ET.Element) -> None:
        link = ET.SubElement(model, "link", {"name": f"obstacle_{self.index:02d}"})
        x = float(self.obstacle["x_m"])
        y = float(self.obstacle["y_m"])
        sx = float(self.obstacle["sx"])
        sy = float(self.obstacle["sy"])
        kind = str(self.obstacle.get("kind") or "block")
        default_height = 0.48 if sx > 0.2 or sy > 0.2 else 0.72
        sz = float(self.obstacle.get("height_m") or default_height)
        pose = f"{x:.3f} {y:.3f} {sz / 2:.3f} 0 0 0"
        size = f"{sx:.3f} {sy:.3f} {sz:.3f}"

        collision = ET.SubElement(link, "collision", {"name": "collision"})
        ET.SubElement(collision, "pose").text = pose
        self._box_geometry(collision, size)
        surface = ET.SubElement(collision, "surface")
        friction = ET.SubElement(surface, "friction")
        ode = ET.SubElement(friction, "ode")
        ET.SubElement(ode, "mu").text = "1.2"
        ET.SubElement(ode, "mu2").text = "1.2"

        color = self.obstacle.get("color", (0.5, 0.5, 0.5))
        r, g, b = (float(component) for component in color[:3])  # type: ignore[index]
        base_color = (r, g, b)
        if kind == "desk":
            self._append_desk_visuals(link, x, y, sx, sy, sz, base_color)
        elif kind == "cabinet":
            self._append_cabinet_visuals(link, x, y, sx, sy, sz, base_color)
        elif kind == "divider":
            self._append_divider_visuals(link, x, y, sx, sy, sz, base_color)
        else:
            self._add_visual_box(link, "visual", pose, size, base_color)

    def occupancy_rectangles(self) -> Iterable[OccupancyRect]:
        yield OccupancyRect(
            float(self.obstacle["x_m"]),
            float(self.obstacle["y_m"]),
            float(self.obstacle["sx"]),
            float(self.obstacle["sy"]),
        )

    def _box_geometry(self, parent: ET.Element, size: str) -> None:
        geometry = ET.SubElement(parent, "geometry")
        box = ET.SubElement(geometry, "box")
        ET.SubElement(box, "size").text = size

    def _add_visual_box(
        self,
        link: ET.Element,
        name: str,
        pose: str,
        size: str,
        color: tuple[float, float, float],
    ) -> None:
        visual = ET.SubElement(link, "visual", {"name": name})
        ET.SubElement(visual, "pose").text = pose
        self._box_geometry(visual, size)
        r, g, b = color
        material = ET.SubElement(visual, "material")
        ET.SubElement(material, "ambient").text = f"{r:.3f} {g:.3f} {b:.3f} 1"
        ET.SubElement(material, "diffuse").text = f"{r:.3f} {g:.3f} {b:.3f} 1"
        ET.SubElement(material, "specular").text = "0.12 0.12 0.12 1"

    def _append_desk_visuals(
        self,
        link: ET.Element,
        x: float,
        y: float,
        sx: float,
        sy: float,
        height: float,
        color: tuple[float, float, float],
    ) -> None:
        top_thickness = 0.07
        self._add_visual_box(
            link,
            "desk_top",
            f"{x:.3f} {y:.3f} {height - top_thickness / 2:.3f} 0 0 0",
            f"{sx:.3f} {sy:.3f} {top_thickness:.3f}",
            color,
        )
        leg_height = height - top_thickness
        leg_color = tuple(max(component * 0.55, 0.08) for component in color)
        for name, dx, dy in (
            ("desk_leg_nw", -sx / 2 + 0.06, sy / 2 - 0.06),
            ("desk_leg_ne", sx / 2 - 0.06, sy / 2 - 0.06),
            ("desk_leg_sw", -sx / 2 + 0.06, -sy / 2 + 0.06),
            ("desk_leg_se", sx / 2 - 0.06, -sy / 2 + 0.06),
        ):
            self._add_visual_box(
                link,
                name,
                f"{x + dx:.3f} {y + dy:.3f} {leg_height / 2:.3f} 0 0 0",
                f"0.065 0.065 {leg_height:.3f}",
                leg_color,
            )
        screen_width = min(0.38, sx * 0.46)
        self._add_visual_box(
            link,
            "monitor_screen",
            f"{x:.3f} {y + sy * 0.12:.3f} {height + 0.18:.3f} 0 0 0",
            f"{screen_width:.3f} 0.035 0.26",
            (0.035, 0.055, 0.070),
        )
        self._add_visual_box(
            link,
            "monitor_stand",
            f"{x:.3f} {y + sy * 0.12:.3f} {height + 0.035:.3f} 0 0 0",
            "0.055 0.055 0.12",
            (0.16, 0.18, 0.20),
        )

    def _append_cabinet_visuals(
        self,
        link: ET.Element,
        x: float,
        y: float,
        sx: float,
        sy: float,
        height: float,
        color: tuple[float, float, float],
    ) -> None:
        self._add_visual_box(
            link,
            "cabinet_body",
            f"{x:.3f} {y:.3f} {height / 2:.3f} 0 0 0",
            f"{sx:.3f} {sy:.3f} {height:.3f}",
            color,
        )
        front_x = x - sx / 2 - 0.006
        for index, offset in enumerate((-0.24, 0.0, 0.24), start=1):
            self._add_visual_box(
                link,
                f"cabinet_handle_{index}",
                f"{front_x:.3f} {y + offset:.3f} {height * 0.58:.3f} 0 0 0",
                "0.025 0.13 0.025",
                (0.78, 0.82, 0.84),
            )

    def _append_divider_visuals(
        self,
        link: ET.Element,
        x: float,
        y: float,
        sx: float,
        sy: float,
        height: float,
        color: tuple[float, float, float],
    ) -> None:
        self._add_visual_box(
            link,
            "divider_panel",
            f"{x:.3f} {y:.3f} {height / 2:.3f} 0 0 0",
            f"{sx:.3f} {sy:.3f} {height:.3f}",
            color,
        )
        self._add_visual_box(
            link,
            "divider_cap",
            f"{x:.3f} {y:.3f} {height + 0.025:.3f} 0 0 0",
            f"{sx + 0.04:.3f} {sy + 0.035:.3f} 0.05",
            (0.78, 0.82, 0.84),
        )


@dataclass(frozen=True)
class ScenarioCatalog:
    name: str
    definition: dict[str, object]
    stations: dict[str, dict[str, object]]
    interactables: dict[str, dict[str, object]]
    obstacles: list[dict[str, object]]


def _scenario_catalog(name: str) -> ScenarioCatalog:
    definition, stations, interactables, obstacles = scenario_visual_catalog(name)
    return ScenarioCatalog(
        name=name,
        definition=definition,
        stations=stations,
        interactables=interactables,
        obstacles=obstacles,
    )


def _scenario_manifest(catalog: ScenarioCatalog) -> dict[str, object]:
    """Compact anti-drift view shared by generated map and object assets."""

    return {
        "schema": "tfg.simulation.scenario-manifest.v1",
        "destination_keys": list(catalog.stations),
        "marker_ids": [
            str(station["marker_id"])
            for station in catalog.stations.values()
            if station.get("marker_id") is not None
        ],
        "inventory_keys": list(catalog.interactables),
        "obstacle_keys": [
            str(obstacle["short_label"]) for obstacle in catalog.obstacles
        ],
    }


def build_sdf(*, scenario: str = "lab_semantic") -> ET.ElementTree:
    catalog = _scenario_catalog(scenario)
    sdf = ET.Element("sdf", {"version": "1.6"})
    model = ET.SubElement(sdf, "model", {"name": "tfg_demo_stations"})
    ET.SubElement(model, "static").text = "true"

    if bool(catalog.definition.get("physical_boundary", True)):
        BoundaryFactory().append_to(model)
    for name, station in catalog.stations.items():
        StationFactory(name, station).append_to(model)
    for index, obstacle in enumerate(catalog.obstacles, start=1):
        ObstacleFactory(index, obstacle).append_to(model)

    return ET.ElementTree(sdf)


def object_entity_name(key: str) -> str:
    """Return the stable Gazebo entity name for a semantic object key."""

    if not key or any(character.isspace() for character in key):
        raise ValueError(f"Invalid interactable object key: {key!r}")
    return f"{OBJECT_ENTITY_PREFIX}{key}"


def build_interactable_sdf(key: str, item: dict[str, object]) -> ET.ElementTree:
    """Build one movable SDF model for an interactable semantic object.

    Gazebo state updates are visible for non-static entities. The link remains
    kinematic and ignores gravity so interaction timelines can set its pose
    without requiring a physics controller or external assets.
    """

    sdf = ET.Element("sdf", {"version": "1.6"})
    model = ET.SubElement(sdf, "model", {"name": object_entity_name(key)})
    ET.SubElement(model, "static").text = "false"
    InteractableObjectFactory(key, item).append_to(model)
    link = model.find(f"link[@name='interactable_{key}']")
    if link is None:
        raise RuntimeError(
            f"No se pudo construir link para objeto interactuable: {key}"
        )
    ET.SubElement(link, "gravity").text = "false"
    ET.SubElement(link, "kinematic").text = "true"
    return ET.ElementTree(sdf)


def button_plunger_entity_name(key: str) -> str:
    return f"{object_entity_name(key)}_plunger"


def build_button_plunger_sdf(key: str, item: dict[str, object]) -> ET.ElementTree:
    """Build the independently movable visual plunger for one button."""

    if str(item.get("object_class") or "") != "button":
        raise ValueError(f"Object is not a button: {key}")
    sdf = ET.Element("sdf", {"version": "1.6"})
    model = ET.SubElement(sdf, "model", {"name": button_plunger_entity_name(key)})
    ET.SubElement(model, "static").text = "false"
    link = ET.SubElement(model, "link", {"name": f"interactable_{key}_plunger"})
    yaw = float(item.get("yaw_deg", 0.0)) * 3.141592653589793 / 180.0
    ET.SubElement(link, "pose").text = f"{item['x_m']} {item['y_m']} 0 0 0 {yaw:.6f}"
    color = tuple(float(value) for value in item["color"])  # type: ignore[arg-type]
    InteractableObjectFactory(key, item)._add_cylinder(
        link,
        "push_button",
        (0.0, -0.005, 0.27),
        0.070,
        0.050,
        color,
        roll=1.570796,
    )
    ET.SubElement(link, "gravity").text = "false"
    ET.SubElement(link, "kinematic").text = "true"
    return ET.ElementTree(sdf)


def write_sdf(path: Path, *, scenario: str = "lab_semantic") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tree = build_sdf(scenario=scenario)
    ET.indent(tree, space="  ")
    path.write_text(
        ET.tostring(tree.getroot(), encoding="unicode") + "\n", encoding="utf-8"
    )


def write_interactable_sdfs(
    objects_dir: Path, *, scenario: str = "lab_semantic"
) -> tuple[Path, ...]:
    """Write spawnable SDFs plus a small catalog of their visual provenance."""

    catalog = _scenario_catalog(scenario)
    objects_dir.mkdir(parents=True, exist_ok=True)
    expected_paths = {
        objects_dir / f"{object_entity_name(key)}.sdf" for key in catalog.interactables
    }
    expected_paths.update(
        objects_dir / f"{button_plunger_entity_name(key)}.sdf"
        for key, item in catalog.interactables.items()
        if str(item.get("object_class") or "") == "button"
    )
    for stale_path in objects_dir.glob(f"{OBJECT_ENTITY_PREFIX}*.sdf"):
        if stale_path not in expected_paths:
            stale_path.unlink()

    written: list[Path] = []
    for key, item in sorted(catalog.interactables.items()):
        path = objects_dir / f"{object_entity_name(key)}.sdf"
        tree = build_interactable_sdf(key, item)
        ET.indent(tree, space="  ")
        path.write_text(
            ET.tostring(tree.getroot(), encoding="unicode") + "\n", encoding="utf-8"
        )
        written.append(path)
        if str(item.get("object_class") or "") == "button":
            plunger_path = objects_dir / f"{button_plunger_entity_name(key)}.sdf"
            plunger_tree = build_button_plunger_sdf(key, item)
            ET.indent(plunger_tree, space="  ")
            plunger_path.write_text(
                ET.tostring(plunger_tree.getroot(), encoding="unicode") + "\n",
                encoding="utf-8",
            )
            written.append(plunger_path)
    manifest = {
        "schema": "tfg.simulation.object-manifest.v1",
        "scenario": scenario,
        "scenario_manifest": _scenario_manifest(catalog),
        "runtime": "gazebo-classic-local-sdf",
        "offline": True,
        "assets": [
            {
                "key": key,
                "entity": object_entity_name(key),
                "object_class": str(item.get("object_class") or "unknown"),
                "sdf": f"{object_entity_name(key)}.sdf",
                "visual_source": "tools/sim_world_generator.py",
                "visual_license": "project-local-parametric",
                "mesh": False,
                "kinematic": True,
                "button_plunger_sdf": (
                    f"{button_plunger_entity_name(key)}.sdf"
                    if str(item.get("object_class") or "") == "button"
                    else None
                ),
            }
            for key, item in sorted(catalog.interactables.items())
        ],
    }
    (objects_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return tuple(sorted(written))


def write_map(
    map_dir: Path, *, scenario: str = "lab_semantic", resolution: float = 0.05
) -> None:
    catalog = _scenario_catalog(scenario)
    map_dir.mkdir(parents=True, exist_ok=True)
    min_x = float(GEOFENCE_BOUNDS["min_x"]) - 0.25
    min_y = float(GEOFENCE_BOUNDS["min_y"]) - 0.25
    max_x = float(GEOFENCE_BOUNDS["max_x"]) + 0.25
    max_y = float(GEOFENCE_BOUNDS["max_y"]) + 0.25
    width = int(round((max_x - min_x) / resolution))
    height = int(round((max_y - min_y) / resolution))
    pixels = bytearray([254] * (width * height))

    def set_occupied(wx: float, wy: float) -> None:
        col = int((wx - min_x) / resolution)
        row_from_bottom = int((wy - min_y) / resolution)
        row = height - 1 - row_from_bottom
        if 0 <= col < width and 0 <= row < height:
            pixels[row * width + col] = 0

    def fill_rect(rect: OccupancyRect, inflation: float = 0.12) -> None:
        x0 = rect.x_m - rect.sx_m / 2 - inflation
        x1 = rect.x_m + rect.sx_m / 2 + inflation
        y0 = rect.y_m - rect.sy_m / 2 - inflation
        y1 = rect.y_m + rect.sy_m / 2 + inflation
        steps_x = range(
            int((x0 - min_x) / resolution), int((x1 - min_x) / resolution) + 1
        )
        steps_y = range(
            int((y0 - min_y) / resolution), int((y1 - min_y) / resolution) + 1
        )
        for col in steps_x:
            for row_bottom in steps_y:
                wx = min_x + col * resolution
                wy = min_y + row_bottom * resolution
                set_occupied(wx, wy)

    if bool(catalog.definition.get("physical_boundary", True)):
        for rect in BoundaryFactory().occupancy_rectangles():
            fill_rect(rect, inflation=0.0)
    for name, station in catalog.stations.items():
        factory = StationFactory(name, station)
        for rect in factory.occupancy_rectangles():
            fill_rect(rect)
    for index, obstacle in enumerate(catalog.obstacles, start=1):
        factory = ObstacleFactory(index, obstacle)
        for rect in factory.occupancy_rectangles():
            fill_rect(rect)

    # Interactable objects stay out of the static map intentionally. Gazebo
    # gives them physical collisions and the local costmap must perceive them
    # through sensors, so they can later move without rebuilding the Nav2 map.
    for col in range(width):
        for row_bottom in (0, height - 1):
            pixels[(height - 1 - row_bottom) * width + col] = 0
    for row_bottom in range(height):
        for col in (0, width - 1):
            pixels[(height - 1 - row_bottom) * width + col] = 0

    pgm_path = map_dir / "tfg_semantic_demo.pgm"
    pgm_path.write_bytes(f"P5\n{width} {height}\n255\n".encode("ascii") + bytes(pixels))

    yaml_path = map_dir / "tfg_semantic_demo.yaml"
    yaml_path.write_text(
        "\n".join(
            [
                "image: tfg_semantic_demo.pgm",
                "mode: trinary",
                f"resolution: {resolution}",
                f"origin: [{min_x:.3f}, {min_y:.3f}, 0.0]",
                "negate: 0",
                "occupied_thresh: 0.65",
                "free_thresh: 0.25",
                "",
            ]
        ),
        encoding="utf-8",
    )

    metadata = {
        "source": "tools/sim_world_generator.py",
        "scenario": scenario,
        "scenario_manifest": _scenario_manifest(catalog),
        "scenario_definition": catalog.definition,
        "resolution_m": resolution,
        "bounds": {"min_x": min_x, "min_y": min_y, "max_x": max_x, "max_y": max_y},
        "stations": catalog.stations,
        "interactable_objects": catalog.interactables,
        "obstacles": catalog.obstacles,
    }
    (map_dir / "tfg_semantic_demo_metadata.json").write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--scenario",
        choices=sorted(SCENARIOS),
        default="lab_semantic",
        help="Escenario semantico a generar. Default: lab_semantic",
    )
    parser.add_argument(
        "--list-scenarios",
        action="store_true",
        help="Lista escenarios disponibles y termina.",
    )
    parser.add_argument(
        "--sdf", type=Path, default=REPO_ROOT / "config/gazebo/tfg_demo_stations.sdf"
    )
    parser.add_argument(
        "--objects-dir",
        type=Path,
        default=REPO_ROOT / "config/gazebo/tfg_objects",
        help="Directorio para los SDF independientes tfg_object_<key>.",
    )
    parser.add_argument("--map-dir", type=Path, default=REPO_ROOT / "config/maps")
    args = parser.parse_args()

    if args.list_scenarios:
        print(json.dumps(SCENARIOS, indent=2, ensure_ascii=False))
        return 0

    try:
        write_sdf(args.sdf, scenario=args.scenario)
        object_paths = write_interactable_sdfs(args.objects_dir, scenario=args.scenario)
        write_map(args.map_dir, scenario=args.scenario)
    except (OSError, ValueError, KeyError) as exc:
        print(f"[FAIL] No se pudo generar el mundo semantico: {exc}", file=sys.stderr)
        return 1

    print(f"[PASS] Escenario generado: {args.scenario}")
    print(f"[PASS] SDF generado: {args.sdf}")
    print(
        f"[PASS] Objetos SDF independientes: {len(object_paths)} en {args.objects_dir}"
    )
    print(f"[PASS] Mapa generado: {args.map_dir / 'tfg_semantic_demo.yaml'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
