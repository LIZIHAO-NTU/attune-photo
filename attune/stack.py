"""景深合成：同一个画面对焦在近、中、远各拍一张，合成一张从前到后都清楚的照片。

做法和 Photoshop「自动混合图层 → 堆栈图像」、Helicon Focus 一样的思路：
1. 对齐：换对焦时画面会轻微缩放（对焦呼吸），手持还会有点移动，用特征点对齐（含缩放）。
2. 每张算「哪里清楚」：亮度的细节强度，稍微平滑一下。
3. 每个地方主要用最清楚的那张；用多层金字塔融合，接缝看不出来。

多做的一步：选片时自动认出像是一组景深合成的照片（连拍、参数完全一样、清楚的地方在不同位置）。
做不到的：前后景交界处可能有一圈淡淡的光晕或虚边（Photoshop 也会）；风吹动的树叶、水面会有重影。
"""
from __future__ import annotations

import cv2
import numpy as np

from .hdr import HdrJob, _gray8, shift
from .i18n import t
from .panorama import _time, _wide

GAP = 4.0
SPREAD = 0.08       # 见 focus_spread（对齐以后算）。开发者图库里 42 组普通连拍最高 0.017；只在下半张换了对焦的模拟景深组 0.16
MAX_FRAMES = 12


def candidates(rows) -> list[list[int]]:
    """参数完全一样、间隔很短的连续几张（只看拍摄参数，画面要等读图才知道）。"""
    out, cur = [], []
    for r in rows:
        if cur:
            p = cur[-1]
            a, b = _time(p.get("time")), _time(r.get("time"))
            if (a and b and 0 <= (b - a).total_seconds() <= GAP and len(cur) < MAX_FRAMES
                    and all(p.get(k) == r.get(k) for k in ("focal", "exposure", "fnum", "iso", "model"))):
                cur.append(r)
                continue
            if len(cur) >= 2:
                out.append([x["id"] for x in cur])
        cur = [r]
    if len(cur) >= 2:
        out.append([x["id"] for x in cur])
    return out


def sharpness(y: np.ndarray, r: float) -> np.ndarray:
    """每个地方有多清楚：去掉噪点后的拉普拉斯强度，再在半径 r 里平滑。"""
    lap = np.abs(cv2.Laplacian(cv2.GaussianBlur(y, (0, 0), 1.0), cv2.CV_32F, ksize=3))
    return cv2.GaussianBlur(lap, (0, 0), r)


def focus_spread(maps: list[np.ndarray]) -> float:
    """几张「清楚的地方」差多少：0 = 一样（普通连拍），越大越像换了对焦。"""
    m = np.stack([x / (x.mean() + 1e-6) for x in maps])
    srt = np.sort(m, 0)
    clear = srt[-1] > 3 * srt[-2] + 1e-6             # 只算比其他几张都清楚三倍以上的地方；差不多清楚的不算谁赢
    best = np.argmax(m, 0)[clear]
    share = np.bincount(best, minlength=len(maps)) / m[0].size
    return float(share.sum() - share.max())          # 整张里，被「最常赢的那张」以外的照片明显赢下的地方占多少


def fuse(frames: list[np.ndarray]) -> np.ndarray:
    """已经对齐的几张线性图 → 一张都清楚的线性图（多层金字塔融合）。"""
    from .benshe import linear_to_srgb, srgb_to_linear
    g = [linear_to_srgb(np.clip(x, 0, 1)).astype(np.float32) for x in frames]
    h, w = g[0].shape[:2]
    r = max(2.0, 0.004 * max(h, w))
    s = np.stack([sharpness(x.mean(-1), r) for x in g])
    s = s / (s.max() + 1e-9)
    wts = s ** 6 + 1e-12                          # 指数大 = 更接近「只用最清楚那张」，又不至于出硬边
    wts /= wts.sum(0, keepdims=True)
    levels = max(1, int(np.log2(min(h, w) / 32)))
    out = None
    for x, wt in zip(g, wts):
        gp, lp = [wt], []
        cur = x
        for _ in range(levels):
            down = cv2.pyrDown(cur)
            lp.append(cur - cv2.pyrUp(down, dstsize=cur.shape[1::-1]))
            cur = down
            gp.append(cv2.pyrDown(gp[-1]))
        lp.append(cur)
        part = [lp[i] * gp[i][..., None] for i in range(levels + 1)]
        out = part if out is None else [a + b for a, b in zip(out, part)]
    res = out[-1]
    for i in range(levels - 1, -1, -1):
        res = cv2.pyrUp(res, dstsize=out[i].shape[1::-1]) + out[i]
    return srgb_to_linear(np.clip(res, 0, 1))


def _aligned_runs(app, pid: str, least: int):
    """参数一样、间隔短、画面几乎没动的连拍，连同对齐后的小预览图。"""
    from .benshe import is_merged
    from .imageio import load_preview
    rec = app.projects.get(pid)
    ids = rec["shots"]
    if not ids:
        return []
    with app.cat.lock:
        rows = [dict(r) for r in app.cat.db.execute(
            f"SELECT id, shot_time AS time, focal, exposure, fnum, iso, model, width, height, jpg, raw FROM shots "
            f"WHERE id IN ({','.join(map(str, ids))}) ORDER BY shot_time, subsec, stem")]
    rows = [r for r in rows if not is_merged(r["jpg"] or r["raw"] or "")]
    out = []
    for run in candidates(rows):
        if len(run) < least:
            continue
        frames = [r for r in rows if r["id"] in run]
        if len({_wide(r) for r in frames}) > 1:
            continue
        try:
            pv = [np.asarray(load_preview(r["jpg"] or r["raw"], 900), np.float32) / 255 for r in frames[:6]]
        except Exception:
            continue
        if len({x.shape for x in pv}) > 1:
            continue
        g8 = [_gray8(x, max(float(np.median(x)), 1e-3))[0] for x in pv]
        h, w = g8[0].shape
        Ms = [shift(g8[0], b) for b in g8[1:]]
        # 景深组几乎不动（三脚架或手持很稳）；挪了好几成的是换了构图，不算
        if any(M is None or abs(M[0, 2]) > 0.03 * w or abs(M[1, 2]) > 0.03 * h for M in Ms):
            continue
        pv = [pv[0]] + [cv2.warpAffine(x, M, (x.shape[1], x.shape[0]), borderMode=cv2.BORDER_REFLECT) for x, M in zip(pv[1:], Ms)]
        out.append((run, pv))
    return out


def suggest(app, pid: str) -> list[list[int]]:
    """项目里像是一组景深合成的照片：参数一样、画面对得上、清楚的地方不在同一处。"""
    return [run for run, pv in _aligned_runs(app, pid, 2)
            if focus_spread([sharpness(x.mean(-1), 6) for x in pv]) > SPREAD]


def suggest_burst(app, pid: str) -> list[list[int]]:
    """能拿来去路人 / 做慢门效果的连拍：至少三张、画面几乎没动。"""
    return [run for run, _ in _aligned_runs(app, pid, 3)]


class StackJob(HdrJob):
    """读出几张 → 对齐 → 每处用最清楚的那张 → 存成 16 位 TIFF → 放进项目并选上。"""
    prefix, tag, max_frames = "stack", "stack", MAX_FRAMES

    def too_many(self):
        return t("景深合成要选 2 到 {n} 张照片", n=MAX_FRAMES)

    def combine(self, lin, gains):
        from .benshe import linear_to_srgb
        return linear_to_srgb(fuse(lin))
 

def average(frames: list[np.ndarray], median: bool) -> np.ndarray:
    """对齐好的几张：中位数（每个地方取「大多数时候的样子」，走过的人、车就没了）或平均（水、云变成丝绸感）。"""
    if not median:
        out = np.zeros_like(frames[0])
        for x in frames:
            out += x
        return out / np.float32(len(frames))
    h = frames[0].shape[0]
    out = np.empty_like(frames[0])
    for y in range(0, h, 256):                      # 分段算，免得一次把几张叠成一大块
        out[y:y + 256] = np.median(np.stack([x[y:y + 256] for x in frames]), 0)
    return out


class AverageJob(HdrJob):
    """连拍几张 → 对齐 → 取中位数（去路人）或平均（慢门效果）。"""
    max_frames, drop_bad = 30, True

    def __init__(self, app, pid, ids, median: bool):
        self.median = median
        self.prefix = self.tag = "median" if median else "mean"
        super().__init__(app, pid, ids)

    def too_many(self):
        return t("要选 2 到 {n} 张照片", n=self.max_frames)

    def combine(self, lin, gains):
        from .benshe import linear_to_srgb
        return linear_to_srgb(np.clip(average(lin, self.median), 0, 1))
