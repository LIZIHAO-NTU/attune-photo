"""去污点：把灰尘、小杂物盖掉。

做法和常见软件的「修复」一样：在附近找一块干净、相似的地方搬过来，再把亮度和颜色对齐到四周。
只搬照片里本来就有的内容，不凭空生成。适合小块；大面积的人物、物体盖不好，界面上会说明。

一处污点：dict(id, p=[x,y,...], r, dx, dy)
- p：一个点（圆形）或一笔（电线、划痕），坐标相对没裁剪的照片（0–1）；
- r：半径，相对照片长边；
- dx, dy：从哪里搬（相对偏移）。没有就自动找。在固定大小的工作图上找，所以预览和导出是同一个来源；
  同步到其他照片时去掉，让每张自己找。
"""
from __future__ import annotations

import hashlib
import json
import threading
import zlib
from collections import OrderedDict

import cv2
import numpy as np

from .masks import _num, paint

WORK = 1400
MAX_SPOTS, MAX_POINTS = 200, 400
SOFT = 0.25                     # 往外多盖一点，灰尘的虚边也盖得住


def clean(spots) -> list[dict]:
    out = []
    for i, s in enumerate(spots if isinstance(spots, list) else []):
        p = s.get("p") if isinstance(s, dict) else None
        if not isinstance(p, list) or len(p) < 2 or len(out) >= MAX_SPOTS:
            continue
        p = [round(_num(v, -0.2, 1.2, 0.0), 5) for v in p[:len(p) // 2 * 2][:2 * MAX_POINTS]]
        d = dict(id=str(s.get("id") or f"s{i}")[:12], p=p, r=round(_num(s.get("r"), 0.0008, 0.12, 0.01), 5))
        if s.get("m") == "fill":                 # 内容填充：不从一个地方搬，按周围纹理重建（fill.py）
            d["m"] = "fill"
        elif all(isinstance(s.get(k), (int, float)) for k in ("dx", "dy")):
            d.update(dx=round(_num(s["dx"], -1, 1, 0.0), 5), dy=round(_num(s["dy"], -1, 1, 0.0), 5))
        out.append(d)
    return out


def unlink(spots) -> list[dict]:
    """给别的照片用：位置一样，来源重新找。"""
    return [{k: v for k, v in s.items() if k not in ("dx", "dy")} for s in spots]


def _box(s, H, W, extra: float):
    p = np.array(s["p"], np.float32).reshape(-1, 2) * (W, H)
    r = max(1.5, s["r"] * max(H, W))
    m = r * extra + 3
    x0, y0 = np.floor(p.min(0) - m).astype(int)
    x1, y1 = np.ceil(p.max(0) + m).astype(int)
    return p, r, max(0, x0), max(0, y0), min(W, x1), min(H, y1)


def _cover(s, H, W, x0, y0, x1, y1, grow=0.0):
    """污点在这个小窗口里的遮罩：里面 1，边缘向外过渡到 0。"""
    p = (np.array(s["p"], np.float32).reshape(-1, 2) * (W, H) - (x0, y0)) / (x1 - x0, y1 - y0)
    L = max(x1 - x0, y1 - y0)
    r = max(1.5, s["r"] * max(H, W)) * (1 + SOFT + grow)
    return paint([dict(e=0, r=r / L, h=1 - 0.13 / (1 + SOFT + grow), f=1, a=0, p=p.ravel().tolist())], y1 - y0, x1 - x0)


def find_source(work: np.ndarray, s: dict, others=()) -> tuple[float, float]:
    """在工作图上找最合适的来源，返回相对偏移。"""
    H0, W0 = work.shape[:2]
    # 污点很大时先缩小再找，速度基本不变
    k = min(1.0, 22 / max(1.5, s["r"] * max(H0, W0)))
    p, r, x0, y0, x1, y1 = _box(s, H0, W0, 1.0)
    reach = max(6 * r, 26) + max(np.ptp(p[:, 0]), np.ptp(p[:, 1])) * 0.6
    X0, Y0, X1, Y1 = (int(v) for v in (max(0, x0 - reach), max(0, y0 - reach), min(W0, x1 + reach), min(H0, y1 + reach)))
    if X1 - X0 < 4 or Y1 - Y0 < 4:          # 整处都在画面外（照片被别的软件裁过之类）
        return (3 * s["r"], 0.0)
    area = work[Y0:Y1, X0:X1]
    size = max(8, round((X1 - X0) * k)), max(8, round((Y1 - Y0) * k))
    if k < 1:
        area = cv2.resize(area, size, interpolation=cv2.INTER_AREA)
    lab = cv2.cvtColor(np.ascontiguousarray(area, np.float32), cv2.COLOR_RGB2LAB)
    h, w = lab.shape[:2]

    def local(q, grow):           # 整个搜索区里的遮罩
        t = (np.array(q["p"], np.float32).reshape(-1, 2) * (W0, H0) - (X0, Y0)) / (X1 - X0, Y1 - Y0)
        rr = max(1.5, q["r"] * max(H0, W0)) * k
        return paint([dict(e=0, r=(rr * grow + 1) / max(h, w), h=0.9, f=1, a=0, p=t.ravel().tolist())], h, w) > 0.3

    hole = local(s, 1.05)
    ring = local(s, 1.9) & ~hole
    bad = hole.copy()
    for q in others:
        bad |= local(q, 1.05)
    ring &= ~bad
    ys, xs = np.where(local(s, 1.9))
    if not len(ys) or ring.sum() < 6:
        return (3 * s["r"], 0.0)
    a, b, c, d = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
    if c - a >= w or d - b >= h:
        return (3 * s["r"], 0.0)
    mask = np.repeat(ring[b:d, a:c, None], 3, -1).astype(np.float32)
    cost = cv2.matchTemplate(lab, lab[b:d, a:c], cv2.TM_SQDIFF, mask=mask) / ring.sum()
    # 来源里面不能碰到污点，也不该有自己的杂物：里面的起伏应该和四周差不多
    inner = hole[b:d, a:c].astype(np.float32)
    n = inner.sum()
    hit = cv2.matchTemplate(bad.astype(np.float32), inner, cv2.TM_CCORR)
    m1 = [cv2.matchTemplate(lab[..., i], inner, cv2.TM_CCORR) / n for i in range(3)]
    m2 = [cv2.matchTemplate(lab[..., i] ** 2, inner, cv2.TM_CCORR) / n for i in range(3)]
    var = sum(np.maximum(v - u * u, 0) for u, v in zip(m1, m2))
    around = lab[b:d, a:c][ring[b:d, a:c]]
    rough = float(around.var(0).sum())
    yy, xx = np.mgrid[0:cost.shape[0], 0:cost.shape[1]]
    away = np.hypot(yy - b, xx - a) / max(h, w)
    score = cost + 1.5 * np.maximum(var - rough, 0) + 0.15 * (rough + 1) * away
    score[hit > 0.5] = np.inf
    score[~np.isfinite(score)] = np.inf
    j = int(np.argmin(score))
    if not np.isfinite(score.flat[j]):
        return (3 * s["r"], 0.0)
    sy, sx = divmod(j, score.shape[1])
    return float((sx - a) / w * (X1 - X0) / W0), float((sy - b) / h * (Y1 - Y0) / H0)


def _fill(diff, known, r):
    """把四周的亮度、颜色差平滑地铺进中间（按半径缩小了算，和尺寸无关）。"""
    h, w = known.shape
    k = 12 / r
    size = (max(3, round(w * k)), max(3, round(h * k))) if k < 1 else (w, h)
    ww = cv2.resize(known, size, interpolation=cv2.INTER_AREA)
    dd = cv2.resize(diff * known[..., None], size, interpolation=cv2.INTER_AREA)
    out, left = np.zeros_like(dd), np.ones(ww.shape, np.float32)
    for sigma in (1.0, 2.5, 6.0, 16.0, 40.0):         # 离边近的用近处的差，中间用更远处的平均
        wb = cv2.GaussianBlur(ww, (0, 0), sigma)
        v = cv2.GaussianBlur(dd, (0, 0), sigma) / np.maximum(wb, 1e-5)[..., None]
        t = np.clip(wb * 4, 0, 1) * left
        out += v * t[..., None]
        left = left - t
    out += v * left[..., None]
    out = cv2.GaussianBlur(out, (0, 0), 1.0)
    return cv2.resize(out, (w, h), interpolation=cv2.INTER_LINEAR) if k < 1 else out


def resolve(x: np.ndarray, spots: list[dict]) -> list[dict]:
    """给还没有来源的污点找来源。"""
    if all("dx" in s or s.get("m") == "fill" for s in spots):
        return spots
    H, W = x.shape[:2]
    k = WORK / max(H, W)
    work = cv2.resize(x, (round(W * k), round(H * k)), interpolation=cv2.INTER_AREA) if k < 1 else x
    out = []
    for i, s in enumerate(spots):
        if "dx" not in s and s.get("m") != "fill":
            dx, dy = find_source(work, s, [q for j, q in enumerate(spots) if j != i])
            s = dict(s, dx=round(dx, 5), dy=round(dy, 5))
        out.append(s)
    return out


def apply(x: np.ndarray, spots: list[dict]) -> np.ndarray:
    """x：没裁剪的照片（sRGB 浮点）。返回新图，不改传入的数组。"""
    if not spots:
        return x
    H, W = x.shape[:2]
    out = x.copy()
    spots = resolve(x, spots)
    dirty = np.zeros((H, W), bool)           # 所有污点的位置：对齐亮度时，这些地方不能当参考
    for s in spots:
        _, _, x0, y0, x1, y1 = _box(s, H, W, 1.7)
        if x1 > x0 and y1 > y0:
            dirty[y0:y1, x0:x1] |= _cover(s, H, W, x0, y0, x1, y1, grow=0.08) >= 0.02
    for s in spots:
        if s.get("m") == "fill":
            _fill_spot(out, s, dirty)
            continue
        _, r, x0, y0, x1, y1 = _box(s, H, W, 1.7)
        if x1 - x0 < 3 or y1 - y0 < 3:
            continue
        a = _cover(s, H, W, x0, y0, x1, y1)
        yy = np.clip(np.arange(y0, y1) + round(s["dy"] * H), 0, H - 1)
        xx = np.clip(np.arange(x0, x1) + round(s["dx"] * W), 0, W - 1)
        src = out[yy[:, None], xx]
        dst = out[y0:y1, x0:x1]
        known = (~dirty[y0:y1, x0:x1] & ~dirty[yy[:, None], xx]).astype(np.float32)
        new = src + _fill(dst - src, known, r) if known.sum() > 8 else src
        out[y0:y1, x0:x1] = np.clip(dst + a[..., None] * (new - dst), 0, 1)
    return out

_FILLS: OrderedDict = OrderedDict()
_FILL_LOCK = threading.Lock()


def _fill_spot(out: np.ndarray, s: dict, dirty: np.ndarray):
    """内容填充一处：在它周围一块窗口里按纹理重建，再用软边混回去。结果按内容缓存，拖别的滑块不用重算。"""
    from .fill import inpaint
    H, W = out.shape[:2]
    p, r, x0, y0, x1, y1 = _box(s, H, W, 1.0 + SOFT + 0.1)
    if x1 - x0 < 3 or y1 - y0 < 3:
        return
    m = max(1.5 * max(x1 - x0, y1 - y0), 0.06 * max(H, W), 24)     # 四周留够大的地方找纹理
    X0, Y0 = max(0, int(x0 - m)), max(0, int(y0 - m))
    X1, Y1 = min(W, int(x1 + m)), min(H, int(y1 + m))
    win = out[Y0:Y1, X0:X1]
    a = _cover(s, H, W, X0, Y0, X1, Y1)
    hole = a >= 0.02
    avoid = dirty[Y0:Y1, X0:X1] & ~hole          # 别的污点不能当来源
    key = hashlib.sha1(json.dumps([s["p"], s["r"], out.shape]).encode() + np.ascontiguousarray(win[::7, ::7]).tobytes()).hexdigest()
    with _FILL_LOCK:
        res = _FILLS.get(key)
        if res is not None:
            _FILLS.move_to_end(key)
    if res is None:
        try:
            res = inpaint(win, hole, avoid, seed=zlib.crc32(s["id"].encode()))
        except ValueError:                       # 四周没有能用的地方（窗口几乎都被盖住）
            return
        with _FILL_LOCK:
            _FILLS[key] = res
            while len(_FILLS) > 12:
                _FILLS.popitem(last=False)
    out[Y0:Y1, X0:X1] = np.clip(win + a[..., None] * (res - win), 0, 1)


DUST_DEPTH = 0.45     # 比四周暗这么多以上的不是灰尘：传感器上的灰只投下一块淡淡的影子


def _faint(g, z, y, r) -> bool:
    """够淡才是灰尘。天上的鸟、电线杆顶、沙滩上的石子都是实打实的东西，比四周暗一半以上（40 张真实照片里量过：
    灰尘 0.12–0.40，鸟 0.53–1.0）。"""
    H, W = g.shape
    r = max(2, int(round(r)))
    zi, yi = int(z), int(y)
    win = g[max(0, yi - 3 * r):yi + 3 * r + 1, max(0, zi - 3 * r):zi + 3 * r + 1]
    core = g[max(0, yi - r):yi + r + 1, max(0, zi - r):zi + r + 1]
    bg = float(np.median(win))
    return (bg - float(core.min())) / max(bg, 1e-3) < DUST_DEPTH


def find_dust(x: np.ndarray, limit: int = 60) -> list[dict]:
    """在平滑的地方（天空、水面、墙）找比四周暗的小圆点。只是建议，由用户检查。"""
    H, W = x.shape[:2]
    L = max(H, W)
    g = (x @ np.array([0.2126, 0.7152, 0.0722], np.float32)).astype(np.float32)
    unit = L / 1400
    fine = g - cv2.GaussianBlur(g, (0, 0), 1.5 * unit)
    found = []
    for size in (2.0, 3.2, 5.0, 8.0):                 # 半径，按 1400 像素算
        s = size * unit * 0.7
        inner, outer = cv2.GaussianBlur(g, (0, 0), s), cv2.GaussianBlur(g, (0, 0), 2.6 * s)
        dark = outer - inner
        # 四周要平滑：用中位数看，免得灰尘自己把起伏拉高
        step = max(1, round(2 * unit))
        a = np.abs(fine[::step, ::step])
        k = max(3, int(5 * s / step) | 1)
        busy = cv2.medianBlur((np.clip(a, 0, 0.1) * 2550).astype(np.uint8), min(k, 31))
        busy = cv2.resize(busy.astype(np.float32) / 2550, (W, H), interpolation=cv2.INTER_LINEAR)
        flat = cv2.GaussianBlur(np.abs(dark), (0, 0), 6 * s)
        peak = dark == cv2.dilate(dark, np.ones((2 * int(2 * s) + 1,) * 2, np.uint8))
        ok = peak & (dark > np.maximum(0.008, 7 * flat)) & (dark > 5 * busy) & (busy < 0.008) & (outer > 0.12)
        dxx, dyy = (cv2.Sobel(inner, cv2.CV_32F, *o, ksize=3) for o in ((2, 0), (0, 2)))
        dxy = cv2.Sobel(inner, cv2.CV_32F, 1, 1, ksize=3)
        for y, z in zip(*np.where(ok)):
            tr, det = dxx[y, z] + dyy[y, z], dxx[y, z] * dyy[y, z] - dxy[y, z] ** 2
            if det <= 0 or tr * tr / det > 6.5:       # 细长的是电线、桅杆，不是灰尘
                continue
            found.append((float(dark[y, z]), float(z), float(y), size * unit * 1.5))
    out = []
    for d, z, y, r in sorted(found, reverse=True):
        if all((z - q[0]) ** 2 + (y - q[1]) ** 2 > (r + q[2]) ** 2 for q in out) and _faint(g, z, y, r):
            out.append((z, y, r))
    return clean([dict(id=f"d{i}", p=[(z + 0.5) / W, (y + 0.5) / H], r=r / L) for i, (z, y, r) in enumerate(out[:limit])])
