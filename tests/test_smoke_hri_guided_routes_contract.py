from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "scripts" / "smoke_hri_guided_routes.sh").read_text(encoding="utf-8")


def test_guided_smoke_correlates_runtime_route_and_visible_evidence() -> None:
    assert 'request_json("/api/status").get("run_id")' in SOURCE
    assert '"completed_guided_route_id") == route_id' in SOURCE
    assert 'evidence.get("gazebo_effect_confirmed") is True' in SOURCE
    assert 'proximity.get("verified") is True' in SOURCE
    assert 'extra.get("snapshot_evidence")' in SOURCE


def test_guided_smoke_releases_payload_and_proves_cancel_recovery() -> None:
    assert 'submit("robot, abre la pinza")' in SOURCE
    assert 'released_extra.get("held_object") is not None' in SOURCE
    assert 'submit("cancela la demostracion")' in SOURCE
    assert 'current["extra"].get("guided_route_active") is False' in SOURCE
    assert "terminal_action=action" in SOURCE
