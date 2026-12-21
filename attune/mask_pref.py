"""学习每个人怎么调「语义蒙版」：例如天空通常压暗多少、加多少去雾，地面（天空反选）通常提亮多少。

只看这个人自己的记录，每张照片取最后一次。至少 3 张才给建议；每个滑块取中位数，
没调的算 0，所以偶尔调一次的滑块不会混进来。只提示，不自动改照片。
"""
from __future__ import annotations

import numpy as np

NEED, RECENT = 3, 40
SEMANTIC = ("sky", "subject", "background", "person", "water", "plant", "building", "mountain", "ground")


def summary(masks) -> list[dict]:
    """存进记录用的精简版：只记以识别类别开头的蒙版，和它的滑块。"""
    out = []
    for m in masks or []:
        parts = [p for p in m.get("parts") or [] if p.get("on", True)]
        if not parts or parts[0].get("kind") not in SEMANTIC or not m.get("ops"):
            continue
        inv = bool(m.get("invert")) != bool(parts[0].get("invert"))
        out.append(dict(k=parts[0]["kind"], inv=int(inv), ops=dict(m["ops"])))
    return out


def choices(events: list[dict]) -> dict[int, list[dict]]:
    out = {}
    for e in events:
        if e.get("kind") == "style_choice" and "shot" in e and e.get("via") != "apply":
            out.pop(int(e["shot"]), None)
            if e.get("masks"):
                out[int(e["shot"])] = e["masks"]
    return out


def suggest(past: dict[int, list[dict]]) -> dict[str, dict]:
    """返回 {"sky": {"ops": {...}, "n": 5}, "sky_inv": {...}}，记录不够的类别不出现。"""
    groups: dict[str, list[dict]] = {}
    for shot in list(past)[-RECENT:]:
        for m in past[shot]:
            groups.setdefault(m["k"] + ("_inv" if m.get("inv") else ""), []).append(m.get("ops") or {})
    out = {}
    for key, ops in groups.items():
        if len(ops) < NEED:
            continue
        keys = {k for o in ops for k, v in o.items() if isinstance(v, (int, float))}
        med = {k: round(float(np.median([float(o.get(k, 0) or 0) for o in ops])), 2) for k in keys}
        med = {k: v for k, v in med.items() if abs(v) >= 0.02}
        if med:
            out[key] = dict(ops=med, n=len(ops))
    return out
