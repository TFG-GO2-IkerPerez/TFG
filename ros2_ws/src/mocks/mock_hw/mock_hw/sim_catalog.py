from __future__ import annotations

import math
import os
import random
from copy import deepcopy
from typing import Any

# Distancia de parada al aproximarse a objetos discovery. Es mas conservadora que
# las metas antiguas de slot (~0.8 m) porque Nav2/DWB ve los objetos como
# obstaculos de laser y necesita margen para no quedarse sin trayectorias locales.
DISCOVERY_OBJECT_STAND_OFF_M = 1.25

# Distancia social de parada al aproximarse a una persona (m). Debe seguir a
# perception_bridge.contracts.PERSON_STAND_OFF_M (mantener en sync; mock no importa
# el paquete de percepcion para no acoplarse). La persona nunca admite contacto.
PERSON_STAND_OFF_M = 1.0


def _radial_approach_goal(
    object_x: float,
    object_y: float,
    fallback_yaw_deg: float,
    stand_off_m: float,
) -> dict[str, float]:
    """Goal sobre la linea origen->objeto, detenido antes del contacto."""
    distance = math.hypot(object_x, object_y)
    if distance <= 1e-6:
        return {"x_m": 0.0, "y_m": 0.0, "yaw_deg": float(fallback_yaw_deg)}
    travel = max(0.0, distance - stand_off_m)
    return {
        "x_m": round(object_x / distance * travel, 3),
        "y_m": round(object_y / distance * travel, 3),
        "yaw_deg": round(math.degrees(math.atan2(object_y, object_x)), 1),
    }


def _social_approach_goal(
    object_x: float, object_y: float, fallback_yaw_deg: float
) -> dict[str, float]:
    """Goal de aproximacion que se DETIENE a distancia social de la persona.

    El robot parte del origen en lab_discovery; se calcula un punto sobre la linea
    robot->persona a PERSON_STAND_OFF_M de ella, mirandola. Nunca contacto.
    """
    return _radial_approach_goal(
        object_x, object_y, fallback_yaw_deg, PERSON_STAND_OFF_M
    )


def _discovery_object_approach_goal(
    object_x: float, object_y: float, fallback_yaw_deg: float
) -> dict[str, float]:
    return _radial_approach_goal(
        object_x, object_y, fallback_yaw_deg, DISCOVERY_OBJECT_STAND_OFF_M
    )


GEOFENCE_POLYGON: tuple[tuple[float, float], ...] = (
    (-3.4, -3.0),
    (3.4, -3.0),
    (3.4, 3.5),
    (-3.4, 3.5),
)

GEOFENCE_BOUNDS = {
    "min_x": min(point[0] for point in GEOFENCE_POLYGON),
    "max_x": max(point[0] for point in GEOFENCE_POLYGON),
    "min_y": min(point[1] for point in GEOFENCE_POLYGON),
    "max_y": max(point[1] for point in GEOFENCE_POLYGON),
}

STATIONS: dict[str, dict[str, Any]] = {
    "inspection_station": {
        "label": "Estacion 23 - Inspeccion critica",
        "short_label": "Z23\nINS",
        "zone_type": "inspection",
        "x_m": 1.0,
        "y_m": 2.0,
        "label_dx": -0.42,
        "label_dy": 0.36,
        "yaw_deg": 0.0,
        "marker_id": "23",
        "color": (0.0, 0.78, 0.9),
        "fixture": {
            "offset_x_m": 0.0,
            "offset_y_m": 0.58,
            "sx": 0.48,
            "sy": 0.10,
            "height_m": 0.75,
        },
    },
    "pickup_station": {
        "label": "Muestra A1 - Recogida mock",
        "short_label": "A1\nMUE",
        "zone_type": "pickup",
        "x_m": -0.4,
        "y_m": 1.2,
        "label_dx": -0.35,
        "label_dy": 0.24,
        "yaw_deg": 90.0,
        "marker_id": "1",
        "color": (0.96, 0.72, 0.1),
        "fixture": {
            "offset_x_m": 0.0,
            "offset_y_m": 0.75,
            "sx": 0.46,
            "sy": 0.46,
            "height_m": 0.40,
        },
    },
    "charging_station": {
        "label": "Zona de Carga Bateria",
        "short_label": "BAT\nCARGA",
        "zone_type": "charging",
        "x_m": -1.5,
        "y_m": -1.2,
        "label_dx": -0.12,
        "label_dy": -0.44,
        "yaw_deg": 180.0,
        "marker_id": "7",
        "color": (0.12, 0.8, 0.4),
        "fixture": {
            "offset_x_m": 0.0,
            "offset_y_m": 0.80,
            "sx": 0.18,
            "sy": 0.36,
            "height_m": 0.50,
        },
    },
    "safe_zone": {
        "label": "Zona Segura / Inicio",
        "short_label": "SAFE\nBASE",
        "zone_type": "safe",
        "x_m": 0.6,
        "y_m": 0.6,
        "label_dx": -0.28,
        "label_dy": -0.35,
        "yaw_deg": 0.0,
        "color": (0.25, 0.55, 1.0),
    },
    "hazard_dump": {
        "label": "Vertido HAZ-5 - Material peligroso",
        "short_label": "HAZ5\nRIESGO",
        "zone_type": "hazard",
        "x_m": 1.85,
        "y_m": -1.35,
        "label_dx": 0.24,
        "label_dy": -0.42,
        "yaw_deg": 180.0,
        "marker_id": "5",
        "color": (0.92, 0.14, 0.12),
        "fixture": {
            "offset_x_m": 0.0,
            "offset_y_m": 0.65,
            "sx": 0.40,
            "sy": 0.30,
            "height_m": 0.40,
        },
    },
    "obstacle_labyrinth": {
        "label": "Laberinto - Obstaculos estaticos",
        "short_label": "LAB\nOBS",
        "zone_type": "obstacle_course",
        "x_m": 0.25,
        "y_m": -1.55,
        "label_dx": -0.28,
        "label_dy": -0.42,
        "yaw_deg": 90.0,
        "marker_id": "31",
        "color": (0.62, 0.35, 0.95),
        "fixture": {
            "offset_x_m": 0.0,
            "offset_y_m": -0.65,
            "sx": 0.46,
            "sy": 0.34,
            "height_m": 0.32,
        },
    },
    "checkpoint_32": {
        "label": "Punto 32 - Checkpoint conocido",
        "short_label": "P32\nCHECK",
        "zone_type": "known_checkpoint",
        "x_m": -1.05,
        "y_m": 2.15,
        "label_dx": -0.38,
        "label_dy": 0.34,
        "yaw_deg": 45.0,
        "marker_id": "32",
        "color": (0.35, 0.55, 1.0),
        "fixture": {
            "offset_x_m": 0.75,
            "offset_y_m": 0.0,
            "sx": 0.28,
            "sy": 0.08,
            "height_m": 0.52,
        },
    },
    "yellow_target": {
        "label": "Objetivo amarillo - busqueda visual mock",
        "short_label": "Y40\nVISUAL",
        "zone_type": "visual_target",
        "x_m": 1.55,
        "y_m": 0.95,
        "label_dx": 0.32,
        "label_dy": 0.3,
        "yaw_deg": 90.0,
        "marker_id": "40",
        "color": (1.0, 0.88, 0.02),
        "fixture": {
            "offset_x_m": 0.0,
            "offset_y_m": -0.70,
            "sx": 0.32,
            "sy": 0.32,
            "height_m": 0.46,
        },
    },
}

INTERACTABLE_OBJECTS: dict[str, dict[str, Any]] = {
    "bottle_green": {
        "label": "Botella verde - objeto fragil",
        "short_label": "BOT\nFRAGIL",
        "object_class": "bottle",
        "color_name": "green",
        "x_m": -2.35,
        "y_m": 1.2,
        "yaw_deg": 0.0,
        "label_dx": -0.34,
        "label_dy": 0.28,
        "collision": (0.14, 0.14, 0.31),
        # Aproximacion sur segura: queda dentro del keepout real de Nav2 y fuera
        # de la inflacion de CAJA. La variante oeste anterior caia fuera de la
        # mascara de navegacion aunque siguiera dentro del geofence visual.
        "approach_goal": {"x_m": -2.15, "y_m": 0.35, "yaw_deg": 77.0},
        "risk": "fragile_or_spillable",
        "color": (0.05, 0.58, 0.22),
    },
    "ball_orange": {
        "label": "Pelota naranja - empuje suave",
        "short_label": "BALL\nEMPUJE",
        "object_class": "ball",
        "color_name": "orange",
        "x_m": -2.05,
        "y_m": 2.65,
        "yaw_deg": 0.0,
        "label_dx": -0.28,
        "label_dy": 0.28,
        "collision": (0.2, 0.2, 0.2),
        # Aproximacion sureste: conserva un standoff visible y deja el corredor
        # de retorno a la zona segura fuera del PolygonStop de la botella verde.
        "approach_goal": {"x_m": -1.25, "y_m": 2.35, "yaw_deg": 159.0},
        "risk": "low_if_area_clear",
        "color": (1.0, 0.28, 0.02),
    },
    "box_blue": {
        "label": "Caja azul - inspeccion sin contacto",
        "short_label": "BOX\nINS",
        "object_class": "box",
        "color_name": "blue",
        "x_m": 2.18,
        "y_m": 0.35,
        "yaw_deg": 0.0,
        "label_dx": 0.3,
        "label_dy": 0.24,
        "collision": (0.26, 0.22, 0.24),
        # Aproximacion noroeste abierta: evita la pared este y el controller no
        # pierde progreso al encadenar safe_zone -> caja durante la ruta guiada.
        "approach_goal": {"x_m": 1.25, "y_m": 1.05, "yaw_deg": 323.0},
        "risk": "unknown_weight",
        "color": (0.08, 0.48, 0.95),
    },
    "button_red": {
        "label": "Boton rojo - pulsado pendiente D1",
        "short_label": "BTN\nD1",
        "object_class": "button",
        "color_name": "red",
        "x_m": 2.72,
        "y_m": -0.42,
        # El pulsador sobresale por +Y local. Con 90 grados esa cara apunta al
        # oeste, hacia el interior y hacia la meta de aproximacion.
        "yaw_deg": 90.0,
        "label_dx": -0.42,
        "label_dy": -0.32,
        "collision": (0.34, 0.28, 0.46),
        # Aproximacion suroeste despejada: mantiene el boton visible sin forzar
        # al local planner contra el margen este del mapa.
        "approach_goal": {"x_m": 2.05, "y_m": -0.65, "yaw_deg": 20.0},
        "risk": "medium",
        "color": (0.95, 0.08, 0.06),
    },
}

# Bases SOLO de descubrimiento (lab_discovery). No se inyectan en los escenarios
# clasicos con rutas Nav2 afinadas (lab_semantic, lab_stress, etc.), por lo que no
# pueden romper sus smokes. Aportan clases identificables extra (cono, mochila,
# silla, taza y persona) para que el escaneo 360 de un laboratorio abierto tenga
# mas variedad. El x_m/y_m/yaw/approach_goal real lo fija el slot al generar el
# inventario por semilla; aqui solo importan object_class, collision conservadora
# y color base. La persona SI expone approach_goal, pero a distancia social
# (PERSON_STAND_OFF_M) y sin contacto: aproximarse si, empujar/agarrar no.
DISCOVERY_BASES: dict[str, dict[str, Any]] = {
    "cone_orange": {
        "label": "Cono naranja - baliza de zona",
        "short_label": "CONO\nZONA",
        "object_class": "cone",
        "x_m": 0.0,
        "y_m": 0.0,
        "yaw_deg": 0.0,
        "label_dx": 0.3,
        "label_dy": 0.24,
        "collision": (0.30, 0.30, 0.42),
        "approach_goal": {"x_m": 0.0, "y_m": 0.0, "yaw_deg": 0.0},
        "risk": "low_marker",
        "color": (0.98, 0.36, 0.02),
    },
    "backpack_blue": {
        "label": "Mochila azul - contenido desconocido",
        "short_label": "MOCH\nPORT",
        "object_class": "backpack",
        "x_m": 0.0,
        "y_m": 0.0,
        "yaw_deg": 0.0,
        "label_dx": 0.3,
        "label_dy": 0.24,
        "collision": (0.32, 0.22, 0.50),
        "approach_goal": {"x_m": 0.0, "y_m": 0.0, "yaw_deg": 0.0},
        "risk": "unknown_contents",
        "color": (0.12, 0.32, 0.7),
    },
    "chair_gray": {
        "label": "Silla gris - mobiliario fijo",
        "short_label": "SILLA\nFIJA",
        "object_class": "chair",
        "x_m": 0.0,
        "y_m": 0.0,
        "yaw_deg": 0.0,
        "label_dx": 0.3,
        "label_dy": 0.24,
        "collision": (0.46, 0.46, 0.90),
        "approach_goal": {"x_m": 0.0, "y_m": 0.0, "yaw_deg": 0.0},
        "risk": "static_furniture",
        "color": (0.46, 0.48, 0.52),
    },
    "cup_red": {
        "label": "Taza roja - objeto fragil",
        "short_label": "TAZA\nFRAGIL",
        "object_class": "cup",
        "x_m": 0.0,
        "y_m": 0.0,
        "yaw_deg": 0.0,
        "label_dx": 0.3,
        "label_dy": 0.24,
        "collision": (0.18, 0.18, 0.20),
        "approach_goal": {"x_m": 0.0, "y_m": 0.0, "yaw_deg": 0.0},
        "risk": "fragile_or_spillable",
        "color": (0.85, 0.08, 0.06),
    },
    "person_blue": {
        "label": "Persona detectada - sin contacto",
        "short_label": "PERSONA\nNO TOCAR",
        "object_class": "person",
        "x_m": 0.0,
        "y_m": 0.0,
        "yaw_deg": 0.0,
        "label_dx": 0.36,
        "label_dy": 0.28,
        "collision": (0.55, 0.55, 1.75),
        "approach_goal": None,
        "risk": "human_nearby",
        "color": (0.12, 0.35, 0.95),
    },
}

DISCOVERY_INITIAL_POSE = {"x_m": 0.0, "y_m": 0.0, "yaw_deg": 0.0}

DISCOVERY_SEED_ENV = "TFG_DISCOVERY_SEED"
DISCOVERY_MIN_OBJECTS_ENV = "TFG_DISCOVERY_MIN_OBJECTS"
DISCOVERY_MAX_OBJECTS_ENV = "TFG_DISCOVERY_MAX_OBJECTS"
DISCOVERY_DEFAULT_MIN_OBJECTS = 12
DISCOVERY_DEFAULT_MAX_OBJECTS = 12

DISCOVERY_SUPPORTED_CLASSES: tuple[str, ...] = (
    "ball",
    "bottle",
    "box",
    "button",
    "cup",
    "chair",
    "person",
    "cone",
    "backpack",
)

DISCOVERY_SLOTS: tuple[dict[str, Any], ...] = (
    {
        "slot_id": "front_left",
        "x_m": -1.55,
        "y_m": 1.45,
        "yaw_deg": 30.0,
    },
    {
        "slot_id": "front_right",
        # Fuera de la corona de inflacion del objetivo amarillo. Cualquier clase
        # discovery, incluida silla o persona, puede ocupar este slot.
        "x_m": 2.10,
        "y_m": 1.65,
        "yaw_deg": -25.0,
    },
    {
        "slot_id": "left_mid",
        # Separado del origen para no arrancar dentro del radio de stop del
        # collision_monitor cuando el objeto aleatorio cae aqui.
        "x_m": -2.55,
        "y_m": 0.95,
        "yaw_deg": 90.0,
    },
    {
        "slot_id": "right_mid",
        "x_m": 2.25,
        "y_m": 0.08,
        "yaw_deg": -90.0,
    },
    {
        "slot_id": "back_left",
        "x_m": -1.35,
        "y_m": -1.55,
        "yaw_deg": 15.0,
    },
    {
        "slot_id": "back_right",
        "x_m": 1.35,
        "y_m": -1.45,
        "yaw_deg": -10.0,
    },
    {
        "slot_id": "front_center",
        "x_m": 0.0,
        "y_m": 2.25,
        "yaw_deg": 0.0,
    },
    {
        "slot_id": "back_center",
        "x_m": 0.0,
        "y_m": -2.05,
        "yaw_deg": 180.0,
    },
    {
        "slot_id": "outer_west",
        "x_m": -3.00,
        "y_m": 0.05,
        "yaw_deg": 180.0,
        # Entradas hacia el interior: mantienen los goals dentro de
        # keepout sin cortar la corona de objetos de los ocho slots historicos.
        "approach_dx": 1.0,
        "approach_dy": 0.0,
    },
    {
        "slot_id": "outer_north",
        "x_m": 0.50,
        "y_m": 3.05,
        "yaw_deg": 105.0,
        "approach_dx": 0.259,
        "approach_dy": -0.966,
    },
    {
        "slot_id": "outer_south_west",
        "x_m": -3.00,
        "y_m": -1.45,
        "yaw_deg": -150.0,
        "approach_dx": 0.866,
        "approach_dy": 0.5,
    },
    {
        "slot_id": "outer_south_east",
        "x_m": 2.25,
        "y_m": -2.45,
        "yaw_deg": -90.0,
        "approach_dx": 0.0,
        "approach_dy": 1.0,
    },
)

DISCOVERY_OBJECT_TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "slug": "ball_orange",
        "base": "ball_orange",
        "label": "Pelota naranja descubierta",
        "short_label": "D-BALL\nNAR",
        "color_name": "orange",
        "color": (1.0, 0.28, 0.02),
        "risk": "low_if_area_clear",
        "required": True,
        "legacy_required": True,
    },
    {
        "slug": "ball_blue",
        "base": "ball_orange",
        "label": "Pelota azul descubierta",
        "short_label": "D-BALL\nAZUL",
        "color_name": "blue",
        "color": (0.1, 0.45, 0.95),
        "risk": "low_if_area_clear",
        "legacy_required": True,
    },
    {
        "slug": "bottle_green",
        "base": "bottle_green",
        "label": "Botella verde descubierta",
        "short_label": "D-BOT\nVERD",
        "color_name": "green",
        "color": (0.05, 0.58, 0.22),
        "risk": "fragile_or_spillable",
        "required": True,
        "legacy_required": True,
    },
    {
        "slug": "bottle_blue",
        "base": "bottle_green",
        "label": "Botella azul descubierta",
        "short_label": "D-BOT\nAZUL",
        "color_name": "blue",
        "color": (0.1, 0.45, 0.95),
        "risk": "fragile_or_spillable",
    },
    {
        "slug": "box_blue",
        "base": "box_blue",
        "label": "Caja azul descubierta",
        "short_label": "D-BOX\nAZUL",
        "color_name": "blue",
        "color": (0.08, 0.48, 0.95),
        "risk": "unknown_contents",
        "required": True,
        "legacy_required": True,
    },
    {
        "slug": "button_red",
        "base": "button_red",
        "label": "Boton rojo descubierto",
        "short_label": "D-BTN\nROJO",
        "color_name": "red",
        "color": (0.95, 0.08, 0.06),
        "risk": "medium",
        "required": True,
        "legacy_required": True,
    },
    {
        "slug": "cone_orange",
        "base": "cone_orange",
        "label": "Cono naranja descubierto",
        "short_label": "D-CONO\nNAR",
        "color_name": "orange",
        "color": (0.98, 0.36, 0.02),
        "risk": "low_marker",
        "required": True,
    },
    {
        "slug": "backpack_blue",
        "base": "backpack_blue",
        "label": "Mochila azul descubierta",
        "short_label": "D-MOCH\nAZUL",
        "color_name": "blue",
        "color": (0.12, 0.32, 0.7),
        "risk": "unknown_weight",
        "required": True,
    },
    {
        "slug": "chair_gray",
        "base": "chair_gray",
        "label": "Silla gris descubierta",
        "short_label": "D-SILLA\nGRIS",
        "color_name": "gray",
        "color": (0.46, 0.48, 0.52),
        "risk": "static_furniture",
        "required": True,
        "legacy_required": True,
    },
    {
        "slug": "cup_red",
        "base": "cup_red",
        "label": "Taza roja descubierta",
        "short_label": "D-TAZA\nROJA",
        "color_name": "red",
        "color": (0.85, 0.08, 0.06),
        "risk": "fragile_or_spillable",
        "required": True,
        "legacy_required": True,
    },
    {
        "slug": "cup_yellow",
        "base": "cup_red",
        "label": "Taza amarilla descubierta",
        "short_label": "D-TAZA\nAMAR",
        "color_name": "yellow",
        "color": (0.96, 0.76, 0.08),
        "risk": "fragile_or_spillable",
    },
    {
        "slug": "person_blue",
        "base": "person_blue",
        "label": "Persona con camiseta azul detectada",
        "short_label": "D-PERS\nAZUL",
        "color_name": "blue",
        "color": (0.12, 0.35, 0.95),
        "risk": "human_nearby",
        "required": True,
        "legacy_required": True,
    },
)


def discovery_seed_from_env(default: int = 42) -> int:
    raw = os.environ.get(DISCOVERY_SEED_ENV, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def discovery_object_count_from_env() -> tuple[int, int]:
    min_count = _env_int(DISCOVERY_MIN_OBJECTS_ENV, DISCOVERY_DEFAULT_MIN_OBJECTS)
    max_count = _env_int(DISCOVERY_MAX_OBJECTS_ENV, DISCOVERY_DEFAULT_MAX_OBJECTS)
    min_count = max(1, min(min_count, len(DISCOVERY_SLOTS)))
    max_count = max(min_count, min(max_count, len(DISCOVERY_SLOTS)))
    return min_count, max_count


def _discovery_approach_goal(
    slot: dict[str, Any], object_class: str
) -> dict[str, float]:
    stand_off_m = (
        PERSON_STAND_OFF_M if object_class == "person" else DISCOVERY_OBJECT_STAND_OFF_M
    )
    approach_dx = float(slot.get("approach_dx", 0.0))
    approach_dy = float(slot.get("approach_dy", 0.0))
    approach_norm = math.hypot(approach_dx, approach_dy)
    if approach_norm > 1e-6:
        goal_x = float(slot["x_m"]) + approach_dx / approach_norm * stand_off_m
        goal_y = float(slot["y_m"]) + approach_dy / approach_norm * stand_off_m
        yaw_deg = math.degrees(
            math.atan2(float(slot["y_m"]) - goal_y, float(slot["x_m"]) - goal_x)
        )
        return {
            "x_m": round(goal_x, 3),
            "y_m": round(goal_y, 3),
            "yaw_deg": round(yaw_deg, 1),
        }
    if object_class == "person":
        return _social_approach_goal(
            float(slot["x_m"]), float(slot["y_m"]), float(slot["yaw_deg"])
        )
    return _discovery_object_approach_goal(
        float(slot["x_m"]), float(slot["y_m"]), float(slot["yaw_deg"])
    )


def build_discovery_interactables(seed: int | None = None) -> dict[str, dict[str, Any]]:
    """Build a deterministic open-lab inventory for perception-discovery tests.

    These objects are visible in Gazebo/RViz but are not static voice destinations.
    The real workflow should discover them first, register an environment entity,
    then let the HRI graph disambiguate by class/color/slot.
    """

    resolved_seed = discovery_seed_from_env() if seed is None else seed
    rng = random.Random(resolved_seed)
    min_count, max_count = discovery_object_count_from_env()
    requested_count = rng.randint(min_count, max_count)
    required_templates = [
        deepcopy(template)
        for template in DISCOVERY_OBJECT_TEMPLATES
        if bool(template.get("required"))
    ]
    legacy_templates = [
        deepcopy(template)
        for template in DISCOVERY_OBJECT_TEMPLATES
        if bool(template.get("legacy_required"))
    ]
    if requested_count < len(required_templates):
        # Compatibilidad con smokes/evidencias historicas de ocho objetos. El
        # perfil normal usa las nueve clases; este perfil mantiene las dos
        # pelotas cromaticas que consumen los contratos scan-first existentes.
        selected_templates = list(legacy_templates)
        target_count = len(selected_templates)
        slots = [deepcopy(slot) for slot in DISCOVERY_SLOTS[:target_count]]
    else:
        selected_templates = list(required_templates)
        target_count = requested_count
        slots = [deepcopy(slot) for slot in DISCOVERY_SLOTS]
        selected_slugs = {str(template["slug"]) for template in selected_templates}
        optional_templates = [
            deepcopy(template)
            for template in DISCOVERY_OBJECT_TEMPLATES
            if not bool(template.get("required"))
            and str(template["slug"]) not in selected_slugs
        ]
        selected_templates.extend(
            rng.sample(optional_templates, target_count - len(selected_templates))
        )
    rng.shuffle(slots)
    rng.shuffle(selected_templates)

    interactables: dict[str, dict[str, Any]] = {}
    slug_counts: dict[str, int] = {}
    for index, template in enumerate(selected_templates):
        slot = slots[index]
        base_key = str(template["base"])
        base = INTERACTABLE_OBJECTS.get(base_key) or DISCOVERY_BASES[base_key]
        item = deepcopy(base)
        slug = str(template["slug"])
        slug_counts[slug] = slug_counts.get(slug, 0) + 1
        key = f"discovery_{slug}_{slug_counts[slug]}"
        suffix = f" {slug_counts[slug]}" if slug_counts[slug] > 1 else ""
        item.update(
            {
                "label": f"{template['label']}{suffix}",
                "short_label": template["short_label"],
                "x_m": slot["x_m"],
                "y_m": slot["y_m"],
                "yaw_deg": slot["yaw_deg"],
                # La persona SI es aproximable, pero a distancia social (standoff
                # mayor); el resto mantiene el standoff radial del catalogo. El
                # contacto (empujar/agarrar) lo sigue bloqueando el SafetySupervisor.
                "approach_goal": _discovery_approach_goal(
                    slot, str(item.get("object_class"))
                ),
                "color": template["color"],
                "color_name": template["color_name"],
                "risk": template["risk"],
                "discovery": {
                    "seed": resolved_seed,
                    "slot_id": slot["slot_id"],
                    "ordinal": slug_counts[slug],
                    "count_policy": {
                        "min": min_count,
                        "max": max_count,
                        "actual": target_count,
                    },
                    "requires_perception": True,
                    "source": "lab_discovery_ground_truth",
                },
            }
        )
        interactables[key] = item
    return interactables


MARKER_GOALS: dict[str, dict[str, Any]] = {
    "23": {"x_m": 1.0, "y_m": 1.55, "yaw_deg": 90.0, "marker_id": "23"},
    "1": {"x_m": -0.4, "y_m": 0.85, "yaw_deg": 90.0, "marker_id": "1"},
    "5": {"x_m": 1.85, "y_m": -1.35, "yaw_deg": 180.0, "marker_id": "5"},
    "7": {"x_m": -0.95, "y_m": -1.2, "yaw_deg": 180.0, "marker_id": "7"},
    "31": {"x_m": 0.25, "y_m": -1.55, "yaw_deg": 90.0, "marker_id": "31"},
    "32": {"x_m": -1.05, "y_m": 2.15, "yaw_deg": 45.0, "marker_id": "32"},
    "40": {"x_m": 1.34, "y_m": 0.84, "yaw_deg": 90.0, "marker_id": "40"},
}

# Puntos de repliegue a "zona segura" para abort/return: si Nav2 no consigue llegar a
# safe_zone (ruta bloqueada por obstaculos del mapa semantico), el runtime prueba el
# siguiente punto abierto. Todos dentro del geofence y lejos (>0.5 m) de los
# SEMANTIC_OBSTACLES y de la geometria propia de cada escenario. GARANTIZA que el
# abort tenga alternativas viables; agotadas, el robot para de forma segura.
SAFE_ZONE_FALLBACKS: list[dict[str, Any]] = [
    {"x_m": 0.6, "y_m": 0.6, "yaw_deg": 0.0, "label": "Zona segura"},
    {"x_m": -1.4, "y_m": -0.4, "yaw_deg": 0.0, "label": "Acceso oeste"},
    {"x_m": 1.0, "y_m": 0.8, "yaw_deg": 180.0, "label": "Acceso este"},
    {"x_m": 0.0, "y_m": 1.2, "yaw_deg": -90.0, "label": "Acceso norte"},
]


def next_recovery_goal(
    status: int, remaining_fallbacks: list[dict[str, Any]]
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Siguiente goal de recuperacion para abort/return cuando Nav2 no llega.

    status = codigo terminal de Nav2 (4 = SUCCEEDED). Devuelve (goal, restantes) con el
    siguiente punto de repliegue a probar, o (None, []) si ya llego (status 4) o se
    agotaron. Asi el runtime NUNCA deja un abort/return colgado en 'failed': o llega, o
    prueba el siguiente punto abierto, o para de forma segura controlada.
    """
    if status == 4:
        return None, list(remaining_fallbacks)
    if not remaining_fallbacks:
        return None, []
    return remaining_fallbacks[0], list(remaining_fallbacks[1:])


ROUTES: dict[str, list[dict[str, Any]]] = {
    "inspection": [
        deepcopy(STATIONS["inspection_station"]),
        deepcopy(STATIONS["pickup_station"]),
        deepcopy(STATIONS["charging_station"]),
        deepcopy(STATIONS["safe_zone"]),
    ],
    "safety": [
        deepcopy(STATIONS["charging_station"]),
        deepcopy(STATIONS["inspection_station"]),
        deepcopy(STATIONS["safe_zone"]),
    ],
    "hazardous": [
        deepcopy(STATIONS["inspection_station"]),
        deepcopy(STATIONS["hazard_dump"]),
        deepcopy(STATIONS["obstacle_labyrinth"]),
        deepcopy(STATIONS["safe_zone"]),
    ],
    "exploration": [
        deepcopy(STATIONS["checkpoint_32"]),
        deepcopy(STATIONS["yellow_target"]),
        deepcopy(STATIONS["hazard_dump"]),
        deepcopy(STATIONS["obstacle_labyrinth"]),
        deepcopy(STATIONS["safe_zone"]),
    ],
    "guided_objects": [
        {
            **deepcopy(INTERACTABLE_OBJECTS["bottle_green"]["approach_goal"]),
            "label": "Botella verde",
            "target_name": "bottle_green",
            "object_class": "bottle",
            "guided_prompt": (
                "He llegado a la botella verde. Puedo fotografiarla, "
                "inspeccionarla o sujetarla con el brazo mock."
            ),
            "guided_options": [
                {
                    "action": "take_snapshot",
                    "label": "Hacer foto",
                    "command": "robot, saca una foto",
                },
                {
                    "action": "grasp_object",
                    "label": "Sujetar botella",
                    "command": "robot, coge la botella verde",
                },
                {
                    "action": "continue_guided_route",
                    "label": "Siguiente objetivo",
                    "command": "siguiente objetivo",
                },
            ],
        },
        {
            **deepcopy(INTERACTABLE_OBJECTS["ball_orange"]["approach_goal"]),
            "label": "Pelota naranja",
            "target_name": "ball_orange",
            "object_class": "ball",
            "guided_prompt": (
                "Estoy junto a la pelota naranja. Puedo hacer una foto, "
                "inspeccionarla o aplicar un empuje suave simulado."
            ),
            "guided_options": [
                {
                    "action": "take_snapshot",
                    "label": "Hacer foto",
                    "command": "robot, saca una foto",
                },
                {
                    "action": "push_object",
                    "label": "Empujar suave",
                    "command": "robot, empuja la pelota naranja",
                },
                {
                    "action": "continue_guided_route",
                    "label": "Siguiente objetivo",
                    "command": "siguiente objetivo",
                },
            ],
        },
        {
            **deepcopy(INTERACTABLE_OBJECTS["box_blue"]["approach_goal"]),
            "label": "Caja azul",
            "target_name": "box_blue",
            "object_class": "box",
            "guided_prompt": (
                "He alcanzado la caja azul. Como su peso no esta validado, "
                "puedo fotografiarla o inspeccionarla sin agarrarla."
            ),
            "guided_options": [
                {
                    "action": "take_snapshot",
                    "label": "Hacer foto",
                    "command": "robot, saca una foto",
                },
                {
                    "action": "inspect_object",
                    "label": "Inspeccionar",
                    "command": "robot, inspecciona la caja azul",
                },
                {
                    "action": "continue_guided_route",
                    "label": "Siguiente objetivo",
                    "command": "siguiente objetivo",
                },
            ],
        },
        {
            **deepcopy(INTERACTABLE_OBJECTS["button_red"]["approach_goal"]),
            "label": "Boton rojo",
            "target_name": "button_red",
            "object_class": "button",
            "guided_prompt": (
                "Estoy frente al boton rojo de demostracion. Puedo registrarlo "
                "con una foto o pulsarlo con el brazo mock."
            ),
            "guided_options": [
                {
                    "action": "take_snapshot",
                    "label": "Hacer foto",
                    "command": "robot, saca una foto",
                },
                {
                    "action": "press_button",
                    "label": "Pulsar boton",
                    "command": "robot, pulsa el boton rojo",
                },
                {
                    "action": "continue_guided_route",
                    "label": "Finalizar recorrido",
                    "command": "siguiente objetivo",
                },
            ],
        },
    ],
    "guided_capabilities": [
        {
            **deepcopy(STATIONS["inspection_station"]),
            "guided_prompt": (
                "Primera parada: estacion 23. Puedo inspeccionar el marcador, "
                "hacer una foto o continuar."
            ),
            "guided_options": [
                {
                    "action": "inspect_marker",
                    "label": "Inspeccionar ArUco 23",
                    "command": "robot, inspecciona el marcador 23",
                },
                {
                    "action": "take_snapshot",
                    "label": "Hacer foto",
                    "command": "robot, saca una foto",
                },
                {
                    "action": "continue_guided_route",
                    "label": "Siguiente objetivo",
                    "command": "siguiente objetivo",
                },
            ],
        },
        {
            **deepcopy(STATIONS["yellow_target"]),
            "guided_prompt": (
                "Segunda parada: objetivo amarillo. Puedo registrar una imagen, "
                "explicar su deteccion visual mock o continuar."
            ),
            "guided_options": [
                {
                    "action": "take_snapshot",
                    "label": "Hacer foto",
                    "command": "robot, saca una foto",
                },
                {
                    "action": "report_status",
                    "label": "Explicar estado",
                    "command": "robot, estado",
                },
                {
                    "action": "continue_guided_route",
                    "label": "Siguiente objetivo",
                    "command": "siguiente objetivo",
                },
            ],
        },
        {
            **deepcopy(STATIONS["charging_station"]),
            "transit_via": {
                **deepcopy(STATIONS["safe_zone"]),
                "label": "Corredor seguro hacia carga",
            },
            "guided_prompt": (
                "Tercera parada: estacion de carga. Puedo hacer una foto, "
                "informar de la pose o continuar hacia zona segura."
            ),
            "guided_options": [
                {
                    "action": "take_snapshot",
                    "label": "Hacer foto",
                    "command": "robot, saca una foto",
                },
                {
                    "action": "report_status",
                    "label": "Informar estado",
                    "command": "robot, estado",
                },
                {
                    "action": "continue_guided_route",
                    "label": "Ir a zona segura",
                    "command": "siguiente objetivo",
                },
            ],
        },
        {
            **deepcopy(STATIONS["safe_zone"]),
            "guided_prompt": (
                "Recorrido completado en zona segura. Puedo resumir el estado, "
                "hacer una ultima foto o cerrar la demostracion."
            ),
            "guided_options": [
                {
                    "action": "take_snapshot",
                    "label": "Foto final",
                    "command": "robot, saca una foto",
                },
                {
                    "action": "report_status",
                    "label": "Resumen final",
                    "command": "robot, estado",
                },
                {
                    "action": "continue_guided_route",
                    "label": "Cerrar recorrido",
                    "command": "siguiente objetivo",
                },
            ],
        },
    ],
}

SEMANTIC_OBSTACLES: list[dict[str, Any]] = [
    {
        "label": "Laberinto - barrera norte de entrada",
        "short_label": "OBS-A",
        "x_m": -1.65,
        "y_m": 0.75,
        "label_dx": -0.16,
        "label_dy": 0.24,
        "sx": 2.00,
        "sy": 0.14,
        "height_m": 0.95,
        "kind": "maze_wall",
        "maze_role": "entry_north_baffle",
        "color": (0.24, 0.43, 0.50),
    },
    {
        "label": "Laberinto - barrera sur central",
        "short_label": "OBS-B",
        "x_m": 0.75,
        "y_m": -0.65,
        "label_dx": 0.18,
        "label_dy": 0.24,
        "sx": 2.20,
        "sy": 0.14,
        "height_m": 0.95,
        "kind": "maze_wall",
        "maze_role": "central_south_baffle",
        "color": (0.24, 0.43, 0.50),
    },
    {
        "label": "Laberinto - barrera norte de salida",
        "short_label": "CIEGA",
        "x_m": 1.20,
        "y_m": 1.90,
        "label_dx": 0.0,
        "label_dy": -0.23,
        "sx": 2.00,
        "sy": 0.14,
        "height_m": 0.95,
        "kind": "maze_wall",
        "maze_role": "exit_north_baffle",
        "color": (0.24, 0.43, 0.50),
    },
    {
        "label": "Laberinto - puerta lateral oeste",
        "short_label": "PASILLO",
        "x_m": -2.55,
        "y_m": -1.80,
        "label_dx": 0.0,
        "label_dy": -0.25,
        "sx": 0.14,
        "sy": 1.30,
        "height_m": 0.95,
        "kind": "maze_wall",
        "maze_role": "west_entry_gate",
        "color": (0.24, 0.43, 0.50),
    },
    {
        "label": "Objetivo bloqueado para recovery",
        "short_label": "RECOVERY",
        "x_m": 2.55,
        "y_m": 2.65,
        "label_dx": -0.48,
        "label_dy": 0.55,
        "sx": 0.90,
        "sy": 0.90,
        "color": (0.92, 0.18, 0.18),
    },
    {
        "label": "Caja baja izquierda",
        "short_label": "CAJA",
        "x_m": -1.45,
        "y_m": 0.85,
        "label_dx": -0.26,
        "label_dy": -0.28,
        "sx": 0.34,
        "sy": 0.42,
        "color": (0.5, 0.36, 0.22),
    },
    {
        "label": "Laberinto - puerta lateral este",
        "short_label": "PASO-S",
        "x_m": 2.55,
        "y_m": 0.65,
        "label_dx": 0.26,
        "label_dy": -0.22,
        "sx": 0.14,
        "sy": 1.30,
        "height_m": 0.95,
        "kind": "maze_wall",
        "maze_role": "east_exit_gate",
        "color": (0.24, 0.43, 0.50),
    },
    {
        "label": "Mesa de trabajo central",
        "short_label": "OF-MESA1",
        "x_m": 0.20,
        "y_m": -0.95,
        "sx": 1.05,
        "sy": 0.55,
        "height_m": 0.74,
        "kind": "desk",
        "color": (0.44, 0.27, 0.13),
    },
    {
        "label": "Mesa de trabajo norte",
        "short_label": "OF-MESA2",
        "x_m": 1.95,
        "y_m": 2.55,
        "sx": 0.90,
        "sy": 0.50,
        "height_m": 0.74,
        "kind": "desk",
        "color": (0.38, 0.24, 0.14),
    },
    {
        "label": "Armario de archivo",
        "short_label": "OF-ARM",
        "x_m": 2.75,
        "y_m": -2.25,
        "sx": 0.30,
        "sy": 0.95,
        "height_m": 1.10,
        "kind": "cabinet",
        "color": (0.28, 0.34, 0.40),
    },
    {
        "label": "Separador de oficina",
        "short_label": "OF-PANEL",
        "x_m": -0.25,
        "y_m": -1.90,
        "sx": 1.20,
        "sy": 0.10,
        "height_m": 1.15,
        "kind": "divider",
        "color": (0.20, 0.48, 0.58),
    },
    {
        "label": "Mesa auxiliar noroeste",
        "short_label": "OF-MESA3",
        "x_m": -0.75,
        "y_m": 3.10,
        "sx": 0.88,
        "sy": 0.48,
        "height_m": 0.72,
        "kind": "desk",
        "color": (0.34, 0.24, 0.16),
    },
    {
        "label": "Armario bajo norte",
        "short_label": "OF-ARM2",
        "x_m": 0.05,
        "y_m": 3.08,
        "sx": 0.34,
        "sy": 0.72,
        "height_m": 0.92,
        "kind": "cabinet",
        "color": (0.32, 0.38, 0.43),
    },
    {
        "label": "Separador lateral sureste",
        "short_label": "OF-PNL2",
        "x_m": 1.35,
        "y_m": -2.58,
        "sx": 1.05,
        "sy": 0.10,
        "height_m": 1.05,
        "kind": "divider",
        "color": (0.24, 0.50, 0.52),
    },
]

SCENARIOS: dict[str, dict[str, Any]] = {
    "lab_basic": {
        "label": "Laboratorio basico",
        "description": "Mapa pequeno y limpio para explicar voz, parada y navegacion simple.",
        "station_keys": ["safe_zone", "inspection_station", "checkpoint_32"],
        "interactable_keys": ["ball_orange", "bottle_green"],
        "obstacle_short_labels": ["CAJA"],
        "recommended_use": "exposicion tecnica inicial y regresion visual rapida",
    },
    "lab_semantic": {
        "label": "Laboratorio semantico completo",
        "description": (
            "Escenario principal abierto con zonas, objetos y rutas HRI repetibles."
        ),
        "station_keys": list(STATIONS.keys()),
        "interactable_keys": list(INTERACTABLE_OBJECTS.keys()),
        # La demo HRI no reutiliza el circuito central de Nav2. Conserva solo
        # el objetivo periférico de recovery; los obstáculos densos viven en
        # lab_obstacles y lab_stress.
        "obstacle_short_labels": ["RECOVERY"],
        "recommended_use": "demo principal con RViz, Gazebo, Nav2 y voz",
    },
    "lab_obstacles": {
        "label": "Laboratorio de obstaculos",
        "description": (
            "Laberinto navegable de corredores amplios con entrada, giros y salida "
            "visibles para validar Nav2 sin encerrar los objetivos."
        ),
        "station_keys": ["safe_zone", "obstacle_labyrinth", "checkpoint_32"],
        "interactable_keys": ["box_blue"],
        "obstacle_short_labels": ["OBS-A", "OBS-B", "CIEGA", "PASILLO", "PASO-S"],
        "recommended_use": "pruebas Nav2, geofence, recovery y parada",
    },
    "lab_interaction": {
        "label": "Laboratorio de interaccion",
        "description": "Objetos portables simples para conversacion e inspeccion.",
        "station_keys": [
            "safe_zone",
            "inspection_station",
            "pickup_station",
            "yellow_target",
        ],
        "interactable_keys": list(INTERACTABLE_OBJECTS.keys()),
        "obstacle_short_labels": ["CAJA"],
        "recommended_use": "botella, pelota, caja, boton, ArUco y camaras mock",
    },
    "lab_discovery": {
        "label": "Laboratorio abierto de descubrimiento",
        "description": (
            "Interior abierto con perimetro fisico observable y objetos variables. "
            "La camara orbital construye el inventario sin mover la base."
        ),
        "station_keys": ["safe_zone", "checkpoint_32", "yellow_target"],
        # Los objetos visibles se generan por semilla y la camara orbital simulada
        # los publica al arrancar. Un refresco posterior permite detectar cambios
        # sin imponer una rotacion de la base.
        "interactable_keys": [
            "ball_orange",
            "bottle_green",
            "box_blue",
            "button_red",
        ],
        "generated_interactables": "seeded_discovery",
        # AMCL necesita que el perimetro ocupado del mapa tenga la misma geometria
        # observable en Gazebo. El interior sigue libre y los objetos descubiertos
        # permanecen fuera del mapa estatico para entrar por laser/costmap dinamico.
        "physical_boundary": True,
        "obstacle_short_labels": [],
        "recommended_use": (
            "prototipo sim-to-real orbital-first con objetos no mapeados y "
            "refresco visual bajo demanda"
        ),
    },
    "lab_office": {
        "label": "Oficina interactiva",
        "description": (
            "Oficina realista y navegable con mobiliario, zonas y objetos HRI "
            "del catalogo estable."
        ),
        "station_keys": [
            "safe_zone",
            "inspection_station",
            "pickup_station",
            "charging_station",
            "checkpoint_32",
            "yellow_target",
        ],
        "interactable_keys": list(INTERACTABLE_OBJECTS.keys()),
        "obstacle_short_labels": [
            "OF-MESA1",
            "OF-MESA2",
            "OF-ARM",
            "OF-PANEL",
            "OF-MESA3",
            "OF-ARM2",
            "OF-PNL2",
        ],
        "recommended_use": (
            "demostracion visual en un entorno de oficina con Nav2, voz y "
            "acciones sobre objetos"
        ),
    },
    "lab_stress": {
        "label": "Laboratorio stress",
        "description": (
            "Escenario completo con objetivo de recovery bloqueado, destinos HRI "
            "libres y recuperacion esperada."
        ),
        "station_keys": list(STATIONS.keys()),
        "interactable_keys": list(INTERACTABLE_OBJECTS.keys()),
        # El slalom completo pertenece a lab_obstacles. Reutilizarlo aqui
        # taparia destinos que este escenario anuncia como disponibles.
        "obstacle_short_labels": ["RECOVERY", "CAJA"],
        "recommended_use": "smokes severos, objetivo imposible y saturacion de ordenes",
    },
}


def scenario_visual_catalog(
    name: str,
) -> tuple[
    dict[str, Any],
    dict[str, dict[str, Any]],
    dict[str, dict[str, Any]],
    list[dict[str, Any]],
]:
    """Return the visible subset for a deterministic simulation scenario."""

    if name not in SCENARIOS:
        raise ValueError(
            f"Escenario no soportado: {name}. Disponibles: {', '.join(sorted(SCENARIOS))}"
        )
    definition = deepcopy(SCENARIOS[name])
    station_keys = [str(item) for item in definition["station_keys"]]
    interactable_keys = [str(item) for item in definition["interactable_keys"]]
    obstacle_short_labels = {str(item) for item in definition["obstacle_short_labels"]}
    stations = {key: deepcopy(STATIONS[key]) for key in station_keys}
    if name == "lab_discovery":
        interactables = build_discovery_interactables()
    else:
        interactables = {
            key: deepcopy(INTERACTABLE_OBJECTS[key]) for key in interactable_keys
        }
    obstacles = [
        deepcopy(obstacle)
        for obstacle in SEMANTIC_OBSTACLES
        if str(obstacle["short_label"]) in obstacle_short_labels
    ]
    return definition, stations, interactables, obstacles


def point_inside_geofence(x_m: float, y_m: float) -> bool:
    inside = False
    points = GEOFENCE_POLYGON
    j = len(points) - 1
    for i, (xi, yi) in enumerate(points):
        xj, yj = points[j]
        if ((yi > y_m) != (yj > y_m)) and (
            x_m < (xj - xi) * (y_m - yi) / ((yj - yi) or 1e-9) + xi
        ):
            inside = not inside
        j = i
    return inside
