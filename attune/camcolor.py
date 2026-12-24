"""解码库还不认识颜色的新相机：借用同款传感器机型的颜色矩阵。

LibRaw 按机型查「相机颜色 → 标准颜色」的矩阵。新机型不在它的表里时，它会把传感器的颜色原样交出来，
看上去整张发灰。这些机型用的是已有机型的传感器，矩阵可以通用；LibRaw 以后认识了，这里自动不再起作用。
"""
from __future__ import annotations

import numpy as np

# XYZ(D65) → 相机，乘过 10000。和 LibRaw 里同款传感器那台的一样
_XT5 = (11809, -5358, -1141, -4248, 12164, 2343, -514, 1097, 5848)
_GFX100_2 = (12806, -5779, -1110, -3546, 11507, 2318, -177, 996, 5715)
_ZF = (11607, -4491, -977, -4522, 12460, 2304, -458, 1519, 7616)
_Z50 = (10339, -3822, -890, -4183, 12023, 2436, -671, 1638, 7049)
SAME_SENSOR = {"X-E5": _XT5, "GFX100RF": _GFX100_2, "Z5_2": _ZF, "Z50_2": _Z50}

_XYZ = np.array([[.412453, .357580, .180423], [.212671, .715160, .072169], [.019334, .119193, .950227]])


def to_srgb(xyz_cam) -> np.ndarray:
    """按 LibRaw 的算法，从矩阵求「相机颜色 → 线性 sRGB」。"""
    m = np.asarray(xyz_cam, dtype=np.float64).reshape(3, 3) / 10000 @ _XYZ
    return np.linalg.inv(m / m.sum(1, keepdims=True)).astype(np.float32)


def missing(raw) -> bool:
    """LibRaw 有没有这台相机的颜色矩阵。DNG 自己带着，读在 color_matrix 里。"""
    return raw.num_colors == 3 and not np.any(raw.rgb_xyz_matrix) and not np.any(raw.color_matrix)


def matrix_for(path) -> np.ndarray | None:
    from .imageio import model_of
    v = SAME_SENSOR.get((model_of(path) or "").upper().removeprefix("NIKON "))
    return None if v is None else to_srgb(v)