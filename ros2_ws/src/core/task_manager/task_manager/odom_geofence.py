"""Geofence sobre odometria real del Go2 (P5). Logica pura, validable offline.

A diferencia del geofence del SafetySupervisor (que valida las coordenadas del
OBJETIVO de navegacion en simulacion), este comprueba la posicion ACTUAL del robot
(de la odometria real) y bloquea el movimiento que sacaria al robot del area
marcada del laboratorio. Si el robot ya esta fuera, solo se permite recuperar
(volver dentro) y parar.

El poligono define el area SEGURA. Para dejar margen, construir el poligono ya
reducido (helper `square`). La parada nunca depende de este guard.

Credito (idea reimplementada, sin copiar codigo): geofence/recovery de
roy4222/PawAI y botbotrobotics/BotBrain.
"""

from __future__ import annotations


class OdomGeofence:
    def __init__(self, polygon: tuple[tuple[float, float], ...]) -> None:
        if len(polygon) < 3:
            raise ValueError("El geofence necesita al menos 3 vertices.")
        self.polygon = tuple((float(x), float(y)) for x, y in polygon)

    @classmethod
    def square(cls, half_size_m: float) -> "OdomGeofence":
        """Cuadrado centrado en el origen de lado 2*half_size_m (ya con margen)."""
        h = float(half_size_m)
        return cls(((-h, -h), (h, -h), (h, h), (-h, h)))

    def contains(self, x: float, y: float) -> bool:
        """Punto dentro del poligono (ray casting), igual criterio que el supervisor."""
        inside = False
        points = self.polygon
        j = len(points) - 1
        for i, (xi, yi) in enumerate(points):
            xj, yj = points[j]
            if ((yi > y) != (yj > y)) and (
                x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-9) + xi
            ):
                inside = not inside
            j = i
        return inside

    def allows_position(self, x: float, y: float) -> bool:
        return self.contains(x, y)

    def allows_move(self, x: float, y: float, dx: float, dy: float) -> bool:
        """Permite el movimiento solo si la posicion actual Y la proyectada estan
        dentro del geofence. Si ya esta fuera, no permite avanzar (solo recuperar)."""
        if not self.contains(x, y):
            return False
        return self.contains(x + dx, y + dy)

    def status(
        self, x: float | None = None, y: float | None = None
    ) -> dict[str, object]:
        return {
            "vertices": len(self.polygon),
            "current_inside": (
                self.contains(x, y) if x is not None and y is not None else None
            ),
        }
