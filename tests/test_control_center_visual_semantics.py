from __future__ import annotations

from pathlib import Path


STATIC_ROOT = (
    Path(__file__).resolve().parents[1]
    / "ros2_ws/src/apps/control_center/control_center/static"
)


def test_mode_selection_preserves_controls_and_has_distinct_semantic_treatment() -> (
    None
):
    html = (STATIC_ROOT / "control.html").read_text(encoding="utf-8")
    css = (STATIC_ROOT / "control.css").read_text(encoding="utf-8")
    js = (STATIC_ROOT / "control.js").read_text(encoding="utf-8")

    for view, control_id in (
        ("simulation", "scenario-select"),
        ("real", "real-mode-select"),
        ("technical", "config-target-mode"),
    ):
        assert f'data-view="{view}"' in html
        assert f'id="{control_id}"' in html
        assert f"--mode-{view}:" in css
        assert f'.mode-card[data-view="{view}"].is-active' in css

    assert "document.body.dataset.activeView = name;" in js
    assert 'button.setAttribute("aria-pressed", String(selected));' in js


def test_primary_launch_and_connection_states_are_announced_without_color_only_cues() -> (
    None
):
    html = (STATIC_ROOT / "control.html").read_text(encoding="utf-8")
    css = (STATIC_ROOT / "control.css").read_text(encoding="utf-8")
    js = (STATIC_ROOT / "control.js").read_text(encoding="utf-8")

    assert 'aria-label="Estado del Centro de Control"' in html
    assert 'id="connection-banner" class="connection-banner" role="status"' in html
    assert 'id="real-start-status" class="real-start-status" role="status"' in html
    assert (
        'id="go2-interface" type="text" placeholder="p. ej. eno1" aria-describedby="real-start-status"'
        in html
    )
    assert (
        'id="start-real-button" class="button primary" type="button" aria-busy="false"'
        in html
    )

    assert (
        'element.dataset.state = tone === "ok" ? "success" : tone === "danger" ? "error" : "attention";'
        in js
    )
    assert 'button.setAttribute("aria-disabled", String(disabled));' in js
    assert 'startRealButton.dataset.uiState = "loading";' in js
    assert 'go2Interface.setAttribute("aria-invalid", "true");' in js
    assert "setStatusState(realStartStatus" in js
    assert "function commandResultState(value)" in js
    assert "commandResult.dataset.state = commandResultState(value);" in js

    for state in ("loading", "success", "error", "attention", "disabled"):
        assert state in css
    assert '.button[aria-busy="true"]' in css
    assert '.button[aria-disabled="true"]' in css
    for panel_color in ("voice", "progress", "guide", "queue"):
        assert f"--panel-{panel_color}:" in css
    for selector in (
        ".hri-console",
        ".runtime-monitor",
        ".mission-guide",
        ".queue-panel",
    ):
        assert f"#simulation-view {selector}" in css
    for index in range(1, 5):
        assert f".simulation-activity-band article:nth-child({index})" in css


def test_visual_semantics_keep_the_existing_responsive_control_contract() -> None:
    html = (STATIC_ROOT / "control.html").read_text(encoding="utf-8")
    css = (STATIC_ROOT / "control.css").read_text(encoding="utf-8")

    for control_id in (
        "start-simulation-button",
        "start-real-button",
        "emergency-button",
        "scenario-select",
        "real-mode-select",
        "config-target-mode",
    ):
        assert f'id="{control_id}"' in html

    assert "@media (max-width: 620px) {" in css
    assert "grid-template-columns: repeat(2, minmax(0, 1fr));" in css
    assert ".status-strip .pill:first-child {" in css
    assert ".real-start-action {" in css
    assert ".real-start-action .button {" in css
    assert "#simulation-view > .section-heading," in css
    assert "#real-view > .section-heading," in css
    assert "#technical-view > .section-heading {" in css


def test_runtime_speech_prefers_the_server_planner_over_raw_runtime_text() -> None:
    js = (STATIC_ROOT / "control.js").read_text(encoding="utf-8")

    assert 'const planned = String(state?.spoken_response || "").trim();' in js
    assert "if (planned)" in js
    assert "return planned;" in js
    assert "He actualizado mi estado" not in js
