"""镜头校正：畸变、暗角、色差。

现在的微单镜头大多靠机内校正，RAW 里存的是没校正的画面：直线会弯、四角偏暗。
尼康 Z、富士 X、索尼把这支镜头在这个焦段、光圈下的校正系数直接写在 RAW 里，这里读出来用，不需要镜头数据库。
读不到系数（其他品牌、老机型、手动镜头）就保持原样。
富士、索尼的写法和检验见 _fuji、_sony（2026-12-24，raw.pixls.us 的公开样片，和相机直出逐点对比）。

尼康的公式是对着相机直出反推并检验的（2026-12-22，开发者的 36 张照片、3 支镜头、16–250mm）：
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


@dataclass(frozen=True)
class Table:
    """富士、索尼：校正量按半径一格一格给出（knots 是直出上的半径，半对角线 = 1）。"""
    knots: tuple
    dist: tuple                            # 直出上半径 r 的点，在没校正的画面上是 r × dist
    red: tuple = ()                        # 红、蓝相对绿再放大多少
    blue: tuple = ()
    vig: tuple = ()                        # 亮度增益
    power: float = 0.85                    # 暗角补几成：和直出比，富士大约补八九成


STEPS = 1 << 14                            # 查表的格数：半径 0..1.25，一格误差不到 0.05 像素


def _dense(knots, v) -> np.ndarray:
    """把一格一格的数值连成光滑曲线（三次 Hermite），做成细表。"""
    x, y = np.asarray(knots, float), np.asarray(v, float)
    r = np.linspace(0, 1.25, STEPS)
    d = np.gradient(y, x)
    i = np.clip(np.searchsorted(x, r, "right") - 1, 0, len(x) - 2)
    h = x[i + 1] - x[i]
    t = np.clip((r - x[i]) / h, 0, 1)
    t2, t3 = t * t, t * t * t
    return ((2 * t3 - 3 * t2 + 1) * y[i] + (t3 - 2 * t2 + t) * h * d[i] + (3 * t2 - 2 * t3) * y[i + 1] + (t3 - t2) * h * d[i + 1]).astype(np.float32)


def _look_up(table, r):
    return table[np.minimum((r * np.float32((STEPS - 1) / 1.25) + 0.5).astype(np.int32), STEPS - 1)]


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


def read(path) -> Lens | Table | None:
    """从 RAW 里读校正系数。任何不认识的结构都返回 None，不影响显影。"""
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
            if head == b"FUJIFILM":
                return _fuji(at)
            if head[:2] not in (b"II", b"MM"):
                return None
            E = "<" if head[:2] == b"II" else ">"
            main = _ifd(at, 0, struct.unpack(E + "I", head[4:])[0], E)
            if 0x14a not in main:
                return None
            pos, size, count = main[0x14a]
            for sub in struct.unpack(E + f"{min(count, 8)}I", at(pos, 4 * min(count, 8))):
                ifd = _ifd(at, 0, sub, E)
                if 0x7037 in ifd:
                    return _sony(at, ifd, E)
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


def _fuji(at) -> Table | None:
    """RAF 的 RAW 数据区里有一段 TIFF：0xf00b 畸变（百分比）、0xf00f 色差、0xf010 暗角（四角剩百分之几）。
    第一个数是像素尺寸，后面先列半径、再列数值。老机型 11 格，新机型 9 格。"""
    base, = struct.unpack(">I", at(100, 4))
    head = at(base, 8)
    if head[:2] not in (b"II", b"MM"):
        return None
    E = "<" if head[:2] == b"II" else ">"
    tags = _ifd(at, base, struct.unpack(E + "I", head[4:])[0], E)
    if 0xf000 in tags:
        tags = _ifd(at, base, struct.unpack(E + "I", at(tags[0xf000][0], 4))[0], E)

    def rows(tag, width):
        """[半径, 数值, …]，每段一样长。"""
        if tag not in tags:
            return None
        pos, size, count = tags[tag]
        v = struct.unpack(E + f"{2 * count}i", at(pos, 8 * count))
        v = [a / b if b else 0.0 for a, b in zip(v[::2], v[1::2])][1:]
        n = len(v) // width
        k = v[:n]
        if not 8 <= n <= 11 or any(b <= a for a, b in zip(k, k[1:])) or not 0 <= k[0] < 0.5 or not 0.95 < k[-1] < 1.2:
            raise ValueError("knots")
        return [v[i * n:(i + 1) * n] for i in range(width)]

    d, c, g = rows(0xf00b, 2), rows(0xf00f, 3), rows(0xf010, 2)
    if d is None or max(map(abs, d[1])) > 40:
        return None
    knots = sorted({0.0, *d[0]})

    def on(row, base=0.0):
        """换到同一组半径上；最里面一格以内，慢慢回到画面中心的「不用校正」。"""
        k, v = row
        return tuple(np.interp(knots, k if k[0] == 0 else [0.0, *k], v if k[0] == 0 else [base, *v]))
    red = blue = vig = ()
    if c is not None and max(map(abs, c[1] + c[2])) < 0.02:
        red, blue = on((c[0], c[1])), on((c[0], c[2]))
    if g is not None and 5 < min(g[1]) <= max(g[1]) < 130:
        vig = tuple(100 / v for v in on(g, 100.0))
    t = Table(tuple(knots), tuple(1 + v / 100 for v in on(d)), red, blue, vig)
    return t if any(d[1]) or any(red) or any(blue) or vig else None


def _sony(at, ifd, E) -> Table | None:
    """ARW：0x7037 畸变、0x7035 色差，都是「个数，后面跟着整数」，半径均匀分布。
    0x7032 是暗角，但 5 个机型的直出都没有按它提亮四角（照着补会亮出最多 1 档），所以不用。"""
    def ints(tag):
        if tag not in ifd:
            return []
        pos, size, count = ifd[tag]
        v = struct.unpack(E + f"{count}h", at(pos, 2 * count))
        return list(v[1:1 + v[0]]) if 0 < v[0] < count else []
    d, c = ints(0x7037), ints(0x7035)
    n = len(d)
    if not 8 <= n <= 32:
        return None
    knots = tuple((i + 0.5) / (n - 1) for i in range(n))
    if 0x7036 in ifd and struct.unpack(E + "H", at(ifd[0x7036][0], 2))[0] == 0:      # 相机里关掉了畸变校正，跟着不校正
        d = [0] * n
    red = blue = ()
    if len(c) == 2 * n:
        red, blue = (tuple(v * 2.0 ** -21 for v in part) for part in (c[:n], c[n:]))
    t = Table(knots, tuple(1 + v * 2.0 ** -14 for v in d), red, blue)
    return t if any(d) or any(c) else None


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
    if isinstance(lens, Table):
        return float((1 / _look_up(_dense(lens.knots, lens.dist), r)).min())
    k2, k4, k6 = lens.dist
    return float((1 / (1 + k2 * r ** 2 + k4 * r ** 4 + k6 * r ** 6)).min())


def correct(x: np.ndarray, lens: Lens, frame: tuple[int, int] | None = None) -> np.ndarray:
    """x：线性 RGB 浮点图（任意缩小倍数、任意朝向）。frame：输出多大，默认和 x 一样大。"""
    h, w = x.shape[:2]
    W, H = frame or (w, h)
    R = np.hypot(W, H) / 2
    table = isinstance(lens, Table)
    # 尼康校正时还会再放大一点，正好是「直出宽 / 传感器宽」（36 张照片上都是 0.57%）；富士不会
    c = scale(lens, W, H) * (max(W, H) / max(w, h) if any(lens.dist) and not table else 1)
    if table:
        dist, red, blue, vig = (_dense(lens.knots, v) if v else None for v in (lens.dist, lens.red, lens.blue, lens.vig))
    else:
        k2, k4, k6 = lens.dist
        v2, v4, v6, v8 = lens.vig
    out = np.empty((H, W, 3), np.float32)
    xs = np.arange(W, dtype=np.float32) + 0.5 - W / 2
    from .benshe import by_rows
    planes = [np.ascontiguousarray(x[..., i]) for i in range(3)]

    def band(r):                                      # 一条一条做，大图也不多占内存
        ys = (np.arange(r.start, r.stop, dtype=np.float32) + 0.5 - H / 2)[:, None]
        q = (xs * xs + ys * ys) / np.float32(R * R)
        if table:
            r0 = np.sqrt(q)
            g = c * _look_up(dist, r0)
            gain = None if vig is None else np.maximum(_look_up(vig, r0 * g), 0.1) ** np.float32(lens.power)
            for i, m in enumerate((red, None, blue)):
                z = g if m is None else g * (1 + _look_up(m, r0))
                v = cv2.remap(planes[i], (xs * z + (w / 2 - 0.5)).astype(np.float32), (ys * z + (h / 2 - 0.5)).astype(np.float32),
                              cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REPLICATE)
                np.maximum(v * gain if gain is not None else v, 0, out=out[r, :, i])
            return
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