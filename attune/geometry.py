"""裁剪与拉直。

一张照片的几何调整存成 dict(x, y, w, h, angle)：
- angle：拉直角度（度），正数 = 画面逆时针转（和 PIL 的 rotate 一致），绕中心转，画布大小不变；
- x, y, w, h：裁剪框，相对「转过之后」的画面（0–1）。界面保证框里没有转出来的黑角。
没有裁剪 = None 或 {}。原图永远不动，只在预览和导出时生效。
"""
from __future__ import annotations

import math

import numpy as np
from PIL import Image

MAX_ANGLE = 15.0


def clean(c) -> dict | None:
    """只收合法的数值；全图且不转 = None。"""
    if not isinstance(c, dict):
        return None
    try:
        x, y, w, h = (float(c.get(k, d)) for k, d in (("x", 0), ("y", 0), ("w", 1), ("h", 1)))
        a = float(c.get("angle", 0) or 0)
    except (TypeError, ValueError):
        return None
    if not all(v == v for v in (x, y, w, h, a)):
        return None
    w, h = min(max(w, 0.02), 1.0), min(max(h, 0.02), 1.0)
    x, y = min(max(x, 0.0), 1 - w), min(max(y, 0.0), 1 - h)
    a = max(-MAX_ANGLE, min(MAX_ANGLE, a))
    if abs(a) < 0.01 and w > 0.999 and h > 0.999:
        return None
    return dict(x=round(x, 5), y=round(y, 5), w=round(w, 5), h=round(h, 5), angle=round(a, 3))


def valid(c: dict, W: int, H: int, tol: float = 0.5) -> bool:
    """裁剪框的四个角转回原图后都在画面里（没有黑角）。"""
    a = math.radians(c.get("angle", 0))
    ca, sa = math.cos(a), math.sin(a)
    for px, py in ((c["x"], c["y"]), (c["x"] + c["w"], c["y"]), (c["x"], c["y"] + c["h"]),
                   (c["x"] + c["w"], c["y"] + c["h"])):
        dx, dy = (px - 0.5) * W, (py - 0.5) * H
        # 画面逆时针转了 a，框里的点在原图里的位置 = 把它顺时针转回去（图像坐标 y 向下）
        ox, oy = ca * dx - sa * dy, sa * dx + ca * dy
        if abs(ox) > W / 2 + tol or abs(oy) > H / 2 + tol:
            return False
    return True


def fit(c: dict, W: int, H: int) -> dict:
    """把裁剪框绕自己的中心等比缩小，直到没有黑角（再不行就移回画面中心）。"""
    c = dict(c)
    if valid(c, W, H):
        return c
    for center in (False, True):
        cx, cy = (0.5, 0.5) if center else (c["x"] + c["w"] / 2, c["y"] + c["h"] / 2)
        lo, hi = 0.0, 1.0
        for _ in range(30):
            m = (lo + hi) / 2
            t = dict(c, w=c["w"] * m, h=c["h"] * m, x=cx - c["w"] * m / 2, y=cy - c["h"] * m / 2)
            if valid(t, W, H) and t["x"] >= 0 and t["y"] >= 0 and t["x"] + t["w"] <= 1 and t["y"] + t["h"] <= 1:
                lo = m
            else:
                hi = m
        if lo > 0.05:
            return dict(c, w=c["w"] * lo, h=c["h"] * lo, x=cx - c["w"] * lo / 2, y=cy - c["h"] * lo / 2)
    return dict(c, x=0.25, y=0.25, w=0.5, h=0.5)


def apply(x: np.ndarray, c: dict | None) -> np.ndarray:
    """x：sRGB 浮点 HxWx3（或 uint8）。返回裁剪 / 拉直后的图。"""
    c = clean(c) if c else None
    if not c:
        return x
    H, W = x.shape[:2]
    if abs(c["angle"]) >= 0.01:
        import cv2
        M = cv2.getRotationMatrix2D((W / 2 - 0.5, H / 2 - 0.5), c["angle"], 1.0)
        x = cv2.warpAffine(x, M, (W, H), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)
        if x.dtype != np.uint8:
            x = np.clip(x, 0, 1)
    x0, y0 = round(c["x"] * W), round(c["y"] * H)
    x1, y1 = max(x0 + 1, round((c["x"] + c["w"]) * W)), max(y0 + 1, round((c["y"] + c["h"]) * H))
    return np.ascontiguousarray(x[y0:y1, x0:x1])


def apply_pil(im: Image.Image, c: dict | None) -> Image.Image:
    if not c:
        return im
    return Image.fromarray(apply(np.asarray(im.convert("RGB")), c))


def _wmedian(a, w):
    o = np.argsort(a)
    a, w = np.asarray(a)[o], np.asarray(w)[o]
    return float(a[min(len(a) - 1, np.searchsorted(np.cumsum(w), w.sum() / 2))])


def _consistent(a, w, med, tol=0.8, share=0.6) -> bool:
    a, w = np.asarray(a), np.asarray(w)
    return w[np.abs(a - med) < tol].sum() >= share * w.sum()


def find_lines(im: Image.Image) -> dict:
    """找直线：接近水平的长线 (h)，接近竖直的线 (v)。角度都按「让画面变正要逆时针转多少度」表示。"""
    import cv2
    g = cv2.cvtColor(np.asarray(im.convert("RGB")), cv2.COLOR_RGB2GRAY)
    s = 1000 / max(g.shape)
    if s < 1:
        g = cv2.resize(g, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    H, W = g.shape
    e = cv2.Canny(cv2.GaussianBlur(g, (5, 5), 0), 50, 150)
    L = cv2.HoughLinesP(e, 1, np.pi / 720, threshold=60, minLineLength=min(H, W) // 6, maxLineGap=6)
    out = dict(W=W, H=H, ha=[], hw=[], hy=[], va=[], vw=[], vu=[])
    if L is None:
        return out
    for x1, y1, x2, y2 in L[:, 0]:
        dx, dy = float(x2 - x1), float(y2 - y1)
        n = math.hypot(dx, dy)
        a = math.degrees(math.atan2(dy, dx))          # 图像 y 向下：向右下倾斜为正
        a = a - 180 if a > 90 else a + 180 if a < -90 else a
        if abs(a) <= 10 and n >= 0.3 * W:             # 较长的接近水平的线
            out["ha"].append(a)
            out["hw"].append(n)
            out["hy"].append((y1 + y2) / 2 / H)
        elif abs(abs(a) - 90) <= 8:                   # 接近竖直的线
            if dy > 0:                                # 统一成「从下往上」的方向
                dx, dy = -dx, -dy
            out["va"].append(math.degrees(math.atan2(dx, -dy)))   # 顶端向右偏为正
            out["vw"].append(n)
            out["vu"].append(((x1 + x2) / 2 - W / 2) / (W / 2))   # 在画面左边（负）还是右边（正）
    return out


# 判断规则的参数：在开发者自己 2476 对「原片 → 成片」上检验过（2026-12-21）：
# - 横线（屋檐、招牌、海平线）在城市照片里几乎都是透视造成的斜线，方向猜对的只有 35%，所以先关掉
#   （h_total=99）。等有海边照片再单独检验海平线；
# - 竖线方向对 87%，但角度常差 1° 左右。只在竖线非常一致时给出建议：2476 张里给了 10 次。
# 把握不够就返回 None，界面提示「这张不可用，请手动拉直」。
RULES = dict(h_min_line=0.45, h_total=99.0, h_tol=0.8, h_share=0.6,
             v_total=0.8, v_mid=0.6, v_side=0.25, v_lr=1.0, v_tol=0.5, v_share=0.85,
             agree=0.5, max_angle=5.0)


def decide(L: dict, r: dict = RULES) -> tuple[float | None, str]:
    """返回 (角度, 依据)。角度 None = 把握不够，不自动拉直。
    依据只有两种（在城市照片上检验过：斜着拍的立面、仰拍的招牌，它们的「水平线」本来就是斜的，不能用）：
    1. 横贯画面的长直线：海平线、地平线；
    2. 竖直线：柱子、楼的边缘。仰拍时左边的线向右倒、右边的向左倒（梯形），歪着拿相机则全部往同一边倒，
       所以要么画面中间有足够的竖线，要么左右两边都有、而且倒向一致。
    两种都有、但彼此矛盾时也不转。"""
    W, H = L["W"], L["H"]
    ha, hw = np.array(L["ha"]), np.array(L["hw"])
    keep = hw >= r["h_min_line"] * W
    ha, hw = ha[keep], hw[keep]
    h = None
    if len(ha) and hw.sum() >= r["h_total"] * W:
        m = _wmedian(ha, hw)
        if _consistent(ha, hw, m, r["h_tol"], r["h_share"]):
            h = m
    va, vw, vu = np.array(L["va"]), np.array(L["vw"]), np.array(L["vu"])
    v, vstrong = None, len(va) >= 3 and vw.sum() >= r["v_total"] * H
    if vstrong:
        mid, lft, rgt = np.abs(vu) <= 0.2, vu < -0.2, vu > 0.2
        cand = None
        if vw[mid].sum() >= r["v_mid"] * H:
            m = _wmedian(va[mid], vw[mid])
            cand = m if _consistent(va[mid], vw[mid], m) else None
        elif vw[lft].sum() >= r["v_side"] * vw.sum() and vw[rgt].sum() >= r["v_side"] * vw.sum():
            if abs(_wmedian(va[lft], vw[lft]) - _wmedian(va[rgt], vw[rgt])) <= r["v_lr"]:
                cand = _wmedian(va, vw)
        if cand is not None and _consistent(va, vw, cand, r["v_tol"], r["v_share"]):
            v = cand
    if h is not None and vstrong and (v is None or abs(h - v) > r["agree"]):
        return None, "横线和竖线说法不一致（多半是透视）"
    if h is not None:
        a, why = h, "海平线 / 地平线"
    elif v is not None:
        a, why = v, "竖直的线（楼、柱子）"
    else:
        return None, "没有足够一致的竖直线（楼、柱子），没法判断哪边是正的"
    if abs(a) > r["max_angle"]:
        return None, f"倾斜超过 {r['max_angle']:g}°，多半是故意的或者是透视"
    return (round(a, 2) if abs(a) >= 0.2 else 0.0), why


def level_info(im: Image.Image) -> dict:
    a, why = decide(find_lines(im))
    return dict(angle=a, why=why)


def level_angle(im: Image.Image) -> float | None:
    """自动拉直要逆时针转的角度；把握不够返回 None（界面提示「这张不可用，请手动拉直」）。"""
    return decide(find_lines(im))[0]


ASPECTS = {"原比例": None, "自由": 0, "1:1": 1.0, "4:5": 0.8, "3:2": 1.5, "2:3": 2 / 3, "16:9": 16 / 9, "9:16": 9 / 16}
