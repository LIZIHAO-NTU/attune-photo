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


def _night_sky(x, Y, rough):
    """夜空：上缘很暗、很平滑、和上缘连在一起；下面要有明显亮得多的东西（城市的灯、被照亮的地面），
    不然整张都黑的照片（镜头盖、没开灯的屋里）会被当成天空。找不到返回 None。"""
    H, W = Y.shape
    top = Y[:max(2, H // 12)]
    if np.median(top) > 0.12 or np.percentile(top, 75) > 0.18:
        return None
    lim = max(0.05, 2.2 * float(np.median(top)))
    ok = (Y < lim) & (rough < 0.03)
    n, lab, stat, _ = cv2.connectedComponentsWithStats(ok.astype(np.uint8), connectivity=4)
    touch = np.bincount(lab[:3].ravel(), minlength=n)
    keep = [i for i in range(1, n) if touch[i] > 0.2 * W and stat[i, cv2.CC_STAT_AREA] > 0.05 * H * W]
    seed = np.isin(lab, keep)
    if seed.mean() < 0.05 or seed[-max(2, H // 10):].mean() > 0.6:      # 一直黑到底：分不出天和地
        return None
    rest = Y[~seed]
    if not len(rest) or np.percentile(rest, 95) < 4 * max(float(np.median(Y[seed])), 0.01):
        return None
    return seed


def sky(img) -> np.ndarray:
    """没有模型时找天空：从画面上缘往下，平滑、偏亮或偏蓝、和上缘连在一起的区域；夜景另外认暗的夜空。"""
    x = _small(img, 480)
    H, W = x.shape[:2]
    hsv = cv2.cvtColor(np.ascontiguousarray(x, np.float32), cv2.COLOR_RGB2HSV)
    Y = cv2.GaussianBlur(x @ np.array([0.2126, 0.7152, 0.0722], np.float32), (0, 0), 1)
    rough = cv2.GaussianBlur(np.hypot(cv2.Sobel(Y, -1, 1, 0), cv2.Sobel(Y, -1, 0, 1)), (0, 0), 2)
    green = (hsv[..., 0] > 60) & (hsv[..., 0] < 165) & (hsv[..., 1] > 0.12)
    top = Y[:max(2, H // 12)]
    lab = cv2.cvtColor(np.ascontiguousarray(x, np.float32), cv2.COLOR_RGB2LAB)
    L, sat = lab[..., 0] / 100, np.hypot(lab[..., 1], lab[..., 2])
    # 天空的颜色：偏蓝、亮的灰白、或很亮的暖色（朝霞晚霞）。红墙、树干、草地这些不像
    skyish = (lab[..., 2] < -3) | ((sat < 14) & (L > 0.5)) | ((L > 0.72) & (sat < 45))
    night = _night_sky(x, Y, rough)
    if night is not None:
        return _night_fill(img, x, night, green)
    ok = (rough < 0.11) & ~green & (Y > 0.45 * np.median(top)) & skyish
    n, lab, stat, _ = cv2.connectedComponentsWithStats(ok.astype(np.uint8), connectivity=4)
    touch = np.bincount(lab[:3].ravel(), minlength=n)
    keep = [i for i in range(1, n) if touch[i] > 0.04 * W and stat[i, cv2.CC_STAT_AREA] > 0.01 * H * W]
    seed = np.isin(lab, keep)
    whole_sky = seed.mean() > 0.85 and np.median(rough[seed]) < 0.012     # 整张都是天（拍飞机、云），水面有波纹不会这么平
    if seed.mean() > 0.02 and seed[-max(2, H // 10):].mean() > 0.3 and not whole_sky:
        # 一直连到画面底下：多半是把水面、地面也算进来了，从地平线截断；找不到地平线就不认
        from PIL import Image as _I
        from .compose import horizon
        hz = horizon(_I.fromarray(np.rint(np.clip(x, 0, 1) * 255).astype(np.uint8)))
        if hz is None or hz < 0.08:
            seed[:] = False
        else:
            seed[int(hz * H):] = False
    elif seed.mean() > 0.02:
        # 没连到底，但地平线以下那段到处是细波纹：远处反光的海面接在天上了，从地平线截断
        from PIL import Image as _I
        from .compose import horizon
        hz = horizon(_I.fromarray(np.rint(np.clip(x, 0, 1) * 255).astype(np.uint8)))
        if hz is not None and 0.08 < hz < 0.92:
            below = seed.copy()
            below[:int(hz * H)] = False
            if below.mean() > 0.01 and np.percentile(rough[below], 25) > 0.03:
                seed[int(hz * H):] = False
    if (seed.mean() < 0.02 or np.median(Y[seed]) < np.percentile(Y, 45)      # 天空通常是画面里偏亮的部分
            or np.percentile(rough[seed], 25) > 0.035):                      # 整片都有细波纹：是水面不是天
        # （用最平滑的四分之一：晚霞、积云本身有纹理，但云缝、云边总有平滑的地方；水面到处都是波纹）
        raise Unavailable(t("没有在这张照片里找到天空"))
    k = np.ones((5, 5), np.uint8)
    label = np.full((H, W), cv2.GC_PR_BGD, np.uint8)
    label[cv2.dilate(seed.astype(np.uint8), k, iterations=2) > 0] = cv2.GC_PR_FGD
    label[cv2.erode(seed.astype(np.uint8), k) > 0] = cv2.GC_FGD
    lowest = np.where(seed.any(1))[0].max()
    label[min(H - 2, lowest + H // 12):] = cv2.GC_BGD
    label[green & ~seed] = cv2.GC_BGD
    a = _no_specks(_grabcut(x, label, 2))
    # 树枝缝里的天空也要：颜色和周围天空一样的小块留下，离天空很远的去掉
    near = cv2.dilate(seed.astype(np.uint8), np.ones((25, 25), np.uint8)) > 0
    return fill_sky(img, a * near)


def _night_fill(img, x, seed, green):
    """夜空的边：楼的轮廓、树梢。GrabCut 按颜色把边贴上去，烟花、月亮这种亮的东西留在外面。"""
    H, W = seed.shape
    k = np.ones((5, 5), np.uint8)
    label = np.full((H, W), cv2.GC_PR_BGD, np.uint8)
    label[cv2.dilate(seed.astype(np.uint8), k, iterations=2) > 0] = cv2.GC_PR_FGD
    label[cv2.erode(seed.astype(np.uint8), k) > 0] = cv2.GC_FGD
    lowest = np.where(seed.any(1))[0].max()
    label[min(H - 2, lowest + H // 12):] = cv2.GC_BGD
    a = _grabcut(x, label, 2) * (cv2.dilate(seed.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0)
    return _back(cv2.GaussianBlur(a.astype(np.float32), (0, 0), 0.8), img)


def _no_specks(a):
    """高感光度的天空里，噪点会在选区上打出几个像素的小洞；后面要收缩选区，小洞会变成一块块方斑。先补上。"""
    n, c, stat, _ = cv2.connectedComponentsWithStats((a < 0.5).astype(np.uint8), connectivity=8)
    hole = stat[:, cv2.CC_STAT_AREA] <= 8
    hole[0] = False
    return np.where(hole[c], np.float32(1), a)


def sky_from(img, p) -> np.ndarray:
    """识别模型给出每个像素是天空的把握 p（0..1，边缘比较粗），这里贴到真正的边上。"""
    if (p > 0.5).mean() < 0.004:
        raise Unavailable(t("没有在这张照片里找到天空"))
    H, W = img.shape[:2]
    s = 480 / max(H, W)
    near = cv2.resize(p, (round(W * s), round(H * s)), interpolation=cv2.INTER_AREA) > 0.15
    near = cv2.dilate(near.astype(np.uint8), np.ones((13, 13), np.uint8)).astype(np.float32)
    no = np.clip((p - 0.004) / 0.012, 0, 1)      # 模型很确定不是天空的（白楼、淡淡的远山），颜色再像也不补
    return fill_sky(img, (p > 0.5).astype(np.float32), p) * _back(near, img) * no


FILL_WORK = 2400


def fill_sky(img, a, sure=None) -> np.ndarray:
    """把天空补到真正的边上：和附近天空颜色一样的地方（树枝缝、被切掉的一角）补进来，
    颜色明显不同的树叶、屋檐退出去。这样压暗天空时，树的边缘不会留一圈亮边。
    sure：识别模型的把握；很有把握、又不比附近天空暗的地方直接算天空（日落时贴着山和树梢的那条亮带）。"""
    from .denoise import denoise
    x = _small(img, FILL_WORK)               # 树叶缝里的小块天空：图太小就糊成树叶了
    H, W = x.shape[:2]
    z = max(1.0, max(H, W) / 1000)           # 下面的核大小是按 1000 像素定的
    kk = lambda n: np.ones((round(n * z) | 1, round(n * z) | 1), np.uint8)
    a = cv2.resize(a.astype(np.float32), (W, H), interpolation=cv2.INTER_LINEAR)
    # 下面逐个像素比颜色：噪点会让选区变成麻点，所以先降噪（没有噪点的照片几乎不变）
    lab = cv2.cvtColor(np.ascontiguousarray(denoise(x, 1, 1), np.float32), cv2.COLOR_RGB2LAB)
    core = cv2.erode((a > 0.5).astype(np.uint8), kk(9)).astype(np.float32)
    if core.mean() < 0.005:
        core = (a > 0.5).astype(np.float32)
    rows = np.where(core.any(1))[0]
    if not len(rows):
        return _back(a, img)
    floor = min(H, rows.max() + H // 50)
    s, size = W / 30, (W // 8, H // 8)
    for _ in range(4):                       # 每一轮往外认一圈，直到颜色不像天空
        c = cv2.resize(core, size, interpolation=cv2.INTER_AREA)
        w = cv2.GaussianBlur(c, (0, 0), s / 8)
        mean = cv2.GaussianBlur(cv2.resize(lab * core[..., None], size, interpolation=cv2.INTER_AREA), (0, 0), s / 8) / (w[..., None] + 1e-4)
        w = cv2.resize(w, (W, H), interpolation=cv2.INTER_LINEAR)
        mean = cv2.resize(mean, (W, H), interpolation=cv2.INTER_LINEAR)
        d = np.sqrt((((lab - mean) * (0.7, 1, 1)) ** 2).sum(-1))
        d[w < 0.01] = 99
        core = np.maximum(core, ((d < 6) & (w > 0.02)).astype(np.float32))
        core[floor:] = 0
    like = 1 - np.clip((d - 7) / 13, 0, 1)
    # 天空深处（云、太阳）保持全选，比周围天空暗一大截的除外：那是逆光的细枝、电线、鸟
    inside = (cv2.erode((a > 0.5).astype(np.uint8), kk(15)) > 0) & (mean[..., 0] - lab[..., 0] < 25)
    out = np.where(inside, 1.0, like).astype(np.float32)
    if sure is not None:
        k = np.clip((cv2.resize(sure, (W, H), interpolation=cv2.INTER_LINEAR) - 0.7) / 0.2, 0, 1)
        out = np.maximum(out, k * np.clip((lab[..., 0] - mean[..., 0] + 14) / 6, 0, 1) * (w > 0.02))
    out[floor:] *= a[floor:]
    return _back(out, img)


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