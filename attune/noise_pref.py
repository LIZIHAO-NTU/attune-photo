"""学习每个人习惯把降噪拉到多少。

只用这个人自己的调整记录：每张照片取最后一次的降噪值，连同它的感光度。
感光度越高，大家通常拉得越多，所以按感光度分别估计：离得越近的记录越算数，取加权中位数，
偶尔拉错一次不会带偏。记录太少就不给建议。
"""
from __future__ import annotations

import numpy as np

NEED, REACH = 3, 1.5                  # 至少几张；感光度最多差几档


def choices(events: list[dict]) -> dict[int, float]:
    """照片 → 最后一次的降噪值（0..1）。最后又拉回 0 的不算。"""
    out = {}
    for e in events:
        if e.get("kind") == "style_choice" and "shot" in e and e.get("via") != "apply":
            v = (e.get("tweak") or {}).get("denoise") or 0.0
            out.pop(int(e["shot"]), None)
            if v > 0:
                out[int(e["shot"])] = float(v)
    return out


def suggest(iso, past: list[tuple[float, float]]) -> dict | None:
    """past：[(感光度, 降噪值), ...]。返回 {"iso","value","n"}，没把握时返回 None。"""
    past = [(i, v) for i, v in past if i and i > 0]
    if not iso or iso <= 0 or not past:
        return None
    i, v = np.array(past, float).T
    d = np.abs(np.log2(i / float(iso)))
    near = d <= REACH
    if near.sum() < NEED:
        return None
    v, w = v[near], np.exp(-(d[near] / 0.75) ** 2 / 2)
    o = np.argsort(v)
    value = v[o][np.searchsorted(np.cumsum(w[o]), w.sum() / 2)]
    return {"iso": int(iso), "value": round(float(value), 2), "n": int(near.sum())}