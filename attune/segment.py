"""识别画面里的天空、主体、物体等，给蒙版用。

有识别模型时用模型；没有模型时，「天空」和「智能选取」用传统图像方法（颜色、纹理、GrabCut），
其余类别如实说明不可用，不拿猜的结果充数。所有计算都在本机。
"""
from __future__ import annotations

import cv2
import numpy as np

from .i18n import t
from .masks import Unavailable, paint

SMALL = 640


def _small(img, size=SMALL):
    s = size / max(img.shape[:2])
    return cv2.resize(img, (round(img.shape[1] * s), round(img.shape[0] * s)), interpolation=cv2.INTER_AREA) if s < 1 else img


def _back(a, img):
    return cv2.resize(a.astype(np.float32), (img.shape[1], img.shape[0]), interpolation=cv2.INTER_LINEAR)


def _grabcut(x, label, n=3):
    u8 = cv2.cvtColor(np.rint(np.clip(x, 0, 1) * 255).astype(np.uint8), cv2.COLOR_RGB2BGR)
    has = [(label == v).any() for v in (cv2.GC_FGD, cv2.GC_BGD)]
    if not all(has):
        return ((label == cv2.GC_FGD) | (label == cv2.GC_PR_FGD)).astype(np.float32)
    cv2.setRNGSeed(1)                        # 同一张照片每次结果都一样
    cv2.grabCut(u8, label, None, np.zeros((1, 65)), np.zeros((1, 65)), n, cv2.GC_INIT_WITH_MASK)
    return ((label == cv2.GC_FGD) | (label == cv2.GC_PR_FGD)).astype(np.float32)


def sky(img) -> np.ndarray:
    """没有模型时找天空：从画面上缘往下，平滑、偏亮或偏蓝、和上缘连在一起的区域。"""
    x = _small(img, 480)
    H, W = x.shape[:2]
    hsv = cv2.cvtColor(np.ascontiguousarray(x, np.float32), cv2.COLOR_RGB2HSV)
    Y = cv2.GaussianBlur(x @ np.array([0.2126, 0.7152, 0.0722], np.float32), (0, 0), 1)
    rough = cv2.GaussianBlur(np.hypot(cv2.Sobel(Y, -1, 1, 0), cv2.Sobel(Y, -1, 0, 1)), (0, 0), 2)
    green = (hsv[..., 0] > 60) & (hsv[..., 0] < 165) & (hsv[..., 1] > 0.12)
    top = Y[:max(2, H // 12)]
    ok = (rough < 0.11) & ~green & (Y > 0.45 * np.median(top))
    n, lab, stat, _ = cv2.connectedComponentsWithStats(ok.astype(np.uint8), connectivity=4)
    touch = np.bincount(lab[:3].ravel(), minlength=n)
    keep = [i for i in range(1, n) if touch[i] > 0.04 * W and stat[i, cv2.CC_STAT_AREA] > 0.01 * H * W]
    seed = np.isin(lab, keep)
    if seed.mean() < 0.02:
        raise Unavailable(t("没有在这张照片里找到天空"))
    k = np.ones((5, 5), np.uint8)
    label = np.full((H, W), cv2.GC_PR_BGD, np.uint8)
    label[cv2.dilate(seed.astype(np.uint8), k, iterations=2) > 0] = cv2.GC_PR_FGD
    label[cv2.erode(seed.astype(np.uint8), k) > 0] = cv2.GC_FGD
    lowest = np.where(seed.any(1))[0].max()
    label[min(H - 2, lowest + H // 12):] = cv2.GC_BGD
    label[green & ~seed] = cv2.GC_BGD
    a = _grabcut(x, label, 2)
    # 树枝缝里的天空也要：颜色和周围天空一样的小块留下，离天空很远的去掉
    near = cv2.dilate(seed.astype(np.uint8), np.ones((25, 25), np.uint8)) > 0
    return _back(cv2.GaussianBlur(a * near, (0, 0), 0.8), img)


def smart(img, strokes) -> np.ndarray:
    """智能选取：在物体上随便涂几笔，自动找到整个物体；用「擦除」涂过的地方不要。"""
    good = [s for s in strokes or [] if not s["e"]]
    if not good:
        return np.zeros(img.shape[:2], np.float32)
    x = _small(img)
    H, W = x.shape[:2]
    hard = [dict(s, h=1.0, f=1.0, a=0, r=s["r"] * 0.6) for s in strokes]
    yes = paint([s for s in hard if not s["e"]], H, W) > 0.5
    no = paint([dict(s, e=0) for s in hard if s["e"]], H, W) > 0.5
    ys, xs = np.where(yes)
    if not len(ys):
        return np.zeros(img.shape[:2], np.float32)
    grow = max(0.9 * max(np.ptp(ys), np.ptp(xs)), 0.12 * max(H, W))
    y0, y1 = max(0, int(ys.min() - grow)), min(H, int(ys.max() + grow) + 1)
    x0, x1 = max(0, int(xs.min() - grow)), min(W, int(xs.max() + grow) + 1)
    label = np.full((H, W), cv2.GC_BGD, np.uint8)
    label[y0:y1, x0:x1] = cv2.GC_PR_BGD
    r = max(3, int(grow / 5)) | 1
    label[cv2.dilate(yes.astype(np.uint8), np.ones((r, r), np.uint8)) > 0] = cv2.GC_PR_FGD
    label[yes], label[no] = cv2.GC_FGD, cv2.GC_BGD
    if y0 == 0 and x0 == 0 and y1 == H and x1 == W:      # 物体几乎占满画面：四角当作背景的起点
        c = max(2, min(H, W) // 40)
        for cy, cx in ((slice(0, c), slice(0, c)), (slice(0, c), slice(-c, None)), (slice(-c, None), slice(0, c)), (slice(-c, None), slice(-c, None))):
            label[cy, cx] = np.where(yes[cy, cx], cv2.GC_FGD, cv2.GC_BGD)
    a = _grabcut(x, label, 4).astype(np.uint8)
    _, lab = cv2.connectedComponents(a)
    a = np.isin(lab, np.unique(lab[yes & (a > 0)])) & (a > 0)      # 只留和笔触连着的
    return _back(cv2.GaussianBlur(a.astype(np.float32), (0, 0), 0.8), img)


class Finder:
    """按类别找选区。以后装了识别模型，在 models 里登记，这里优先用模型。"""

    def __init__(self, models=None):
        self.models = models

    def kinds(self) -> dict:
        """每一类能不能用：model（识别模型）/ basic（传统方法）/ none。"""
        have = set(self.models.kinds()) if self.models else set()
        return {k: "model" if k in have else "basic" if k in ("sky", "object") else "none"
                for k in ("sky", "subject", "background", "person", "water", "plant", "building", "mountain", "ground", "object")}

    def __call__(self, kind, img, strokes=None):
        if self.models and kind in self.models.kinds():
            return self.models(kind, img, strokes)
        if kind == "sky":
            return sky(img)
        if kind == "object":
            return smart(img, strokes)
        raise Unavailable(t("这一类要先安装识别模型"))