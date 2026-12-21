"""参考图仿色：从一张你喜欢的参考图里，提炼出一个「参数化」的风格层，叠加在「本色」之上。

不复制参考图的像素，也不做逐像素映射；只提炼几项可解释、可调强度的特征：
  黑位抬升（胶片感）、反差、整体明暗、饱和度、阴影 / 高光的色调倾向、是否黑白。
因此同一个风格可以用在任何照片上，也能用强度滑杆控制浓淡。
"""
from __future__ import annotations

import cv2
import numpy as np
from PIL import Image

from .i18n import source
from .styles import Style

# 「中性」照片的典型统计（L* 0–100）：大致是正常曝光、未加风格的照片
NEUTRAL = dict(p1=3.0, p50=45.0, p99=97.0, std=23.0, C=18.0)


def _zone_tint(rgb: np.ndarray, mask: np.ndarray) -> tuple[float, float] | None:
    """某个亮度区间的平均色调：(HSV 色相, 强度 0..1)。"""
    if mask.sum() < 50:
        return None
    m = rgb[mask].mean(0)
    c = m - m.mean()
    chroma = float(np.linalg.norm(c))
    if chroma < 0.01:
        return None
    hsv = cv2.cvtColor(np.array([[m / max(m.max(), 1e-6)]], np.float32), cv2.COLOR_RGB2HSV)[0, 0]
    return float(hsv[0]), float(np.clip(chroma * 6, 0, 0.8))


def style_from_reference(ref: Image.Image, name: str = "参考图风格") -> Style:
    a = np.asarray(ref.convert("RGB").resize((512, max(1, round(512 * ref.height / ref.width)))), np.float32) / 255
    lab = cv2.cvtColor(a, cv2.COLOR_RGB2LAB)
    L, A, B = lab[..., 0], lab[..., 1], lab[..., 2]
    C = np.hypot(A, B)
    p1, p50, p99 = np.percentile(L, [1, 50, 99])
    o: dict = {}
    mid = (L > 20) & (L < 85)          # 饱和度只看中间调：大片黑底 / 白底不代表「低饱和」
    Cm = C[mid] if mid.sum() > 500 else C
    if Cm.mean() < 2.5:
        o["bw"] = True
    else:
        o["saturation"] = float(np.clip(Cm.mean() / NEUTRAL["C"] - 1, -0.5, 0.6))
        split = {}
        # 每个亮度区间里去掉最鲜艳的 40%（物体本身的颜色），剩下的整体色偏才是「调色倾向」
        for key, zone in (("shadow", L < 35), ("highlight", L > 65)):
            if zone.sum() < 50:
                continue
            mask = zone & (C <= np.percentile(C[zone], 60))
            t = _zone_tint(a, mask)
            if t and t[1] > 0.05:
                split[key] = [t[0], t[1]]
        if split:
            o["split"] = split
    o["fade"] = float(np.clip((p1 - NEUTRAL["p1"]) / 100 * 0.8, 0, 0.15))
    o["contrast"] = float(np.clip((L.std() / NEUTRAL["std"] - 1) * 1.2, -0.6, 0.6))
    # 低调（大片暗部）/ 高调的参考图，明暗是题材决定的，不当作风格搬过来
    dark, bright = float((L < 15).mean()), float((L > 90).mean())
    if dark < 0.35 and bright < 0.35:
        o["exposure"] = float(np.clip((p50 - NEUTRAL["p50"]) / 14 * 0.3, -0.4, 0.4))
    if p99 < 90:
        o["whites"] = float(np.clip((p99 - NEUTRAL["p99"]) / 10, -1, 0))
    o = {k: v for k, v in o.items() if not (isinstance(v, float) and abs(v) < 0.02)}
    return Style(name, source="reference", ops=o,
                 note=source("从参考图提炼：") + _describe(o))


def _describe(o: dict) -> str:
    parts = []
    if o.get("bw"):
        parts.append(source("黑白"))
    if o.get("fade", 0) > 0.03:
        parts.append(source("黑位抬起（胶片感）"))
    if o.get("contrast", 0) > 0.1:
        parts.append(source("反差偏高"))
    elif o.get("contrast", 0) < -0.1:
        parts.append(source("反差偏低、柔和"))
    if o.get("saturation", 0) > 0.1:
        parts.append(source("色彩浓郁"))
    elif o.get("saturation", 0) < -0.15:
        parts.append(source("低饱和"))
    if o.get("exposure", 0) < -0.15:
        parts.append(source("整体偏暗"))
    elif o.get("exposure", 0) > 0.15:
        parts.append(source("整体偏亮"))
    sp = o.get("split", {})
    name = lambda h: source("红") if h < 15 or h >= 345 else source("橙") if h < 45 else source("黄") if h < 70 else source("绿") if h < 150 \
        else source("青") if h < 200 else source("蓝") if h < 255 else source("紫") if h < 300 else source("品红")
    if "shadow" in sp:
        parts.append(source("阴影偏{n}", n=name(sp['shadow'][0])))
    if "highlight" in sp:
        parts.append(source("高光偏{n}", n=name(sp['highlight'][0])))
    return "、".join(parts) or source("接近中性")
