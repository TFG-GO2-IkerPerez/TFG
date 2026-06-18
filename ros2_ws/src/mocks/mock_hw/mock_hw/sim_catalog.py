from __future__ import annotations

from copy import deepcopy
from typing import Any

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
    },
    "safe_zone": {
        "label": "Zona Segura / Inicio",
        "short_label": "SAFE\nBASE",
        "zone_type": "safe",
        "x_m": -2.0,
        "y_m": -0.5,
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
    },
}

INTERACTABLE_OBJECTS: dict[str, dict[str, Any]] = {
    "bottle_green": {
        "label": "Botella verde - objeto fragil",
        "short_label": "BOT\nFRAGIL",
        "object_class": "bottle",
        "x_m": -2.35,
        "y_m": 1.2,
        "yaw_deg": 0.0,
        "label_dx": -0.34,
        "label_dy": 0.28,
        "collision": (0.14, 0.14, 0.31),
        # Aproximacion oeste conservadora: mantiene la botella visible sin dejar
        # al robot pegado al objeto, para poder encadenar otra orden Nav2.
        "approach_goal": {"x_m": -3.05, "y_m": 0.55, "yaw_deg": 55.0},
        "risk": "fragile_or_spillable",
        "color": (0.05, 0.58, 0.22),
    },
    "ball_orange": {
        "label": "Pelota naranja - empuje suave",
        "short_label": "BALL\nEMPUJE",
        "object_class": "ball",
        "x_m": -2.05,
        "y_m": 2.65,
        "yaw_deg": 0.0,
        "label_dx": -0.28,
        "label_dy": 0.28,
        "collision": (0.2, 0.2, 0.2),
        # Aproximacion sur-central: mantiene la pelota visible y deja margen al
        # local costmap; la pose oeste antigua era libre en el mapa, pero hacia
        # fallar el progreso Nav2 al encadenar la ruta guiada desde botella.
        "approach_goal": {"x_m": -2.0, "y_m": 1.4, "yaw_deg": 90.0},
        "risk": "low_if_area_clear",
        "color": (1.0, 0.28, 0.02),
    },
    "box_blue": {
        "label": "Caja azul - inspeccion sin contacto",
        "short_label": "BOX\nINS",
        "object_class": "box",
        "x_m": 2.18,
        "y_m": 0.35,
        "yaw_deg": 0.0,
        "label_dx": 0.3,
        "label_dy": 0.24,
        "collision": (0.26, 0.22, 0.24),
        # Aproximacion norte despejada, mirando al sur. Evita el corredor PASO-S
        # al venir desde la pelota y no colapsa sobre yellow_target (1.55, 0.95).
        "approach_goal": {"x_m": 2.35, "y_m": 1.3, "yaw_deg": 270.0},
        "risk": "unknown_weight",
        "color": (0.08, 0.48, 0.95),
    },
    "button_red": {
        "label": "Boton rojo - pulsado pendiente D1",
        "short_label": "BTN\nD1",
        "object_class": "button",
        "x_m": 2.72,
        "y_m": -0.42,
        "yaw_deg": 90.0,
        "label_dx": -0.42,
        "label_dy": -0.32,
        "collision": (0.34, 0.28, 0.46),
        # Aproximacion norte despejada, mirando al sur hacia el boton. Evita el
        # keepout sureste y no obliga a cruzar el pasillo inferior desde la caja.
        "approach_goal": {"x_m": 2.55, "y_m": 0.95, "yaw_deg": 270.0},
        "risk": "medium",
        "color": (0.95, 0.08, 0.06),
    },
}

MARKER_GOALS: dict[str, dict[str, Any]] = {
    "23": {"x_m": 1.0, "y_m": 1.55, "yaw_deg": 90.0, "marker_id": "23"},
    "1": {"x_m": -0.4, "y_m": 0.85, "yaw_deg": 90.0, "marker_id": "1"},
    "5": {"x_m": 1.55, "y_m": -1.25, "yaw_deg": 180.0, "marker_id": "5"},
    "7": {"x_m": -0.95, "y_m": -1.2, "yaw_deg": 180.0, "marker_id": "7"},
    "31": {"x_m": 0.25, "y_m": -2.2, "yaw_deg": 90.0, "marker_id": "31"},
    "32": {"x_m": -1.05, "y_m": 1.85, "yaw_deg": 45.0, "marker_id": "32"},
    "40": {"x_m": 1.34, "y_m": 0.84, "yaw_deg": 90.0, "marker_id": "40"},
}

# Puntos de repliegue a "zona segura" para abort/return: si Nav2 no consigue llegar a
# safe_zone (ruta bloqueada por obstaculos del mapa semantico), el runtime prueba el
# siguiente punto abierto. Todos dentro del geofence y lejos (>0.5 m) de los
# SEMANTIC_OBSTACLES, en la esquina suroeste despejada. GARANTIZA que el abort siempre
# tenga una ruta viable; agotados, el robot para de forma segura (nunca queda colgado).
SAFE_ZONE_FALLBACKS: list[dict[str, Any]] = [
    {"x_m": -2.0, "y_m": -0.5, "yaw_deg": 0.0, "label": "Zona segura"},
    {"x_m": -2.6, "y_m": -0.5, "yaw_deg": 0.0, "label": "Zona segura (oeste)"},
    {"x_m": -2.0, "y_m": -1.8, "yaw_deg": 0.0, "label": "Zona segura (sur)"},
    {"x_m": -2.8, "y_m": -2.2, "yaw_deg": 0.0, "label": "Esquina segura SO"},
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
            "transit_via": {
                **deepcopy(STATIONS["safe_zone"]),
                "label": "Corredor seguro hacia pelota",
            },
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
            "transit_via": {
                **deepcopy(STATIONS["safe_zone"]),
                "label": "Corredor seguro hacia caja",
            },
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
            "transit_via": {
                **deepcopy(STATIONS["safe_zone"]),
                "label": "Corredor seguro hacia boton",
            },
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
            "transit_via": {
                **deepcopy(STATIONS["safe_zone"]),
                "label": "Corredor seguro hacia objetivo visual",
            },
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
        "label": "Columna estrecha A",
        "short_label": "OBS-A",
        "x_m": 0.35,
        "y_m": -0.35,
        "label_dx": -0.16,
        "label_dy": 0.24,
        "sx": 0.18,
        "sy": 0.18,
        "color": (0.72, 0.76, 0.78),
    },
    {
        "label": "Columna estrecha B",
        "short_label": "OBS-B",
        "x_m": 0.85,
        "y_m": -0.35,
        "label_dx": 0.18,
        "label_dy": 0.24,
        "sx": 0.18,
        "sy": 0.18,
        "color": (0.72, 0.76, 0.78),
    },
    {
        "label": "Esquina ciega",
        "short_label": "CIEGA",
        "x_m": 0.55,
        "y_m": -1.02,
        "label_dx": 0.0,
        "label_dy": -0.23,
        "sx": 0.88,
        "sy": 0.12,
        "color": (0.44, 0.47, 0.5),
    },
    {
        "label": "Pasillo estrecho",
        "short_label": "PASILLO",
        "x_m": -0.15,
        "y_m": -1.65,
        "label_dx": 0.0,
        "label_dy": -0.25,
        "sx": 1.12,
        "sy": 0.12,
        "color": (0.44, 0.47, 0.5),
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
        "label": "Paso en S",
        "short_label": "PASO-S",
        "x_m": 1.35,
        "y_m": -0.55,
        "label_dx": 0.26,
        "label_dy": -0.22,
        "sx": 0.18,
        "sy": 0.92,
        "color": (0.36, 0.4, 0.44),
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
        "description": "Escenario principal con zonas, objetos, obstaculos y rutas HRI.",
        "station_keys": list(STATIONS.keys()),
        "interactable_keys": list(INTERACTABLE_OBJECTS.keys()),
        "obstacle_short_labels": [
            str(item["short_label"]) for item in SEMANTIC_OBSTACLES
        ],
        "recommended_use": "demo principal con RViz, Gazebo, Nav2 y voz",
    },
    "lab_obstacles": {
        "label": "Laboratorio de obstaculos",
        "description": "Pasillos, columnas y esquina ciega para tensionar costmaps.",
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
    "lab_stress": {
        "label": "Laboratorio stress",
        "description": "Escenario completo con objetivo encerrado y recuperacion esperada.",
        "station_keys": list(STATIONS.keys()),
        "interactable_keys": list(INTERACTABLE_OBJECTS.keys()),
        "obstacle_short_labels": [
            str(item["short_label"]) for item in SEMANTIC_OBSTACLES
        ],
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
