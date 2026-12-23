"""去紫边 / 绿边：高反差边缘旁边的彩色镶边。

和 Lightroom「去边」一样只动边缘附近的像素，不用吸管：
紫边在「亮暗交界旁边、偏紫红到蓝紫」的地方找；绿边在「偏黄绿到青绿」的地方找。
离强反差边缘远的颜色（紫色的花、衣服的大面积部分）不动，所以拉满也不会把紫花变灰。

做不到的：焦外大片的紫色光晕（纵向色差）只能减淡，去不干净。
"""
from __future__ import annotations

import cv2
import numpy as np


def _band(h, lo, hi, soft=15.0):
    """色相 h（度，-180..180）落在 [lo, hi] 里为 1，两边各 soft 度渐变到 0。"""
    d = np.maximum(lo - h, h - hi)
    return np.clip(1 - d / soft, 0, 1)


def _radius(x) -> int:
    return max(1, round(0.0012 * max(x.shape[:2])))


def edges(x: np.ndarray) -> np.ndarray:
    """紧挨着很亮的地方、自己又明显暗一截（光溢出来的那一侧）。半径按长边换算，预览和导出一致。"""
    r = _radius(x)
    Y = x @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    top = cv2.dilate(Y, k)
    bright = np.clip((top - 0.6) / 0.25, 0, 1)                    # 旁边有接近过曝的亮处
    drop = np.clip((top - Y - 0.12) / 0.2, 0, 1)                   # 自己比亮处暗一截
    return bright * drop


def fringe_weight(x: np.ndarray, purple: float, green: float, near=None):
    lab = cv2.cvtColor(np.ascontiguousarray(x, np.float32), cv2.COLOR_RGB2LAB)
    a, b = lab[..., 1], lab[..., 2]
    hue = np.degrees(np.arctan2(b, a))
    chroma = np.hypot(a, b)
    m = np.zeros(x.shape[:2], np.float32)
    if purple:
        m = np.maximum(m, purple * _band(hue, -70, -12, 12))     # 品红到紫，不含纯蓝（蓝天、蓝衣服）
    if green:
        m = np.maximum(m, green * _band(hue, 100, 160, 12))      # 黄绿到青绿
    c = m * np.clip((chroma - 6) / 14, 0, 1)
    # 镶边是细细一条，周围一大片里没有这种颜色；整片都是紫的（花、灯、衣服）就不是镶边
    r = _radius(x)
    around = cv2.GaussianBlur(c, (0, 0), 10 * r)
    foreign = np.clip(1 - around / (0.35 * c + 1e-3), 0, 1)
    near = edges(x) if near is None else near
    return (c * near * foreign).astype(np.float32), lab


def defringe(x: np.ndarray, purple: float = 0.0, green: float = 0.0) -> np.ndarray:
    """purple / green：0..1。被认作镶边的地方把颜色退成中性，亮度不动。"""
    if purple <= 0 and green <= 0:
        return x
    x = np.ascontiguousarray(x, np.float32)
    w, lab = fringe_weight(x, max(0.0, purple), max(0.0, green))
    if not w.any():
        return x
    # 镶边通常只有几个像素宽：权重稍微扩一点、羽化，免得边缘留一圈残色
    w = cv2.GaussianBlur(cv2.dilate(w, np.ones((3, 3), np.uint8)), (0, 0), 0.8)
    keep = 1 - np.clip(w, 0, 1)
    lab[..., 1] *= keep
    lab[..., 2] *= keep
    out = np.clip(cv2.cvtColor(lab, cv2.COLOR_LAB2RGB), 0, 1)
    far = w <= 0                    # 离镶边远的地方原样留着：来回换算颜色会让平滑的天空断成一级一级的
    out[far] = x[far]
    return out


def score(x: np.ndarray) -> float:
    """这张照片紫边有多明显（给测试和「自动」建议用）：边缘旁边、紫色、够鲜艳的像素占多少。"""
    w, _ = fringe_weight(x, 1.0, 0.0)
    return float((w > 0.5).mean())
