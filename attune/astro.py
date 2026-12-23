"""星空：去光污染（实验功能）。

做法参照 Sequator、Siril 的「背景提取」：光污染是叠在整片天空上的一层平滑的光（城市方向更亮、偏橙），
星星、地面不是。在小图上按格子取中位数（星星被中位数去掉），反复剔掉太亮（亮着灯的楼）和太暗（地面剪影）的格子，
每个通道拟合一个平滑的二次曲面当作背景，再减掉「背景 - 中性灰底」：
- 天空回到均匀、不偏色的暗灰，星星的亮度差不变；
- 比背景暗得多的地方（地面剪影，挡住了天空）不减：亮度不到背景 0.3 倍的不动，0.7 倍以上全减，中间平滑过渡。
在线性亮度上算（光污染是相加的），结果再转回 sRGB。
"""
from __future__ import annotations

import threading
import zlib
from collections import OrderedDict

import cv2
import numpy as np

from .benshe import linear_to_srgb, srgb_to_linear

WORK = 256          # 在长边 256 像素的小图上拟合背景
CELLS = 16          # 长边分成几格取样
MIN_CELLS = 12      # 能用的格子太少（几乎没有天空）就不动
SKY_MIN = 0.08      # 认出的天空占画面不到 8% 就当作没认出
NIGHT = 0.2         # 中位亮度（sRGB）低于这个当作夜里拍的
LOW, HIGH = 0.3, 0.7   # 亮度 / 背景：低于 LOW 当作地面不动，高于 HIGH 全额去掉光污染


_LOCK = threading.Lock()
_DONE: OrderedDict = OrderedDict()        # 预览大小的结果，留最近两份
KEEP_PX = 3_000_000


def _design(u, v):
    return np.stack([np.ones_like(u), u, v, u * u, u * v, v * v], -1)


def background(lin: np.ndarray, where: np.ndarray | None = None) -> np.ndarray | None:
    """估计光污染背景（线性，和输入同尺寸）；估不出来返回 None。where：只在这里（天空）取样。"""
    H, W = lin.shape[:2]
    s = WORK / max(H, W)
    size = (max(8, round(W * s)), max(8, round(H * s)))
    small = cv2.resize(lin, size, interpolation=cv2.INTER_AREA)
    ws = cv2.resize(where.astype(np.float32), size, interpolation=cv2.INTER_AREA) if where is not None else None
    h, w = small.shape[:2]
    c = max(4, round(max(h, w) / CELLS))
    pts, vals = [], []
    for y0 in range(0, h - c + 1, c):
        for x0 in range(0, w - c + 1, c):
            if ws is not None and ws[y0:y0 + c, x0:x0 + c].mean() < 0.7:
                continue
            b = small[y0:y0 + c, x0:x0 + c].reshape(-1, 3)
            pts.append(((x0 + c / 2) / w - 0.5, (y0 + c / 2) / h - 0.5))
            vals.append(np.median(b, 0))
    pts, vals = np.array(pts, np.float32), np.array(vals, np.float32)
    if len(pts) < MIN_CELLS:
        return None
    A = _design(pts[:, 0], pts[:, 1])
    lum = vals @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    keep = np.ones(len(pts), bool)
    for _ in range(5):                                   # 剔掉离群的格子：亮着灯的地方、地面剪影
        if keep.sum() < MIN_CELLS:
            return None
        coef, *_ = np.linalg.lstsq(A[keep], lum[keep], rcond=None)
        r = lum - A @ coef
        mad = np.median(np.abs(r[keep] - np.median(r[keep]))) * 1.4826 + 1e-6
        new = np.abs(r - np.median(r[keep])) < 2.5 * mad
        if (new == keep).all():
            break
        keep = new
    if keep.sum() < MIN_CELLS:
        return None
    coef, *_ = np.linalg.lstsq(A[keep], vals[keep], rcond=None)       # 每个通道一组系数
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    bg = _design((xx + 0.5) / w - 0.5, (yy + 0.5) / h - 0.5) @ coef
    bg = np.maximum(bg.astype(np.float32), 1e-5)
    return cv2.resize(bg, (W, H), interpolation=cv2.INTER_LINEAR)


def skyglow(x: np.ndarray, amount: float) -> np.ndarray:
    """去光污染（见 _skyglow），记住最近两次：拖别的滑块时这一步没变，不用每帧重新找天空（一次要半秒多）。"""
    if amount <= 0 or x.shape[0] * x.shape[1] > KEEP_PX:
        return _skyglow(x, amount)
    few = np.ascontiguousarray(x[::3, ::3])
    key = (x.shape, x.dtype.str, zlib.crc32(few), zlib.adler32(few), round(float(amount), 4))
    with _LOCK:
        hit = key in _DONE
        if hit:
            _DONE.move_to_end(key)
            y = _DONE[key]                # None = 没有可去的，原样
    if not hit:
        y = _skyglow(x, amount)
        y = None if y is x else y
        with _LOCK:
            _DONE[key] = y
            while len(_DONE) > 2:
                _DONE.popitem(last=False)
    return x if y is None else y.copy()                       # 后面的步骤会直接改这份图


def _skyglow(x: np.ndarray, amount: float) -> np.ndarray:
    """去光污染，amount 0..1。x 是 sRGB 0..1。返回新数组，不改输入。
    只去掉天空里「不均匀的那部分」和偏色，天空整体亮度保持（中性灰底取天空背景亮度的中位数）。"""
    if amount <= 0:
        return x
    lin = srgb_to_linear(x)
    from .segment import sky
    try:                                                 # 认得出天空就只动天空；认不出再按亮度猜地面
        a = sky(np.clip(x, 0, 1))
        a = a if (a > 0.5).mean() > SKY_MIN else None
    except Exception:
        a = None
    H, W = x.shape[:2]
    Y = np.array([0.2126, 0.7152, 0.0722], np.float32)
    if a is not None:
        r = max(1, round(max(H, W) / 300))
        inner = cv2.erode((a > 0.5).astype(np.uint8), np.ones((2 * r + 1, 2 * r + 1), np.uint8))
        w = cv2.GaussianBlur(inner.astype(np.float32), (0, 0), r)        # 只往天空里面羽化，不糊到楼和树上
    elif float(np.median(x)) < NIGHT:
        w = None                                         # 星空照：天空太暗、星星太多，认天空的办法常认不出；按亮度猜地面
    else:
        return x                                         # 认不出天空、也不是夜里：宁可不动
    bg = background(lin, a)
    if bg is None:
        return x
    if w is None:
        L = bg @ Y
        w = np.clip(((lin @ Y) / np.maximum(L, 1e-6) - LOW) / (HIGH - LOW), 0, 1)
        w = w * w * (3 - 2 * w)
        sky_px = w > 0.5
    else:
        sky_px = a > 0.5
    ped = np.median(bg[sky_px], 0)                       # 只去掉不均匀的部分，天空整体的亮度和颜色留着（偏色交给白平衡）
    return linear_to_srgb(lin - amount * (bg - ped) * w[..., None])