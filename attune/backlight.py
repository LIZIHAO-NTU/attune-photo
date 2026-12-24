"""人物补光：背景很亮、人却是黑的（逆光）时，只把人提亮。

要提多少由照片自己定：量一下人的上半身皮肤有多亮，差得多才补，补到看得清为止，不追求和正面光一样亮。
没有人、人本来就不暗、远处的小人和剪影、人物模型没下载：什么都不做。界面上是「明暗」里的一个滑块，自动给的值可以改。
"""
from __future__ import annotations

import cv2
import numpy as np

GOAL, UNDER = 54, 12        # 皮肤最多提到多亮（L），而且要比背景暗这么多，才像真的逆光
SHARE = 0.7                 # 只补这么多，留一点逆光的气氛
TALL = 0.3                  # 人至少占画面高度的这么多才算主角；远处的人影本来就该是暗的
MOST = 1.5                  # 自动最多补几档；再多就只剩噪点了
CLEAN_FROM = 0.8            # 补得比这个多：暗部的噪点跟着变明显，顺手在人身上降一点噪
WORK = 700


def _small(v, n=WORK):
    s = n / max(v.shape[:2])
    v = np.ascontiguousarray(v, np.float32)
    return v if s >= 1 else cv2.resize(v, (round(v.shape[1] * s), round(v.shape[0] * s)), interpolation=cv2.INTER_AREA)


def _lab(x):
    return cv2.cvtColor(np.clip(x, 0, 1).astype(np.float32), cv2.COLOR_RGB2LAB)


def maybe(x) -> bool:
    """像不像逆光：又有一片亮的，又有一片暗的。不像就不用去认人（认人要一秒左右）。"""
    L = _lab(_small(x, 300))[..., 0]
    return bool((L > 60).mean() > 0.12 and (L < 42).mean() > 0.04)


def _where(a, guide, full):
    """补在哪里（0..1）：往里收一点再贴着照片里的边，本来就亮的地方（发丝边的光、背景）不补。"""
    from .masks import _fit_edges
    from .styles import _luma
    k = max(3, max(a.shape) // 350)
    g = _luma(full)
    q = _fit_edges(cv2.erode(a, np.ones((k, k), np.uint8)), guide, g)
    q = np.clip((q - 0.08) / 0.84, 0, 1)
    g = cv2.GaussianBlur(g, (0, 0), max(0.6, max(g.shape) / 900))
    q *= np.clip((0.75 - g) / 0.16, 0, 1) * (1 - 0.6 * np.clip((g - 0.35) / 0.3, 0, 1))      # 浅色衣服少补，不然会发白
    return q.astype(np.float32)


def auto(x, hit) -> float:
    """这张照片该补几档。x：预览大小的「本色」；hit：people.find 的结果。"""
    from .styles import _tone
    if hit is None:
        return 0.0
    y = _small(x)
    a, guide = (cv2.resize(v.astype(np.float32), y.shape[1::-1], interpolation=cv2.INTER_AREA) for v in hit)
    lab = _lab(y)
    L, h, C = lab[..., 0], np.degrees(np.arctan2(lab[..., 2], lab[..., 1])), np.hypot(lab[..., 1], lab[..., 2])
    n, tag, st, _ = cv2.connectedComponentsWithStats((a > 0.5).astype(np.uint8))
    up = np.zeros(L.shape, bool)
    for i in range(1, n):                                  # 每个人只看上面一截：裤子、鞋子的颜色也可能像皮肤
        z = tag == i
        if st[i, cv2.CC_STAT_HEIGHT] < TALL * len(L):
            continue
        z[st[i, cv2.CC_STAT_TOP] + int(st[i, cv2.CC_STAT_HEIGHT] * 0.45):] = False
        up |= z
    skin = up & (a > 0.7) & (h > 15) & (h < 85) & (C > 5) & (C < 55)
    around = a < 0.1
    r = 2 * round(max(L.shape) * 0.05) + 1
    behind = around & (cv2.dilate(up.astype(np.uint8), np.ones((r, r), np.uint8)) > 0)      # 头和上身后面的一圈
    if skin.mean() < 1.6e-4 or around.mean() < 0.05 or behind.mean() < 0.005:
        return 0.0
    now = float(np.median(L[skin]))
    goal = min(GOAL, float(np.median(L[around])) - UNDER, float(np.median(L[behind])) - UNDER / 2)
    if now >= goal - 4:
        return 0.0
    where, want = _where(a, guide, y), now + (goal - now) * SHARE
    for ev in np.arange(0.1, MOST + 0.01, 0.1):
        if np.median(_lab(_tone(y.copy(), np.float32(ev) * where))[..., 0][skin]) >= want:
            break
    return round(float(ev), 2) if ev > 0.15 else 0.0


def where(hit, full):
    return _where(hit[0].astype(np.float32), hit[1].astype(np.float32), full)


def apply(x, w, ev: float, keep: dict | None = None):
    """x：没裁剪的照片；w：where 的结果；ev：几档。返回新的图。
    keep：拖滑块时每次传同一个字典，降过噪的那一块只算一次。"""
    from .denoise import denoise
    from .styles import _tone
    out = x.copy()
    ys, xs = np.flatnonzero(w.max(1) > 0.004), np.flatnonzero(w.max(0) > 0.004)
    if not len(ys) or ev <= 0:
        return out
    box = slice(ys[0], ys[-1] + 1), slice(xs[0], xs[-1] + 1)
    k, y = w[box], np.ascontiguousarray(x[box], np.float32)
    if ev > CLEAN_FROM:
        keep = {} if keep is None else keep
        if "clean" not in keep:
            keep["clean"] = denoise(y, 0.25, 0.5)
        y = y + (k * np.float32(min(1.0, (ev - CLEAN_FROM) / 0.6)))[..., None] * (keep["clean"] - y)
    out[box] = np.clip(_tone(y, np.float32(ev) * k), 0, 1)
    return out
