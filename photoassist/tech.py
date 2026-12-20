"""客观技术指标：清晰度、抖动、曝光裁切、噪点。

这些只回答「技术上有没有问题」，不涉及审美。
"""
from __future__ import annotations

import cv2
import numpy as np
from PIL import Image

TECH_KEYS = ["sharp_peak", "sharp_mid", "sharp_global", "motion", "clip_hi", "clip_lo",
             "luma", "contrast", "noise", "sat"]


def measure(im: Image.Image) -> dict:
    a = np.asarray(im.convert("RGB"))
    y = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY).astype(np.float32)
    h, w = y.shape
    s = 1024 / max(h, w)
    if s < 1:
        y = cv2.resize(y, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)
        h, w = y.shape

    # 清晰度：分块计算拉普拉斯能量，再除以块对比度，降低「纹理多 = 清晰」的偏差
    lap = cv2.Laplacian(cv2.GaussianBlur(y, (3, 3), 0), cv2.CV_32F)
    gy, gx = np.gradient(cv2.GaussianBlur(y, (3, 3), 0))
    T = 8
    th, tw = h // T, w // T
    sharp, contrast, aniso = [], [], []
    for i in range(T):
        for j in range(T):
            sl = (slice(i * th, (i + 1) * th), slice(j * tw, (j + 1) * tw))
            c = float(y[sl].std())
            e = float(lap[sl].std())
            sharp.append(e / (c + 8.0))
            contrast.append(c)
            # 结构张量各向异性：运动模糊会让梯度集中在一个方向
            jxx, jyy, jxy = float((gx[sl] ** 2).mean()), float((gy[sl] ** 2).mean()), float((gx[sl] * gy[sl]).mean())
            tr = jxx + jyy
            det = jxx * jyy - jxy ** 2
            disc = max(tr * tr / 4 - det, 0) ** 0.5
            l1, l2 = tr / 2 + disc, tr / 2 - disc
            aniso.append((l1 - l2) / (l1 + l2 + 1e-6))
    sharp = np.array(sharp)
    order = np.argsort(-sharp)
    top = order[: max(3, len(order) // 10)]

    # 噪点：最平坦区域相邻像素差的中位数
    y8 = y[: h // 8 * 8, : w // 8 * 8]
    blocks = y8.reshape(h // 8, 8, w // 8, 8).transpose(0, 2, 1, 3)
    flat = blocks.std((2, 3))
    noise = float(np.median(np.abs(np.diff(blocks[flat <= np.percentile(flat, 20)], axis=2))))

    hsv = cv2.cvtColor(a, cv2.COLOR_RGB2HSV)
    return dict(
        sharp_peak=round(float(sharp[top].mean()), 4),
        sharp_mid=round(float(np.median(sharp)), 4),
        sharp_global=round(float(lap.std()), 3),
        motion=round(float(np.array(aniso)[top].mean()), 4),
        clip_hi=round(float((y >= 250).mean()), 5),
        clip_lo=round(float((y <= 4).mean()), 5),
        luma=round(float(y.mean()), 2),
        contrast=round(float(np.percentile(y, 99) - np.percentile(y, 1)), 2),
        noise=round(noise, 3),
        sat=round(float(hsv[..., 1].mean()), 2),
    )


def vector(tech: dict) -> np.ndarray:
    """技术指标 -> 数值向量（对偏态量取对数）。"""
    t = tech
    return np.array([
        np.log1p(t["sharp_peak"] * 10), np.log1p(t["sharp_mid"] * 10), np.log1p(t["sharp_global"]),
        t["motion"], np.log1p(t["clip_hi"] * 100), np.log1p(t["clip_lo"] * 100),
        t["luma"] / 255, t["contrast"] / 255, np.log1p(t["noise"]), t["sat"] / 255,
    ], dtype=np.float32)
