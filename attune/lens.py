"""镜头校正：畸变、暗角、色差。

现在的微单镜头大多靠机内校正，RAW 里存的是没校正的画面：直线会弯、四角偏暗。
尼康 Z 系列把这支镜头在这个焦段、光圈下的校正系数直接写在 NEF 里，这里读出来用，不需要镜头数据库。
读不到系数（其他品牌、老机型、手动镜头）就保持原样。

公式是对着相机直出反推并检验的（2026-12-22，开发者的 36 张照片、3 支镜头、16–250mm）：
r 是到画面中心的距离，相对相机直出画面的半对角线，
- 畸变：原始半径 = c · r · (1 + k2 r² + k4 r⁴ + k6 r⁶)，c 取「刚好没有黑边」的最大画面。
  和相机直出逐点对比，误差中位数 0.47 像素（5568 像素宽）；
- 暗角：亮度增益 = 1 + v2 r² + v4 r⁴ + v6 r⁶ + v8 r⁸。相机默认只用大约六成，这里也用六成，和拍的时候看到的一样；
- 色差：红、蓝通道相对绿通道的放大率 = m0 + m2 r² + m4 r⁴。
系数的存放位置参考 ExifTool 公开的标签说明，没有复制代码。
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

import cv2
import numpy as np

VIGNETTE = 0.6
_SIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8}


@dataclass(frozen=True)
class Lens:
    dist: tuple = (0.0, 0.0, 0.0)          # k2, k4, k6
    vig: tuple = (0.0, 0.0, 0.0, 0.0)      # v2, v4, v6, v8
    red: tuple = (0.0, 0.0, 0.0)           # m0, m2, m4
    blue: tuple = (0.0, 0.0, 0.0)


def _ifd(read, base: int, off: int, E: str) -> dict:
    n, = struct.unpack(E + "H", read(base + off, 2))
    if n > 500:
        raise ValueError("IFD")
    rows = read(base + off + 2, 12 * n)
    out = {}
    for i in range(n):
        tag, kind, count = struct.unpack_from(E + "HHI", rows, 12 * i)
        size = _SIZE.get(kind, 1) * count
        at = base + struct.unpack_from(E + "I", rows, 12 * i + 8)[0] if size > 4 else base + off + 2 + 12 * i + 8
        out[tag] = (at, size, count)
    return out


def read(path) -> Lens | None:
    """从 NEF 里读校正系数。任何不认识的结构都返回 None，不影响显影。"""
    try:
        with open(path, "rb") as f:
            def at(pos, size):
                if size > 1 << 20:
                    raise ValueError("size")
                f.seek(pos)
                b = f.read(size)
                if len(b) != size:
                    raise ValueError("EOF")
                return b

            head = at(0, 8)
            if head[:2] not in (b"II", b"MM"):
                return None
            E = "<" if head[:2] == b"II" else ">"
            main = _ifd(at, 0, struct.unpack(E + "I", head[4:])[0], E)
            if 0x14a not in main:
                return None
            pos, size, count = main[0x14a]
            for sub in struct.unpack(E + f"{min(count, 8)}I", at(pos, 4 * min(count, 8))):
                ifd = _ifd(at, 0, sub, E)
                if 0xc7d5 not in ifd:
                    continue
                pos, size, _ = ifd[0xc7d5]
                if at(pos, 5) != b"Nikon":
                    return None
                base = pos + 10
                e = "<" if at(base, 2) == b"II" else ">"
                return _nikon(at, base, _ifd(at, base, struct.unpack(e + "I", at(base + 4, 4))[0], e), e)
    except (OSError, ValueError, struct.error):
        pass
    return None


def _nikon(at, base, tags, E) -> Lens | None:
    def coef(tag, start, n):
        """n 个有理数，从高次到低次。"""
        pos, size, _ = tags[tag]
        if size < start + 8 * n:
            raise ValueError("short")
        v = struct.unpack(E + f"{2 * n}i", at(pos + start, 8 * n))
        out = [a / b if b else 0.0 for a, b in zip(v[::2], v[1::2])]
        if any(abs(x) > 50 for x in out):
            raise ValueError("range")
        return out

    dist, vig, red, blue = (0.0,) * 3, (0.0,) * 4, (0.0,) * 3, (0.0,) * 3
    if 5 in tags and at(tags[5][0] + 4, 1)[0] in (1, 3):        # 1 开、3 必须开；相机里关掉了就跟着不校正
        k6, k4, k2 = coef(5, 0x14, 3)
        if max(abs(k2), abs(k4), abs(k6)) < 1:
            dist = (k2, k4, k6)
    if 6 in tags:
        v = coef(6, 0x14, 9)
        if abs(v[8] - 1) < 1e-3:
            vig = (v[6], v[4], v[2], v[0])
    if 7 in tags:
        r4, r2, _, r0 = coef(7, 0x14, 4)
        b4, b2, _, b0 = coef(7, 0x38, 4)
        if max(abs(x) for x in (r4, r2, r0, b4, b2, b0)) < 0.01:
            red, blue = (r0, r2, r4), (b0, b2, b4)
    lens = Lens(dist, vig, red, blue)
    return lens if lens != Lens() else None


def scale(lens: Lens, W: float, H: float) -> float:
    """画面整体要缩放多少，才刚好没有黑边：沿着画框从短边中点到四角，取最严的一处。"""
    r = np.linspace(min(W, H) / np.hypot(W, H), 1, 64)
    k2, k4, k6 = lens.dist
    return float((1 / (1 + k2 * r ** 2 + k4 * r ** 4 + k6 * r ** 6)).min())


def correct(x: np.ndarray, lens: Lens, frame: tuple[int, int] | None = None) -> np.ndarray:
    """x：线性 RGB 浮点图（任意缩小倍数、任意朝向）。frame：输出多大，默认和 x 一样大。"""
    h, w = x.shape[:2]
    W, H = frame or (w, h)
    R = np.hypot(W, H) / 2
    # 相机校正时还会再放大一点，正好是「直出宽 / 传感器宽」（36 张照片上都是 0.57%）
    c = scale(lens, W, H) * (max(W, H) / max(w, h) if any(lens.dist) else 1)
    k2, k4, k6 = lens.dist
    v2, v4, v6, v8 = lens.vig
    out = np.empty((H, W, 3), np.float32)
    xs = np.arange(W, dtype=np.float32) + 0.5 - W / 2
    from .benshe import by_rows
    planes = [np.ascontiguousarray(x[..., i]) for i in range(3)]

    def band(r):                                      # 一条一条做，大图也不多占内存
        ys = (np.arange(r.start, r.stop, dtype=np.float32) + 0.5 - H / 2)[:, None]
        q = (xs * xs + ys * ys) / np.float32(R * R)
        g = c * (1 + q * (k2 + q * (k4 + q * k6)))
        s = q * g * g                                 # 暗角、色差按传感器上的位置算
        gain = None
        if any(lens.vig):
            gain = np.clip(1 + s * (v2 + s * (v4 + s * (v6 + s * v8))), 1, 16) ** np.float32(VIGNETTE)
        for i, m in enumerate((lens.red, (0, 0, 0), lens.blue)):
            z = g * (1 + m[0] + s * (m[1] + s * m[2])) if any(m) else g
            v = cv2.remap(planes[i], (xs * z + (w / 2 - 0.5)).astype(np.float32), (ys * z + (h / 2 - 0.5)).astype(np.float32),
                          cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REPLICATE)
            np.maximum(v * gain if gain is not None else v, 0, out=out[r, :, i])

    by_rows(band, H)
    return out