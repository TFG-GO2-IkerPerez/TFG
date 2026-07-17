"""Conversiones puras de ``sensor_msgs/Image`` a arrays NumPy."""

from __future__ import annotations

from typing import Any


def _reshape_image(msg: Any, *, dtype: Any, channels: int) -> Any:
    import numpy as np

    height = int(msg.height)
    width = int(msg.width)
    if height <= 0 or width <= 0:
        raise ValueError("La imagen ROS requiere width y height positivos.")
    itemsize = np.dtype(dtype).itemsize
    row_items = int(msg.step) // itemsize
    minimum = width * channels
    if row_items < minimum:
        raise ValueError("El step de la imagen ROS es menor que su ancho declarado.")
    raw = np.frombuffer(msg.data, dtype=dtype)
    if raw.size < height * row_items:
        raise ValueError("El buffer de la imagen ROS esta truncado.")
    rows = raw[: height * row_items].reshape(height, row_items)[:, :minimum]
    if channels == 1:
        return rows.reshape(height, width)
    return rows.reshape(height, width, channels)


def color_image_to_bgr(msg: Any) -> Any:
    """Convierte rgb/bgr/rgba/bgra/mono8 a BGR contiguo para YOLO."""

    import numpy as np

    encoding = str(msg.encoding).lower()
    if encoding == "bgr8":
        return np.ascontiguousarray(_reshape_image(msg, dtype=np.uint8, channels=3))
    if encoding == "rgb8":
        return np.ascontiguousarray(
            _reshape_image(msg, dtype=np.uint8, channels=3)[..., ::-1]
        )
    if encoding == "bgra8":
        return np.ascontiguousarray(
            _reshape_image(msg, dtype=np.uint8, channels=4)[..., :3]
        )
    if encoding == "rgba8":
        rgba = _reshape_image(msg, dtype=np.uint8, channels=4)
        return np.ascontiguousarray(rgba[..., [2, 1, 0]])
    if encoding in {"mono8", "8uc1"}:
        mono = _reshape_image(msg, dtype=np.uint8, channels=1)
        return np.ascontiguousarray(np.repeat(mono[..., None], 3, axis=2))
    raise ValueError(f"Encoding RGB no soportado: {msg.encoding}")


def depth_image_to_meters(msg: Any) -> Any:
    """Convierte 16UC1 (milimetros) o 32FC1 (metros) a float32."""

    import numpy as np

    encoding = str(msg.encoding).lower()
    if encoding in {"16uc1", "mono16"}:
        depth = _reshape_image(msg, dtype=np.uint16, channels=1).astype(np.float32)
        depth *= 0.001
    elif encoding in {"32fc1"}:
        depth = _reshape_image(msg, dtype=np.float32, channels=1).astype(
            np.float32, copy=False
        )
    else:
        raise ValueError(f"Encoding depth no soportado: {msg.encoding}")
    depth[~np.isfinite(depth)] = np.nan
    depth[depth <= 0.0] = np.nan
    return depth
