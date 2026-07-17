from __future__ import annotations

import re
import threading
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any


_OBJECT_CLASS_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,47}$")
_MAX_ALIASES = 8
_MAX_TEXT_LENGTH = 80


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _clean_text(value: object, *, field: str, required: bool = True) -> str:
    text = " ".join(str(value or "").strip().split())
    if required and not text:
        raise ValueError(f"{field} no puede estar vacio.")
    if len(text) > _MAX_TEXT_LENGTH:
        raise ValueError(f"{field} supera {_MAX_TEXT_LENGTH} caracteres.")
    return text


class OperatorObjectRegistry:
    """Registro volatil de objetos declarados explicitamente por el operador."""

    def __init__(self, *, max_objects: int = 32) -> None:
        if max_objects <= 0:
            raise ValueError("max_objects debe ser positivo.")
        self._lock = threading.RLock()
        self._objects: dict[str, dict[str, Any]] = {}
        self._next_by_class: Counter[str] = Counter()
        self._max_objects = int(max_objects)

    def register(
        self,
        *,
        object_class: str,
        label: str,
        color: str | None,
        aliases: list[str] | tuple[str, ...],
        affordances: list[str] | tuple[str, ...],
        risk: str,
    ) -> dict[str, Any]:
        object_class = _clean_text(object_class, field="object_class").lower()
        if not _OBJECT_CLASS_PATTERN.fullmatch(object_class):
            raise ValueError("object_class debe usar letras minusculas, numeros o '_'.")
        label = _clean_text(label, field="label")
        clean_color = _clean_text(color, field="color", required=False).lower() or None
        clean_aliases: list[str] = []
        alias_keys: set[str] = set()
        for raw_alias in aliases:
            alias = _clean_text(raw_alias, field="alias", required=False)
            alias_key = alias.casefold()
            if alias and alias_key not in alias_keys:
                if len(clean_aliases) >= _MAX_ALIASES:
                    raise ValueError(
                        f"aliases admite como maximo {_MAX_ALIASES} valores."
                    )
                clean_aliases.append(alias)
                alias_keys.add(alias_key)
        clean_affordances = sorted(
            {str(action).strip() for action in affordances if str(action).strip()}
        )

        with self._lock:
            if len(self._objects) >= self._max_objects:
                raise ValueError("El registro de objetos del operador esta completo.")
            self._next_by_class[object_class] += 1
            object_id = (
                f"operator_{object_class}_{self._next_by_class[object_class]:02d}"
            )
            registered_at = _utc_now_iso()
            item: dict[str, Any] = {
                "object_id": object_id,
                "name": object_id,
                "label": label,
                "object_class": object_class,
                "confidence": 1.0,
                "confidence_scope": "operator_confirmed_semantics",
                "semantic_validated": True,
                "presence_confirmed": True,
                "localized": False,
                "validated": False,
                "motion_target_ready": False,
                "stale": False,
                "source": "operator_declared",
                "affordances": clean_affordances,
                "risk": _clean_text(risk, field="risk", required=False) or "unknown",
                "aliases": clean_aliases,
                "registered_at": registered_at,
                "provenance": {
                    "kind": "operator_declaration",
                    "scope": "semantic_only",
                    "persistent": False,
                    "spatial_authority": False,
                },
            }
            if clean_color is not None:
                item["color"] = clean_color
            self._objects[object_id] = item
            return deepcopy(item)

    def remove(self, object_id: str) -> dict[str, Any]:
        object_id = _clean_text(object_id, field="object_id")
        with self._lock:
            try:
                return deepcopy(self._objects.pop(object_id))
            except KeyError as exc:
                raise KeyError(object_id) from exc

    def snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            return [deepcopy(self._objects[key]) for key in sorted(self._objects)]

    def clear(self) -> int:
        with self._lock:
            count = len(self._objects)
            self._objects.clear()
            return count
