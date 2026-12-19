from intent_parser import CommandAction, CommandTarget, RuleIntentParser
from intent_parser.reference_catalog import station_pose


def test_parse_forward_distance() -> None:
    parser = RuleIntentParser()

    command = parser.parse("Robot, avanza 2 metros")

    assert command.action == CommandAction.MOVE_FORWARD
    assert command.target == CommandTarget.BASE
    assert command.parameters["distance_m"] == 2.0


def test_asr_sentence_punctuation_does_not_hide_object_target() -> None:
    parser = RuleIntentParser()

    command = parser.parse("Acercate a la pelota, naraj.")

    assert command.action == CommandAction.FIND_VISUAL_TARGET
    assert command.target == CommandTarget.TASK
    assert command.parameters["object_class"] == "ball"


def test_normalization_preserves_decimal_separators() -> None:
    parser = RuleIntentParser()

    comma = parser.parse("Robot, avanza 1,5 metros.")
    point = parser.parse("Robot, avanza 1.5 metros.")

    assert comma.parameters["distance_m"] == 1.5
    assert point.parameters["distance_m"] == 1.5


def test_parse_half_meter() -> None:
    parser = RuleIntentParser()

    command = parser.parse("avanza medio metro")

    assert command.action == CommandAction.MOVE_FORWARD
    assert command.parameters["distance_m"] == 0.5


def test_parse_lab_micro_distance_in_centimeters() -> None:
    parser = RuleIntentParser()

    command = parser.parse("robot, avanza 20 centimetros")

    assert command.action == CommandAction.MOVE_FORWARD
    assert command.parameters["distance_m"] == 0.2


def test_parse_lab_micro_distance_with_number_word() -> None:
    parser = RuleIntentParser()

    command = parser.parse("robot, retrocede diez centimetros")

    assert command.action == CommandAction.MOVE_BACKWARD
    assert command.parameters["distance_m"] == 0.1


def test_parse_inspection_target() -> None:
    parser = RuleIntentParser()

    command = parser.parse("inspecciona el panel electrico")

    assert command.action == CommandAction.INSPECT
    assert command.parameters["target_name"] == "panel electrico"


def test_parse_show_me_object_as_read_only_snapshot() -> None:
    parser = RuleIntentParser()

    bottle = parser.parse("ensename la botella verde")
    chair = parser.parse("robot, muestrame la silla azul")

    assert bottle.action == CommandAction.TAKE_SNAPSHOT
    assert bottle.target == CommandTarget.VISION
    assert bottle.parameters["camera"] == "front"
    assert bottle.parameters["target_name"] == "botella verde"
    assert chair.action == CommandAction.TAKE_SNAPSHOT
    assert chair.parameters["target_name"] == "silla azul"


def test_parse_unknown_command() -> None:
    parser = RuleIntentParser()

    command = parser.parse("haz algo sorprendente")

    assert command.action == CommandAction.UNKNOWN
    assert command.target == CommandTarget.UNKNOWN


def test_parse_go_to_pose() -> None:
    parser = RuleIntentParser()

    command = parser.parse("robot, navega a x 1 y 2")

    assert command.action == CommandAction.GO_TO_POSE
    assert command.target == CommandTarget.BASE
    assert command.parameters == {"x_m": 1.0, "y_m": 2.0, "yaw_deg": 0.0}


def test_parse_named_location_as_navigation_goal() -> None:
    parser = RuleIntentParser()

    command = parser.parse("robot, ve a la zona de inspeccion")

    assert command.action == CommandAction.GO_TO_POSE
    assert command.parameters["location_name"] == "inspection_station"
    assert {
        key: command.parameters[key] for key in ("x_m", "y_m", "yaw_deg")
    } == station_pose("inspection_station")


def test_parse_demo_friendly_named_locations() -> None:
    parser = RuleIntentParser()

    critical = parser.parse("robot, ve a inspeccion critica")
    battery = parser.parse("robot, ve al punto de bateria")
    sample = parser.parse("robot, ve a la recogida de muestra")

    assert critical.action == CommandAction.GO_TO_POSE
    assert critical.parameters["location_name"] == "inspection_station"
    assert battery.action == CommandAction.GO_TO_CHARGING_STATION
    assert battery.parameters["location_name"] == "charging_station"
    assert sample.action == CommandAction.GO_TO_POSE
    assert sample.parameters["location_name"] == "pickup_station"


def test_parse_para_preposition_is_not_stop() -> None:
    parser = RuleIntentParser()

    turn = parser.parse("robot, gira para la derecha")
    forward = parser.parse("robot, avanza para adelante")
    capabilities = parser.parse("que acciones tienes disponibles para la pelota azul")
    snapshot = parser.parse("saca una foto para el informe")

    assert turn.action == CommandAction.TURN_RIGHT
    assert forward.action == CommandAction.MOVE_FORWARD
    assert capabilities.action != CommandAction.STOP
    assert snapshot.action != CommandAction.STOP


def test_parse_para_imperative_still_stops() -> None:
    parser = RuleIntentParser()

    bare = parser.parse("robot para")
    with_task = parser.parse("robot, para la patrulla")
    trailing = parser.parse("para")

    assert bare.action == CommandAction.STOP
    assert with_task.action == CommandAction.STOP
    assert trailing.action == CommandAction.STOP


def test_parse_natural_stop_phrases() -> None:
    parser = RuleIntentParser()

    for phrase in (
        "no te muevas",
        "no sigas",
        "para ahora",
        "para ya",
        "corta la ejecucion",
        "interrumpe la orden",
    ):
        command = parser.parse(phrase)
        assert command.action == CommandAction.STOP
        assert command.target == CommandTarget.SYSTEM


def test_parse_natural_safe_return_phrases() -> None:
    parser = RuleIntentParser()

    for phrase in (
        "vuelve a un sitio seguro",
        "vuelve a sitio seguro",
        "llevame a un sitio seguro",
    ):
        command = parser.parse(phrase)
        assert command.action == CommandAction.GO_TO_POSE
        assert command.target == CommandTarget.BASE
        assert command.parameters["location_name"] == "safe_zone"


def test_parse_strips_courtesy_fillers() -> None:
    parser = RuleIntentParser()

    polite = parser.parse("oye robot, puedes avanzar un poco por favor")
    childlike = parser.parse("porfa gira a la izquierda")
    wish = parser.parse("quiero que vayas a la zona segura")
    greeting = parser.parse("hola robot, estado")

    assert polite.action == CommandAction.MOVE_FORWARD
    assert polite.parameters["distance_m"] == 0.2
    assert childlike.action == CommandAction.TURN_LEFT
    assert wish.action == CommandAction.GO_TO_POSE
    assert wish.parameters["location_name"] == "safe_zone"
    assert greeting.action == CommandAction.REPORT_STATUS


def test_parse_conversational_motion_modifiers() -> None:
    parser = RuleIntentParser()

    short = parser.parse("robot, avanza un poco")
    away = parser.parse("robot, alejate un poco")
    big = parser.parse("robot, retrocede bastante")
    soft_turn = parser.parse("robot, gira izquierda un poco")
    half_turn = parser.parse("robot, gira derecha media vuelta")

    assert short.action == CommandAction.MOVE_FORWARD
    assert short.parameters["distance_m"] == 0.2
    assert away.action == CommandAction.MOVE_BACKWARD
    assert away.parameters["distance_m"] == 0.2
    assert big.action == CommandAction.MOVE_BACKWARD
    assert big.parameters["distance_m"] == 1.2
    assert soft_turn.action == CommandAction.TURN_LEFT
    assert soft_turn.parameters["degrees"] == 30.0
    assert half_turn.action == CommandAction.TURN_RIGHT
    assert half_turn.parameters["degrees"] == 180.0


def test_parse_patrol_route() -> None:
    parser = RuleIntentParser()

    command = parser.parse("robot, patrulla la ruta de inspeccion")

    assert command.action == CommandAction.PATROL_ROUTE
    assert command.parameters["route_name"] == "inspection"


def test_parse_hazardous_patrol_route() -> None:
    parser = RuleIntentParser()

    command = parser.parse("robot, patrulla las zonas peligrosas")

    assert command.action == CommandAction.PATROL_HAZARDOUS_ZONES
    assert command.target == CommandTarget.BASE
    assert command.parameters["route_name"] == "hazardous"


def test_parse_guided_routes_and_continuation() -> None:
    parser = RuleIntentParser()

    objects = parser.parse("inicia la ruta guiada de objetos")
    capabilities = parser.parse("haz la demo guiada de capacidades")
    continuation = parser.parse("vamos al siguiente objetivo")

    assert objects.action == CommandAction.GUIDED_DEMO_ROUTE
    assert objects.parameters["route_name"] == "guided_objects"
    assert capabilities.action == CommandAction.GUIDED_DEMO_ROUTE
    assert capabilities.parameters["route_name"] == "guided_capabilities"
    assert continuation.action == CommandAction.CONTINUE_GUIDED_ROUTE


def test_parse_natural_scan_requests_as_environment_exploration() -> None:
    parser = RuleIntentParser()

    for text in (
        "mira que hay ahi",
        "haz un barrido 360",
        "haz un escaneo",
        "inicia el escaneo",
        "mira toda la habitacion",
        "revisa que hay en la sala",
        "escanea",
    ):
        command = parser.parse(text)
        assert command.action == CommandAction.EXPLORE_ENVIRONMENT, text
        assert command.parameters["route_name"] == "exploration"
        assert command.parameters["mode"] == "orbital_refresh"
        assert command.parameters["presentation_tour"] is False
        assert command.target == CommandTarget.VISION


def test_parse_explicit_object_interactions() -> None:
    parser = RuleIntentParser()

    push = parser.parse("robot, empuja la pelota naranja")
    grasp = parser.parse("robot, coge la botella verde")
    press = parser.parse("robot, pulsa el boton rojo")

    assert push.action == CommandAction.PUSH_OBJECT
    assert push.parameters["object_class"] == "ball"
    assert push.parameters["distance_m"] == 0.18
    assert grasp.action == CommandAction.GRASP_OBJECT
    assert grasp.parameters["object_class"] == "bottle"
    assert press.action == CommandAction.PRESS_BUTTON
    assert press.parameters["target_name"] == "button_red"


def test_unknown_object_word_does_not_alias_to_cone() -> None:
    parser = RuleIntentParser()

    command = parser.parse("inspecciona el objeto desconocido morado")

    assert command.action == CommandAction.INSPECT
    assert command.parameters.get("object_class") != "cone"


def test_parse_emergency_abort_to_safe_zone() -> None:
    parser = RuleIntentParser()

    command = parser.parse("robot, aborta emergencia a zona segura")

    assert command.action == CommandAction.EMERGENCY_ABORT_TO_SAFE_ZONE
    assert command.target == CommandTarget.SYSTEM
    assert command.parameters["location_name"] == "safe_zone"


def test_parse_safe_zone_as_confirmable_known_navigation() -> None:
    parser = RuleIntentParser()

    for phrase in (
        "robot, vuelve a la zona segura",
        "robot, ve a la zona segura",
        "robot, navega a zona segura",
    ):
        command = parser.parse(phrase)

        assert command.action == CommandAction.GO_TO_POSE, phrase
        assert command.target == CommandTarget.BASE
        assert command.parameters["location_name"] == "safe_zone"


def test_parse_displacement_to_inspection_area_as_known_navigation() -> None:
    parser = RuleIntentParser()

    command = parser.parse("desplazate al area de inspeccion")

    assert command.action == CommandAction.GO_TO_POSE
    assert command.target == CommandTarget.BASE
    assert command.parameters["location_name"] == "inspection_station"


def test_parse_charging_station() -> None:
    parser = RuleIntentParser()

    command = parser.parse("robot, ve a la estacion de carga")

    assert command.action == CommandAction.GO_TO_CHARGING_STATION
    assert command.parameters["location_name"] == "charging_station"


def test_parse_hazard_zone_inspection() -> None:
    parser = RuleIntentParser()

    command = parser.parse("robot, inspecciona el vertido peligroso")

    assert command.action == CommandAction.INSPECT_HAZARD_ZONE
    assert command.target == CommandTarget.TASK
    assert command.parameters["location_name"] == "hazard_dump"


def test_parse_known_point_32_as_navigation_goal() -> None:
    parser = RuleIntentParser()

    command = parser.parse("robot, ve al punto 32")

    assert command.action == CommandAction.GO_TO_POSE
    assert command.parameters["location_name"] == "checkpoint_32"


def test_parse_visual_yellow_target_requires_search() -> None:
    parser = RuleIntentParser()

    search = parser.parse("robot, busca el punto amarillo")
    navigate = parser.parse("robot, ve al objetivo amarillo")

    assert search.action == CommandAction.FIND_VISUAL_TARGET
    assert search.target == CommandTarget.TASK
    assert search.parameters["target_name"] == "yellow_target"
    assert search.parameters["color"] == "yellow"
    assert navigate.action == CommandAction.GO_TO_POSE
    assert navigate.parameters == {
        "location_name": "yellow_target",
        **station_pose("yellow_target"),
    }


def test_parse_visual_portable_object_search() -> None:
    parser = RuleIntentParser()

    command = parser.parse("robot, busca la pelota naranja")

    assert command.action == CommandAction.FIND_VISUAL_TARGET
    assert command.target == CommandTarget.TASK
    assert command.parameters["target_name"] == "orange_ball"
    assert command.parameters["color"] == "orange"
    assert command.parameters["object_class"] == "ball"


def test_parse_noisy_asr_visual_target_aliases() -> None:
    for asr_color in ("laranja", "maranja"):
        command = RuleIntentParser().parse(
            f"Recate a la pelota {asr_color}.", source="local_voice_roundtrip"
        )

        assert command.action == CommandAction.FIND_VISUAL_TARGET
        assert command.target == CommandTarget.TASK
        assert command.parameters["object_class"] == "ball"
        assert command.parameters["color"] == "orange"


def test_parse_explore_environment() -> None:
    parser = RuleIntentParser()

    command = parser.parse("robot, explora el laboratorio")

    assert command.action == CommandAction.EXPLORE_ENVIRONMENT
    assert command.target == CommandTarget.VISION
    assert command.parameters["route_name"] == "exploration"
    assert command.parameters["mode"] == "orbital_refresh"
    assert command.parameters["presentation_tour"] is True


def test_parse_marker_workflow_actions() -> None:
    parser = RuleIntentParser()

    approach = parser.parse("acercate al marcador aruco 23")
    inspect = parser.parse("inspecciona el marcador 23")

    assert approach.action == CommandAction.APPROACH_MARKER
    assert approach.parameters["marker_id"] == 23
    assert inspect.action == CommandAction.INSPECT_MARKER
    assert inspect.parameters["marker_id"] == 23


def test_parse_pick_marker_task() -> None:
    parser = RuleIntentParser()

    command = parser.parse("recoge la muestra del marcador aruco 23")

    assert command.action == CommandAction.PICK_MARKER_OBJECT
    assert command.target == CommandTarget.TASK
    assert command.parameters["marker_id"] == 23


def test_parse_snapshot_external_camera() -> None:
    parser = RuleIntentParser()

    command = parser.parse("captura camara externa")

    assert command.action == CommandAction.TAKE_SNAPSHOT
    assert command.target == CommandTarget.VISION
    assert command.parameters["camera"] == "external"
    assert "target_name" not in command.parameters


def test_parse_snapshot_normalizes_orbital_external_camera_aliases() -> None:
    parser = RuleIntentParser()

    for phrase in (
        "captura orbital",
        "captura camara external",
        "saca una foto con la camara externa",
    ):
        command = parser.parse(phrase)

        assert command.action == CommandAction.TAKE_SNAPSHOT
        assert command.parameters["camera"] == "external"
        assert "target_name" not in command.parameters


def test_parse_snapshot_realsense_stays_external() -> None:
    command = RuleIntentParser().parse("saca una foto con la realsense")

    assert command.action == CommandAction.TAKE_SNAPSHOT
    assert command.parameters["camera"] == "external"


def test_parse_snapshot_explicit_front_camera_is_preserved() -> None:
    command = RuleIntentParser().parse("saca una foto con la camara frontal")

    assert command.action == CommandAction.TAKE_SNAPSHOT
    assert command.parameters["camera"] == "front"


def test_parse_snapshot_defaults_to_robot_front_camera() -> None:
    command = RuleIntentParser().parse("haz una foto de la botella verde")

    assert command.action == CommandAction.TAKE_SNAPSHOT
    assert command.parameters == {
        "camera": "front",
        "target_name": "botella verde",
        "object_class": "bottle",
        "color": "green",
    }


def test_parse_catalog_locations_precede_visual_targets() -> None:
    parser = RuleIntentParser()

    cases = {
        "vea la zona segura": "safe_zone",
        "bea la zona de inspeccion": "inspection_station",
        "v a la recogida de muestra": "pickup_station",
        "b a la recarga energetica": "charging_station",
        "ve a hazard dump": "hazard_dump",
        "ve a labyrinth": "obstacle_labyrinth",
        "ve a safe zone": "safe_zone",
        "ve a inspection station": "inspection_station",
        "ve a pickup station": "pickup_station",
        "ve a charging station": "charging_station",
        "por favor vea la zona segura": "safe_zone",
        "robot, por favor b a la zona de inspeccion": "inspection_station",
    }
    for phrase, location_name in cases.items():
        command = parser.parse(phrase)

        assert command.parameters["location_name"] == location_name, phrase
        if location_name == "charging_station":
            assert command.action == CommandAction.GO_TO_CHARGING_STATION
        else:
            assert command.action == CommandAction.GO_TO_POSE

    yellow_target = parser.parse("ve a yellow target")
    assert yellow_target.action == CommandAction.GO_TO_POSE
    assert yellow_target.parameters["location_name"] == "yellow_target"


def test_go_to_asr_repair_requires_a_destination_signal() -> None:
    parser = RuleIntentParser()

    for phrase in (
        "vea la botella verde",
        "bea la botella verde",
        "v a la botella verde",
        "b a la botella verde",
    ):
        command = parser.parse(phrase)

        assert command.action == CommandAction.FIND_VISUAL_TARGET, phrase
        assert command.parameters["target_name"] == "green_bottle", phrase

    # "Vea" can be a real verb. Without a known destination it must not be
    # rewritten as a navigation command.
    assert parser.parse("vea el informe").action == CommandAction.UNKNOWN


def test_parse_photo_inspect_and_approach_are_distinct() -> None:
    parser = RuleIntentParser()

    photo = parser.parse("saca una foto de la botella")
    inspect = parser.parse("inspecciona la botella")
    approach = parser.parse("acercate a la botella")

    assert photo.action == CommandAction.TAKE_SNAPSHOT
    assert inspect.action == CommandAction.INSPECT
    assert approach.action == CommandAction.FIND_VISUAL_TARGET


def test_parse_release_object_opens_gripper_with_controlled_place_profile() -> None:
    parser = RuleIntentParser()

    for phrase in ("suelta la botella verde", "deja la botella verde"):
        command = parser.parse(phrase)

        assert command.action == CommandAction.GRIPPER_OPEN, phrase
        assert command.target == CommandTarget.ARM
        assert command.parameters == {
            "target_name": "bottle_green",
            "object_class": "bottle",
            "release_profile": "controlled_place",
        }


def test_parse_levanta_brazo_alias() -> None:
    parser = RuleIntentParser()

    for phrase in (
        "levanta brazo",
        "levanta el brazo",
        "levantar brazo",
        "levantar el brazo",
    ):
        command = parser.parse(phrase)

        assert command.action == CommandAction.ARM_READY
        assert command.target == CommandTarget.ARM


def test_parse_ambiguous_targetless_forms_remain_unknown() -> None:
    parser = RuleIntentParser()

    for phrase in (
        "ve a",
        "vea",
        "b a",
        "v a",
        "acercate",
        "inspecciona",
        "suelta",
        "deja",
    ):
        assert parser.parse(phrase).action == CommandAction.UNKNOWN, phrase


def test_arm_ready_is_not_misclassified_as_stop() -> None:
    parser = RuleIntentParser()

    command = parser.parse("prepara brazo")

    assert command.action == CommandAction.ARM_READY
    assert command.target == CommandTarget.ARM


def test_stow_arm_subject_takes_priority_over_pick_object() -> None:
    parser = RuleIntentParser()

    command = parser.parse("recoge el brazo")

    assert command.action == CommandAction.ARM_STOW
    assert command.target == CommandTarget.ARM


def test_parse_report_status() -> None:
    parser = RuleIntentParser()

    command = parser.parse("robot, estado")

    assert command.action == CommandAction.REPORT_STATUS
    assert command.target == CommandTarget.SYSTEM
