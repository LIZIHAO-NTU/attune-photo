"""蒙版：只调画面里的一部分。

一张照片可以有多个蒙版，每个蒙版 = 一个选区 + 一组滑块。选区由若干「部分」依次组合：
- 加入 add：min(1, a + b)。紧挨着的两块之间不会留缝，低流量的笔触可以越涂越浓；
- 减去 sub：max(0, a − b)。同一个选区减掉自己正好是空的，不会剩一圈边；
- 相交 int：a × b。渐变和天空相交时，渐变的过渡保持自然。
第一个部分如果是「减去 / 相交」，就从整张照片开始算。
多个蒙版按列表从上到下依次生效，重叠的地方效果叠加。

所有坐标都相对「没有裁剪过的照片」（0–1），以后再裁剪、拉直，选区仍然贴着原来的景物。
选区先在固定大小的工作图上算，再放大到需要的尺寸，所以预览和导出是同一个选区。
"""
from __future__ import annotations

import json
import math
import threading
import zlib
from collections import OrderedDict

import cv2
import numpy as np

from . import geometry as G

WORK = 1400                      # 工作图长边
AI_KINDS = ("sky", "subject", "background", "person", "water", "plant", "building", "mountain", "ground")
KINDS = ("brush", "object", "linear", "radial", "luma", "color", "all", *AI_KINDS)
MODES = ("add", "sub", "int")
MAX_MASKS, MAX_PARTS, MAX_POINTS = 20, 20, 60000


class Unavailable(Exception):
    """这个选区现在算不出来（比如识别模型还没装、画面里没有天空）。"""


# ---------- 校验 ----------
def _num(v, lo, hi, default):
    return min(hi, max(lo, float(v))) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v else default


def _strokes(v, budget):
    out = []
    for s in v if isinstance(v, list) else []:
        pts = s.get("p") if isinstance(s, dict) else None
        if not isinstance(pts, list) or len(pts) < 2 or budget[0] <= 0:
            continue
        pts = [round(_num(t, -0.5, 1.5, 0.0), 4) for t in pts[:len(pts) // 2 * 2][:2 * budget[0]]]
        budget[0] -= len(pts) // 2
        one = dict(e=int(bool(s.get("e"))), r=round(_num(s.get("r"), 0.001, 0.5, 0.04), 4),
                   h=round(_num(s.get("h"), 0, 1, 0.5), 3), f=round(_num(s.get("f"), 0.01, 1, 1.0), 3),
                   a=int(bool(s.get("a"))), p=pts)
        w = s.get("w")                    # 数位笔的压力，每个点一个，0..1：越轻笔越细
        if isinstance(w, list) and len(w) >= len(pts) // 2:
            one["w"] = [round(_num(v, 0, 1, 1.0), 2) for v in w[:len(pts) // 2]]
        out.append(one)
    return out


def _part(p, budget):
    if not isinstance(p, dict) or p.get("kind") not in KINDS:
        return None
    k = p["kind"]
    out = dict(id=str(p.get("id") or "")[:12], kind=k, mode=p.get("mode") if p.get("mode") in MODES else "add",
               on=bool(p.get("on", True)), invert=bool(p.get("invert")),
               feather=round(_num(p.get("feather"), 0, 1, 0.0), 3), grow=round(_num(p.get("grow"), -1, 1, 0.0), 3))
    if k in ("brush", "object"):
        out["strokes"] = _strokes(p.get("strokes"), budget)
    elif k == "linear":
        for name, d in (("x0", 0.5), ("y0", 0.2), ("x1", 0.5), ("y1", 0.6)):
            out[name] = round(_num(p.get(name), -2, 3, d), 5)
    elif k == "radial":
        for name, lo, hi, d in (("cx", -1, 2, 0.5), ("cy", -1, 2, 0.5), ("rx", 0.005, 3, 0.2), ("ry", 0.005, 3, 0.15),
                                ("angle", -360, 360, 0.0), ("soft", 0, 1, 0.5)):
            out[name] = round(_num(p.get(name), lo, hi, d), 5)
    elif k == "luma":
        lo, hi = sorted((_num(p.get("lo"), 0, 1, 0.6), _num(p.get("hi"), 0, 1, 1.0)))
        out.update(lo=round(lo, 3), hi=round(hi, 3), soft=round(_num(p.get("soft"), 0, 1, 0.3), 3))
    elif k == "color":
        cs = [[round(_num(v, 0, 1, 0.0), 4) for v in c] for c in p.get("colors") or [] if isinstance(c, list) and len(c) == 3]
        out.update(colors=cs[:5], range=round(_num(p.get("range"), 0, 1, 0.4), 3))
    return out


def clean(masks, clean_ops) -> list[dict]:
    """只收认识的字段，数值限幅。clean_ops：滑块的白名单校验。"""
    out, budget = [], [MAX_POINTS]
    for i, m in enumerate(masks if isinstance(masks, list) else []):
        if not isinstance(m, dict) or len(out) >= MAX_MASKS:
            continue
        parts = [q for q in (_part(p, budget) for p in (m.get("parts") or [])[:MAX_PARTS]) if q]
        out.append(dict(id=str(m.get("id") or f"m{i + 1}")[:12], name=str(m.get("name") or "")[:40], on=bool(m.get("on", True)),
                        invert=bool(m.get("invert")), amount=round(_num(m.get("amount"), 0, 1, 1.0), 3),
                        ops=clean_ops(m.get("ops")), parts=parts))
    return out


# ---------- 单个部分 ----------
def _smooth(t):
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


def _luma(x):
    return x @ np.array([0.2126, 0.7152, 0.0722], np.float32)


def _lab(x):
    return cv2.cvtColor(np.ascontiguousarray(x, np.float32), cv2.COLOR_RGB2LAB)


PRESSURE_MIN = 0.15      # 数位笔最轻的时候，笔头是设定大小的多少


def paint(strokes, H: int, W: int, lab=None) -> np.ndarray:
    """把笔触画成选区。每一笔按到路径的距离算软硬，来回重叠的同一笔不会变浓。"""
    L = max(H, W)
    a = np.zeros((H, W), np.float32)
    for s in strokes:
        pts = np.array(s["p"], np.float32).reshape(-1, 2) * (W, H)
        r = max(0.6, s["r"] * L)
        x0, y0 = np.floor(pts.min(0) - r - 2).astype(int)
        x1, y1 = np.ceil(pts.max(0) + r + 3).astype(int)
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
        if x1 <= x0 or y1 <= y0:
            continue
        # 路径可能有一段在画面外：先在带边的小图上画，再切回来
        pad = int(r) + 2
        path = np.full((y1 - y0 + 2 * pad, x1 - x0 + 2 * pad), 255, np.uint8)
        q = np.round((pts - (x0 - pad, y0 - pad)) * 8).astype(np.int32).reshape(-1, 1, 2)
        if "w" in s:
            # 压感：每个像素按离它最近的那个路径点的压力定半径
            pw = np.zeros(path.shape, np.uint8)
            w = np.maximum(PRESSURE_MIN, np.asarray(s["w"], np.float32))
            seg = np.repeat(q, 2, 0) if len(q) == 1 else q
            for i in range(max(1, len(seg) - 1)):
                cv2.line(pw, tuple(seg[i, 0]), tuple(seg[i + 1, 0]), int(max(1, round(w[min(i, len(w) - 1)] * 255))), 1, cv2.LINE_8, 3)
            path[pw > 0] = 0
            if not pw.any():                  # 只从画面角外擦过
                continue
            d, nearest = cv2.distanceTransformWithLabels(path, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
            near = pw[path == 0].astype(np.float32) / 255          # 零像素按行优先编号，从 1 开始
            rr = r * near[nearest - 1][pad:-pad, pad:-pad]
            d = d[pad:-pad, pad:-pad]
            t = _smooth((rr - d) / np.maximum(1.0, rr * (1 - s["h"])))
        else:
            cv2.polylines(path, [q] if len(q) > 1 else [np.repeat(q, 2, 0)], False, 0, 1, cv2.LINE_8, 3)
            d = cv2.distanceTransform(path, cv2.DIST_L2, 5)[pad:-pad, pad:-pad]
            t = _smooth((r - d) / max(1.0, r * (1 - s["h"])))
        if s["a"] and lab is not None:
            t = t * _like(lab, pts, slice(y0, y1), slice(x0, x1))
        t = t * s["f"]
        box = a[y0:y1, x0:x1]
        box[:] = np.maximum(0, box - t) if s["e"] else box + (1 - box) * t   # 擦除直接扣掉，不留一圈边
    return a


def _like(lab, pts, ys, xs):
    """自动贴边：只涂到和笔触中心颜色接近的地方。"""
    H, W = lab.shape[:2]
    step = max(1, len(pts) // 60)
    q = np.round(pts[::step]).astype(int)
    q = q[(q[:, 0] >= 0) & (q[:, 0] < W) & (q[:, 1] >= 0) & (q[:, 1] < H)]
    if not len(q):
        return 1.0
    c = lab[q[:, 1], q[:, 0]].astype(np.float32)
    if len(c) > 6:
        _, _, c = cv2.kmeans(c, 4, None, (cv2.TERM_CRITERIA_MAX_ITER, 10, 1), 2, cv2.KMEANS_PP_CENTERS)
    part = lab[ys, xs]
    d = np.min([np.sqrt((((part - k) * (0.6, 1, 1)) ** 2).sum(-1)) for k in c], axis=0)
    return 1 - _smooth((d - 9) / 14)


def _shape(p, img, find) -> tuple[np.ndarray, bool]:
    """返回 (工作图上的选区, 是否需要贴合边缘)。"""
    H, W = img.shape[:2]
    L, k = max(H, W), p["kind"]
    if k == "all":
        return np.ones((H, W), np.float32), False
    if k == "brush":
        auto = any(s["a"] for s in p["strokes"])
        return paint(p["strokes"], H, W, _lab(img) if auto else None), auto
    if k in ("linear", "radial"):
        y, x = np.mgrid[0:H, 0:W].astype(np.float32) + 0.5
        if k == "linear":
            dx, dy = (p["x1"] - p["x0"]) * W, (p["y1"] - p["y0"]) * H
            n = max(dx * dx + dy * dy, 1.0)
            return 1 - _smooth(((x - p["x0"] * W) * dx + (y - p["y0"] * H) * dy) / n), False
        t = math.radians(p["angle"])
        u, v = x - p["cx"] * W, y - p["cy"] * H
        d = np.hypot((u * math.cos(t) + v * math.sin(t)) / (p["rx"] * L), (v * math.cos(t) - u * math.sin(t)) / (p["ry"] * L))
        soft = max(p["soft"], 2 / (min(p["rx"], p["ry"]) * L))
        return 1 - _smooth((d - (1 - soft)) / soft), False
    if k == "luma":
        Y, s = _luma(cv2.GaussianBlur(img, (0, 0), 1.5)), 0.01 + 0.3 * p["soft"]
        a = np.ones((H, W), np.float32)
        if p["lo"] > 0:
            a = a * _smooth((Y - p["lo"] + s) / s)
        if p["hi"] < 1:
            a = a * (1 - _smooth((Y - p["hi"]) / s))
        return a, True
    if k == "color":
        if not p["colors"]:
            return np.zeros((H, W), np.float32), False
        lab = _lab(cv2.GaussianBlur(img, (0, 0), 1.5))
        c = _lab(np.array(p["colors"], np.float32).reshape(1, -1, 3))[0]
        d = np.min([np.sqrt((((lab - v) * (0.4, 1, 1)) ** 2).sum(-1)) for v in c], axis=0)
        tol = 4 + 46 * p["range"]
        return 1 - _smooth((d - 0.5 * tol) / tol), True
    return find(k, img, p.get("strokes")), True


_CACHE: OrderedDict = OrderedDict()
_LOCK = threading.Lock()
_GEN = 0


def generation() -> int:
    """识别模型换过几次。正在算的旧选区记在旧的编号下面，不会再被用到。"""
    return _GEN


def forget():
    """识别模型下载、删除以后：记住的选区作废。"""
    global _GEN
    with _LOCK:
        _GEN += 1
        _CACHE.clear()
        _FIT.clear()


def _key(p, img, stamp):
    body = {k: v for k, v in p.items() if k not in ("id", "mode", "on", "invert")}
    return stamp, img.shape, json.dumps(body, sort_keys=True)


_FIT: OrderedDict = OrderedDict()       # 贴好边的预览尺寸选区：拖滑块时不用每次重算
FIT_MAX_PX = 3_000_000                  # 只缓存预览大小的；导出大图算一次就用完，不占内存


def _part_alpha(p, img, stamp, find):
    key = _key(p, img, stamp)
    with _LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return _CACHE[key]
    a, edge = _shape(p, img, find)
    a = a.astype(np.float32)
    L = max(img.shape[:2])
    if p["grow"]:
        r = max(1, round(abs(p["grow"]) * 0.03 * L))
        ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
        a = cv2.GaussianBlur((cv2.dilate if p["grow"] > 0 else cv2.erode)(a, ker), (0, 0), max(0.8, r / 4))
        edge = False
    if p["feather"]:
        a = cv2.GaussianBlur(a, (0, 0), max(0.8, p["feather"] * 0.05 * L), borderType=cv2.BORDER_REPLICATE)
        edge = False
    out = (a.astype(np.float16), edge)
    with _LOCK:
        _CACHE[key] = out
        while len(_CACHE) > 40:
            _CACHE.popitem(last=False)
    return out


def _fit_edges(a, guide_small, guide):
    """引导滤波：让选区的边贴着照片里真正的边（树梢、屋檐、山脊），再放大到目标尺寸。"""
    r = max(2, round(max(a.shape) / 280))
    k, eps = (2 * r + 1, 2 * r + 1), 4e-4

    def box(v):
        return cv2.boxFilter(v, -1, k, borderType=cv2.BORDER_REFLECT)
    mi, ma = box(guide_small), box(a)
    A = (box(guide_small * a) - mi * ma) / (box(guide_small * guide_small) - mi * mi + eps)
    B = ma - A * mi
    size = guide.shape[1], guide.shape[0]
    A, B = (cv2.resize(box(v), size, interpolation=cv2.INTER_LINEAR) for v in (A, B))
    return np.clip(A * guide + B, 0, 1)


# 只看像素自己的调整：先裁再算和先算再裁完全一样（tests/test_mask_speed.py 守着这一点）
POINTWISE = frozenset({"exposure", "temp", "tint", "whites", "black", "fade", "contrast",
                       "curve", "curve_r", "curve_g", "curve_b", "hsl", "saturation", "vibrance", "split", "grade", "bw"})


# ---------- 整个蒙版 ----------
class Picture:
    """一张（没裁剪的）照片，按需给出各个蒙版的选区。"""

    def __init__(self, full: np.ndarray, find):
        self.full, self.find = full, find
        H, W = full.shape[:2]
        s = WORK / max(H, W)
        self.work = cv2.resize(full, (round(W * s), round(H * s)), interpolation=cv2.INTER_AREA) if s < 1 else full
        tiny = cv2.resize(self.work, (48, 48), interpolation=cv2.INTER_AREA)
        self.stamp = _GEN, zlib.crc32(np.rint(tiny * 255).astype(np.uint8).tobytes())
        self._gray = None

    def part(self, p) -> np.ndarray:
        H, W = self.full.shape[:2]
        fk = (_key(p, self.work, self.stamp), (H, W)) if H * W <= FIT_MAX_PX else None
        if fk is not None:
            with _LOCK:
                hit = _FIT.get(fk)
                if hit is not None:
                    _FIT.move_to_end(fk)
            if hit is not None:
                a = hit.astype(np.float32)
                return 1 - a if p["invert"] else a
        a, edge = _part_alpha(p, self.work, self.stamp, self.find)
        a = a.astype(np.float32)
        if edge:
            if self._gray is None:
                self._gray = _luma(self.work), _luma(self.full)
            a = _fit_edges(a, *self._gray)
        elif a.shape != self.full.shape[:2]:
            a = cv2.resize(a, (self.full.shape[1], self.full.shape[0]), interpolation=cv2.INTER_LINEAR)
        if fk is not None:
            with _LOCK:
                _FIT[fk] = a.astype(np.float16)
                while len(_FIT) > 24:
                    _FIT.popitem(last=False)
        return 1 - a if p["invert"] else a

    def alpha(self, m, problems: list | None = None) -> np.ndarray:
        """problems：收集算不出来的部分，返回给界面说明；这些部分当作没有。"""
        a, missing = None, False
        for p in m["parts"]:
            if not p["on"]:
                continue
            try:
                b = self.part(p)
            except Unavailable as e:
                missing = True
                if problems is not None:
                    problems.append(dict(mask=m["id"], part=p["id"], error=str(e)))
                if p["mode"] == "int" or p["mode"] == "add" and a is None:
                    a = np.zeros(self.full.shape[:2], np.float32)     # 不能因为少了一块就变成整张都调
                continue
            if a is None:
                a = b if p["mode"] != "sub" else 1 - b
            elif p["mode"] == "add":
                a = np.minimum(1, a + b)
            elif p["mode"] == "sub":
                a = np.maximum(0, a - b)
            else:
                a = a * b
        if a is None:
            return np.zeros(self.full.shape[:2], np.float32)
        if missing and a.max() <= 0:
            return a                 # 什么都没识别到时，反选也不能变成整张照片
        return 1 - a if m["invert"] else a


def apply(x: np.ndarray, masks: list[dict], full: np.ndarray, crop: dict | None, find, problems=None) -> np.ndarray:
    """x：裁剪后的照片；full：同一张没裁剪的照片。返回叠加各蒙版调整后的照片。"""
    from .styles import _by_rows, apply_ops
    todo = [m for m in masks or [] if m["on"] and m["amount"] > 0 and m["ops"] and m["parts"]]
    if not todo:
        return x
    pic = Picture(full, find)
    x = np.array(x, np.float32)          # 下面原地改；传进来的可能就是缓存里的图
    for m in todo:
        a = np.clip(G.apply(pic.alpha(m, problems), crop), 0, 1) * m["amount"]
        if a.shape != x.shape[:2]:       # 拖滑块时 x 是缩小过的：选区照样在原来的大小上算，再缩成一样大
            a = cv2.resize(a, (x.shape[1], x.shape[0]), interpolation=cv2.INTER_AREA)
        on = a > 0.002
        if not on.any():
            continue
        ys, xs = np.where(on.any(1))[0], np.where(on.any(0))[0]
        box = slice(ys[0], ys[-1] + 1), slice(xs[0], xs[-1] + 1)       # 只在选中的范围里混合
        if POINTWISE.issuperset(m["ops"]):
            y = apply_ops(x[box].copy(), m["ops"], x)                   # 逐像素的调整：只算选中的那一块
        else:
            y = apply_ops(x.copy(), m["ops"])[box]                      # 降噪、清晰度、去雾等要看整张图
        part, k = x[box], a[box]

        def blend(rows):
            part[rows] += k[rows][..., None] * (y[rows] - part[rows])

        _by_rows(part, blend)
    _by_rows(x, lambda rows: np.clip(x[rows], 0, 1, out=x[rows]))
    return x
