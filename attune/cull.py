"""对一次拍摄做选片：分组 → 技术排除 → 个人偏好排序 → 推荐 + 理由 + 「差一点入选」。

输出只是建议，不删除、不移动任何文件。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

import numpy as np

from .i18n import source
from .group import scene_groups
from .prefs import Head, assemble


TECH_WARNING_PREFIX = source("技术提示：")


@dataclass
class Pick:
    id: int
    group: int
    score: float
    status: str                  # "pick" 推荐 / "near" 差一点入选 / "reject" 技术问题 / "rest" 其余
    reasons: list = field(default_factory=list)


EDGE_SOFT = 3.0         # 最强边缘宽于这么多像素（1024 长边）才算整张不清楚：晚霞剪影 2.3–2.5，真的跑焦 3.3
MOTION_ONE_WAY = 0.6    # 清楚的那几块糊的方向要一致才算手抖：玻璃倒影、剪影的边方向各不相同（0.2–0.5）


TILT_NOTE = 1.0       # 歪了几度以上才提示：再小的大多是故意的或看不出来


def tech_problems(t: dict, ref: dict) -> list[str]:
    """客观的技术问题。ref 是这次拍摄的整体分布（用相对阈值，避免把整组夜景都判成糊片）。"""
    out = []
    if "error" in t:
        return [source("文件读取失败")]
    # 新指标（边缘宽度、抖动方向）旧项目里没有，没有时照旧判断
    soft = t.get("edge_width") is None or t["edge_width"] > EDGE_SOFT
    one_way = t.get("motion_dir") is None or t["motion_dir"] >= MOTION_ONE_WAY
    if t["sharp_peak"] < min(ref["sharp_p10"] * 0.8, 0.35) and soft:
        out.append(source("整张都不清晰（可能跑焦）"))
    if t["motion"] > 0.6 and t["sharp_peak"] < ref["sharp_p50"] and one_way:
        out.append(source("可能有抖动或运动模糊"))
    if t["clip_hi"] > 0.25:
        out.append(source("大面积过曝（{n}）", n=f"{t['clip_hi']:.0%}"))
    if t["clip_lo"] > 0.6:
        out.append(source("大面积死黑"))
    return out


def _why(i, m, tech, scores, personal=True, last_habit=False):
    """推荐理由：和同组其他照片比，这张好在哪里。"""
    r = []
    others = [j for j in m if j != i]
    if not others:
        return [source("这一组只有这一张")]
    if last_habit and i == m[-1] and len(m) >= 3:
        r.append(source("这组最后一张——你通常拍到满意才停手"))
    sp = np.array([tech[j].get("sharp_peak", 0) for j in m])
    if tech[i].get("sharp_peak", 0) >= sp.max() - 1e-9:
        r.append(source("这组里对焦最清晰"))
    mo = np.array([tech[j].get("motion", 1) for j in m])
    if tech[i].get("motion", 1) <= mo.min() + 1e-9 and len(m) > 2:
        r.append(source("这组里最稳，没有抖动"))
    ch = np.array([tech[j].get("clip_hi", 1) for j in m])
    if tech[i].get("clip_hi", 1) <= ch.min() + 1e-9 and ch.max() > 0.02:
        r.append(source("高光保留得最好"))
    gap = scores[i] - max(scores[j] for j in others)
    if not personal:
        # 还没学到这位用户的偏好：如实说明没有按审美判断
        if not r:
            r.append(source("还没学到你的偏好，暂按清晰度和拍摄先后排第一，建议你看一眼"))
        return r
    if gap > 0.5:
        r.append(source("最符合你以往的选片偏好"))
    elif not r:
        r.append(source("综合你的偏好排在这组第一，但和第二名差距不大，建议你看一眼"))
    return r


def cold_score(parts: dict) -> np.ndarray:
    """还没学到个人偏好时的排序：组内清晰度 + 「组里最后一张」（多数人拍到满意才停手）
    + 拍得越多的场景越优先（说明更在意）。不判断美丑。"""
    return 0.3 * parts["R"].sum(1) + 0.5 * parts["B"][:, 1] + 0.3 * parts["B"][:, 3]


def cull(rows: list[dict], E: np.ndarray, tech: list[dict], head: Head | None,
         keep_rate: float = 0.11, near_rate: float = 0.06) -> list[Pick]:
    """rows 需按拍摄时间排序，每行至少包含 id / time / day。"""
    n = len(rows)
    gid = np.zeros(n, np.int64)
    off = 0
    days = np.array([r["day"] for r in rows])
    for d in np.unique(days):
        idx = np.flatnonzero(days == d)
        g = scene_groups([rows[i]["time"] for i in idx], E[idx])
        gid[idx] = g + off
        off = gid[idx].max() + 1
    parts = assemble(E, tech, gid, [r["time"] for r in rows])
    scores = head.score(parts) if head is not None else cold_score(parts)
    # 这位用户学到了「偏爱最后一张」：是否最后一张 + 组内位置 + 之后停顿越久，三者合计明显为正
    last_habit = head is not None and head.weight("B", 1) + head.weight("B", 2) + head.weight("B", 4) > 0.2
    sp = np.array([t.get("sharp_peak", np.nan) for t in tech], float)
    ref = dict(sharp_p10=float(np.nanpercentile(sp, 10)), sharp_p50=float(np.nanpercentile(sp, 50)))
    problems = [tech_problems(t, ref) for t in tech]
    out = [Pick(rows[i]["id"], int(gid[i]), float(scores[i]), "rest") for i in range(n)]
    for i, pr in enumerate(problems):
        if pr:
            out[i].status, out[i].reasons = "reject", pr
            scores[i] -= 3
    # 每组最好的一张；再按组的最高分决定推荐多少组（目标数量 ≈ 你的历史留片率）
    best = {}
    for g in np.unique(gid):
        m = np.flatnonzero(gid == g)
        ok = [j for j in m if out[j].status != "reject"] or list(m)
        best[g] = max(ok, key=lambda j: scores[j])
    target = max(1, round(keep_rate * n))
    near_n = max(1, round(near_rate * n))
    ranked = sorted(best.values(), key=lambda j: -scores[j])
    for j in ranked[:target]:
        m = np.flatnonzero(gid == gid[j])
        out[j].status = "pick"
        out[j].reasons = [TECH_WARNING_PREFIX + reason for reason in problems[j]]
        out[j].reasons.extend(_why(j, m, tech, scores, head is not None, last_habit))
    # 差一点入选：未入选组里的最佳 + 已入选组里的第二名，按分数取前 near_n
    cand = [j for j in range(n) if out[j].status == "rest"]
    cand.sort(key=lambda j: -scores[j])
    for j in cand[:near_n]:
        out[j].status = "near"
        out[j].reasons = [source("排名紧挨着入选线，看看要不要加回来")]
    for j in range(n):
        if abs(tech[j].get("tilt") or 0) >= TILT_NOTE:
            out[j].reasons.append(source("地平线或竖线有点歪，修图页「裁剪」里可以一键拉直"))
    return out


def to_json(picks: list[Pick]) -> str:
    return json.dumps([p.__dict__ for p in picks], ensure_ascii=False)
