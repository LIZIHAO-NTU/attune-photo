"""按嵌入的 ICC 色彩配置，把浮点图像转成线性 sRGB。

Pillow 自带的色彩转换只支持 8 位，16 位 TIFF（Lightroom、Photoshop 导出的多是 ProPhoto、Adobe RGB）用它会丢掉精度。
这里只认「三原色 + 曲线」这一类配置，常见的 RGB 工作空间都是；别的（印刷、查表式）返回 None。"""
from __future__ import annotations

import struct

import numpy as np

# D50 下的 XYZ → 线性 sRGB（ICC 的连接空间是 D50）
_TO_SRGB = np.array([[3.1338561, -1.6168667, -0.4906146],
                     [-0.9787684, 1.9161415, 0.0334540],
                     [0.0719453, -0.2289914, 1.4052427]])


def _tags(icc: bytes) -> dict:
    n = struct.unpack(">I", icc[128:132])[0]
    out = {}
    for i in range(min(n, 200)):
        sig, off, size = struct.unpack(">4sII", icc[132 + 12 * i:144 + 12 * i])
        if off + size > len(icc):
            raise ValueError("truncated")        # 配置不完整：当作没有
        out[sig] = icc[off:off + size]
    return out


def _s15(b: bytes) -> np.ndarray:
    return np.frombuffer(b, ">i4").astype(np.float64) / 65536


def _curve(tag: bytes):
    """返回 编码值 → 线性值 的函数。"""
    if tag[:4] == b"curv":
        n = struct.unpack(">I", tag[8:12])[0]
        if n == 0:
            return lambda v: v
        if len(tag) < 12 + 2 * n:
            raise ValueError("curve")
        t = np.frombuffer(tag[12:12 + 2 * n], ">u2").astype(np.float32)
        if n == 1:
            g = float(t[0]) / 256
            return lambda v: v ** g
        xs, t = np.linspace(0, 1, n, dtype=np.float32), t / 65535
        return lambda v: np.interp(v, xs, t).astype(np.float32)
    if tag[:4] == b"para":
        kind = struct.unpack(">H", tag[8:10])[0]
        n = (1, 3, 4, 5, 7)[kind]
        if len(tag) < 12 + 4 * n:
            raise ValueError("curve")
        p = _s15(tag[12:12 + 4 * n])
        g, a, b, c, d, e, f = [*p, *[0.0] * (7 - len(p))]
        if kind == 0:
            return lambda v: v ** g
        if kind in (1, 2):                 # c 是两段都加的常数
            return lambda v: np.where(v >= -b / a, np.maximum(a * v + b, 0) ** g + c, c).astype(np.float32)
        return lambda v: np.where(v >= d, np.maximum(a * v + b, 0) ** g + e, c * v + f).astype(np.float32)
    raise ValueError("curve")


def to_linear(x: np.ndarray, icc: bytes | None) -> np.ndarray | None:
    """x：0..1 的浮点 RGB。没有配置或认不出来返回 None。"""
    try:
        if not icc or icc[16:20] != b"RGB " or icc[20:24] != b"XYZ ":
            return None
        tags = _tags(icc)
        m = np.stack([_s15(tags[k][8:20]) for k in (b"rXYZ", b"gXYZ", b"bXYZ")], 1)
        curves = [_curve(tags[k]) for k in (b"rTRC", b"gTRC", b"bTRC")]
        lin = np.stack([c(np.asarray(x[..., i], np.float32)) for i, c in enumerate(curves)], -1)
        return np.clip(lin @ (_TO_SRGB @ m).T.astype(np.float32), 0, 1).astype(np.float32)
    except (KeyError, ValueError, IndexError, struct.error):
        return None
