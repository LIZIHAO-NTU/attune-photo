"""降噪：从照片本身估计噪点有多强，再按频率压掉，尽量留住边缘、纹理和颜色。不需要模型。

做法是公开的老方法（重叠小块的余弦变换 + 收缩），加上两点：
1. 噪点强度不用用户填：按亮度分档，在每一档里找最平滑的那些小块，它们剩下的起伏就是噪点；
   暗部和亮部、细颗粒和粗斑块各有各的强度；
2. 亮度和颜色分开。颜色噪点常常是大块的斑，所以颜色还要在缩小几级的画面上再压。
边缘处的信号远大于噪点，收缩时几乎不动，所以颜色不会糊到旁边去。
"""
from __future__ import annotations

import cv2
import numpy as np

N, PAD, BINS = 8, 16, 10
PCT, COMP, CAP0, CAP1 = 0.10, 0.72, 9.0, 2.5
_c = np.array([[np.cos(np.pi * (2 * j + 1) * i / (2 * N)) for j in range(N)] for i in range(N)]) * np.sqrt(2 / N)
_c[0] /= np.sqrt(2)
K = np.einsum("ia,jb->ijab", _c, _c).reshape(64, 64).astype(np.float32)          # 每行一个二维余弦基
SHIFTS = ((0, 0), (4, 4), (2, 6), (6, 2))
# 正交的亮度、颜色轴
M = np.array([[1, 1, 1], [1, 0, -1], [1, -2, 1]], np.float32) / np.sqrt([[3], [2], [6]]).astype(np.float32)


def _blocks(a):
    h, w = a.shape
    return a.reshape(h // N, N, w // N, N).transpose(0, 2, 1, 3).reshape(-1, 64)


def _join(b, h, w):
    return b.reshape(h // N, w // N, N, N).transpose(0, 2, 1, 3).reshape(h, w)


_uv = np.add.outer(np.arange(N), np.arange(N)).ravel()
_HF = _uv >= 8


def _noise(planes, level: int = 0) -> np.ndarray:
    """噪点强度的平方：通道 × 亮度档 × 频率。

    只看最高的频率最平滑的那一小部分块，照片里的纹理很少混进来；低频的强度不能超过
    噪点应有的比例（去马赛克后的噪点低频偏多，缩小一级后接近均匀），免得把纹理当成噪点。
    """
    h, w = (s // N * N for s in planes[0].shape)
    c = [_blocks(p[:h, :w]) for p in planes]
    step = max(1, len(c[0]) // 60000)
    c = [b[::step] @ K.T for b in c]
    lum = c[0][:, 0] / N / np.sqrt(3)                                            # 小块的平均亮度 0..1
    ok = (lum > 0.004) & (lum < 0.985)                                           # 纯黑、纯白被截断过，不能拿来估计
    pos = np.clip(np.floor(lum * BINS), 0, BINS - 1).astype(int)
    ratio = (CAP0 if level == 0 else CAP1) * np.clip(1.25 - _uv / 8, 0, 1) + 1
    out = np.zeros((len(planes), BINS, 64), np.float32)
    for i, b in enumerate(c):
        e = (b[:, _HF] ** 2).mean(1)
        n, hf, sp = np.zeros(BINS), np.zeros(BINS), np.zeros((BINS, 64))
        for k in range(BINS):
            m = np.flatnonzero(ok & (pos == k))
            if len(m) < 80:
                continue
            m = m[np.argsort(e[m])[:max(30, int(len(m) * PCT))]]
            n[k], hf[k], sp[k] = len(m), e[m].mean() / COMP, (b[m] ** 2).mean(0)
        got = np.flatnonzero(n)
        if not len(got):
            continue
        # 真实的噪点随亮度平缓变化：某一档突然高出很多，多半是纹理
        base = np.partition(hf[got], len(got) // 3)[len(got) // 3]
        for k in range(BINS):
            g = got[np.argmin(np.abs(got - k))]
            v = min(hf[g], 2.5 * base)
            out[i, k] = np.minimum(sp[g] / COMP, v * ratio)
            out[i, k] = np.maximum(out[i, k], v * 0.7)
    out[:, :, 0] = 0
    return out

def _shrink(planes, noise, lam, rows=32):      # 横条窄一点：8 个线程同时算时临时数组少占几百 MB，也不更慢
    """一级收缩。lam：每个通道压多狠（0 = 不动）。"""
    from .benshe import by_rows
    h, w = planes[0].shape
    H, W = -(-h // N) * N, -(-w // N) * N
    pad = [np.pad(p, ((PAD, PAD + H - h), (PAD, PAD + W - w)), "reflect") for p in planes]
    out = [np.empty((h, w), np.float32) if l > 0 else p for p, l in zip(planes, lam)]

    def strip(r):
        y0, y1 = r.start, min(H, -(-r.stop // N) * N)
        acc = [np.zeros((y1 - y0, W), np.float32) if l > 0 else None for l in lam]
        for sy, sx in SHIFTS:
            top, left = y0 + PAD - sy, PAD - sx                                  # 整张图对齐的网格，所以横条之间没有接缝
            hh, ww = y1 - y0 + N, W + N
            c = [_blocks(p[top:top + hh, left:left + ww]) @ K.T if l > 0 or i == 0 else None
                 for i, (p, l) in enumerate(zip(pad, lam))]
            f = np.clip(c[0][:, 0] / N / np.sqrt(3) * BINS - 0.5, 0, BINS - 1.001)
            k = f.astype(int)
            t = (f - k)[:, None]
            for i, l in enumerate(lam):
                if l <= 0:
                    continue
                s = noise[i][k] * (1 - t) + noise[i][k + 1] * t
                q = c[i] * c[i]
                g = np.maximum(1 - l * l * s / np.maximum(q, 1e-12), 0)
                b = _join((c[i] * g) @ K, hh, ww)
                acc[i] += b[sy:sy + y1 - y0, sx:sx + W]
        for i, a in enumerate(acc):
            if a is not None:
                out[i][r] = (a / len(SHIFTS))[:r.stop - r.start, :w]

    by_rows(strip, h, rows)
    return out


def denoise(x: np.ndarray, lum: float, col: float) -> np.ndarray:
    """x：sRGB 浮点图。lum、col：0..1。没有噪点的照片几乎不变。"""
    if (lum <= 0 and col <= 0) or min(x.shape[:2]) < 64:
        return x
    # 原尺寸一张图上百 MB：用完的中间结果马上放掉，能原地算的原地算（结果和以前逐位相同）
    p = cv2.split(cv2.transform(np.ascontiguousarray(x, np.float32), M))
    lam0 = (2.4 * lum, 3.0 * col, 3.0 * col)
    deep = 4 if col > 0 else 2
    out = []
    for i in range(deep):
        if min(p[0].shape) < 64:
            break
        lam = lam0 if i == 0 else ((1.8 * lum if i == 1 else 0.0), 2.6 * col, 2.6 * col)
        d = _shrink(p, _noise(p, i), lam)
        p = None
        out.append(d)
        p = [cv2.resize(q, (-(-q.shape[1] // 2), -(-q.shape[0] // 2)), interpolation=cv2.INTER_AREA) for q in d]
    p = None
    up = out.pop()
    while out:                                                                    # 从最粗一级往回合：换掉低频部分
        d = out.pop()
        for a, b in zip(d, up):
            low = cv2.resize(a, b.shape[::-1], interpolation=cv2.INTER_AREA)
            np.subtract(b, low, out=low)
            a += cv2.resize(low, a.shape[::-1], interpolation=cv2.INTER_LINEAR)
        up = d
    y = cv2.merge(up)
    up = None
    y = cv2.transform(y, M.T.copy())
    return np.clip(y, 0, 1, out=y)

def split(tweak: dict | None) -> tuple[tuple[float, float], dict]:
    """把整张照片的降噪从其他调整里拆出来：(强度, 其余)。

    降噪要在显影之后、所有调整之前做：反差、曲线会改变噪点的样子，风格里的胶片颗粒也不该被当成噪点抹掉。
    denoise 是主滑块，会一起压掉颜色噪点；denoise_color 可以单独再加强颜色噪点。
    ai_denoise（AI 降噪强度）大于 0 时排在第三位：(强度, 颜色, AI)，它在显影之前做（见 ai_denoise）。
    fill（人物补光，几档）排在第四位，降噪以后马上做：(强度, 颜色, AI, 补光)。
    """
    rest = dict(tweak or {})
    lum, col, ai = (max(0.0, float(rest.pop(k, 0) or 0)) for k in ("denoise", "denoise_color", "ai_denoise"))
    noise = (lum, max(col, min(1.0, 2 * lum)))
    fill = max(0.0, float(rest.pop("fill", 0) or 0))
    if fill:
        return noise + (min(1.0, ai), fill), rest
    return (noise + (min(1.0, ai),) if ai else noise), rest
