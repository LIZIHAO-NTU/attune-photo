"""风格偏好：只学「什么样的画面你会选哪个风格、多浓」，不改变风格本身。

做法很简单：在你过去选过风格的照片里，找和这张最像的几张（图像特征余弦相似度），
按相似度加权投票。少于 3 次选择时不给建议（不假装懂你）。
"""
from __future__ import annotations

from collections import defaultdict

import numpy as np

from .styles import RENAMED

MIN_CHOICES = 3


def choices(events: list[dict]) -> list[dict]:
    """同一张照片以最后一次选择为准。"""
    last = {}
    for e in events:
        if e.get("kind") == "style_choice" and "shot" in e:
            last.setdefault(int(e["shot"]), []).append({**e, "style": RENAMED.get(e.get("style"), e.get("style"))})
        elif e.get("kind") == "style_undo":              # 撤销了整组套用：不算你的选择
            for sid in e.get("shots", []):
                if last.get(int(sid)):
                    last[int(sid)].pop()
    return [v[-1] for v in last.values() if v]


def suggest(e: np.ndarray, past_E: np.ndarray, past: list[dict], k: int = 7) -> list[dict]:
    """返回 [{"style", "share", "strength"}]，按可能性从高到低。past_E 与 past 一一对应（已 L2 归一化）。"""
    if len(past) < MIN_CHOICES:
        return []
    sim = past_E @ e
    idx = np.argsort(-sim)[:k]
    w = np.clip(sim[idx], 0, None) ** 2
    if w.sum() <= 0:
        return []
    vote, stren = defaultdict(float), defaultdict(list)
    for i, wi in zip(idx[w > 0], w[w > 0]):
        vote[past[i]["style"]] += wi
        stren[past[i]["style"]].append((wi, past[i].get("strength", 1.0)))
    tot = sum(vote.values())
    out = []
    for s, v in sorted(vote.items(), key=lambda t: -t[1]):
        ws = np.array([a for a, _ in stren[s]])
        ss = np.array([b for _, b in stren[s]])
        out.append(dict(style=s, share=float(v / tot), strength=float((ws * ss).sum() / ws.sum())))
    return out
