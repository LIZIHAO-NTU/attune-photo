"""风格层：叠在「本色」之上的固定风格，每个风格只有一个「强度」滑杆。

- 风格本身固定不变，不学习偏好；只记录「你在什么画面下选了哪个风格、强度多少」。
- 风格来源：内置风格、导入的 .cube LUT、导入的 Lightroom / Camera Raw 预设（.xmp），
  以及以后的「参考图仿色」。导入的风格一律成为新的风格，不覆盖任何已有风格。
- 所有运算都在 sRGB 浮点（0–1）上进行；强度 = 风格结果和「本色」结果之间的混合比例。
"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from .i18n import source, t

# Lightroom 的 8 个色相区间（中心角度，度）
HSL_BANDS = {"Red": 0, "Orange": 30, "Yellow": 60, "Green": 120, "Aqua": 180, "Blue": 225, "Purple": 270, "Magenta": 315}


@dataclass
class Style:
    name: str
    source: str = "builtin"          # builtin | lut | lightroom | reference
    note: str = ""                   # 给用户看的一句话说明
    ops: dict = field(default_factory=dict)
    lut: np.ndarray | None = None    # (N, N, N, 3)，索引顺序 [b][g][r]
    approx: bool = False             # 导入时有无法精确还原的设置
    base: dict | None = None         # 自己存的风格：垫在下面的那一层 {ops, strength, base}
    hidden: bool = False             # 用户删掉了：不再列出，但用过它的照片不受影响

    def to_json(self) -> str:
        d = asdict(self)
        d.pop("lut")
        return json.dumps(d, ensure_ascii=False)


# ---------------------------------------------------------------- 基础运算

def _lin(x):
    y = x + 0.055
    y /= 1.055
    np.power(y, 2.4, out=y)
    np.copyto(y, x / 12.92, where=x <= 0.04045)
    return y


def _srgb(x):
    x = np.clip(x, 0, 1)
    y = x ** (1 / 2.4)
    y *= 1.055
    y -= 0.055
    np.copyto(y, 12.92 * x, where=x <= 0.0031308)
    return y


def _luma(x):
    return x[..., 0] * 0.2126 + x[..., 1] * 0.7152 + x[..., 2] * 0.0722


def _hsv(x):
    return cv2.cvtColor(x.astype(np.float32, copy=False), cv2.COLOR_RGB2HSV)   # H 0..360, S 0..1, V 0..1


def _rgb(h):
    return cv2.cvtColor(h.astype(np.float32, copy=False), cv2.COLOR_HSV2RGB)


def _blocks(x):
    """逐像素调色按整行分块，临时数组控制在约 6 万像素。"""
    rows = max(1, 65536 // x.shape[1])
    for start in range(0, len(x), rows):
        yield x[start:start + rows]


def _adjust_hsl(h, hsl):
    """原地调整 HSV。权重在色相中心和中心 ±45° 之间分段线性，折点都是 15° 的倍数。"""
    knots = np.arange(0, 361, 15, dtype=float)
    centers = np.array(list(HSL_BANDS.values()), float)
    d = np.abs((knots[:, None] - centers + 180) % 360 - 180)
    w = np.clip(1 - d / 45.0, 0, 1)
    # 分子和分母分别插值，归一化后的权重不再是线性的。
    total = w.sum(-1) + 1e-6
    dh, ds, dl = (w @ np.array([hsl.get(k, [0, 0, 0]) for k in HSL_BANDS], float)).T
    for block in _blocks(h):
        hue = block[..., 0]
        norm = np.interp(hue, knots, total)
        block[..., 1] = np.clip(block[..., 1] * (1 + np.interp(hue, knots, ds) / norm), 0, 1)
        block[..., 2] = np.clip(block[..., 2] * (1 + 0.5 * np.interp(hue, knots, dl) / norm * block[..., 1]), 0, 1)
        hue[:] = (hue + np.interp(hue, knots, dh) / norm) % 360


def curve_lut(points, n: int = 1024) -> np.ndarray:
    """曲线：经过所有控制点的平滑单调曲线（Fritsch–Carlson 单调三次插值），不会出现过冲和折角。"""
    p = np.array(sorted((float(a), float(b)) for a, b in points), float)
    xs, ys = p[:, 0], np.clip(p[:, 1], 0, 1)
    keep = np.concatenate([[True], np.diff(xs) > 1e-4])
    xs, ys = xs[keep], ys[keep]
    t = np.linspace(0, 1, n)
    if len(xs) < 2:
        return t.astype(np.float32)
    h = np.diff(xs)
    d = np.diff(ys) / h
    m = np.empty(len(xs))
    m[0], m[-1] = d[0], d[-1]
    for i in range(1, len(xs) - 1):
        m[i] = 0.0 if d[i - 1] * d[i] <= 0 else 3 * (h[i - 1] + h[i]) / ((2 * h[i] + h[i - 1]) / d[i - 1] + (h[i] + 2 * h[i - 1]) / d[i])
    tc = np.clip(t, xs[0], xs[-1])
    k = np.clip(np.searchsorted(xs, tc) - 1, 0, len(xs) - 2)
    s = (tc - xs[k]) / h[k]
    y = ((2 * s ** 3 - 3 * s ** 2 + 1) * ys[k] + (s ** 3 - 2 * s ** 2 + s) * h[k] * m[k] +
         (-2 * s ** 3 + 3 * s ** 2) * ys[k + 1] + (s ** 3 - s ** 2) * h[k] * m[k + 1])
    y = np.where(t < xs[0], ys[0], np.where(t > xs[-1], ys[-1], y))
    return np.clip(y, 0, 1).astype(np.float32)


def _detail_scale(x) -> float:
    """细节类运算的半径跟着画面尺寸走，预览（约 1400 像素）和导出大图看起来一致。"""
    return max(x.shape[:2]) / 1400


def _denoise(x, lum: float, col: float):
    """降噪。lum 是主滑块，会一起压掉颜色噪点；col 可以单独再加强颜色噪点。0..1。"""
    from .denoise import denoise
    return denoise(x, lum, max(col, min(1.0, 2 * lum)))


def _region(L, radius: float, eps: float):
    """每个像素所在的那一片有多亮：片内的纹理被抹平，明暗分界处不串（引导滤波）。radius：占长边的比例。
    在小图上算系数再放大，预览和导出大图得到同样的结果。"""
    h, w = L.shape
    s = min(1.0, 640 / max(h, w))
    small = cv2.resize(L, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA).astype(np.float32)
    r = max(1, round(radius * max(small.shape)))
    box = lambda v: cv2.blur(v, (2 * r + 1, 2 * r + 1), borderType=cv2.BORDER_REFLECT)
    mean = box(small)
    var = np.maximum(box(small * small) - mean * mean, 0)
    a = var / (var + eps)
    a, b = (cv2.resize(box(v), (w, h), interpolation=cv2.INTER_LINEAR) for v in (a, mean - a * mean))
    out = np.empty_like(a)
    _by_rows(L, lambda rows: np.add(a[rows] * L[rows], b[rows], out=out[rows]))
    return out


def _local_contrast(x, amount: float, sigma: float, midtones: bool):
    """在亮度上加减局部反差：质感（细）和清晰度（粗）。只改亮度，颜色不跟着变脏。"""
    L = _luma_rows(x)
    # 清晰度的范围大，普通模糊会在屋檐、山脊旁边留一圈亮边或暗边，所以用贴着边缘的
    b = _region(L, 1.5 * sigma / max(L.shape), 0.01) if midtones else cv2.GaussianBlur(L, (0, 0), sigma)
    gain = (2.4 if amount > 0 else 0.8) if midtones else (1.6 if amount > 0 else 1.0)      # 清晰度的力度和 Camera Raw 比对过
    out = np.empty_like(x)

    def adjust(rows):
        l = L[rows]
        d = l - b[rows]
        if midtones:                                  # 清晰度主要作用在中间调，避免高光、暗部出光晕
            d = d * (1 - np.abs(2 * l - 1) ** 2)
        l2 = np.clip(l + amount * gain * d, 0, 1)
        np.clip(x[rows] * ((l2 + 1e-4) / (l + 1e-4))[..., None], 0, 1, out=out[rows])

    _by_rows(x, adjust)
    return out


def _dehaze(x, amount: float):
    """去雾（暗通道法）：估计雾的亮度和浓度后反推；负数 = 加一层雾。-1..1。"""
    if amount < 0:
        A = np.percentile(x, 99, axis=(0, 1))
        return x + (-amount) * 0.6 * (A - x)
    h, w = x.shape[:2]
    s = 400 / max(h, w)
    small = cv2.resize(x, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)
    dark = cv2.erode(small.min(-1), np.ones((9, 9), np.uint8))
    A = small.reshape(-1, 3)[np.argsort(dark.ravel())[-max(1, dark.size // 1000):]].mean(0)
    t = 1 - 0.9 * amount * cv2.erode((small / np.maximum(A, 1e-3)).min(-1), np.ones((9, 9), np.uint8))
    t = cv2.resize(cv2.GaussianBlur(t, (0, 0), 3), (w, h), interpolation=cv2.INTER_LINEAR)[..., None]
    out = np.empty_like(x)
    _by_rows(x, lambda rows: np.clip((x[rows] - A) / np.maximum(t[rows], 0.25) + A, 0, 1, out=out[rows]))
    return out


SHARP_EDGE = 0.06      # 锐化蒙版拉满时，边缘要多陡才锐化（按 1400 像素预览里每像素的亮度变化）


def sharpen_mask(x, m: float):
    """锐化蒙版（同 Lightroom 锐化里的「蒙版」）：0 全都锐化；越大越只锐化明显的边缘，
    天空、墙面、皮肤这类平滑的地方（还有上面的噪点）不锐化。返回 0..1，1 = 锐化。"""
    if m <= 0:
        return None
    H, W = x.shape[:2]
    L = _luma(x)
    if max(H, W) > 1400:               # 统一在预览尺寸上算：大图的噪点更细、梯度更大，直接算会比预览白一片
        s = 1400 / max(H, W)
        L = cv2.resize(L, (round(W * s), round(H * s)), interpolation=cv2.INTER_AREA)
    L = cv2.GaussianBlur(L, (0, 0), 0.7)
    g = cv2.magnitude(cv2.Sobel(L, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(L, cv2.CV_32F, 0, 1, ksize=3)) / 8
    t = SHARP_EDGE * m * m              # 低档只排除平坦的地方，高档才只留明显的边缘
    k = np.clip((g - 0.4 * t) / (0.8 * t), 0, 1)
    k = cv2.GaussianBlur(k * k * (3 - 2 * k), (0, 0), 0.7)
    return k if k.shape[:2] == (H, W) else cv2.resize(k, (W, H), interpolation=cv2.INTER_LINEAR)


def _sharpen(x, amount: float, radius: float = 1.0, mask: float = 0.0):
    """锐化：只锐化亮度，带一点阈值，避免把平滑的天空和噪点也锐化。0..1。"""
    L = _luma_rows(x)
    b = cv2.GaussianBlur(L, (0, 0), max(0.5, radius * _detail_scale(x) * 0.8))
    k = sharpen_mask(x, mask)
    out = np.empty_like(x)

    def adjust(rows):
        l = L[rows]
        d = l - b[rows]
        d = np.sign(d) * np.maximum(np.abs(d) - 0.004, 0)
        if k is not None:
            d = d * k[rows]
        l2 = np.clip(l + amount * 2.2 * d, 0, 1)
        np.clip(x[rows] * ((l2 + 1e-4) / (l + 1e-4))[..., None], 0, 1, out=out[rows])

    _by_rows(x, adjust)
    return out


def _split(x, sp: dict):
    L = _luma(x)
    bal = sp.get("balance", 0.0)
    mh = np.clip((L - 0.5 + 0.25 * bal) * 2, 0, 1)
    ms = np.clip((0.5 + 0.25 * bal - L) * 2, 0, 1)
    falloff = 1 - np.abs(2 * L - 1) * 0.5
    channels = cv2.split(x)
    for key, m in (("shadow", ms), ("highlight", mh)):
        if key in sp and sp[key][1] > 0:
            hue, s = sp[key]
            tint = _rgb(np.array([[[hue, 1.0, 1.0]]], np.float32))[0, 0]
            # 高光用染过阴影后的均值，但两个区共用原亮度和衰减。
            mean = (channels[0] + channels[1] + channels[2]) / 3
            strength = m * s * 0.35
            for channel, value in zip(channels, tint):
                channel += strength * (value - mean) * falloff
    return cv2.merge(channels)


def _grade(x, g: dict):
    """三区着色：阴影 / 中间调 / 高光各自染一种颜色。g = {"shadow": [色相, 强度0..1], "mid": [...], "high": [...], "balance": -1..1}"""
    L = _luma(x)
    bal = float(g.get("balance", 0.0))
    p = 0.5 - 0.25 * bal                              # balance 正 = 更多算作高光
    ms = np.clip((p - L) / p, 0, 1) ** 1.5
    mh = np.clip((L - p) / (1 - p), 0, 1) ** 1.5
    mm = np.clip(1 - ms - mh, 0, 1)
    channels = cv2.split(x)
    for key, m in (("shadow", ms), ("mid", mm), ("high", mh)):
        v = g.get(key)
        if v and v[1] > 0:
            tint = _rgb(np.array([[[float(v[0]) % 360, 1.0, 1.0]]], np.float32))[0, 0]
            strength = m * float(v[1]) * 0.3
            for channel, offset in zip(channels, tint - tint.mean()):
                channel += strength * offset
    return np.clip(cv2.merge(channels), 0, 1)


def wb_from_patch(rgb_mean) -> tuple[float, float]:
    """白平衡吸管：给一块本该是中性灰的颜色（sRGB 0–1 的均值），算出让它变成中性要的 temp、tint（-2..2）。"""
    r, g, b = (max(1e-4, float(v)) for v in _lin(np.asarray(rgb_mean, np.float64)))
    t = 2 * (np.log2(b) - np.log2(r))
    tint = 4 * (np.log2(g) - (np.log2(r) + np.log2(b)) / 2)
    return float(np.clip(t, -2, 2)), float(np.clip(tint, -2, 2))


# 多个预览和导出共用线程上限。每个任务只写自己的连续几行。
_workers = ThreadPoolExecutor(max_workers=4)


def _by_rows(x, adjust):
    rows = max(1, 81920 // max(1, x.shape[1]))
    if len(x) <= rows:
        adjust(slice(None))
    else:
        list(_workers.map(adjust, (slice(i, i + rows) for i in range(0, len(x), rows))))


def _luma_rows(x):
    L = np.empty(x.shape[:2], x.dtype)

    def adjust(rows):
        L[rows] = _luma(x[rows])

    _by_rows(x, adjust)
    return L


# 曝光、高光、阴影都在同一个刻度上加减：「离纯黑、纯白多远」，单位是档。暗部像加光一样变亮，越接近白收得越慢，
# 纯白始终是纯白；加 1 档再加 1 档正好等于加 2 档。这里和下面的系数是 2026-12-23 和 Camera Raw 18.1 逐档比对出来的
#（同一张成片分别交给两边，23 张照片）；它没有公开算法，这里是按它的结果自己拟合的公式。
EV_DARK, EV_LIGHT = 1.2, 0.55
_FINE = 65535
_v = np.arange(1, _FINE) / _FINE
_TO_EV = np.concatenate([[-99], EV_DARK * np.log2(_v) - EV_LIGHT * np.log2(1 - _v), [99]]).astype(np.float32)
_EV_LO, _EV_HI = -26.0, 14.0
_EV_STEP = np.float32(_FINE / (_EV_HI - _EV_LO))
_FROM_EV = np.interp(np.linspace(_EV_LO, _EV_HI, _FINE + 1), _TO_EV[1:-1], _v).astype(np.float32)
_FROM_EV[0], _FROM_EV[-1] = 0, 1
del _v


def _move(v, ev):
    e = _TO_EV[(v * _FINE + 0.5).astype(np.int32)] + ev
    return _FROM_EV[((np.clip(e, _EV_LO, _EV_HI) - _EV_LO) * _EV_STEP + 0.5).astype(np.int32)]


def _tone(x, ev, even: float = 0.0):
    """x：一条画面；ev：加减多少档，一个数或者每个像素各自的值。
    最亮和最暗的通道走曲线，中间那个按原来的比例放，颜色不会跑。
    even：几成改为三个通道乘同样的倍数。压高光时用一半，不然快过曝的皮肤会发红、起斑。"""
    x = np.clip(x, 0, 1)
    r, g, b = x[..., 0], x[..., 1], x[..., 2]
    top, low = np.maximum(np.maximum(r, g), b), np.minimum(np.minimum(r, g), b)
    top2, low2 = _move(top, ev), _move(low, ev)
    k = (top2 - low2) / np.maximum(top - low, 1e-6)
    y = (x - low[..., None]) * k[..., None] + low2[..., None]
    if even:
        L = np.clip(_luma(x), 0, 1)
        y += np.float32(even) * (x * (_move(L, ev) / np.maximum(L, 1e-4))[..., None] - y)
    return y


# 高光、阴影看的是「这一片有多亮」，不是单个像素：同一片里加减一样多，树叶、砖墙的纹理不会被抹平。
# 多亮算亮、多暗算暗，跟着整张照片走：夜景里的灰墙算亮的，雪景里的灰墙算暗的。
SHADE = (2.7, 0.56, 1.56, 2.2)       # 最多几档、分界在哪、分界跟着整张的明暗走多少、过渡快慢
LIGHT = (0.8, 0.87, 1.9)             # 几档、跟着整张的亮处走多少、过渡快慢
LIGHT_MAX = 1.6                      # 夜景里的灯最多压这么多档
AREA = (1 / 30, 0.01)                # 一片有多大（占长边），多强的明暗差算边界


def _area_ev(L, high: float, low: float):
    """每个像素因为「阴影」「高光」要加减多少档，两张图；没动的那项是 None。"""
    s = min(1.0, 400 / max(L.shape))
    small = cv2.resize(L, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else L
    dark = float(np.exp(np.log(np.maximum(small, 0) + 0.1).mean()))       # 整张的平均明暗
    bright = max(0.05, float(np.percentile(small, 90)))                   # 整张的亮处
    area = _region(L, *AREA)
    dim, lit = (np.empty_like(area) if v else None for v in (low, high))

    def rows_ev(rows):
        g = np.clip(area[rows], 0, 1)
        if low:
            most, edge, follow, power = SHADE
            dim[rows] = np.float32(low * most) / (1 + (g / np.float32(edge * dark ** follow)) ** np.float32(power))
        if high:
            most, follow, power = LIGHT
            h = np.minimum(np.float32(most) * (g / np.float32(bright ** follow)) ** np.float32(power), np.float32(LIGHT_MAX))
            if high < 0:                 # 接近纯白的少压：过曝的灯、白天空不会变成一圈灰
                h = h * (1 - HIGH_KEEP * _ease(L[rows], *HIGH_TOP))
            lit[rows] = np.float32(high) * h

    _by_rows(L, rows_ev)
    return dim, lit


def _expose(x, o):
    if o.get("exposure"):
        x[:] = _tone(x, np.float32(o["exposure"]))
    if not (o.get("temp") or o.get("tint")):
        return
    lin = _lin(x)
    t, g = o.get("temp", 0.0), o.get("tint", 0.0)
    if t:
        lin[..., 0] *= np.float32(2 ** (0.25 * t))
        lin[..., 2] *= np.float32(2 ** (-0.25 * t))
    if g:
        lin[..., 1] *= np.float32(2 ** (-0.25 * g))
    x[:] = _srgb(lin)


# 最亮的一段归「白色」：拉低高光不会把过曝的灯、白天空压成一片灰（这一点有意和 Camera Raw 不同，它会压灰）
HIGH_TOP, HIGH_KEEP = (0.85, 1.0), 0.5       # 从多亮开始放手；纯白处放手多少
WHITE_RANGE = (0.6, 0.95)                    # 「白色」从多亮开始起作用，到多亮用足


def _ease(v, a, b):
    t = np.clip((v - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def _contrast(x, c):
    if c < 0:
        return x + abs(c) * 0.5 * (0.5 - x) * (1 - np.abs(2 * x - 1))
    k = 4 + 6 * c
    s = (0.5 - x) * k
    np.exp(s, out=s)
    s += 1
    np.reciprocal(s, out=s)
    # 两端归一化保留原来的双精度，直到曲线取整。
    s0, s1 = 1 / (1 + np.exp(k / 2)), 1 / (1 + np.exp(-k / 2))
    s = s - s0
    s /= s1 - s0
    s -= x
    s *= c
    s += x
    return s


def _curves(o):
    # 总曲线和单通道曲线串联时，在 1024 个表项上完成第二次查表。
    base = curve_lut(o["curve"]) if "curve" in o else None
    channels = {}
    for ch, key in enumerate(("curve_r", "curve_g", "curve_b")):
        if key in o:
            lut = curve_lut(o[key])
            channels[ch] = lut if base is None else lut[np.rint(base * 1023).astype(np.int32)]
    if base is not None:
        if not channels:
            return {None: base}
        for ch in range(3):
            channels.setdefault(ch, base)
    return channels


def _basic(x, o):
    """按原顺序完成降噪、曝光和白平衡、去雾、明暗调整与曲线。"""
    light = o.get("exposure") or o.get("temp") or o.get("tint")
    denoise = o.get("denoise") or o.get("denoise_color")
    fringe = o.get("defringe") or o.get("defringe_green")
    whole = denoise or fringe or o.get("dehaze") or o.get("skyglow")
    if whole:
        x = x.astype(np.float32)
    if denoise:
        x = _denoise(x, max(0.0, o.get("denoise", 0.0)), max(0.0, o.get("denoise_color", 0.0)))
    if fringe:          # 要看整张图（边缘旁边一大片的颜色），也要在改色之前做
        from .fringe import defringe
        x = defringe(x, max(0.0, o.get("defringe", 0.0)), max(0.0, o.get("defringe_green", 0.0)))
    if o.get("skyglow"):  # 去光污染（星空，实验功能）：拟合整片天空的背景，要在曝光、白平衡之前做
        from .astro import skyglow
        x = skyglow(x, max(0.0, float(o["skyglow"]))).astype(np.float32, copy=False)
    if o.get("dehaze"):  # 去雾需要整图统计，不能和前后步骤一起分块。
        if light:
            _by_rows(x, lambda rows: _expose(x[rows], o))
            light = False
        x = _dehaze(x, float(o["dehaze"])).astype(np.float32, copy=False)
    high, low = o.get("highlights"), o.get("shadows")
    whites = 0.06 * o.get("whites", 0.0)
    levels = o.get("blacks") or o.get("fade")
    if levels:
        bk = -0.06 * o.get("blacks", 0.0) + o.get("fade", 0.0)
    contrast = o.get("contrast")
    curves = _curves(o)

    # 降噪、去雾已有私有副本。其余情况分块复制，绝不写调用者的数组。
    result = x if whole and x.dtype == np.float32 else np.empty(x.shape, np.float32)

    ev = None
    if high or low:                      # 要看一整片有多亮：前面的步骤先整张做完
        def before(rows):
            if result is not x:
                result[rows] = x[rows]
            if light:
                _expose(result[rows], o)

        _by_rows(x, before)
        ev = _area_ev(_luma_rows(result), float(high or 0), float(low or 0))

    def adjust(rows):
        block = result[rows]
        if ev is not None:
            dim, lit = ev
            y = block
            if dim is not None:
                y = _tone(y, dim[rows])
            if lit is not None:
                y = _tone(y, lit[rows], 0.5 if high < 0 else 0.0)
        else:
            if result is not x:
                block[:] = x[rows]
            if light:
                _expose(block, o)
            y = block
        if levels:
            y = bk + (1 - bk) * y
        if whites:
            y = y * (1 + whites * _ease(_luma(y), *WHITE_RANGE))[..., None]
        if contrast:
            y = _contrast(y, contrast)
        np.clip(y, 0, 1, out=y)
        for ch, lut in curves.items():
            a = y if ch is None else y[..., ch]
            a *= 1023
            np.rint(a, out=a)
            a[:] = lut[a.astype(np.int32)]
        if y is not block:
            block[:] = y

    _by_rows(x, adjust)
    return result


def _vignette(h, w):
    # 横纵坐标各存一条，靠广播得到半径。
    dx = (np.arange(w, dtype=np.float32) - w / 2) / (w / 2)
    dy = (np.arange(h, dtype=np.float32) - h / 2) / (h / 2)
    r = dy[:, None] ** 2 + dx ** 2
    r *= 0.5
    np.sqrt(r, out=r)
    r -= 0.3
    np.maximum(r, 0, out=r)
    r *= r
    r *= 1.5
    return r


def _grain(h, w):
    n = np.random.default_rng(0).normal(0, 1, (h, w)).astype(np.float32)
    return cv2.GaussianBlur(n, (0, 0), 0.7)


@lru_cache(maxsize=4)
def _preview_mask(make, h, w):
    mask = make(h, w)
    mask.flags.writeable = False
    return mask


def _finish(x, vignette, grain):
    h, w = x.shape[:2]
    # 最多缓存四张单通道预览蒙版（合计不超过 32 MiB），不保留导出大图。
    def mask(make):
        return _preview_mask(make, h, w) if h * w <= 2 * 1024 ** 2 else make(h, w)

    falloff = mask(_vignette) if vignette else None
    noise = mask(_grain) if grain else None

    def adjust(rows):
        y = x[rows]
        if vignette:
            scale = 1 + vignette * falloff[rows]
            for ch in range(3):
                y[..., ch] *= scale
        if grain:
            amount = grain * 0.08 * noise[rows] * (1 - np.abs(2 * _luma(y) - 1))
            for ch in range(3):
                y[..., ch] += amount

    _by_rows(x, adjust)


def apply_ops(x: np.ndarray, o: dict) -> np.ndarray:
    """x: sRGB float HxWx3。o 里各项都是可选的，数值范围见每行注释。"""
    x = _basic(x, o)
    if o.get("texture"):                                           # -1..1：细小纹理（皮肤、树叶、石头）
        x = _local_contrast(x, float(o["texture"]), 2.5 * _detail_scale(x), False)
    if o.get("clarity"):                                           # -1..1：中间调的大块反差
        x = _local_contrast(x, float(o["clarity"]), 18 * _detail_scale(x), True)
    if o.get("keep_hue"):                                          # [色相, 半宽]：只留这个色相附近的颜色，其余变成同样亮度的灰
        center, width = o["keep_hue"]
        for block in _blocks(x):
            away = np.abs((_hsv(block)[..., 0] - center + 180) % 360 - 180)
            keep = np.clip((width + 20 - away) / 20, 0, 1)[..., None]
            gray = _luma(block)[..., None]
            block[:] = gray + keep * (block - gray)
    if any(k in o for k in ("hsl", "saturation", "vibrance", "split")):
        h = _hsv(x)
        if "hsl" in o:                                             # {"Green": [色相偏移度, 饱和度 -1..1, 明度 -1..1]}
            _adjust_hsl(h, o["hsl"])
        vibrance, saturation = o.get("vibrance"), o.get("saturation")
        if vibrance or saturation:
            def adjust(rows):
                s = h[rows, :, 1]
                if vibrance:  # 低饱和的颜色加得多
                    s *= 1 + vibrance * (1 - s)
                    np.clip(s, 0, 1, out=s)
                if saturation:
                    s *= 1 + saturation
                    np.clip(s, 0, 1, out=s)

            _by_rows(h, adjust)
        x = cv2.cvtColor(h, cv2.COLOR_HSV2RGB, dst=x)
    if "split" in o or o.get("grade"):
        for block in _blocks(x):
            if "split" in o:                                       # 分离色调：{"shadow": [色相, 强度], "highlight": [...], "balance": -1..1}
                block[:] = _split(block, o["split"])
            if o.get("grade"):                                     # 三区着色
                block[:] = _grade(block, o["grade"])
    if o.get("sharpen"):                                           # 0..1
        x = _sharpen(x, max(0.0, float(o["sharpen"])), mask=min(1.0, max(0.0, float(o.get("sharpen_mask", 0)))))
    if o.get("bw"):                                                # 黑白：按颜色加权混合（默认橙色滤镜）
        mix = np.array(o["bw"] if isinstance(o["bw"], list) else [0.35, 0.55, 0.10], np.float32)
        x = x @ mix
    if o.get("glow"):                                              # 柔光
        b = cv2.GaussianBlur(x, (0, 0), max(x.shape[:2]) / 80)
        # x 是本次调整的私有副本。复用两块缓冲区，黑白图只模糊一次。
        b *= o["glow"]
        np.subtract(1, b, out=b)
        np.subtract(1, x, out=x)
        x *= b
        np.subtract(1, x, out=x)
    if o.get("bw"):
        x = np.repeat(x[..., None], 3, -1)
    if o.get("halation"):                                          # 灯光红晕：高光透过片基反射，在亮处外圈留下偏红的光
        light = np.clip((_luma(x) - 0.75) * 4, 0, 1)
        ring = np.clip(cv2.GaussianBlur(light, (0, 0), max(x.shape[:2]) / 70) - 0.5 * light, 0, 1)
        for ch, k in enumerate((1.0, 0.3, 0.12)):
            x[..., ch] += o["halation"] * k * ring * (1 - x[..., ch])
    if o.get("vignette") or o.get("grain"):
        _finish(x, o.get("vignette"), o.get("grain"))
    _by_rows(x, lambda rows: np.clip(x[rows], 0, 1, out=x[rows]))
    return x.astype(np.float32, copy=False)


def apply_lut(x: np.ndarray, lut: np.ndarray) -> np.ndarray:
    """3D LUT 三线性插值。lut 形状 (N,N,N,3)，索引 [b][g][r]（.cube 的标准顺序）。"""
    n = lut.shape[0]
    p = np.clip(x, 0, 1) * (n - 1)
    i0 = np.floor(p).astype(np.int32)
    i1 = np.minimum(i0 + 1, n - 1)
    f = p - i0
    r0, g0, b0 = i0[..., 0], i0[..., 1], i0[..., 2]
    r1, g1, b1 = i1[..., 0], i1[..., 1], i1[..., 2]
    fr, fg, fb = f[..., 0:1], f[..., 1:2], f[..., 2:3]
    c = lambda b, g, r: lut[b, g, r]
    c00 = c(b0, g0, r0) * (1 - fr) + c(b0, g0, r1) * fr
    c01 = c(b0, g1, r0) * (1 - fr) + c(b0, g1, r1) * fr
    c10 = c(b1, g0, r0) * (1 - fr) + c(b1, g0, r1) * fr
    c11 = c(b1, g1, r0) * (1 - fr) + c(b1, g1, r1) * fr
    c0 = c00 * (1 - fg) + c01 * fg
    c1 = c10 * (1 - fg) + c11 * fg
    return np.clip(c0 * (1 - fb) + c1 * fb, 0, 1).astype(np.float32)


def apply(x: np.ndarray, style: Style, strength: float = 1.0) -> np.ndarray:
    """把风格叠加到「本色」结果上。strength 0 = 纯本色，1 = 风格原样，最多 1.5。"""
    strength = float(np.clip(strength, 0, 1.5))
    if strength == 0:
        return x
    y = _layers(x, style.ops, style.base, style.lut)
    return np.clip(x + strength * (y - x), 0, 1).astype(np.float32)


def _layers(x, ops, base, lut):
    """自己存的风格 = 原来的风格按当时的强度垫底，再加当时的滑块，和存之前看到的一模一样。LUT 只会在最底层。"""
    if base:
        y = np.clip(x + base["strength"] * (_layers(x, base["ops"], base.get("base"), lut) - x), 0, 1).astype(np.float32)
    else:
        y = apply_lut(x, lut) if lut is not None else x
    return apply_ops(y, ops) if ops else y


def clean_base(b, depth: int = 0) -> dict | None:
    """分享码里的底层：只收认识的结构，最多叠 5 层。"""
    if not isinstance(b, dict) or not isinstance(b.get("ops"), dict) or depth >= 5:
        return None
    s = b.get("strength", 1.0)
    out = dict(ops=b["ops"], strength=min(1.5, max(0.0, float(s))) if isinstance(s, (int, float)) and s == s else 1.0)
    under = clean_base(b.get("base"), depth + 1)
    return dict(out, base=under) if under else out


def compose(name: str, style: Style | None, strength: float, tweak: dict) -> Style:
    """把「当前风格 + 强度 + 滑块」合成一个新风格。style 为 None = 本色。"""
    base = lut = None
    if style is not None and strength > 0:
        base, lut = dict(ops=style.ops, strength=min(1.5, float(strength))), style.lut
        if style.base:
            base["base"] = style.base
    return Style(name, source="mine", ops=dict(tweak), lut=lut, approx=bool(style and style.approx), base=base,
                 note=source("我自己存的风格"))


# ---------------------------------------------------------------- 内置风格（固定，不学习）

BUILTIN = [
    Style(source("胶片暖调"), note=source("微微抬起的黑位、偏暖、颗粒，像彩色负片"),
          ops=dict(fade=0.05, temp=0.45, contrast=0.15, saturation=-0.1, grain=0.35,
                   hsl={"Orange": [0, 0.1, 0.05], "Green": [-12, -0.2, 0], "Blue": [-5, -0.15, 0]},
                   split={"shadow": [200, 0.12], "highlight": [38, 0.35]})),
    Style(source("日系清新"), note=source("明亮、低反差、颜色清淡，带一点青绿"),
          ops=dict(exposure=0.6, contrast=-0.1, highlights=-0.25, shadows=0.35, fade=0.04, temp=-0.15, saturation=-0.12,
                   hsl={"Green": [15, -0.2, 0.2], "Yellow": [10, -0.15, 0.1], "Orange": [0, -0.05, 0.15], "Blue": [-12, -0.05, 0.15]},
                   split={"shadow": [185, 0.18]})),
    Style(source("浓郁风光"), note=source("颜色饱满、天空更深、草木更绿，适合风景"),
          ops=dict(contrast=0.22, vibrance=0.35, saturation=0.08, highlights=-0.2, clarity=0.15,
                   hsl={"Green": [8, 0.1, -0.1], "Blue": [0, 0.1, -0.15], "Aqua": [5, 0.1, -0.05], "Orange": [3, -0.28, 0.05], "Red": [0, -0.12, 0]})),
    Style(source("沉静纪实"), note=source("颜色收敛、暗部扎实，适合街头和日常"),
          ops=dict(contrast=0.32, saturation=-0.3, highlights=-0.25, shadows=-0.2, clarity=0.12,
                   hsl={"Blue": [-15, -0.2, -0.1], "Red": [5, -0.1, -0.05], "Green": [-10, -0.2, -0.05], "Yellow": [-5, -0.1, 0]},
                   split={"shadow": [210, 0.1], "highlight": [45, 0.1]})),
    Style(source("怀旧琥珀"), note=source("褪色、泛黄的高光，像放了很多年的相片"),
          ops=dict(fade=0.06, contrast=-0.05, saturation=-0.18, temp=0.2, grain=0.3,
                   curve_b=[[0, 0.05], [0.5, 0.47], [1, 0.88]], hsl={"Blue": [-15, -0.25, 0], "Green": [-15, -0.2, 0]},
                   split={"shadow": [20, 0.12], "highlight": [42, 0.35]})),
    Style(source("港风"), note=source("红色浓郁、暗部偏青绿、带颗粒，像八九十年代的港片"),
          ops=dict(contrast=0.25, fade=0.03, saturation=0.05, grain=0.35, vignette=-0.25, halation=0.25,
                   hsl={"Red": [-3, 0.2, -0.05], "Orange": [-4, 0.08, 0], "Yellow": [-8, 0.05, 0], "Green": [25, -0.1, -0.1], "Blue": [-20, -0.15, -0.05]},
                   split={"shadow": [168, 0.42], "highlight": [36, 0.4]})),
    Style(source("青橙电影"), note=source("阴影偏青、高光和肤色偏橙，反差略高"),
          ops=dict(contrast=0.3, split={"shadow": [190, 0.5], "highlight": [32, 0.4], "balance": -0.2},
                   hsl={"Green": [40, -0.4, -0.1], "Blue": [-10, 0.1, -0.1], "Orange": [0, 0.15, 0.05]},
                   vignette=-0.25)),
    Style(source("灰绿"), note=source("低饱和、绿色偏灰青，安静克制的电影感"),
          ops=dict(saturation=-0.3, fade=0.04, contrast=0.1,
                   hsl={"Green": [25, -0.45, -0.1], "Yellow": [-10, -0.3, 0], "Aqua": [0, -0.2, 0]},
                   split={"shadow": [165, 0.25], "highlight": [45, 0.15]})),
    Style(source("暗调"), note=source("压暗、浓郁、阴影偏冷高光偏暖的暗调电影感"),
          ops=dict(exposure=-0.65, contrast=0.35, highlights=-0.5, saturation=0.05,
                   split={"shadow": [205, 0.4], "highlight": [30, 0.35]}, vignette=-0.4,
                   hsl={"Red": [0, 0.15, -0.1], "Orange": [0, 0.1, 0]})),
    Style(source("柔光"), note=source("柔光、低反差、粉青色调，像记忆里的画面"),
          ops=dict(fade=0.1, contrast=-0.4, glow=0.35, saturation=-0.15,
                   split={"shadow": [185, 0.3], "highlight": [330, 0.3]}, exposure=0.15)),
    Style(source("霓虹夜色"), note=source("冷蓝的暗部，灯光带一圈红晕，适合夜景"),
          ops=dict(temp=-0.8, contrast=0.2, vibrance=0.15, halation=1.0, grain=0.25,
                   split={"shadow": [195, 0.5], "highlight": [195, 0.1]},
                   hsl={"Green": [30, -0.2, 0], "Orange": [0, -0.1, 0.05]})),
    Style(source("黑金"), note=source("只留下金色的灯光，其余接近黑白，适合城市夜景"),
          ops=dict(contrast=0.3, clarity=0.2, exposure=-0.05, keep_hue=[35, 40],
                   hsl={"Red": [18, -0.1, 0], "Orange": [6, 0.15, 0.1], "Yellow": [-14, 0, 0.05]},
                   split={"highlight": [40, 0.25]})),
    Style(source("冷峻"), note=source("高反差、低饱和、质感硬朗，像留银冲洗的电影"),
          ops=dict(saturation=-0.5, contrast=0.45, clarity=0.25, grain=0.3, split={"shadow": [215, 0.12]})),
    Style(source("黑白"), note=source("橙色滤镜式黑白，天空更深、肤色更亮"),
          ops=dict(bw=[0.35, 0.55, 0.10], contrast=0.25, grain=0.2)),
]


# 改过名的内置风格。旧项目和旧记录里还存着原来的名字，读取时换成现在的。
RENAMED = {"倾城": "暗调", "梦核": "柔光"}


def builtin(name: str) -> Style:
    for s in BUILTIN:
        if s.name == name:
            return s
    raise KeyError(name)


# ---------------------------------------------------------------- 导入

def load_cube(path: str | Path, name: str | None = None) -> Style:
    """读取 .cube 3D LUT（Resolve / Premiere / LR 导出的常见格式）。"""
    size, data, dmin, dmax = None, [], np.zeros(3), np.ones(3)
    for line in Path(path).read_text("utf-8", errors="ignore").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        u = s.upper()
        if u.startswith("LUT_3D_SIZE"):
            size = int(s.split()[1])
        elif u.startswith("DOMAIN_MIN"):
            dmin = np.array(s.split()[1:4], float)
        elif u.startswith("DOMAIN_MAX"):
            dmax = np.array(s.split()[1:4], float)
        elif u.startswith(("TITLE", "LUT_1D_SIZE", "LUT_3D_INPUT_RANGE")):
            if u.startswith("LUT_1D_SIZE"):
                raise ValueError(t("暂不支持 1D LUT"))
        elif re.match(r"^[-+0-9.eE]", s):
            data.append([float(v) for v in s.split()[:3]])
    if not size or len(data) != size ** 3:
        raise ValueError(t("不是有效的 3D LUT（大小 {size}，数据 {m} 行）", size=size, m=len(data)))
    lut = (np.array(data, np.float32) - dmin) / (dmax - dmin)
    lut = lut.reshape(size, size, size, 3)        # .cube：红最快变化 → [b][g][r]
    return Style(name or Path(path).stem, source="lut", note=source("从 {n} 导入的 LUT", n=Path(path).name), lut=lut)


_LR_ATTR = re.compile(r'crs:(\w+)="([^"]*)"')


def load_lightroom_preset(path: str | Path, name: str | None = None) -> Style:
    """读取 Lightroom / Camera Raw 预设（.xmp）里的基本面板、HSL、分离色调 / 颜色分级、曲线、颗粒、暗角。
    两边的算法不同，所以是「近似还原」，界面上会如实标注。"""
    t = Path(path).read_text("utf-8", errors="ignore")
    a = {k: v for k, v in _LR_ATTR.findall(t)}
    num = lambda k, d=0.0: float(a.get(k, d)) if a.get(k, "") not in ("",) else d
    o: dict = {}
    unsupported = []
    if "Exposure2012" in a:
        o["exposure"] = num("Exposure2012")
    for lr, ours in (("Contrast2012", "contrast"), ("Highlights2012", "highlights"), ("Shadows2012", "shadows"),
                     ("Whites2012", "whites"), ("Blacks2012", "blacks"), ("Vibrance", "vibrance"),
                     ("Saturation", "saturation")):
        if lr in a:
            o[ours] = num(lr) / 100.0
    if "IncrementalTemperature" in a:
        o["temp"] = num("IncrementalTemperature") / 100.0
    if "IncrementalTint" in a:
        o["tint"] = num("IncrementalTint") / 100.0
    if "Temperature" in a or "Tint" in a:
        unsupported.append(source("绝对色温 / 色调（只对单张 RAW 有意义，作为风格时忽略）"))
    hsl = {}
    for band in HSL_BANDS:
        h, s, l = num(f"HueAdjustment{band}"), num(f"SaturationAdjustment{band}"), num(f"LuminanceAdjustment{band}")
        if h or s or l:
            hsl[band] = [h * 0.3, s / 100.0, l / 100.0]     # LR 色相 ±100 ≈ ±30°
    if hsl:
        o["hsl"] = hsl
    split = {}
    if num("SplitToningShadowSaturation") or num("ColorGradeShadowSat"):
        split["shadow"] = [num("ColorGradeShadowHue", num("SplitToningShadowHue")),
                           max(num("SplitToningShadowSaturation"), num("ColorGradeShadowSat")) / 100.0]
    if num("SplitToningHighlightSaturation") or num("ColorGradeHighlightSat"):
        split["highlight"] = [num("ColorGradeHighlightHue", num("SplitToningHighlightHue")),
                              max(num("SplitToningHighlightSaturation"), num("ColorGradeHighlightSat")) / 100.0]
    if split:
        split["balance"] = num("SplitToningBalance", num("ColorGradeBlending", 0)) / 100.0
        o["split"] = split
    if num("ColorGradeMidtoneSat") or num("ColorGradeGlobalSat"):
        unsupported.append(source("颜色分级的中间调 / 全局色轮（近似为分离色调）"))
    if num("GrainAmount"):
        o["grain"] = num("GrainAmount") / 100.0
    if num("PostCropVignetteAmount"):
        o["vignette"] = num("PostCropVignetteAmount") / 100.0
    m = re.search(r"<crs:ToneCurvePV2012>\s*<rdf:Seq>(.*?)</rdf:Seq>", t, re.S)
    if m:
        pts = [[float(v) / 255 for v in li.split(",")] for li in re.findall(r"<rdf:li>([^<]+)</rdf:li>", m.group(1))]
        if len(pts) >= 2 and pts != [[0, 0], [1, 1]]:
            o["curve"] = pts
    if a.get("ConvertToGrayscale", "False") == "True":
        o["bw"] = True
    for k in ("Clarity2012", "Texture", "Dehaze", "Sharpness", "LuminanceSmoothing"):
        if num(k):
            unsupported.append(k)
    nm = name or a.get("Name") or Path(path).stem
    m = re.search(r'<crs:Name>\s*<rdf:Alt>\s*<rdf:li[^>]*>([^<]+)</rdf:li>', t)
    if m and not name:
        nm = m.group(1)
    return Style(nm, source="lightroom", ops=o, approx=True,
                 note=source("从 Lightroom 预设导入（近似还原）") + (source("；未还原：{n}", n='、'.join(unsupported)) if unsupported else ""))
