"""Clasificador determinista de color dominante dentro de una deteccion."""

from __future__ import annotations

import colorsys
from typing import Any

from .contracts import BoundingBox2D


def estimate_color_bgr(image: Any, bbox: BoundingBox2D) -> str | None:
    """Devuelve un color canonico usando la mediana del centro de la caja."""

    import numpy as np

    height, width = image.shape[:2]
    x1 = max(0, min(width - 1, int(round(bbox.x_min))))
    x2 = max(x1 + 1, min(width, int(round(bbox.x_max))))
    y1 = max(0, min(height - 1, int(round(bbox.y_min))))
    y2 = max(y1 + 1, min(height, int(round(bbox.y_max))))
    inset_x = int((x2 - x1) * 0.2)
    inset_y = int((y2 - y1) * 0.2)
    crop = image[y1 + inset_y : y2 - inset_y or y2, x1 + inset_x : x2 - inset_x or x2]
    if crop.size == 0:
        return None
    b, g, r = (float(value) for value in np.median(crop.reshape(-1, 3), axis=0))
    maximum = max(r, g, b)
    minimum = min(r, g, b)
    saturation = 0.0 if maximum <= 0.0 else (maximum - minimum) / maximum
    if maximum < 45.0:
        return "black"
    if saturation < 0.16:
        return "white" if maximum > 205.0 else "gray"
    hue, _sat, _value = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    degrees = hue * 360.0
    if degrees < 15.0 or degrees >= 345.0:
        return "red"
    if degrees < 45.0:
        return "orange"
    if degrees < 75.0:
        return "yellow"
    if degrees < 165.0:
        return "green"
    if degrees < 255.0:
        return "blue"
    if degrees < 325.0:
        return "purple"
    return "red"
