"""「本色」对这张照片做了什么，用界面上的滑块说出来（像 Camera Raw 的「自动」）。

画面仍然由 benshe 计算，这里只负责换算：滑块显示「本色给的值 + 用户自己调的」。
换算的标准是诚实：把这些滑块全拉回 0，看到的就是没调过的样子。
126 张真实 RAW 上，本色平均改动 5.3 个色差，全拉回 0 以后剩下的中位数是 1.0。
"""
from __future__ import annotations

import cv2
import numpy as np

# 滑块：界面上 100 格（曝光是 1 档）对应的存储值、显示的步长（存储值）、上限
KEYS = {"exposure": (1, .05, 2), "contrast": (1, .01, 1), "highlights": (1, .01, 1), "shadows": (1, .01, 1),
        "temp": (2, .05, 5), "tint": (2, .04, 4), "saturation": (1, .01, 1)}
RIDGE = 0.6              # 分不清是哪一项的时候都尽量小，不出现两个大数互相抵消
SAMPLE = 72              # 换算用的小图长边。要是一张完整的画面：「阴影」会看周围一片有多亮


def _lab(x):
    return cv2.cvtColor(np.clip(x, 0, 1).astype(np.float32), cv2.COLOR_RGB2LAB).reshape(-1, 3)


def auto_ops(x: np.ndarray, done: np.ndarray, p, raw: bool) -> dict:
    """x：线性原图；done：「本色」结果。返回 {滑块: 存储值}，没动的不列。"""
    from .benshe import Params, render
    from .styles import apply_ops
    k = max(1, round(max(x.shape[:2]) / 500))
    plain = render(np.ascontiguousarray(x[::k, ::k]), Params(sat=1.15 if raw else 1.0, legacy=p.legacy, clip=p.clip), raw)
    s = min(1.0, SAMPLE / max(plain.shape[:2]))
    h, w = (max(1, round(n * s)) for n in plain.shape[:2])
    base, plain = (cv2.resize(np.ascontiguousarray(v).astype(np.float32), (w, h), interpolation=cv2.INTER_AREA)
                   for v in (done[::k, ::k], plain))
    goal = _lab(plain)
    unit = np.array([u for u, _, _ in KEYS.values()], float)
    n = len(KEYS)

    def off(v):
        back = {key: float(-a) for key, a in zip(KEYS, v * unit) if abs(a) > 1e-9}
        return (_lab(apply_ops(base, back)) - goal).ravel() / np.sqrt(h * w)

    v = np.zeros(n)
    r = off(v)
    cost = r @ r
    for _ in range(6):                                     # 高斯-牛顿，步子不见效就缩小
        J = np.stack([(off(v + d) - off(v - d)) / .08 for d in np.eye(n) * .04], 1)
        step = np.linalg.solve(J.T @ J + RIDGE * np.eye(n), -(J.T @ r + RIDGE * v))
        for a in (1, .5, .25, .1):
            v2 = np.clip(v + a * step, -1, 1)
            r2 = off(v2)
            c2 = r2 @ r2 + RIDGE * (v2 @ v2)
            if c2 < cost - 1e-4:
                v, r, cost = v2, r2, c2
                break
        else:
            break
    out = {}
    for (key, (_, step, lim)), a in zip(KEYS.items(), v * unit):
        a = round(float(np.clip(round(a / step) * step, -lim, lim)), 4)
        if a:
            out[key] = a
    return out
