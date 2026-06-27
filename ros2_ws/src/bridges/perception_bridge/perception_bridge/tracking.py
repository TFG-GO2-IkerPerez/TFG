"""Registro espacial persistente para objetos localizados durante un barrido 360."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass

from .contracts import LocalizedObservation, PerceivedObject, PerceptionInventory


@dataclass
class _Track:
    object_id: str
    observation: LocalizedObservation
    last_seen_s: float


class LocalizedObjectRegistry:
    """Fusiona observaciones por clase, color y proximidad en coordenadas map."""

    def __init__(
        self, *, merge_distance_m: float = 0.35, retention_s: float = 300.0
    ) -> None:
        if merge_distance_m <= 0.0 or retention_s <= 0.0:
            raise ValueError("Los umbrales del registro deben ser positivos.")
        self.merge_distance_m = merge_distance_m
        self.retention_s = retention_s
        self._tracks: dict[str, _Track] = {}
        self._next_by_class_color: Counter[tuple[str, str]] = Counter()

    @staticmethod
    def _key(observation: LocalizedObservation) -> tuple[str, str]:
        detection = observation.detection
        return detection.object_class, detection.color or "unknown"

    def _new_id(self, key: tuple[str, str]) -> str:
        self._next_by_class_color[key] += 1
        return f"{key[0]}_{key[1]}_{self._next_by_class_color[key]}"

    def update(
        self, observations: list[LocalizedObservation], *, now_s: float
    ) -> tuple[PerceivedObject, ...]:
        self._expire(now_s)
        claimed: set[str] = set()
        for observation in observations:
            key = self._key(observation)
            candidates = [
                track
                for track in self._tracks.values()
                if track.object_id not in claimed
                and self._key(track.observation) == key
            ]
            track = min(
                candidates,
                key=lambda item: math.hypot(
                    item.observation.x_m - observation.x_m,
                    item.observation.y_m - observation.y_m,
                ),
                default=None,
            )
            if (
                track is None
                or math.hypot(
                    track.observation.x_m - observation.x_m,
                    track.observation.y_m - observation.y_m,
                )
                > self.merge_distance_m
            ):
                object_id = self._new_id(key)
                track = _Track(object_id, observation, now_s)
                self._tracks[object_id] = track
            else:
                track.observation = observation
                track.last_seen_s = now_s
            claimed.add(track.object_id)
        return self.snapshot(now_s=now_s)

    def _expire(self, now_s: float) -> None:
        expired = [
            object_id
            for object_id, track in self._tracks.items()
            if now_s - track.last_seen_s > self.retention_s
        ]
        for object_id in expired:
            self._tracks.pop(object_id, None)

    def snapshot(self, *, now_s: float) -> tuple[PerceivedObject, ...]:
        self._expire(now_s)
        counts = Counter(
            self._key(track.observation) for track in self._tracks.values()
        )
        objects = []
        for object_id, track in self._tracks.items():
            item = PerceivedObject.from_observation(
                track.observation,
                object_id=object_id,
                ambiguous=counts[self._key(track.observation)] > 1,
            )
            objects.append(item)
        return tuple(sorted(objects, key=lambda item: item.object_id))

    def inventory(
        self,
        *,
        now_s: float,
        updated_at: str,
        source: str = "yolo26_depth_tf_registry",
    ) -> PerceptionInventory:
        return PerceptionInventory(
            detections=self.snapshot(now_s=now_s),
            updated_at=updated_at,
            mode="localized_3d",
            source=source,
            available=True,
        )

    def clear(self) -> None:
        self._tracks.clear()
        self._next_by_class_color.clear()
