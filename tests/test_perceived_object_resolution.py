from __future__ import annotations

import pytest

from voice_gateway.perceived_objects import (
    describe_detection,
    human_object_label,
    perception_parameters,
    resolve_perceived_object,
)


def _inventory() -> dict[str, object]:
    return {
        "available": True,
        "detections": [
            {
                "object_id": "discovery_ball_blue_1",
                "label": "Pelota azul izquierda",
                "object_class": "ball",
                "color": "blue",
                "bearing_deg": 36.0,
                "distance_m": 1.2,
                "confidence": 0.92,
                "validated": True,
                "source": "semantic_discovery_ground_truth",
                "approach_goal": {"x_m": 0.8, "y_m": 0.4, "yaw_deg": 20.0},
            },
            {
                "object_id": "discovery_ball_blue_2",
                "label": "Pelota azul derecha",
                "object_class": "ball",
                "color": "blue",
                "bearing_deg": -42.0,
                "distance_m": 1.5,
                "confidence": 0.88,
                "validated": True,
                "source": "semantic_discovery_ground_truth",
                "approach_goal": {"x_m": 1.0, "y_m": -0.5, "yaw_deg": -25.0},
            },
            {
                "object_id": "discovery_ball_orange_1",
                "label": "Pelota naranja",
                "object_class": "ball",
                "color": "orange",
                "bearing_deg": 5.0,
                "distance_m": 0.9,
                "confidence": 0.95,
                "validated": True,
            },
        ],
    }


def test_spoken_object_label_never_exposes_technical_identifier() -> None:
    item = {
        "object_id": "discovery_ball_blue_2",
        "label": "Pelota azul - empuje suave",
        "object_class": "ball",
        "color": "blue",
        "bearing_deg": -42.0,
        "distance_m": 1.5,
    }

    assert human_object_label(item) == "pelota azul"
    description = describe_detection(item)
    assert description == "pelota azul, a la derecha, a 1.5 metros"
    assert "discovery" not in description
    assert "ball_blue" not in description


@pytest.mark.parametrize(
    ("bearing_deg", "expected_position"),
    [
        (90.0, "a la izquierda"),
        (-90.0, "a la derecha"),
        (180.0, "detras de mi"),
        (-180.0, "detras de mi"),
    ],
)
def test_spoken_relative_position_distinguishes_left_right_and_behind(
    bearing_deg: float, expected_position: str
) -> None:
    description = describe_detection(
        {
            "object_id": "target",
            "object_class": "ball",
            "color": "orange",
            "bearing_deg": bearing_deg,
            "distance_m": 1.0,
        }
    )

    assert expected_position in description


def test_spoken_object_label_strips_catalog_affordance_suffix() -> None:
    assert (
        human_object_label(
            {
                "object_id": "unknown_1",
                "label": "Objeto blando - solo demostracion",
            }
        )
        == "objeto blando"
    )


def test_indefinite_article_does_not_select_first_candidate() -> None:
    result = resolve_perceived_object(
        _inventory(),
        text="quiero una pelota",
        object_class="ball",
    )

    assert result.status == "ambiguous"
    assert result.selected is None
    assert len(result.candidates) == 3


def test_fourth_announced_option_round_trips() -> None:
    inventory = _inventory()
    detections = inventory["detections"]
    assert isinstance(detections, list)
    detections.append(
        {
            "object_id": "discovery_ball_red_4",
            "label": "Pelota roja",
            "object_class": "ball",
            "color": "red",
            "bearing_deg": 80.0,
            "distance_m": 2.0,
            "confidence": 0.9,
            "validated": True,
        }
    )

    for phrase in ("la cuarta", "opcion cuatro", "opcion 4", "cuatro"):
        result = resolve_perceived_object(
            inventory,
            text=phrase,
            object_class="ball",
        )
        assert result.resolved is True
        assert result.selected is not None
        assert result.selected["object_id"] == "discovery_ball_red_4"


def test_duplicate_class_without_descriptor_requires_clarification() -> None:
    result = resolve_perceived_object(
        _inventory(), text="acercate a la pelota azul", object_class="ball"
    )

    assert result.status == "ambiguous"
    assert len(result.candidates) == 2


def test_position_and_color_resolve_one_instance() -> None:
    result = resolve_perceived_object(
        _inventory(),
        text="acercate a la pelota azul de la derecha",
        object_class="ball",
    )

    assert result.resolved is True
    assert result.selected["object_id"] == "discovery_ball_blue_2"


def test_nearest_and_ordinal_are_deterministic() -> None:
    nearest = resolve_perceived_object(
        _inventory(), text="busca la pelota mas cercana", object_class="ball"
    )
    second = resolve_perceived_object(
        _inventory(), text="busca la segunda pelota", object_class="ball"
    )

    assert nearest.selected["object_id"] == "discovery_ball_orange_1"
    assert second.selected["object_id"] == "discovery_ball_blue_1"


def test_perception_parameters_preserve_identity_and_approach_pose() -> None:
    result = resolve_perceived_object(
        _inventory(),
        text="ve a la pelota azul de la izquierda",
        object_class="ball",
    )

    parameters = perception_parameters(result.selected)

    assert parameters["object_id"] == "discovery_ball_blue_1"
    assert parameters["target_name"] == "discovery_ball_blue_1"
    assert parameters["object_class"] == "ball"
    assert parameters["color"] == "blue"
    assert parameters["x_m"] == 0.8
    assert parameters["y_m"] == 0.4
    assert parameters["perception_validated"] is True


def test_unvalidated_detection_is_not_motion_target() -> None:
    inventory = _inventory()
    inventory["detections"].append(
        {
            "object_id": "discovery_bottle_green_unsafe",
            "object_class": "bottle",
            "color": "green",
            "validated": False,
        }
    )

    result = resolve_perceived_object(
        inventory, text="ve a la botella verde", object_class="bottle"
    )

    assert result.status == "observed_not_motion_ready"
    assert result.selected["object_id"] == "discovery_bottle_green_unsafe"
    assert "validacion espacial" in result.reason


def test_legacy_detection_without_spatial_evidence_fails_closed() -> None:
    inventory = {
        "available": True,
        "detections": [
            {
                "object_id": "legacy_ball_1",
                "object_class": "ball",
                "color": "orange",
            }
        ],
    }

    result = resolve_perceived_object(
        inventory, text="ve a la pelota naranja", object_class="ball"
    )

    assert result.status == "observed_not_motion_ready"
    assert result.selected["object_id"] == "legacy_ball_1"


def test_stale_detection_cannot_become_motion_target_even_if_marked_ready() -> None:
    inventory = {
        "available": True,
        "detections": [
            {
                "object_id": "ball_orange_stale",
                "object_class": "ball",
                "color": "orange",
                "validated": True,
                "motion_target_ready": True,
                "observed_in_current_frame": False,
                "stale": True,
            }
        ],
    }

    result = resolve_perceived_object(
        inventory, text="ve a la pelota naranja", object_class="ball"
    )

    assert result.status == "observed_not_motion_ready"
    assert "vista actual" in result.reason
    assert "camara orbital" in result.reason
