"""裁剪与拉直。

一张照片的几何调整存成 dict(x, y, w, h, angle)：
- angle：拉直角度（度），正数 = 画面逆时针转（和 PIL 的 rotate 一致），绕中心转，画布大小不变；
- pv, ph：竖直 / 水平透视（-100–100，可省略），相当于拍的时候把相机扶正。负的 pv 修仰拍（楼往后倒）。
  先做透视再转角度；画布会缩小到正好装下整张照片，所以内容不会被切掉，由裁剪框决定留哪里；
- x, y, w, h：裁剪框，相对「转过之后」的画面（0–1）。界面保证框里没有转出来的黑角。
没有裁剪 = None 或 {}。原图永远不动，只在预览和导出时生效。
"""
from __future__ import annotations

import math

import numpy as np
from PIL import Image

from .i18n import t


MAX_ANGLE = 15.0
PERSP = 0.006                    # 滑块 100 对应的强度，相对照片长边。界面 app.js 里的 persp() 用同一套公式


def clean(c) -> dict | None:
    """只收合法的数值；全图且不转 = None。"""
    if not isinstance(c, dict):
        return None
    try:
        x, y, w, h = (float(c.get(k, d)) for k, d in (("x", 0), ("y", 0), ("w", 1), ("h", 1)))
        a, pv, ph = (float(c.get(k, 0) or 0) for k in ("angle", "pv", "ph"))
    except (TypeError, ValueError):
        return None
    if not all(v == v for v in (x, y, w, h, a, pv, ph)):
        return None
    w, h = min(max(w, 0.02), 1.0), min(max(h, 0.02), 1.0)
    x, y = min(max(x, 0.0), 1 - w), min(max(y, 0.0), 1 - h)
    a = max(-MAX_ANGLE, min(MAX_ANGLE, a))
    extra = {k: round(max(-100.0, min(100.0, v)), 2) for k, v in (("pv", pv), ("ph", ph)) if abs(v) >= 0.05}
    if abs(a) < 0.01 and w > 0.999 and h > 0.999 and not extra:
        return None
    return dict(x=round(x, 5), y=round(y, 5), w=round(w, 5), h=round(h, 5), angle=round(a, 3), **extra)


def _persp(c: dict, W: int, H: int):
    """画布上的点（以中心为原点，单位像素）→ 原图上的点的 3x3 矩阵，和画布缩小的倍数。"""
    a = math.radians(c.get("angle", 0))
    ca, sa = math.cos(a), math.sin(a)
    L = max(W, H)
    kv, kh = PERSP * c.get("pv", 0), PERSP * c.get("ph", 0)
    sx, sy, z = 1 / math.hypot(1, kh), 1 / math.hypot(1, kv), 1.0
    if kv or kh:
        # 原图四个角落在画布的哪里，决定缩小多少才装得下
        for i in (-0.5, 0.5):
            for j in (-0.5, 0.5):
                qx, qy = i * W / L / sx, j * H / L / sy
                d = 1 - (kh * qx + kv * qy)
                z = max(z, abs(qx / d) / (0.5 * W / L), abs(qy / d) / (0.5 * H / L))
    P = np.array([[sx * z, 0, 0], [0, sy * z, 0], [kh * z / L, kv * z / L, 1]])
    return np.array([[ca, -sa, 0], [sa, ca, 0], [0, 0, 1]]) @ P, z


def valid(c: dict, W: int, H: int, tol: float = 0.5) -> bool:
    """裁剪框的四个角转回原图后都在画面里（没有黑角）。"""
    M, _ = _persp(c, W, H)
    for px, py in ((c["x"], c["y"]), (c["x"] + c["w"], c["y"]), (c["x"], c["y"] + c["h"]),
                   (c["x"] + c["w"], c["y"] + c["h"])):
        dx, dy = (px - 0.5) * W, (py - 0.5) * H
        # 画面逆时针转了 a，框里的点在原图里的位置 = 把它顺时针转回去（图像坐标 y 向下）
        ox, oy, d = M @ (dx, dy, 1)
        if d <= 0:
            return False
        ox, oy = ox / d, oy / d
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


def settle(c: dict, W: float, H: float) -> dict:
    """从别的比例的照片粘贴过来的裁剪会带出黑角：缩到画面里。
    统一按长边 6000 判断，缩略图、预览和导出得到的是同一个框。"""
    if c["angle"] or c.get("pv") or c.get("ph"):
        k = 6000 / max(W, H)
        W, H = W * k, H * k
        if not valid(c, W, H, tol=0.004 * 6000):
            return clean(fit(c, W, H)) or c
    return c


WARP_MAX = 32000                 # OpenCV 一次最多变换这么宽，超宽的全景要分块


def _warp(x, A, w: int, h: int) -> np.ndarray:
    """A：输出的像素坐标 → 原图像素坐标（3x3）。"""
    import cv2
    how = dict(flags=cv2.INTER_LANCZOS4 | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REFLECT)
    H, W = x.shape[:2]
    if max(W, H, w, h) <= WARP_MAX:
        return cv2.warpPerspective(x, A, (w, h), **how)
    out, step, pad = np.empty((h, w, *x.shape[2:]), x.dtype), 4096, 8
    for y0 in range(0, h, step):
        for x0 in range(0, w, step):
            y1, x1 = min(h, y0 + step), min(w, x0 + step)
            q = A @ np.array([[x0, x1, x0, x1], [y0, y0, y1, y1], [1, 1, 1, 1]], float)
            q = q[:2] / q[2]
            a, b = np.clip(np.floor(q.min(1)).astype(int) - pad, 0, (W - 1, H - 1))
            c, d = np.clip(np.ceil(q.max(1)).astype(int) + pad, (a + 1, b + 1), (W, H))
            T = np.array([[1, 0, -a], [0, 1, -b], [0, 0, 1]]) @ A @ np.array([[1, 0, x0], [0, 1, y0], [0, 0, 1]])
            out[y0:y1, x0:x1] = cv2.warpPerspective(x[b:d, a:c], T, (x1 - x0, y1 - y0), **how)
    return out


def apply(x: np.ndarray, c: dict | None) -> np.ndarray:
    """x：sRGB 浮点 HxWx3（或 uint8）。返回裁剪 / 拉直后的图。"""
    c = clean(c) if c else None
    if not c:
        return x
    H, W = x.shape[:2]
    c = settle(c, W, H)
    if c.get("pv") or c.get("ph"):
        M, z = _persp(c, W, H)
        z = min(z, 1 / max(c["w"], c["h"]))      # 画布缩小过，输出时放回来，保住像素
        w, h = max(1, round(c["w"] * W * z)), max(1, round(c["h"] * H * z))
        out = np.array([[c["w"] * W / w, 0, (c["x"] - 0.5) * W + 0.5 * c["w"] * W / w],
                        [0, c["h"] * H / h, (c["y"] - 0.5) * H + 0.5 * c["h"] * H / h], [0, 0, 1]])
        A = np.array([[1, 0, W / 2 - 0.5], [0, 1, H / 2 - 0.5], [0, 0, 1]]) @ M @ out
        x = _warp(x, A, w, h)
        return x if x.dtype == np.uint8 else np.clip(x, 0, 1)
    if abs(c["angle"]) >= 0.01:
        import cv2
        M = cv2.getRotationMatrix2D((W / 2 - 0.5, H / 2 - 0.5), c["angle"], 1.0)
        if max(W, H) > WARP_MAX:
            x = _warp(x, np.linalg.inv(np.vstack([M, [0, 0, 1]])), W, H)
        else:
            x = cv2.warpAffine(x, M, (W, H), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REFLECT)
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
        return None, t("横线和竖线说法不一致（多半是透视）")
    if h is not None:
        a, why = h, t("海平线 / 地平线")
    elif v is not None:
        a, why = v, t("竖直的线（楼、柱子）")
    else:
        return None, t("没有足够一致的竖直线（楼、柱子），没法判断哪边是正的")
    if abs(a) > r["max_angle"]:
        return None, t("倾斜超过 {n}°，多半是故意的或者是透视", n=f"{r['max_angle']:g}")
    return (round(a, 2) if abs(a) >= 0.2 else 0.0), why


def level_info(im: Image.Image) -> dict:
    a, why = decide_vp(vp_stats(im))
    return dict(angle=a, why=why)


def level_angle(im: Image.Image) -> float | None:
    """自动拉直要逆时针转的角度；把握不够返回 None（界面提示「这张不可用，请手动拉直」）。"""
    return level_info(im)["angle"]


# ---------- 自动拉直（第二版）：竖直方向的消失点 ----------
# 思路来自公开的做法：ShiftN / darktable「旋转与透视」模块、Lee 等人的 Automatic Upright Adjustment（CVPR 2012）。
# 现实里竖直的线（楼边、柱子、门框）拍出来会汇聚到同一个「消失点」。仰拍、俯拍只会让它们汇聚，
# 不会让画面「歪」；只有相机横向歪了，消失点才会偏离画面正中的竖直线。所以：
#   1. 找出所有接近竖直的线段；
#   2. 用随机抽样（RANSAC）找出它们共同的消失点，不汇聚到那里的线（树枝、斜的招牌）当作杂线丢掉；
#   3. 画面中心指向消失点的方向和正上方的夹角，就是要转的角度。
# 这里是按论文和公开说明自己写的，没有复制任何代码。

# 在开发者 1164 张原片上检验（2026-12-21）：开发者自己拉直过的照片里，给出建议的约四分之一，方向对 98%；
# 抽查「开发者没转、这里却建议转」的照片，多数确实有一点歪；明显错的是大角度仰拍和近距离的物件，所以加了下面两条限制。
VP_RULES = dict(min_inliers=10, min_len=0.9, min_spread=0.5, min_frac=0.7, max_std=0.35, max_angle=3.0, tol_deg=0.8,
                steep_conv=0.5, steep_max=2.0)


def _segments(im: Image.Image):
    import cv2
    g = cv2.cvtColor(np.asarray(im.convert("RGB")), cv2.COLOR_RGB2GRAY)
    s = 1000 / max(g.shape)
    if s < 1:
        g = cv2.resize(g, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    H, W = g.shape
    seg = cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD).detect(g)[0]
    return (np.zeros((0, 4), np.float64) if seg is None else seg[:, 0].astype(np.float64)), W, H


def _vp_fit(P1, P2, w, iters=400, tol=0.8, rng=None):
    """P1/P2：线段两端（已居中、按长边归一）。返回 (消失点齐次坐标, 内点掩码)。"""
    rng = rng or np.random.default_rng(0)
    n = len(w)
    ones = np.ones((n, 1))
    L = np.cross(np.hstack([P1, ones]), np.hstack([P2, ones]))
    L /= np.linalg.norm(L[:, :2], axis=1, keepdims=True) + 1e-12
    mid, d = (P1 + P2) / 2, P2 - P1
    d /= np.linalg.norm(d, axis=1, keepdims=True) + 1e-12
    ct = math.cos(math.radians(tol))

    def inl(v):
        # 中点指向消失点的方向和线段方向的夹角
        if abs(v[2]) < 1e-9:
            t = np.tile(v[:2] / (np.linalg.norm(v[:2]) + 1e-12), (n, 1))
        else:
            t = v[:2] / v[2] - mid
            t /= np.linalg.norm(t, axis=1, keepdims=True) + 1e-12
        return np.abs((t * d).sum(1)) >= ct

    p = w / w.sum()
    best, bm = None, None
    for _ in range(iters):
        i, j = rng.choice(n, 2, replace=False, p=p)
        v = np.cross(L[i], L[j])
        if np.linalg.norm(v) < 1e-12:
            continue
        m = inl(v)
        sc = w[m].sum()
        if bm is None or sc > w[bm].sum():
            best, bm = v, m
    if best is None:
        return None, np.zeros(n, bool)
    for _ in range(2):                                   # 用所有内点做最小二乘，再重新找内点
        A = L[bm] * np.sqrt(w[bm])[:, None]
        v = np.linalg.svd(A.T @ A)[2][-1]
        m = inl(v)
        if m.sum() < 2:
            break
        best, bm = v, m
    return best, bm


def _roll_of(v) -> float:
    """画面中心指向（上方的）消失点的方向偏离正上方多少度：顶端向右偏为正。"""
    if abs(v[2]) < 1e-9:
        dx, dy = v[0], v[1]
    else:
        dx, dy = v[0] / v[2], v[1] / v[2]
    if dy > 0:                                           # 消失点在下方（俯拍）：方向反过来看
        dx, dy = -dx, -dy
    return math.degrees(math.atan2(dx, -dy))


def vp_stats(im: Image.Image) -> dict:
    seg, W, H = _segments(im)
    S = max(W, H)
    out = dict(W=W, H=H, n=0)
    if len(seg) == 0:
        return out
    x1, y1, x2, y2 = seg.T
    dx, dy = x2 - x1, y2 - y1
    ln = np.hypot(dx, dy)
    ang = np.degrees(np.arctan2(np.abs(dx), np.abs(dy)))   # 偏离竖直多少度
    k = (ang <= 25) & (ln >= 0.04 * S)
    out["n"] = int(k.sum())
    if k.sum() < 4:
        return out
    c = np.array([W / 2, H / 2])
    P1 = (np.stack([x1[k], y1[k]], 1) - c) / S
    P2 = (np.stack([x2[k], y2[k]], 1) - c) / S
    w = ln[k] / S
    v, m = _vp_fit(P1, P2, w)
    if v is None:
        return out
    roll = _roll_of(v)
    # 稳不稳：随机去掉三成内点重新拟合 12 次，看角度抖多少
    rng = np.random.default_rng(1)
    idx = np.flatnonzero(m)
    rolls = []
    for _ in range(12):
        sub = rng.choice(idx, max(2, int(len(idx) * 0.7)), replace=False)
        A = np.cross(np.hstack([P1[sub], np.ones((len(sub), 1))]), np.hstack([P2[sub], np.ones((len(sub), 1))]))
        A /= np.linalg.norm(A[:, :2], axis=1, keepdims=True) + 1e-12
        A = A * np.sqrt(w[sub])[:, None]
        rolls.append(_roll_of(np.linalg.svd(A.T @ A)[2][-1]))
    mx = ((P1[m, 0] + P2[m, 0]) / 2) * S / W + 0.5         # 内点在画面横向的位置 0..1
    out.update(roll=round(roll, 3), inl=int(m.sum()), inl_len=round(float(w[m].sum() * S / H), 3),
               frac=round(float(w[m].sum() / w.sum()), 3), spread=round(float(mx.max() - mx.min()), 3),
               std=round(float(np.std(rolls)), 3),
               k=0.0 if abs(v[2]) < 1e-9 else round(float(math.copysign(1 / max(math.hypot(v[0], v[1]) / abs(v[2]), 1e-6), v[1] / v[2])), 5),
               conv=round(float(0 if abs(v[2]) < 1e-9 else 1 / (abs(v[1] / v[2]) + 1e-9)), 3))   # 汇聚程度（仰拍越多越大）
    return out


def decide_vp(st: dict, r: dict = VP_RULES) -> tuple[float | None, str]:
    if st.get("roll") is None or st.get("inl", 0) < r["min_inliers"]:
        return None, t("画面里没有足够的竖直线（楼边、柱子、门框），没法判断哪边是正的")
    if st["inl_len"] < r["min_len"] or st["spread"] < r["min_spread"]:
        return None, t("竖直的线太少或者都挤在一处，判断不可靠")
    if st["frac"] < r["min_frac"]:
        return None, t("竖直方向的线互相矛盾（多半是树枝、斜的招牌），判断不可靠")
    if st["std"] > r["max_std"]:
        return None, t("竖直的线算出来的角度不稳定，判断不可靠")
    a = st["roll"]
    if st.get("conv", 0) > r["steep_conv"] and abs(a) > r["steep_max"]:
        return None, t("仰拍或俯拍得比较厉害，竖线本来就是斜的，判断不可靠")
    if abs(a) > r["max_angle"]:
        return None, t("算出来要转 {n}°，超过 {m}°，多半是故意斜拍的", n=f"{abs(a):.1f}", m=f"{r['max_angle']:g}")
    return (round(a, 2) if abs(a) >= 0.15 else 0.0), t("竖直的线（楼边、柱子）汇聚的方向")


def upright(im: Image.Image, r: dict = VP_RULES) -> dict:
    """「扶正竖线」：让楼边、柱子重新变成互相平行的竖线。返回要转的角度和竖直透视；把握不够时 angle=None。"""
    st = vp_stats(im)
    ok = (st.get("roll") is not None and st["inl"] >= r["min_inliers"] and st["inl_len"] >= r["min_len"]
          and st["spread"] >= r["min_spread"] and st["frac"] >= r["min_frac"] and st["std"] <= 2 * r["max_std"])
    if not ok:
        return dict(angle=None, why=decide_vp(st, dict(r, max_std=2 * r["max_std"], max_angle=90, steep_conv=9))[1])
    k = abs(st["k"])
    pv = math.copysign(math.sqrt((math.sqrt(1 + 4 * k * k) - 1) / 2) / PERSP, st["k"])     # 满足 kv·√(1+kv²) = k
    # 真实照片上抽查（2026-12-22，243 张）：大角度「俯拍」多半是把路面、弧形的楼当成了竖线，所以卡得更紧
    if not -60 <= pv <= 25 or abs(st["roll"]) > 4:
        return dict(angle=None, why=t("仰拍或俯拍得太厉害，完全扶正会严重变形，请用滑块手动修一部分"))
    return dict(angle=round(st["roll"], 2) if abs(st["roll"]) >= 0.15 else 0.0, pv=round(pv, 1) if abs(pv) >= 1.5 else 0.0,
                why=t("竖直的线（楼边、柱子）汇聚的方向"))


ASPECTS = {"原比例": None, "自由": 0, "1:1": 1.0, "4:5": 0.8, "3:2": 1.5, "2:3": 2 / 3, "16:9": 16 / 9, "9:16": 9 / 16}
