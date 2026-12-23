"""还原拍摄时的轻微模糊：RAW 完整解码以后自动做一次很轻的反卷积。

传感器前的滤镜、镜头、去马赛克都会让画面软一点。相机直出和多数 RAW 软件都会默认补回来，
不补的话，最大尺寸导出的最细纹理只有相机直出的七成多（2026-12-23 在低感光度 NEF 上量的）。

做法是公开的 Richardson-Lucy 反卷积，在线性亮度上做，白边比普通锐化少。三处保护：
- 天空、墙面这类平坦的地方不动，免得把噪点也锐化；
- 感光度越高越轻，做过 AI 降噪的少减一些；
- 快过曝的地方不动，亮灯边上不会出黑圈。
"""
from __future__ import annotations

import cv2
import numpy as np

SIGMA = 0.6                  # 模糊有多宽（像素）
STEPS = 8
STRENGTH = 0.8               # 补多少：1 会比相机直出更锐
QUIET, NOISY = 800, 6400     # 感光度：低于前者全力，高于后者只剩三成
EDGE = 32                    # 分条算时上下多带几行，接缝处才和整张一起算一样


BLOWN = 0.6                  # 三个通道都超过这么多（传感器满格算 1）才算过曝的白光
FRINGE = 4                   # 紫边最多多宽（像素，完整解码时）


def defringe(x: np.ndarray, half: bool = False) -> np.ndarray:
    """去掉过曝白光边上一圈很细的紫边、蓝边、红边（镜头色差加上去马赛克在这里算不准）。

    x：刚解码、校正过镜头的线性 RGB，传感器满格是 1；原地改。half：半尺寸解码的，边也只有一半宽。
    真实的亮边是灯光和旁边背景混在一起，偏色不会比背景更重，多出来的才是假的。
    所以灯本来的光晕、紫色霓虹灯、白灯箱上的红字都不受影响。亮度不变，只收颜色。
    """
    from .benshe import by_rows
    h, found = x.shape[0], []

    def strip(r):                                         # 一条一条算，没有过曝的整条跳过
        a = max(0, r.start - EDGE)
        change = _fringe(x[a:min(h, r.stop + EDGE)], FRINGE // 2 if half else FRINGE)
        if change is not None:
            found.append((r, change[r.start - a:r.stop - a]))

    by_rows(strip, h)
    for r, change in found:                               # 全部算完再改，免得相邻的条读到改过的
        x[r] += change
    return x


def _fringe(x: np.ndarray, r: int) -> np.ndarray | None:
    from .benshe import luminance
    core = (x.min(-1) > BLOWN).astype(np.uint8)
    if not core.any():
        return None
    disk = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    around = (4 * r + 1, 4 * r + 1)
    near = cv2.dilate(core, np.ones(around, np.uint8)).astype(np.float32)
    near = cv2.GaussianBlur(near, (0, 0), r / 2)
    dark = 1 / (luminance(x) + 0.01) ** 4                 # 旁边的背景：附近越暗的地方越算数
    total = cv2.blur(dark, around)
    thin = []
    for c in (0, 2):
        over = np.maximum(x[..., c] - x[..., 1], 0)
        behind = cv2.blur(dark * over, around) / total
        wide = cv2.morphologyEx(cv2.medianBlur(over, 5), cv2.MORPH_OPEN, disk)      # 成片的颜色
        thin.append(np.maximum(over - 1.25 * np.maximum(behind, wide) - 0.004, 0) * near)
    red, blue = thin
    keep = 0.2126 * red + 0.0722 * blue                   # 减掉的亮度平均补回三个通道
    return np.dstack([keep - red, keep, keep - blue])


def _ramp(v, a, b):
    t = np.clip((v - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def edges(y: np.ndarray) -> np.ndarray:
    """每像素的亮度变化（档）。太暗的地方按同一个底算，不然噪点会显得很陡。"""
    g = cv2.GaussianBlur(np.log2(np.clip(y, 2e-3, 4)), (0, 0), 1.0)
    return cv2.magnitude(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1)) / 8


def noise_of(y: np.ndarray, e: np.ndarray) -> float:
    """平静的地方有多少起伏：看最平静的那些小块。比这个大不少的才算细节。"""
    size = (max(1, y.shape[1] // 32), max(1, y.shape[0] // 32))
    level, calm = (cv2.resize(a, size, interpolation=cv2.INTER_AREA) for a in (y, e))
    lit = calm[(level > 0.01) & (level < 0.8)]            # 死黑、死白的地方看不出噪点
    return float(np.percentile(lit if lit.size >= 20 else calm, 5))


def amount_for(iso, ai: float = 0.0) -> float:
    """补多少。感光度高的照片噪点多，要轻；ai 是 AI 降噪的强度。读不到感光度时按低的算。"""
    high = float(_ramp(np.log2(max(iso or 100, 1)), np.log2(QUIET), np.log2(NOISY)))
    return STRENGTH * (1 - 0.7 * high * (1 - min(max(ai, 0.0), 1.0)))


def _sharpened(y: np.ndarray) -> np.ndarray:
    u = y.copy()
    for _ in range(STEPS):
        u *= cv2.GaussianBlur(y / np.maximum(cv2.GaussianBlur(u, (0, 0), SIGMA), 1e-6), (0, 0), SIGMA)
        np.maximum(u, 1e-6, out=u)
    return u


def restore(x: np.ndarray, white: float = 1.0, iso=None, ai: float = 0.0) -> np.ndarray:
    """x：线性 RGB 浮点图，没有缩小过，亮度已经对齐到相机的测光。white：传感器过曝的地方现在是多少。"""
    from .benshe import by_rows, luminance
    h, w = x.shape[:2]
    y, top, e, mask = (np.empty((h, w), np.float32) for _ in range(4))
    white, amount = min(1.0, white), amount_for(iso, ai)

    def wide(r):
        """这一条加上下多带的几行，和去掉多带部分的切片。"""
        a = max(0, r.start - EDGE)
        return slice(a, min(h, r.stop + EDGE)), slice(r.start - a, r.stop - a)

    def first(r):
        y[r] = np.maximum(luminance(x[r]), 1e-5)
        top[r] = x[r].max(-1)

    def second(r):
        a, keep = wide(r)
        e[r] = edges(y[a])[keep]

    by_rows(first, h)
    by_rows(second, h)
    noise = noise_of(y, e)
    by_rows(lambda r: mask.__setitem__(r, _ramp(e[r], 2 * noise + 0.02, 4 * noise + 0.07)), h)
    out = np.empty_like(x)
    spot = np.ones((9, 9), np.uint8)

    def last(r):
        a, keep = wide(r)
        m = amount * cv2.GaussianBlur(mask[a], (0, 0), 1.5)[keep]
        m *= 1 - _ramp(cv2.dilate(top[a], spot)[keep], 0.8 * white, white)
        out[r] = x[r] * (1 + m * (np.clip(_sharpened(y[a])[keep] / y[r], 0.5, 2) - 1))[..., None]

    by_rows(last, h)
    return out
