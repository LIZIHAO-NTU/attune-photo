"""给一组照片推荐风格。

先看你过去给相似画面选过什么（完全属于你自己的记录）；记录不够时，按画面里看得见的光线和颜色给「常见搭配」，
并说清楚这还不是你的口味。只负责推荐和说明理由，不评判照片好坏，也不会自动套用。
"""
from __future__ import annotations

from collections import Counter

import cv2
import numpy as np

from .i18n import source
from .style_pref import MIN_CHOICES, suggest

# 场景 → （界面上的理由，常见搭配）
SCENES = {
    "night": (source("夜景灯光的常见搭配"), ["霓虹夜色", "黑金", "港风", "暗调", "冷峻", "黑白"]),
    "green": (source("绿色植物多的常见搭配"), ["日系清新", "浓郁风光", "灰绿", "胶片暖调", "沉静纪实", "湖光秋色"]),
    "warm": (source("暖色光线的常见搭配"), ["胶片暖调", "湖光秋色", "青橙电影", "怀旧琥珀", "浓郁风光", "暗调"]),
    "blue": (source("蓝天和蓝色水面的常见搭配"), ["浓郁风光", "湖光秋色", "日系清新", "青橙电影", "胶片暖调", "沉静纪实"]),
    "gray": (source("颜色少、光线平的常见搭配"), ["沉静纪实", "冷峻", "黑白", "灰绿", "怀旧琥珀", "日系清新"]),
    "plain": (source("日常照片的常见搭配"), ["胶片暖调", "日系清新", "沉静纪实", "青橙电影", "怀旧琥珀", "黑白"]),
}
SIMILAR = source("你给相似画面常选这个")
FREQUENT = source("你最常用的风格")


def exposure_value(row) -> float | None:
    """用光圈、快门、ISO 算出现场有多亮（ISO 100 时的 EV）。晴天约 15，室内约 6，夜里低于 5。"""
    f, e, iso = row["fnum"], row["exposure"], row["iso"]
    return float(np.log2(f * f / e * 100 / iso)) if f and e and iso else None


def scene(x: np.ndarray, ev: float | None = None) -> str:
    """x：缩略图，sRGB 0–1。只用亮度和颜色判断，不需要分析模型。"""
    h = cv2.cvtColor(np.ascontiguousarray(x, np.float32), cv2.COLOR_RGB2HSV)
    hue, sat, val = h[..., 0], h[..., 1], h[..., 2]
    light = x @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    top = slice(0, max(1, len(x) // 2))
    median, bright = np.median(light), (light > 0.45).mean()
    green = ((hue > 62) & (hue < 170) & (sat > 0.18) & (val > 0.12)).mean()
    warm = ((hue > 12) & (hue < 55) & (sat > 0.28) & (val > 0.45)).mean()
    blue = ((hue[top] > 190) & (hue[top] < 250) & (sat[top] > 0.18) & (val[top] > 0.45)).mean()
    if median < 0.1 and bright < 0.05 or ev is not None and ev < 4.5 and median < 0.45:
        return "night"
    if (ev is None or ev < 7.5) and median < 0.2 and warm < 0.2 and bright < 0.2:
        return "night"
    if ev is not None and ev < 8:
        return "plain"                    # 多半是室内灯光，不按户外的光线猜
    if green > 0.18 and green > blue * 0.8:
        return "green"
    if warm > 0.05 and median < 0.6 and (ev is None or ev > 9.5):
        return "warm"
    if blue > 0.3:
        return "blue"
    return "gray" if (sat * val).mean() < 0.075 else "plain"


def beats_habit(past_E: np.ndarray, past: list[dict]) -> bool:
    """用你自己的记录检验：每次藏起一条，看「相似画面」猜得是不是不比「总猜最常用的」差。"""
    styles = [p["style"] for p in past]
    hit = habit = 0
    for i, actual in enumerate(styles):
        keep = [j for j in range(len(past)) if j != i]
        guess = suggest(past_E[i], past_E[keep], [past[j] for j in keep])
        hit += bool(guess) and guess[0]["style"] == actual
        habit += Counter(styles[j] for j in keep).most_common(1)[0][0] == actual
    return hit >= habit


def personal(E: np.ndarray, past_E: np.ndarray, past: list[dict]) -> list[dict]:
    """整组投票：每张照片各找相似画面，再把票合起来。"""
    if len(past) < MIN_CHOICES or not len(E):
        return []
    if len(past) >= 8:
        recent = slice(-200, None)
        if not beats_habit(past_E[recent], past[recent]):
            out = []
            for name, _ in Counter(p["style"] for p in past).most_common():
                s = [p.get("strength", 1.0) for p in past if p["style"] == name]
                out.append(dict(style=name, strength=float(np.median(s)), why=FREQUENT))
            return out
    votes: dict[str, list] = {}
    for e in E:
        for g in suggest(e, past_E, past):
            votes.setdefault(g["style"], []).append((g["share"], g["strength"]))
    rows = sorted(votes.items(), key=lambda kv: -sum(a for a, _ in kv[1]))
    return [dict(style=name, why=SIMILAR,
                 strength=float(np.average([b for _, b in v], weights=[a + 1e-6 for a, _ in v]))) for name, v in rows]


def recommend(scenes: list[str], mine: list[dict], available: set[str], skip=(), n: int = 3) -> dict:
    """合并两种来源，取前 n 个。「本色」一直单独显示，不占名额。"""
    count = Counter(scenes)
    main = count.most_common(1)[0][0] if count else "plain"
    why, usual = SCENES[main]
    rows = mine + [dict(style=s, strength=1.0, why=why) for s in usual]
    seen, picks = {"本色", *skip}, []
    for r in rows:
        if r["style"] in available and r["style"] not in seen:
            seen.add(r["style"])
            picks.append(dict(r, strength=round(min(1.5, max(0.2, r["strength"])), 2)))
    return dict(picks=picks[:n], more=len(picks) > n, learned=bool(mine),
                mixed=len(scenes) > 2 and count[main] / len(scenes) < 0.6)