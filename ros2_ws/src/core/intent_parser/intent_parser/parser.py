from __future__ import annotations

import re
import unicodedata

from .models import CommandAction, CommandTarget, HighLevelCommand


class RuleIntentParser:
    _NUMBER_WORDS: dict[str, float] = {
        "un": 1.0,
        "uno": 1.0,
        "una": 1.0,
        "dos": 2.0,
        "tres": 3.0,
        "cuatro": 4.0,
        "cinco": 5.0,
        "diez": 10.0,
        "quince": 15.0,
        "veinte": 20.0,
        "treinta": 30.0,
        "cuarenta": 40.0,
        "cincuenta": 50.0,
    }

    # Pose de aproximacion (approach_goal) de los objetos conocidos del mundo
    # semantico de simulacion, indexada por (color, clase). INTERIM: idealmente la
    # capa de ejecucion (sim runtime) resolveria target_name -> coords leyendo
    # mock_hw/sim_catalog.py; aqui se embeben para que el objetivo visual vaya al
    # sitio REAL del objeto (no a coordenadas genericas) sin acoplar core->mock.
    # Mantener en sync con INTERACTABLE_OBJECTS de sim_catalog.py.
    _SIM_OBJECT_APPROACH: dict[tuple[str, str], tuple[float, float, float]] = {
        ("orange", "ball"): (-1.25, 2.35, 159.0),
        ("green", "bottle"): (-2.15, 0.35, 77.0),
        ("blue", "box"): (1.25, 1.05, 323.0),
        ("red", "button"): (2.05, -0.65, 20.0),
    }

    def parse(self, text: str, source: str = "text") -> HighLevelCommand:
        normalized = self._normalize(text)

        for parser in (
            self._parse_emergency_abort,
            self._parse_stop,
            self._parse_status,
            self._parse_snapshot,
            self._parse_return_home,
            self._parse_charging_station,
            self._parse_hazard_patrol,
            self._parse_hazard_inspection,
            self._parse_guided_route,
            self._parse_exploration,
            self._parse_arm_pose,
            self._parse_object_manipulation,
            self._parse_go_to_pose,
            self._parse_marker_task,
            self._parse_gripper,
            self._parse_inspect,
            self._parse_visual_target,
            self._parse_patrol,
            self._parse_turn,
            self._parse_move,
        ):
            command = parser(normalized, text, source)
            if command:
                return command

        return HighLevelCommand(
            raw_text=text,
            normalized_text=normalized,
            action=CommandAction.UNKNOWN,
            target=CommandTarget.UNKNOWN,
            confidence=0.0,
            source=source,
            matched_rule="unknown",
        )

    _PARA_DIRECTIONAL_FOLLOWERS = (
        "adelante",
        "delante",
        "atras",
        "detras",
        "alla",
        "alli",
        "arriba",
        "abajo",
    )
    _PARA_DIRECTIONAL_ARTICLE_TARGETS = ("derecha", "izquierda", "frente")
    _PARA_IMPERATIVE_PREFIXES = {
        "asistente",
        "eh",
        "ey",
        "favor",
        "no",
        "oye",
        "por",
        "robot",
    }

    def _is_stop_para(self, normalized: str) -> bool:
        # "para" imperativo (STOP) vs preposicional ("gira para la derecha").
        # Solo se acepta como STOP en posicion de comando; la parada roja y el
        # resto de expresiones inequivocas siguen teniendo prioridad fail-safe.
        tokens = [token.strip(".,;:!?") for token in normalized.split()]
        for index, token in enumerate(tokens):
            if token != "para":
                continue
            # El imperativo aparece al principio de la orden, tras un vocativo o
            # tras cortesia. Con contenido semantico previo, "para" es preposicion:
            # "opciones para la pelota" o "foto para el informe".
            if any(
                prefix not in self._PARA_IMPERATIVE_PREFIXES
                for prefix in tokens[:index]
            ):
                continue
            follower = tokens[index + 1] if index + 1 < len(tokens) else ""
            second = tokens[index + 2] if index + 2 < len(tokens) else ""
            if follower in self._PARA_DIRECTIONAL_FOLLOWERS:
                continue
            if (
                follower in ("la", "el")
                and second in self._PARA_DIRECTIONAL_ARTICLE_TARGETS
            ):
                continue
            return True
        return False

    def _parse_stop(
        self, normalized: str, raw_text: str, source: str
    ) -> HighLevelCommand | None:
        stop_words = (
            "stop",
            "deten",
            "detente",
            "parar",
            "cancela",
            "aborta",
            "interrumpe",
            "quieto",
        )
        stop_phrases = (
            "no te muevas",
            "no sigas",
            "para ahora",
            "para ya",
            "corta la ejecucion",
            "corta ejecucion",
            "corta la tarea",
            "detente ahora",
            "interrumpe la orden",
            "interrumpe la tarea",
            "aborta la orden",
            "aborta la tarea",
        )
        if (
            any(self._contains_phrase(normalized, word) for word in stop_words)
            or any(self._contains_phrase(normalized, phrase) for phrase in stop_phrases)
            or self._is_stop_para(normalized)
        ):
            return HighLevelCommand(
                raw_text=raw_text,
                normalized_text=normalized,
                action=CommandAction.STOP,
                target=CommandTarget.SYSTEM,
                confidence=0.99,
                source=source,
                matched_rule="stop",
            )
        return None

    def _parse_emergency_abort(
        self, normalized: str, raw_text: str, source: str
    ) -> HighLevelCommand | None:
        emergency_phrases = (
            "abort emergencia",
            "aborta emergencia",
            "aborta a zona segura",
            "emergencia zona segura",
            "escape a zona segura",
            "parada segura",
            "emergency abort",
            "emergency safe zone",
        )
        if not any(phrase in normalized for phrase in emergency_phrases):
            return None

        return HighLevelCommand(
            raw_text=raw_text,
            normalized_text=normalized,
            action=CommandAction.EMERGENCY_ABORT_TO_SAFE_ZONE,
            target=CommandTarget.SYSTEM,
            parameters={
                "location_name": "safe_zone",
                "x_m": 0.6,
                "y_m": 0.6,
                "yaw_deg": 0.0,
                "priority": "emergency",
            },
            confidence=0.99,
            source=source,
            matched_rule="emergency_abort_to_safe_zone",
        )

    def _parse_status(
        self, normalized: str, raw_text: str, source: str
    ) -> HighLevelCommand | None:
        status_words = (
            "estado",
            "status",
            "como estas",
            "diagnostico",
            "resume",
            "que puedo hacer",
            "que puedes hacer",
        )
        if any(self._contains_phrase(normalized, word) for word in status_words):
            return HighLevelCommand(
                raw_text=raw_text,
                normalized_text=normalized,
                action=CommandAction.REPORT_STATUS,
                target=CommandTarget.SYSTEM,
                confidence=0.95,
                source=source,
                matched_rule="report_status",
            )
        return None

    def _parse_snapshot(
        self, normalized: str, raw_text: str, source: str
    ) -> HighLevelCommand | None:
        snapshot_words = (
            "captura",
            "saca foto",
            "sacar foto",
            "foto",
            "snapshot",
            "imagen",
            "camara",
            "camera",
            "orbital",
            "externa",
            "external",
            "realsense",
            "ensename",
            "ensena",
            "muestrame",
            "visualiza",
            "ensenamelo",
            "muestramelo",
        )
        if not any(self._contains_phrase(normalized, word) for word in snapshot_words):
            return None

        external_camera_words = ("orbital", "externa", "external", "realsense")
        front_camera_words = ("frontal", "front", "delantera")
        camera = "front"
        if any(self._contains_phrase(normalized, word) for word in front_camera_words):
            camera = "front"
        if any(
            self._contains_phrase(normalized, word) for word in external_camera_words
        ):
            camera = "external"
        parameters: dict[str, str] = {"camera": camera}
        target_name = self._extract_target_name(normalized)
        camera_only_tokens = {
            "camara",
            "camera",
            "externa",
            "external",
            "orbital",
            "realsense",
            "frontal",
            "front",
            "delantera",
            "imagen",
            "foto",
            "fotografia",
            "con",
        }
        if target_name and not set(target_name.split()) <= camera_only_tokens:
            parameters["target_name"] = target_name
        parameters.update(self._extract_object_reference(normalized))

        return HighLevelCommand(
            raw_text=raw_text,
            normalized_text=normalized,
            action=CommandAction.TAKE_SNAPSHOT,
            target=CommandTarget.VISION,
            parameters=parameters,
            confidence=0.93,
            source=source,
            matched_rule="take_snapshot",
        )

    def _parse_return_home(
        self, normalized: str, raw_text: str, source: str
    ) -> HighLevelCommand | None:
        home_phrases = (
            "vuelve a casa",
            "vuelve al origen",
            "regresa al origen",
            "return home",
            "home",
        )
        if not any(phrase in normalized for phrase in home_phrases):
            return None

        return HighLevelCommand(
            raw_text=raw_text,
            normalized_text=normalized,
            action=CommandAction.RETURN_HOME,
            target=CommandTarget.BASE,
            parameters={"x_m": 0.6, "y_m": 0.6, "yaw_deg": 0.0},
            confidence=0.91,
            source=source,
            matched_rule="return_home",
        )

    def _parse_charging_station(
        self, normalized: str, raw_text: str, source: str
    ) -> HighLevelCommand | None:
        phrases = (
            "ve a cargar",
            "vete a cargar",
            "estacion de carga",
            "zona de carga",
            "cargador",
            "bateria",
            "punto de bateria",
            "recarga bateria",
            "carga bateria",
            "recarga energetica",
            "charging station",
        )
        if not any(phrase in normalized for phrase in phrases):
            return None

        return HighLevelCommand(
            raw_text=raw_text,
            normalized_text=normalized,
            action=CommandAction.GO_TO_CHARGING_STATION,
            target=CommandTarget.BASE,
            parameters={
                "location_name": "charging_station",
                "x_m": -1.5,
                "y_m": -1.2,
                "yaw_deg": 180.0,
            },
            confidence=0.91,
            source=source,
            matched_rule="go_to_charging_station",
        )

    def _parse_hazard_patrol(
        self, normalized: str, raw_text: str, source: str
    ) -> HighLevelCommand | None:
        if "patrulla" not in normalized and "ronda" not in normalized:
            return None
        if not any(
            word in normalized for word in ("riesgo", "peligro", "peligrosas", "hazard")
        ):
            return None

        return HighLevelCommand(
            raw_text=raw_text,
            normalized_text=normalized,
            action=CommandAction.PATROL_HAZARDOUS_ZONES,
            target=CommandTarget.BASE,
            parameters={"route_name": "hazardous", "dwell_time_s": 2.0},
            confidence=0.9,
            source=source,
            matched_rule="patrol_hazardous_zones",
        )

    def _parse_hazard_inspection(
        self, normalized: str, raw_text: str, source: str
    ) -> HighLevelCommand | None:
        inspect_words = ("inspecciona", "inspeccionar", "revisa", "examina", "mira")
        hazard_words = (
            "riesgo",
            "peligro",
            "peligrosa",
            "vertedero",
            "vertido",
            "hazard",
        )
        if not any(word in normalized for word in inspect_words):
            return None
        if not any(word in normalized for word in hazard_words):
            return None

        return HighLevelCommand(
            raw_text=raw_text,
            normalized_text=normalized,
            action=CommandAction.INSPECT_HAZARD_ZONE,
            target=CommandTarget.TASK,
            parameters={
                "location_name": "hazard_dump",
                "x_m": 1.85,
                "y_m": -1.35,
                "yaw_deg": 180.0,
            },
            confidence=0.9,
            source=source,
            matched_rule="inspect_hazard_zone",
        )

    def _parse_exploration(
        self, normalized: str, raw_text: str, source: str
    ) -> HighLevelCommand | None:
        scan_phrases = (
            "que hay ahi",
            "que hay delante",
            "que hay enfrente",
            "haz un escaneo",
            "inicia el escaneo",
            "haz un barrido",
            "barrido 360",
            "mira toda la habitacion",
            "mira toda la sala",
            "revisa que hay en la sala",
            "escanea",
            "reconoce objetos",
        )
        direct_scan_request = any(phrase in normalized for phrase in scan_phrases)
        if not direct_scan_request and not any(
            word in normalized
            for word in ("explora", "explorar", "descubre", "mapea", "reconoce")
        ):
            return None
        if not direct_scan_request and not any(
            word in normalized
            for word in ("laboratorio", "entorno", "mapa", "circuito")
        ):
            return None

        return HighLevelCommand(
            raw_text=raw_text,
            normalized_text=normalized,
            action=CommandAction.EXPLORE_ENVIRONMENT,
            target=CommandTarget.VISION,
            parameters={
                "route_name": "exploration",
                # Hardware keeps the orbital, non-moving observation contract.
                # The simulation adapter may turn a genuine exploration request
                # into a finite narrated tour without changing that real boundary.
                "mode": "orbital_refresh",
                "presentation_tour": not direct_scan_request,
            },
            confidence=0.86,
            source=source,
            matched_rule="explore_environment",
        )

    def _parse_guided_route(
        self, normalized: str, raw_text: str, source: str
    ) -> HighLevelCommand | None:
        continue_phrases = (
            "siguiente objetivo",
            "siguiente punto",
            "continua el recorrido",
            "continua la ruta",
            "seguimos con la ruta",
            "vamos al siguiente",
        )
        if any(phrase in normalized for phrase in continue_phrases):
            return HighLevelCommand(
                raw_text=raw_text,
                normalized_text=normalized,
                action=CommandAction.CONTINUE_GUIDED_ROUTE,
                target=CommandTarget.TASK,
                parameters={},
                confidence=0.95,
                source=source,
                matched_rule="continue_guided_route",
            )

        guided_words = ("guiada", "guiado", "interactiva", "interactivo")
        route_words = ("ruta", "recorrido", "demo", "demostracion", "tour")
        if not any(word in normalized for word in guided_words):
            return None
        if not any(word in normalized for word in route_words):
            return None

        route_name = (
            "guided_capabilities"
            if any(
                word in normalized
                for word in ("capacidad", "capacidades", "completa", "sistema")
            )
            else "guided_objects"
        )
        return HighLevelCommand(
            raw_text=raw_text,
            normalized_text=normalized,
            action=CommandAction.GUIDED_DEMO_ROUTE,
            target=CommandTarget.TASK,
            parameters={"route_name": route_name, "interactive": True},
            confidence=0.92,
            source=source,
            matched_rule="guided_demo_route",
        )

    def _parse_object_manipulation(
        self, normalized: str, raw_text: str, source: str
    ) -> HighLevelCommand | None:
        object_aliases = {
            "pelota": ("ball_orange", "ball"),
            "balon": ("ball_orange", "ball"),
            "bola": ("ball_orange", "ball"),
            "botella": ("bottle_green", "bottle"),
            "cubo blando": ("soft_object", "soft_object"),
            "objeto blando": ("soft_object", "soft_object"),
            "caja": ("box_blue", "box"),
            "boton": ("button_red", "button"),
            "pulsador": ("button_red", "button"),
        }
        target = next(
            (
                value
                for alias, value in object_aliases.items()
                if self._contains_phrase(normalized, alias)
            ),
            None,
        )
        if target is None:
            return None
        target_name, object_class = target

        if any(
            self._contains_phrase(normalized, word)
            for word in ("empuja", "empujar", "desplaza suavemente")
        ):
            return HighLevelCommand(
                raw_text=raw_text,
                normalized_text=normalized,
                action=CommandAction.PUSH_OBJECT,
                target=CommandTarget.TASK,
                parameters={
                    "target_name": target_name,
                    "object_class": object_class,
                    "distance_m": 0.18,
                    "force_profile": "gentle_bounded",
                },
                confidence=0.93,
                source=source,
                matched_rule="push_object",
            )

        if any(
            self._contains_phrase(normalized, word)
            for word in (
                "suelta",
                "soltar",
                "deja",
                "dejar",
                "posa",
                "posar",
                "deposita",
                "depositar",
            )
        ):
            return HighLevelCommand(
                raw_text=raw_text,
                normalized_text=normalized,
                action=CommandAction.GRIPPER_OPEN,
                target=CommandTarget.ARM,
                parameters={
                    "target_name": target_name,
                    "object_class": object_class,
                    "release_profile": "controlled_place",
                },
                confidence=0.93,
                source=source,
                matched_rule="release_object",
            )

        if any(
            self._contains_phrase(normalized, word)
            for word in ("coge", "coger", "agarra", "agarrar", "sujeta", "sujetar")
        ):
            return HighLevelCommand(
                raw_text=raw_text,
                normalized_text=normalized,
                action=CommandAction.GRASP_OBJECT,
                target=CommandTarget.ARM,
                parameters={
                    "target_name": target_name,
                    "object_class": object_class,
                    "grasp_profile": "gentle",
                },
                confidence=0.91,
                source=source,
                matched_rule="grasp_object",
            )

        if object_class == "button" and any(
            self._contains_phrase(normalized, word)
            for word in ("pulsa", "pulsar", "presiona", "presionar", "toca")
        ):
            return HighLevelCommand(
                raw_text=raw_text,
                normalized_text=normalized,
                action=CommandAction.PRESS_BUTTON,
                target=CommandTarget.ARM,
                parameters={
                    "target_name": target_name,
                    "object_class": object_class,
                    "press_profile": "single_gentle",
                },
                confidence=0.93,
                source=source,
                matched_rule="press_button",
            )
        return None

    def _resolve_visual_goal(
        self, color: str | None, object_class: str | None
    ) -> tuple[float, float, float]:
        """Coordenadas de aproximacion de un objetivo visual.

        Prioridad: (1) coincidencia exacta color+clase; (2) si la clase tiene un unico
        objeto en el catalogo, ese ("la botella" -> botella verde, aunque no se diga el
        color); (3) pose generica de busqueda visual (no se conoce el objeto).
        """
        exact = self._SIM_OBJECT_APPROACH.get((color or "", object_class or ""))
        if exact is not None:
            return exact
        if object_class:
            matches = [
                coords
                for (_color, cls), coords in self._SIM_OBJECT_APPROACH.items()
                if cls == object_class
            ]
            if len(matches) == 1:
                return matches[0]
        return (1.55, 0.95, 90.0)

    def _parse_visual_target(
        self, normalized: str, raw_text: str, source: str
    ) -> HighLevelCommand | None:
        color_aliases = {
            "amarillo": "yellow",
            "amarilla": "yellow",
            "yellow": "yellow",
            "naranja": "orange",
            "orange": "orange",
            # ASR may preserve the Portuguese cognate in noisy speech.
            "laranja": "orange",
            "verde": "green",
            "green": "green",
            "azul": "blue",
            "blue": "blue",
            "rojo": "red",
            "roja": "red",
            "red": "red",
            "gris": "gray",
            "gray": "gray",
            "grey": "gray",
        }
        object_aliases = {
            "punto": "target",
            "objetivo": "target",
            "target": "target",
            "pelota": "ball",
            "balon": "ball",
            "cubo": "soft_object",
            "bloque": "soft_object",
            "cono": "cone",
            "botella": "bottle",
            "vaso": "cup",
            "taza": "cup",
            "caja": "box",
            "boton": "button",
            "mochila": "backpack",
            "macuto": "backpack",
            "silla": "chair",
            "asiento": "chair",
            "persona": "person",
            "humano": "person",
            "usuario": "person",
        }
        task_words = (
            "busca",
            "encuentra",
            "localiza",
            "ve a",
            "ve al",
            "ve hacia",
            "ve junto",
            "vete a",
            "vete hacia",
            "acercate",
            "acercarte",
            # Faster-Whisper may clip the first syllable of "acercate".
            "recate",
            "acerca a",
            "aproximate",
            "aproxima",
            "dirigete",
            "muevete hacia",
            "anda a",
            "anda hacia",
            "ponte cerca",
            "ponte junto",
            "junto a",
            "cerca de",
            "al lado de",
            "desplazate",
            "llega a",
            "navega hacia",
            "inspecciona",
        )
        if not any(self._contains_phrase(normalized, word) for word in task_words):
            return None
        color = next(
            (
                value
                for word, value in color_aliases.items()
                if self._contains_phrase(normalized, word)
            ),
            None,
        )
        object_class = next(
            (
                value
                for word, value in object_aliases.items()
                if self._contains_phrase(normalized, word)
            ),
            None,
        )
        if color is None and object_class is None:
            return None
        if color is None and object_class == "target":
            return None
        # Una persona SI se puede aproximar (a distancia social de seguridad) y
        # observar, pero NUNCA empujar/agarrar/pulsar: ese contacto lo bloquea el
        # SafetySupervisor. La distancia de parada la garantiza el standoff (mayor
        # para persona) al construir el approach_goal.
        target_name = "_".join(
            item for item in (color, object_class or "target") if item
        )
        # Coords del objeto REAL: exacto (color,clase); si no, el unico objeto de esa
        # clase ("la botella" -> botella verde); si no, pose generica de busqueda.
        goal_x, goal_y, goal_yaw = self._resolve_visual_goal(color, object_class)

        return HighLevelCommand(
            raw_text=raw_text,
            normalized_text=normalized,
            action=CommandAction.FIND_VISUAL_TARGET,
            target=CommandTarget.TASK,
            parameters={
                "target_name": target_name,
                "color": color,
                "object_class": object_class,
                "x_m": goal_x,
                "y_m": goal_y,
                "yaw_deg": goal_yaw,
            },
            confidence=0.85,
            source=source,
            matched_rule="find_visual_target",
        )

    def _parse_go_to_pose(
        self, normalized: str, raw_text: str, source: str
    ) -> HighLevelCommand | None:
        if not any(
            phrase in normalized
            for phrase in (
                "ve a",
                "vete a",
                "vuelve a",
                "regresa a",
                "navega a",
                "ir a",
                "vayas a",
                "vaya a",
                "llevame a",
                "vamos a la",
                "desplazate a",
                "desplazate al",
                "go to",
                "go-to",
            )
        ):
            return None

        pose = self._extract_pose(normalized)
        if pose is None:
            pose = self._extract_named_location(normalized)
        if pose is None:
            return None

        return HighLevelCommand(
            raw_text=raw_text,
            normalized_text=normalized,
            action=CommandAction.GO_TO_POSE,
            target=CommandTarget.BASE,
            parameters=pose,
            confidence=0.9,
            source=source,
            matched_rule="go_to_pose",
        )

    def _parse_patrol(
        self, normalized: str, raw_text: str, source: str
    ) -> HighLevelCommand | None:
        if not any(word in normalized for word in ("patrulla", "patrullar", "ronda")):
            return None

        route = "inspection"
        if "seguridad" in normalized or "perimetro" in normalized:
            route = "safety"
        return HighLevelCommand(
            raw_text=raw_text,
            normalized_text=normalized,
            action=CommandAction.PATROL_ROUTE,
            target=CommandTarget.BASE,
            parameters={"route_name": route},
            confidence=0.88,
            source=source,
            matched_rule="patrol_route",
        )

    def _parse_marker_task(
        self, normalized: str, raw_text: str, source: str
    ) -> HighLevelCommand | None:
        marker_id = self._extract_marker_id(normalized)
        mentions_marker = (
            marker_id is not None or "marcador" in normalized or "aruco" in normalized
        )
        if not mentions_marker:
            return None

        parameters: dict[str, int | str | float] = {}
        if marker_id is not None:
            parameters["marker_id"] = marker_id
        else:
            parameters["target_name"] = (
                self._extract_target_name(normalized) or "marker"
            )

        if (
            "acerc" in normalized
            or "aproxima" in normalized
            or "approach" in normalized
        ):
            return HighLevelCommand(
                raw_text=raw_text,
                normalized_text=normalized,
                action=CommandAction.APPROACH_MARKER,
                target=CommandTarget.BASE,
                parameters={**parameters, "standoff_m": 0.7},
                confidence=0.89,
                source=source,
                matched_rule="approach_marker",
            )

        if any(
            word in normalized for word in ("recoge", "agarra", "coge", "toma muestra")
        ):
            return HighLevelCommand(
                raw_text=raw_text,
                normalized_text=normalized,
                action=CommandAction.PICK_MARKER_OBJECT,
                target=CommandTarget.TASK,
                parameters=parameters,
                confidence=0.86,
                source=source,
                matched_rule="pick_marker_object",
            )

        if any(
            word in normalized for word in ("inspecciona", "revisa", "examina", "mira")
        ):
            return HighLevelCommand(
                raw_text=raw_text,
                normalized_text=normalized,
                action=CommandAction.INSPECT_MARKER,
                target=CommandTarget.TASK,
                parameters=parameters,
                confidence=0.89,
                source=source,
                matched_rule="inspect_marker",
            )

        return None

    def _parse_gripper(
        self, normalized: str, raw_text: str, source: str
    ) -> HighLevelCommand | None:
        # Cualquier mencion de la pinza/garra + verbo, con o sin articulo
        # ("abre pinza", "abre la pinza", "abrir la garra", "cierra el gripper").
        if not any(word in normalized for word in ("pinza", "garra", "gripper")):
            return None

        if any(
            word in normalized for word in ("abre", "abrir", "abra", "suelta", "soltar")
        ):
            return HighLevelCommand(
                raw_text=raw_text,
                normalized_text=normalized,
                action=CommandAction.GRIPPER_OPEN,
                target=CommandTarget.ARM,
                confidence=0.95,
                source=source,
                matched_rule="gripper_open",
            )

        if any(word in normalized for word in ("cierra", "cerrar", "cierre")):
            return HighLevelCommand(
                raw_text=raw_text,
                normalized_text=normalized,
                action=CommandAction.GRIPPER_CLOSE,
                target=CommandTarget.ARM,
                confidence=0.95,
                source=source,
                matched_rule="gripper_close",
            )
        return None

    def _parse_arm_pose(
        self, normalized: str, raw_text: str, source: str
    ) -> HighLevelCommand | None:
        # Requiere mencionar el brazo + un verbo, con o sin articulo ("sube brazo",
        # "sube el brazo", "levanta el brazo", "recoge el brazo", "guarda brazo").
        if "brazo" not in normalized:
            return None

        if any(
            word in normalized
            for word in (
                "sube",
                "subir",
                "prepara",
                "preparar",
                "listo",
                "levanta",
                "levantar",
            )
        ):
            return HighLevelCommand(
                raw_text=raw_text,
                normalized_text=normalized,
                action=CommandAction.ARM_READY,
                target=CommandTarget.ARM,
                confidence=0.9,
                source=source,
                matched_rule="arm_ready",
            )

        if any(
            word in normalized
            for word in ("recoge", "recoger", "repliega", "guarda", "guardar", "baja")
        ):
            return HighLevelCommand(
                raw_text=raw_text,
                normalized_text=normalized,
                action=CommandAction.ARM_STOW,
                target=CommandTarget.ARM,
                confidence=0.9,
                source=source,
                matched_rule="arm_stow",
            )
        return None

    def _parse_turn(
        self, normalized: str, raw_text: str, source: str
    ) -> HighLevelCommand | None:
        if "gira" not in normalized:
            return None

        degrees = self._extract_degrees(normalized)
        if "izquierda" in normalized:
            action = CommandAction.TURN_LEFT
            matched_rule = "turn_left"
        elif "derecha" in normalized:
            action = CommandAction.TURN_RIGHT
            matched_rule = "turn_right"
        else:
            return None

        return HighLevelCommand(
            raw_text=raw_text,
            normalized_text=normalized,
            action=action,
            target=CommandTarget.BASE,
            parameters={"degrees": degrees},
            confidence=0.92,
            source=source,
            matched_rule=matched_rule,
        )

    def _parse_move(
        self, normalized: str, raw_text: str, source: str
    ) -> HighLevelCommand | None:
        # "Acercate" necesita un objetivo y se resuelve en _parse_visual_target.
        # Sin objetivo debe quedar UNKNOWN para que el dialogo pida aclaracion.
        forward_words = ("avanza", "adelante", "forward")
        backward_words = ("retrocede", "atras", "alejate", "aleja", "backward")

        if any(word in normalized for word in forward_words):
            action = CommandAction.MOVE_FORWARD
            matched_rule = "move_forward"
        elif any(word in normalized for word in backward_words):
            action = CommandAction.MOVE_BACKWARD
            matched_rule = "move_backward"
        else:
            return None

        return HighLevelCommand(
            raw_text=raw_text,
            normalized_text=normalized,
            action=action,
            target=CommandTarget.BASE,
            parameters={"distance_m": self._extract_distance(normalized)},
            confidence=0.9,
            source=source,
            matched_rule=matched_rule,
        )

    def _parse_inspect(
        self, normalized: str, raw_text: str, source: str
    ) -> HighLevelCommand | None:
        inspect_words = ("inspecciona", "inspeccionar", "revisa", "examina", "mira")
        if not any(word in normalized for word in inspect_words):
            return None

        parameters: dict[str, object] = {}
        object_reference = self._extract_object_reference(normalized)
        if object_reference:
            object_class = object_reference["object_class"]
            color = object_reference.get("color")
            target_name = "_".join(
                item for item in (color, object_class) if item is not None
            )
            goal_x, goal_y, goal_yaw = self._resolve_visual_goal(color, object_class)
            parameters.update(
                {
                    "target_name": target_name,
                    "object_class": object_class,
                    "color": color,
                    "x_m": goal_x,
                    "y_m": goal_y,
                    "yaw_deg": goal_yaw,
                }
            )
        else:
            target_name = self._extract_target_name(normalized)
            if not target_name:
                return None
            parameters["target_name"] = target_name

        return HighLevelCommand(
            raw_text=raw_text,
            normalized_text=normalized,
            action=CommandAction.INSPECT,
            target=CommandTarget.TASK,
            parameters=parameters,
            confidence=0.88,
            source=source,
            matched_rule="inspect",
        )

    # Muletillas y cortesia que un hablante natural (o un nino) intercala y
    # que no aportan semantica de accion. Se eliminan como frase completa,
    # de mas larga a mas corta, antes de aplicar los sub-parsers.
    _FILLER_PHRASES = (
        "me gustaria que",
        "me gustaria",
        "necesito que",
        "quiero que",
        "por favor",
        "podrias",
        "puedes",
        "porfis",
        "porfa",
        "porfi",
        "gracias",
        "venga",
        "hola",
        "oye",
        "hey",
        "ey",
    )
    _ASR_TOKEN_CORRECTIONS = {
        "velota": "pelota",
        "laranja": "naranja",
        "maranja": "naranja",
    }
    _LEADING_GO_TO_MISHEAR = re.compile(
        r"^(?P<vocative>robot\s+)?(?:vea|bea|ber\s+a|[vb]e?\s+a)\b"
    )
    _GO_TO_DESTINATION_HINT = re.compile(
        r"\b(?:area|zona|punto|estacion|base|cargador|recarga|recogida|muestra|"
        r"casa|origen|inicio|laberinto|marcador|objetivo|target|pelota|balon|bola|botella|"
        r"recipiente|caja|contenedor|boton|pulsador|taza|vaso|silla|mochila|"
        r"cono|persona)\b"
    )

    def _strip_fillers(self, normalized: str) -> str:
        stripped = normalized
        for phrase in self._FILLER_PHRASES:
            stripped = re.sub(
                rf"(^|\s){re.escape(phrase)}(?=$|[\s,.!?])", r"\1", stripped
            )
        return re.sub(r"\s+", " ", stripped).strip()

    def _normalize(self, text: str) -> str:
        lowered = text.strip().lower()
        without_accents = "".join(
            char
            for char in unicodedata.normalize("NFD", lowered)
            if unicodedata.category(char) != "Mn"
        )
        without_punctuation = re.sub(r"[¡!¿?;:]", " ", without_accents)
        # Whisper anade comas y puntos de frase. Se convierten en separadores,
        # pero se preservan dentro de numeros como 1,5 o 2.0.
        without_punctuation = re.sub(
            r"(?<!\d)[,.]|[,.](?!\d)", " ", without_punctuation
        )
        collapsed = re.sub(r"\s+", " ", without_punctuation).strip()
        without_fillers = self._strip_fillers(collapsed)
        go_to_mishear = self._LEADING_GO_TO_MISHEAR.match(without_fillers)
        if go_to_mishear and self._GO_TO_DESTINATION_HINT.search(
            without_fillers[go_to_mishear.end() :]
        ):
            without_fillers = self._LEADING_GO_TO_MISHEAR.sub(
                r"\g<vocative>ve a", without_fillers, count=1
            )
        corrected = " ".join(
            self._ASR_TOKEN_CORRECTIONS.get(token, token)
            for token in without_fillers.split()
        )
        return corrected

    def _extract_distance(self, normalized: str) -> float:
        if "medio metro" in normalized:
            return 0.5
        cm_match = re.search(
            r"(\d+(?:[.,]\d+)?)\s*(?:centimetros?|centimetro|cm)\b", normalized
        )
        if cm_match:
            return float(cm_match.group(1).replace(",", ".")) / 100.0
        for word, value in self._NUMBER_WORDS.items():
            if re.search(rf"\b{word}\s+(?:centimetros?|centimetro|cm)\b", normalized):
                return value / 100.0
        match = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:metros?|m)\b", normalized)
        if match:
            return float(match.group(1).replace(",", "."))
        for word, value in self._NUMBER_WORDS.items():
            if re.search(rf"\b{word}\s+metros?\b", normalized):
                return value
        # Modificadores conversacionales (sin numero explicito).
        if re.search(
            r"\b(?:un\s+)?(?:poquito|poco|pelin)\b|\bligeramente\b", normalized
        ):
            return 0.2
        if re.search(r"\b(?:mucho|bastante)\b", normalized):
            return 1.2
        return 1.0

    def _extract_degrees(self, normalized: str) -> float:
        match = re.search(r"(\d+(?:[.,]\d+)?)\s*grados?\b", normalized)
        if match:
            return float(match.group(1).replace(",", "."))
        if "media vuelta" in normalized:
            return 180.0
        if re.search(
            r"\b(?:un\s+)?(?:poquito|poco|pelin)\b|\bligeramente\b", normalized
        ):
            return 30.0
        if re.search(r"\b(?:mucho|bastante)\b", normalized):
            return 120.0
        return 90.0

    def _extract_pose(self, normalized: str) -> dict[str, float] | None:
        x_match = re.search(r"\bx\s*[:=]?\s*(-?\d+(?:[.,]\d+)?)", normalized)
        y_match = re.search(r"\by\s*[:=]?\s*(-?\d+(?:[.,]\d+)?)", normalized)
        if not x_match or not y_match:
            tuple_match = re.search(
                r"(?:punto|pose|posicion)\s+(-?\d+(?:[.,]\d+)?)\s+(-?\d+(?:[.,]\d+)?)",
                normalized,
            )
            if not tuple_match:
                return None
            x_value = tuple_match.group(1)
            y_value = tuple_match.group(2)
        else:
            x_value = x_match.group(1)
            y_value = y_match.group(1)

        yaw = 0.0
        yaw_match = re.search(
            r"(?:yaw|rumbo|orientacion)\s*[:=]?\s*(-?\d+(?:[.,]\d+)?)",
            normalized,
        )
        if yaw_match:
            yaw = float(yaw_match.group(1).replace(",", "."))

        return {
            "x_m": float(x_value.replace(",", ".")),
            "y_m": float(y_value.replace(",", ".")),
            "yaw_deg": yaw,
        }

    def _extract_named_location(self, normalized: str) -> dict[str, float | str] | None:
        locations: tuple[tuple[tuple[str, ...], str, float, float, float], ...] = (
            (
                (
                    "zona de inspeccion",
                    "zona inspeccion",
                    "area de inspeccion",
                    "area inspeccion",
                    "estacion de inspeccion",
                    "inspeccion critica",
                    "estacion critica",
                    "objetivo critico",
                    "inspection station",
                ),
                "inspection_station",
                1.0,
                2.0,
                0.0,
            ),
            (
                (
                    "punto de recogida",
                    "zona de recogida",
                    "recogida de muestra",
                    "punto de muestra",
                    "muestra",
                    "pickup station",
                ),
                "pickup_station",
                -0.4,
                1.2,
                90.0,
            ),
            (
                (
                    "estacion de carga",
                    "zona de carga",
                    "cargador",
                    "bateria",
                    "punto de bateria",
                    "recarga energetica",
                    "charging station",
                ),
                "charging_station",
                -1.5,
                -1.2,
                180.0,
            ),
            (
                (
                    "zona de vertido",
                    "vertido peligroso",
                    "material peligroso",
                    "hazard dump",
                ),
                "hazard_dump",
                1.85,
                -1.35,
                180.0,
            ),
            (
                ("laberinto", "labyrinth", "obstaculos estaticos"),
                "obstacle_labyrinth",
                0.25,
                -1.55,
                90.0,
            ),
            (("punto 32", "checkpoint 32"), "checkpoint_32", -1.05, 2.15, 45.0),
            (
                (
                    "zona segura",
                    "punto seguro",
                    "sitio seguro",
                    "area segura",
                    "safe zone",
                ),
                "safe_zone",
                0.6,
                0.6,
                0.0,
            ),
        )
        for phrases, location_name, x_m, y_m, yaw_deg in locations:
            if any(phrase in normalized for phrase in phrases):
                return {
                    "location_name": location_name,
                    "x_m": x_m,
                    "y_m": y_m,
                    "yaw_deg": yaw_deg,
                }
        return None

    def _extract_marker_id(self, normalized: str) -> int | None:
        match = re.search(r"(?:aruco|marcador)\s*(?:id)?\s*(\d+)", normalized)
        return int(match.group(1)) if match else None

    def _extract_target_name(self, normalized: str) -> str | None:
        match = re.search(
            r"(?:inspecciona|inspeccionar|revisa|examina|mira|ensename|ensena|"
            r"muestrame|visualiza|captura|fotografia)\s+"
            r"(?:a\s+|de\s+|del\s+)?(?:el|la|los|las)?\s*(.+)",
            normalized,
        )
        if not match:
            match = re.search(
                r"(?:foto|fotografia|imagen|captura)\s+"
                r"(?:a\s+|de\s+|del\s+)(?:el|la|los|las)?\s*(.+)",
                normalized,
            )
        if not match:
            return None
        return match.group(1).strip(" .") or None

    def _extract_object_reference(self, normalized: str) -> dict[str, str]:
        object_aliases = (
            ("pelota", "ball"),
            ("balon", "ball"),
            ("bola", "ball"),
            ("botella", "bottle"),
            ("recipiente", "bottle"),
            ("caja", "box"),
            ("contenedor", "box"),
            ("boton", "button"),
            ("pulsador", "button"),
            ("taza", "cup"),
            ("vaso", "cup"),
            ("silla", "chair"),
            ("mochila", "backpack"),
            ("cono", "cone"),
            ("persona", "person"),
        )
        color_aliases = (
            ("naranja", "orange"),
            ("verde", "green"),
            ("esmeralda", "green"),
            ("azul", "blue"),
            ("rojo", "red"),
            ("roja", "red"),
            ("amarillo", "yellow"),
            ("amarilla", "yellow"),
            ("blanco", "white"),
            ("blanca", "white"),
            ("negro", "black"),
            ("negra", "black"),
        )
        object_class = next(
            (
                canonical
                for alias, canonical in object_aliases
                if self._contains_phrase(normalized, alias)
            ),
            None,
        )
        if object_class is None:
            return {}
        result = {"object_class": object_class}
        color = next(
            (
                canonical
                for alias, canonical in color_aliases
                if self._contains_phrase(normalized, alias)
            ),
            None,
        )
        if color is not None:
            result["color"] = color
        return result

    def _contains_phrase(self, normalized: str, phrase: str) -> bool:
        pattern = rf"(^|\s){re.escape(phrase)}($|\s)"
        return re.search(pattern, normalized) is not None
