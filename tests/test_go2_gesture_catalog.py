"""Tests offline del catalogo cerrado de gestos del Go2 y su coherencia con el
action_allowlist (un gesto safe nunca puede estar en hard_blocked)."""

from __future__ import annotations

from go2_gesture_catalog import (
    blocked_gestures,
    cross_check_with_allowlist,
    load_allowlist,
    load_catalog,
    safe_gestures,
    validate_catalog,
)


def test_catalog_is_structurally_valid() -> None:
    assert validate_catalog(load_catalog()) == []


def test_catalog_is_coherent_with_allowlist() -> None:
    assert cross_check_with_allowlist(load_catalog(), load_allowlist()) == []


def test_every_gesture_is_non_publishable_directly() -> None:
    catalog = load_catalog()
    for g in catalog["gestures"]:
        assert g.get("do_not_publish_directly") is True, g.get("name")


def test_safe_gestures_are_postures_in_allowlist_allow() -> None:
    catalog = load_catalog()
    allowlist = load_allowlist()
    allowed_union = set()
    for prof in allowlist["profiles"].values():
        allowed_union |= set(prof.get("allow", []))
    by_name = {g["name"]: g for g in catalog["gestures"]}
    for name in safe_gestures(catalog):
        assert by_name[name]["api_name"] in allowed_union


def test_blocked_gestures_match_hard_blocked() -> None:
    catalog = load_catalog()
    hard_blocked = set(load_allowlist()["hard_blocked"])
    by_name = {g["name"]: g for g in catalog["gestures"]}
    for name in blocked_gestures(catalog):
        assert by_name[name]["api_name"] in hard_blocked
    # Todas las acrobacias del allowlist estan documentadas como blocked.
    blocked_apis = {by_name[n]["api_name"] for n in blocked_gestures(catalog)}
    assert hard_blocked <= blocked_apis


def test_safe_and_blocked_do_not_overlap() -> None:
    catalog = load_catalog()
    assert set(safe_gestures(catalog)).isdisjoint(set(blocked_gestures(catalog)))


def test_validate_catches_safe_without_api_id() -> None:
    bad = {
        "gestures": [
            {
                "name": "x",
                "api_name": "BalanceStand",
                "safety_class": "safe",
                "do_not_publish_directly": True,
                "requires_confirmation": False,
            }
        ]
    }
    assert any("api_id" in p for p in validate_catalog(bad))


def test_cross_check_flags_safe_gesture_in_hard_blocked() -> None:
    catalog = {
        "gestures": [
            {
                "name": "evil",
                "api_name": "FrontFlip",
                "safety_class": "safe",
                "do_not_publish_directly": True,
                "requires_confirmation": False,
                "api_id": 1,
            }
        ]
    }
    allowlist = {"hard_blocked": ["FrontFlip"], "profiles": {}}
    problems = cross_check_with_allowlist(catalog, allowlist)
    assert any("INCOHERENCIA" in p for p in problems)


def test_unpublishable_flag_required() -> None:
    bad = {
        "gestures": [
            {
                "name": "x",
                "api_name": "BalanceStand",
                "safety_class": "safe",
                "requires_confirmation": False,
                "api_id": 1002,
            }
        ]
    }
    assert any("do_not_publish_directly" in p for p in validate_catalog(bad))
