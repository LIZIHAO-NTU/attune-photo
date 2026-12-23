"""保护人物：套风格时，人跟着环境变一部分，不会和背景一样暗、一样偏色。

人在哪里由场景识别模型（ADE20K 的 person 类）找，边缘再按照片自己的明暗贴合。
模型没下载、照片里没有人：什么都不做，和没有这个功能时完全一样。
只管「风格」；用户自己拖的滑块照样作用在整张照片上。

比例没有行业标准，是 2026-12-23 和开发者一起看对比图定的：
明暗和褪色跟六成（环境暗了，人也暗一点；背景褪了色，衣服也不能太艳），冷暖和染色跟四成，变浓和分色跟两成；暗角、颗粒、柔光照旧。
"""
from __future__ import annotations

import threading
from collections import OrderedDict
from pathlib import Path

import cv2
import numpy as np

FILE = "scene-upernet-swin-tiny.zip"
URL = "https://github.com/LIZIHAO-NTU/attune-photo/releases/download/models-1/scene-upernet-swin-tiny.zip"
SIZE = 119552900
SHA256 = "1adaa6e6247233ffccf7f51d6137a08e297a3f93b586ffc95a8a7c8b1000a028"

LIGHT, TINT, COLOR = 0.6, 0.4, 0.2
_LIGHT = ("exposure", "contrast", "highlights", "shadows", "whites", "black", "fade", "dehaze", "clarity", "texture")
_TINT = ("temp", "tint")
_COLOR = ("vibrance", "saturation")
OFF = "protect_off"             # 存在这张照片的调整里：1 = 不保护。没有 = 保护（默认）


# ---------------------------------------------------------------- 风格里给人用的那一份

def _curve(points, k):
    return [[x, x + k * (y - x)] for x, y in points]


def _gray(o) -> bool:
    """黑白、只留一种颜色的风格：人也得一起变，不然只有人是彩色的。"""
    return bool(o.get("bw") or o.get("keep_hue") or o.get("saturation", 0) <= -0.9)


def ops_for_people(o: dict) -> dict:
    out, gray = dict(o), _gray(o)
    tint, color = (1.0, 1.0) if gray else (TINT, COLOR)
    for keys, k in ((_LIGHT, LIGHT), (_TINT, tint), (_COLOR, color)):
        for name in keys:
            if name in out:
                out[name] = out[name] * (max(k, LIGHT) if keys is _COLOR and out[name] < 0 else k)
    for name, k in (("curve", LIGHT), ("curve_r", tint), ("curve_g", tint), ("curve_b", tint)):
        if out.get(name):
            out[name] = _curve(out[name], k)
    if out.get("hsl"):
        out["hsl"] = {band: [v * color for v in vals] for band, vals in out["hsl"].items()}
    for name in ("split", "grade"):
        if out.get(name):
            out[name] = {z: [v[0], v[1] * tint] if isinstance(v, (list, tuple)) else v for z, v in out[name].items()}
    return out


def style_for_people(style):
    """返回 (给人用的风格, LUT 要按几成混合)。LUT 分不开明暗和颜色，整个按四成；黑白 LUT 照旧。"""
    from dataclasses import replace

    def layer(b):
        return b and dict(b, ops=ops_for_people(b["ops"]), base=layer(b.get("base")))
    lut = style.lut
    if lut is not None and np.ptp(lut, axis=-1).max() > 0.02:
        n = lut.shape[0]
        g = np.linspace(0, 1, n, dtype=np.float32)
        same = np.stack(np.meshgrid(g, g, g, indexing="ij")[::-1], -1)       # 索引 [b][g][r]
        lut = (same + TINT * (lut - same)).astype(np.float32)
    return replace(style, ops=ops_for_people(style.ops or {}), base=layer(style.base), lut=lut)


def full(x: np.ndarray, style, alpha: np.ndarray | None) -> np.ndarray:
    """风格原样（强度 100%）的结果；alpha（和 x 一样大，0..1）是人，None = 没有人或者不保护。"""
    from .styles import _by_rows
    from .styles import full as plain
    y = plain(x, style)
    if alpha is None:
        return y
    if y is x:                      # 空的风格：别改到传进来的图
        y = x.copy()
    p = plain(x, style_for_people(style))

    def blend(rows):
        y[rows] += alpha[rows][..., None] * (p[rows] - y[rows])
    _by_rows(y, blend)
    return y


def apply(x: np.ndarray, style, strength: float, alpha: np.ndarray | None) -> np.ndarray:
    from .styles import mix
    strength = float(np.clip(strength, 0, 1.5))
    return x if strength == 0 else mix(x, full(x, style, alpha), strength)


# ---------------------------------------------------------------- 找人

def clean(p: np.ndarray) -> np.ndarray | None:
    """模型给的概率 → 选区。零碎的、没把握的（雕像的一角、动物的尾巴）不要；一个人都没有返回 None。"""
    a = np.clip((p - 0.3) / 0.4, 0, 1).astype(np.float32)
    n, lab, stat, _ = cv2.connectedComponentsWithStats((p > 0.3).astype(np.uint8), connectivity=8)
    if n < 2:
        return None
    top = np.zeros(n, np.float32)
    np.maximum.at(top, lab.ravel(), p.ravel())
    keep = (top > 0.97) & (stat[:, cv2.CC_STAT_AREA] > 0.0003 * p.size)
    keep[0] = False
    if not keep.any():
        return None
    return a * keep[lab]


def download(data: Path, progress=None, cancel=None, fetch=None) -> Path:
    from .download import fetch_file
    from .models import path
    return fetch_file(URL, path(data, "people"), SIZE, SHA256, progress, cancel, fetch)


class People:
    """按需加载模型，记住最近几十张照片里人在哪里。同一时间只认一张。"""

    def __init__(self, data: Path):
        self.data = Path(data)
        self._model, self._lock, self._seen = None, threading.Lock(), OrderedDict()

    @property
    def path(self) -> Path:
        from .models import path
        return path(self.data, "people")

    def reset(self):
        """模型刚下载、删掉或换了位置：重新来过。"""
        with self._lock:
            self._model = None
            self._seen.clear()

    def ready(self) -> bool:
        try:
            return self.path.stat().st_size == SIZE
        except OSError:
            return False

    def model(self):
        if self._model is None:
            from .seg_models import load
            self._model = load(self.path, square=768)
        return self._model

    # 蒙版里的「人物」和「天空」也用它（见 segment.Finder）。
    # 天空在 129 张真实风光上和传统方法比过（2026-12-24）：日落、夜景、被桥和树隔开的天空都找得到，也不会把水面当成天空。
    # 别的类别还没在真实照片上试过，先不开放
    def kinds(self):
        return ["person", "sky"]

    def __call__(self, kind, img, strokes=None) -> np.ndarray:
        from .i18n import t
        from .masks import Unavailable
        with self._lock:
            p = self.model()(kind, img)
        if kind == "sky":
            from .segment import sky_from
            return sky_from(img, p)
        a = clean(p)
        if a is None:
            raise Unavailable(t("没有在这张照片里找到人"))
        return a

    def find(self, key, picture):
        """picture()：给出没裁剪的照片（预览大小）。返回 (选区, 那张照片的明暗)，没有人返回 None。"""
        if not self.ready():
            return None
        with self._lock:
            if key in self._seen:
                self._seen.move_to_end(key)
                return self._seen[key]
            from .styles import _luma
            x = picture()
            a = clean(self.model()("person", x))
            hit = None if a is None else (a.astype(np.float16), _luma(x).astype(np.float16))
            self._seen[key] = hit
            while len(self._seen) > 40:
                self._seen.popitem(last=False)
            return hit

    def forget(self):
        with self._lock:
            self._seen.clear()


def alpha_for(hit, full: np.ndarray, crop: dict | None, shape) -> np.ndarray | None:
    """把选区贴到 full（没裁剪的照片）的边上，再裁剪、缩放到画面的大小。"""
    from . import geometry as G
    from .masks import _fit_edges
    from .styles import _luma
    if hit is None:
        return None
    a, guide = (v.astype(np.float32) for v in hit)
    a = np.clip(G.apply(_fit_edges(a, guide, _luma(full)), crop), 0, 1)
    if a.shape != tuple(shape[:2]):
        a = cv2.resize(a, (shape[1], shape[0]), interpolation=cv2.INTER_AREA)
    return a if a.max() > 0.02 else None