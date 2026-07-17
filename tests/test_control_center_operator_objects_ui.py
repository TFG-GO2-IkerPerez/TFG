from pathlib import Path


STATIC_ROOT = (
    Path(__file__).resolve().parents[1]
    / "ros2_ws"
    / "src"
    / "apps"
    / "control_center"
    / "control_center"
    / "static"
)


def test_operator_object_form_is_wired_to_the_semantic_only_api() -> None:
    html = (STATIC_ROOT / "control.html").read_text(encoding="utf-8")
    script = (STATIC_ROOT / "control.js").read_text(encoding="utf-8")

    for element_id in (
        "operator-object-form",
        "operator-object-class",
        "operator-object-label",
        "operator-object-color",
        "operator-object-aliases",
        "operator-object-presence",
        "operator-object-add",
        "operator-object-status",
    ):
        assert f'id="{element_id}"' in html

    assert 'gatewayJson("/api/perception/operator-objects"' in script
    assert "presence_confirmed: Boolean(operatorObjectPresence?.checked)" in script
    assert "renderOperatorObjectCatalog(operatorObjects)" in script
    assert 'item.source === "operator_declared"' in script
    assert 'removeButton.textContent = "×"' in script


def test_operator_registration_payload_cannot_supply_spatial_authority() -> None:
    script = (STATIC_ROOT / "control.js").read_text(encoding="utf-8")
    start = script.index("async function registerOperatorObject")
    end = script.index("async function removeOperatorObject", start)
    registration = script[start:end]

    for forbidden in (
        "x_m:",
        "y_m:",
        "z_m:",
        "distance_m:",
        "bearing_deg:",
        "approach_goal:",
        "validated:",
        "motion_target_ready:",
    ):
        assert forbidden not in registration


def test_operator_form_has_responsive_stable_layout() -> None:
    stylesheet = (STATIC_ROOT / "control.css").read_text(encoding="utf-8")

    assert ".operator-object-form {" in stylesheet
    assert "repeat(auto-fit, minmax(150px, 1fr))" in stylesheet
    assert ".perception-chip-actions .perception-chip-remove" in stylesheet
