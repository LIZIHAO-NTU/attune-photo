"""构图：显著性、主体位置、裁切候选，以及从问卷答案里学「你偏好的构图」。

问卷题目（同一张照片的几种裁切）由这里生成；题库图片来自标准开放许可图集，不使用用户照片。
学到的只是几个可解释的倾向，例如：
  tight    偏紧（主体占比大） ↔ 偏松（留白多）
  center   主体居中 ↔ 主体在三分线附近
  low_hz   地平线偏低（多留天空） ↔ 偏高（多留地面）
  space    主体前方留空间（看向 / 朝向的方向）
这些倾向再用于裁切建议和选片排序中的构图项。
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass

import cv2
import numpy as np
from PIL import Image

from .i18n import t


ASPECTS = {"3:2": 1.5, "4:3": 4 / 3, "1:1": 1.0, "4:5": 0.8, "16:9": 16 / 9}


def saliency(im: Image.Image, size=256) -> np.ndarray:
    """谱残差显著性（Hou & Zhang 2007）+ 轻微中心先验。返回与缩略图同尺寸、和为 1 的图。"""
    a = np.asarray(im.convert("L").resize((size, int(size * im.height / im.width))), np.float32) / 255
    f = np.fft.fft2(a)
    logamp = np.log(np.abs(f) + 1e-6)
    phase = np.angle(f)
    resid = logamp - cv2.blur(logamp, (3, 3))
    s = np.abs(np.fft.ifft2(np.exp(resid + 1j * phase))) ** 2
    s = cv2.GaussianBlur(s.astype(np.float32), (0, 0), 3)
    # 颜色对比也算显著（红柱子、人物衣服）
    lab = cv2.cvtColor(np.asarray(im.convert("RGB").resize(a.shape[::-1])), cv2.COLOR_RGB2LAB).astype(np.float32)
    # 局部颜色对比：和周围大范围平均色的差。紧凑的物体得分高，天空 / 地面这种大块面得分低
    surround = cv2.GaussianBlur(lab, (0, 0), a.shape[1] / 8)
    cdist = np.linalg.norm(lab - surround, axis=-1)
    cdist = cv2.GaussianBlur(cdist, (0, 0), 2)
    s = 0.5 * s / (s.max() + 1e-9) + cdist / (cdist.max() + 1e-9)
    h, w = s.shape
    yy, xx = np.mgrid[0:h, 0:w]
    s *= 0.6 + 0.4 * np.exp(-(((xx / w - 0.5) / 0.35) ** 2 + ((yy / h - 0.5) / 0.35) ** 2))
    return s / s.sum()


def horizon(im: Image.Image) -> float | None:
    """粗略估计地平线 / 天际线高度（0 顶 … 1 底）。找不到明显水平分界返回 None。"""
    g = np.asarray(im.convert("L").resize((200, int(200 * im.height / im.width))), np.float32)
    rows = np.abs(np.diff(cv2.GaussianBlur(g, (0, 0), 2).mean(1)))
    if rows.max() < 4:
        return None
    return float((np.argmax(rows) + 1) / len(rows))


@dataclass
class Crop:
    x: float   # 相对坐标，左上角
    y: float
    w: float
    h: float
    label: str = ""

    def box(self, W, H):
        return (round(self.x * W), round(self.y * H), round((self.x + self.w) * W), round((self.y + self.h) * H))


def crop_features(sal: np.ndarray, c: Crop, hz: float | None) -> dict:
    """一个裁切的可解释构图量。"""
    h, w = sal.shape
    x0, y0, x1, y1 = int(c.x * w), int(c.y * h), int((c.x + c.w) * w), int((c.y + c.h) * h)
    sub = sal[y0:y1, x0:x1]
    mass = float(sub.sum())
    if mass <= 0:
        return dict(tight=0, center=0, thirds=0, low_hz=0, kept=0)
    yy, xx = np.mgrid[0:sub.shape[0], 0:sub.shape[1]]
    cx = float((sub * xx).sum() / mass / max(sub.shape[1], 1))
    cy = float((sub * yy).sum() / mass / max(sub.shape[0], 1))
    # 主体占比：显著性最高的 60% 质量所占面积比例越小，主体越「小」；裁切越紧，占比越大
    flat = np.sort(sub.ravel())[::-1]
    k = np.searchsorted(np.cumsum(flat), 0.6 * mass)
    tight = float(k / flat.size)
    dc = float(np.hypot(cx - 0.5, cy - 0.5))
    dthirds = float(min(np.hypot(cx - a, cy - b) for a in (1 / 3, 2 / 3) for b in (1 / 3, 2 / 3)))
    hz_c = None
    if hz is not None and c.y < hz < c.y + c.h:
        hz_c = (hz - c.y) / c.h
    return dict(tight=tight, center=1 - min(dc / 0.35, 1), thirds=1 - min(dthirds / 0.2, 1),
                low_hz=(hz_c - 0.5) * 2 if hz_c is not None else 0.0, kept=mass)


def candidates(im: Image.Image, aspect: float | None = None, n_scale=4) -> list[Crop]:
    """生成一组差异明显的裁切：不同松紧 × 主体放在中心 / 左右三分线 / 上下三分线。"""
    W, H = im.size
    sal = saliency(im)
    h, w = sal.shape
    yy, xx = np.mgrid[0:h, 0:w]
    sx, sy = float((sal * xx).sum() / w), float((sal * yy).sum() / h)
    ar = aspect or W / H
    out = []
    for scale in np.linspace(1.0, 0.55, n_scale):
        cw = min(1.0, scale * (ar * H / W) if ar * H / W < 1 else scale)
        ch = cw * (W / H) / ar
        if ch > 1:
            ch, cw = 1.0, (1.0 * ar * H / W)
        cw, ch = min(cw, 1.0), min(ch, 1.0)
        for name, (px, py) in {"居中": (0.5, 0.5), "左三分": (1 / 3, 0.5), "右三分": (2 / 3, 0.5),
                               "上三分": (0.5, 1 / 3), "下三分": (0.5, 2 / 3)}.items():
            x = float(np.clip(sx - px * cw, 0, 1 - cw))
            y = float(np.clip(sy - py * ch, 0, 1 - ch))
            c = Crop(x, y, cw, ch, f"{'原图' if scale >= 0.999 else f'{scale:.0%}'}·{name}")
            if not any(abs(c.x - o.x) < 0.02 and abs(c.y - o.y) < 0.02 and abs(c.w - o.w) < 0.02 for o in out):
                out.append(c)
    return out


# ---------------- 偏好 ----------------
DIMS = ["tight", "center", "thirds", "low_hz"]


@dataclass
class ComposePref:
    w: list            # 每个维度的权重（正 = 喜欢这个方向）
    n: int = 0         # 回答过的题数
    consistency: float | None = None   # 重复题的一致率

    @classmethod
    def neutral(cls):
        return cls([0.0] * len(DIMS))

    def score(self, feats: dict) -> float:
        return float(sum(wi * feats[d] for wi, d in zip(self.w, DIMS)))

    def describe(self) -> list[str]:
        weights = dict(zip(DIMS, self.w))
        out = []
        if abs(weights["tight"]) > 0.3:
            out.append(t("你喜欢主体更突出、裁得紧一些") if weights["tight"] > 0 else t("你喜欢多留一些环境和空间"))
        if weights["thirds"] - weights["center"] > 0.3:
            out.append(t("你常把主体放在三分线附近，而不是正中间"))
        elif weights["center"] - weights["thirds"] > 0.3:
            out.append(t("你喜欢居中、对称的构图"))
        if abs(weights["low_hz"]) > 0.3:
            out.append(t("风景里你倾向地平线偏低、多留天空") if weights["low_hz"] > 0 else t("风景里你倾向多留地面和前景"))
        return out or [t("目前还看不出明显的构图倾向")]

    def to_json(self):
        return json.dumps(asdict(self), ensure_ascii=False)


def fit_pref(answers: list[dict], l2=1.0) -> ComposePref:
    """answers: [{"options": [feats, ...], "chosen": i 或 None（差不多 / 都不好）, "repeat_of": 题号或 None}]
    用多项 logit（条件 logit）拟合：P(选 i) ∝ exp(w·f_i)。"「差不多」不提供信息，跳过。"""
    X, Y = [], []
    for a in answers:
        if a.get("chosen") is None:
            continue
        F = np.array([[o[d] for d in DIMS] for o in a["options"]], float)
        X.append(F - F.mean(0))
        Y.append(a["chosen"])
    w = np.zeros(len(DIMS))
    for _ in range(300):
        g = l2 * w
        for F, y in zip(X, Y):
            z = F @ w
            p = np.exp(z - z.max())
            p /= p.sum()
            g -= F[y] - p @ F
        w -= 0.1 * g / max(len(X), 1)
    # 一致性：重复出现的题（选项顺序打乱）是否选了同一个裁切
    reps = [(a, answers[a["repeat_of"]]) for a in answers if a.get("repeat_of") is not None]
    same = [a.get("chosen_key") == b.get("chosen_key") for a, b in reps if a.get("chosen_key") is not None]
    return ComposePref(list(map(float, w)), len(X), float(np.mean(same)) if same else None)


def suggest_crop(im: Image.Image, pref: ComposePref, aspect: float | None = None, top=3) -> list[tuple[Crop, float]]:
    """按「你的构图偏好」给出裁切建议。没学到偏好时，只返回原图（不替用户做主）。"""
    if pref.n == 0:
        W, H = im.size
        return [(Crop(0, 0, 1, 1, "原图"), 0.0)]
    sal = saliency(im)
    hz = horizon(im)
    scored = []
    for c in candidates(im, aspect):
        f = crop_features(sal, c, hz)
        if f["kept"] < 0.6:      # 不能把主体裁掉
            continue
        scored.append((c, pref.score(f)))
    scored.sort(key=lambda t: -t[1])
    return scored[:top]
