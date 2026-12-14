"""Registro espacial persistente para objetos localizados durante un barrido 360."""

from __future__ import annotations

import math
from collections import Counter, deque
from dataclasses import dataclass

from .contracts import (
    LocalizedObservation,
    PerceivedObject,
    PerceptionInventory,
    is_spatially_validated_source,
)


@dataclass
class _Track:
    object_id: str
    observation: LocalizedObservation
    last_seen_s: float
    captured_at: str | None
    last_seen_cycle: int
    position_evidence: deque[tuple[float, float, float]]


class LocalizedObjectRegistry:
    """Fusiona observaciones por clase, color y proximidad en coordenadas map."""

    def __init__(
        self,
        *,
        merge_distance_m: float = 0.35,
        retention_s: float = 300.0,
        max_tracks: int = 128,
        min_consecutive_valid_observations: int = 1,
        min_observation_span_s: float = 0.0,
        max_position_spread_m: float = math.inf,
        min_track_confidence: float = 0.5,
    ) -> None:
        if merge_distance_m <= 0.0 or retention_s <= 0.0 or max_tracks <= 0:
            raise ValueError("Los umbrales del registro deben ser positivos.")
        if (
            isinstance(min_consecutive_valid_observations, bool)
            or not isinstance(min_consecutive_valid_observations, int)
            or not 1 <= min_consecutive_valid_observations <= 64
        ):
            raise ValueError(
                "min_consecutive_valid_observations debe estar entre 1 y 64."
            )
        if (
            not math.isfinite(min_observation_span_s)
            or min_observation_span_s < 0.0
            or max_position_spread_m <= 0.0
            or math.isnan(max_position_spread_m)
            or not math.isfinite(min_track_confidence)
            or not 0.0 <= min_track_confidence <= 1.0
        ):
            raise ValueError("Los umbrales de estabilidad temporal no son validos.")
        self.merge_distance_m = merge_distance_m
        self.retention_s = retention_s
        self.max_tracks = max_tracks
        self.min_consecutive_valid_observations = min_consecutive_valid_observations
        self.min_observation_span_s = min_observation_span_s
        self.max_position_spread_m = max_position_spread_m
        self.min_track_confidence = min_track_confidence
        self.temporal_stability_required = (
            min_consecutive_valid_observations > 1
            or min_observation_span_s > 0.0
            or math.isfinite(max_position_spread_m)
        )
        self._evidence_window_size = max(min_consecutive_valid_observations, 8)
        self._tracks: dict[str, _Track] = {}
        self._next_by_class_color: Counter[tuple[str, str]] = Counter()
        self._update_cycle = 0

    @staticmethod
    def _key(observation: LocalizedObservation) -> tuple[str, str]:
        detection = observation.detection
        return detection.object_class, detection.color or "unknown"

    def _new_id(self, key: tuple[str, str]) -> str:
        self._next_by_class_color[key] += 1
        return f"{key[0]}_{key[1]}_{self._next_by_class_color[key]}"

    def _valid_temporal_observation(self, observation: LocalizedObservation) -> bool:
        return (
            observation.detection.confidence >= self.min_track_confidence
            and is_spatially_validated_source(observation.source)
        )

    @staticmethod
    def _position_spread(
        evidence: deque[tuple[float, float, float]],
    ) -> float:
        positions = [(x_m, y_m) for _time_s, x_m, y_m in evidence]
        return max(
            (
                math.hypot(x1 - x2, y1 - y2)
                for index, (x1, y1) in enumerate(positions)
                for x2, y2 in positions[index + 1 :]
            ),
            default=0.0,
        )

    def _new_position_evidence(
        self,
        observation: LocalizedObservation,
        *,
        now_s: float,
    ) -> deque[tuple[float, float, float]]:
        evidence: deque[tuple[float, float, float]] = deque(
            maxlen=self._evidence_window_size
        )
        if self._valid_temporal_observation(observation):
            evidence.append((now_s, observation.x_m, observation.y_m))
        return evidence

    def _update_position_evidence(
        self,
        track: _Track,
        observation: LocalizedObservation,
        *,
        now_s: float,
    ) -> None:
        if (
            track.last_seen_cycle != self._update_cycle - 1
            or not self._valid_temporal_observation(observation)
        ):
            track.position_evidence = self._new_position_evidence(
                observation, now_s=now_s
            )
            return
        candidate = deque(
            track.position_evidence,
            maxlen=self._evidence_window_size,
        )
        candidate.append((now_s, observation.x_m, observation.y_m))
        if self._position_spread(candidate) > self.max_position_spread_m:
            candidate = self._new_position_evidence(observation, now_s=now_s)
        track.position_evidence = candidate

    def _temporal_metrics(self, track: _Track) -> tuple[bool, int, float, float | None]:
        count = len(track.position_evidence)
        if count:
            span_s = max(
                0.0,
                track.position_evidence[-1][0] - track.position_evidence[0][0],
            )
            spread_m: float | None = self._position_spread(track.position_evidence)
        else:
            span_s = 0.0
            spread_m = None
        stable = (
            count >= self.min_consecutive_valid_observations
            and span_s >= self.min_observation_span_s
            and spread_m is not None
            and spread_m <= self.max_position_spread_m
        )
        return stable, count, span_s, spread_m

    @staticmethod
    def _observation_sort_key(
        observation: LocalizedObservation,
    ) -> tuple[object, ...]:
        """Stable tie-breaker independent of detector list order."""

        bbox = observation.detection.bbox
        return (
            observation.x_m,
            observation.y_m,
            -observation.detection.confidence,
            bbox.x_min,
            bbox.y_min,
            bbox.x_max,
            bbox.y_max,
            (
                observation.detection.track_id
                if observation.detection.track_id is not None
                else -1
            ),
        )

    def update(
        self,
        observations: list[LocalizedObservation],
        *,
        now_s: float,
        captured_at: str | None = None,
    ) -> tuple[PerceivedObject, ...]:
        self._expire(now_s)
        self._update_cycle += 1
        candidate_edges: list[tuple[float, str, tuple[object, ...], int]] = []
        for index, observation in enumerate(observations):
            key = self._key(observation)
            for object_id, track in self._tracks.items():
                if self._key(track.observation) != key:
                    continue
                distance = math.hypot(
                    track.observation.x_m - observation.x_m,
                    track.observation.y_m - observation.y_m,
                )
                if distance <= self.merge_distance_m:
                    candidate_edges.append(
                        (
                            distance,
                            object_id,
                            self._observation_sort_key(observation),
                            index,
                        )
                    )

        claimed_tracks: set[str] = set()
        claimed_observations: set[int] = set()
        for _distance, object_id, _sort_key, index in sorted(candidate_edges):
            if object_id in claimed_tracks or index in claimed_observations:
                continue
            track = self._tracks[object_id]
            observation = observations[index]
            self._update_position_evidence(track, observation, now_s=now_s)
            track.observation = observation
            track.last_seen_s = now_s
            track.captured_at = captured_at
            track.last_seen_cycle = self._update_cycle
            claimed_tracks.add(object_id)
            claimed_observations.add(index)

        # The fixed-capacity registry preserves known tracks under overload instead
        # of allowing a noisy detector stream to grow CPU and memory without bound.
        unmatched = sorted(
            (
                (self._observation_sort_key(observation), index, observation)
                for index, observation in enumerate(observations)
                if index not in claimed_observations
            ),
        )
        for _sort_key, _index, observation in unmatched:
            if len(self._tracks) >= self.max_tracks:
                break
            key = self._key(observation)
            object_id = self._new_id(key)
            self._tracks[object_id] = _Track(
                object_id,
                observation,
                now_s,
                captured_at,
                self._update_cycle,
                self._new_position_evidence(observation, now_s=now_s),
            )
        return self.snapshot(now_s=now_s)

    @property
    def update_cycle(self) -> int:
        """Identifica la ultima actualizacion para distinguir tracks retenidos."""

        return self._update_cycle

    def freshness_by_object_id(
        self, *, now_s: float, current_cycle: int | None
    ) -> dict[str, dict[str, object]]:
        """Expone la frescura autoritativa de cada track que aun se retiene.

        ``updated_at`` describe el inventario publicado, no cada observacion. Los
        consumidores deben rechazar objetos con ``stale=True`` o
        ``observed_in_current_frame=False``.
        """

        self._expire(now_s)
        freshness: dict[str, dict[str, object]] = {}
        for object_id, track in self._tracks.items():
            observed_in_current_frame = (
                current_cycle is not None and track.last_seen_cycle == current_cycle
            )
            age_s = max(0.0, now_s - track.last_seen_s)
            freshness[object_id] = {
                "captured_at": track.captured_at,
                "last_seen_at": track.captured_at,
                "last_seen_age_s": round(age_s, 3),
                "observed_in_current_frame": observed_in_current_frame,
                "stale": not observed_in_current_frame,
            }
        return freshness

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
            stable, count, span_s, spread_m = self._temporal_metrics(track)
            item = PerceivedObject.from_observation(
                track.observation,
                object_id=object_id,
                ambiguous=counts[self._key(track.observation)] > 1,
                min_confidence=self.min_track_confidence,
                temporal_stability_required=self.temporal_stability_required,
                temporal_stable=stable,
                consecutive_valid_observations=count,
                observation_span_s=span_s,
                position_spread_m=spread_m,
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
        self._update_cycle = 0
