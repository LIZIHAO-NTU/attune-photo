"""单次拍摄复盘：一次选片完成后，给一页客观的小结。不评判照片美丑，只说事实和可以试试的地方。

内容：拍了多少、留了多少（和你以往比）、技术问题分布、手持安全快门、常用焦段和光圈、拍摄时间段、连拍习惯。
"""
from __future__ import annotations

from collections import Counter

import numpy as np

from .i18n import source, t
from .cull import TECH_WARNING_PREFIX
from .imageio import parse_shot_time

_PROBLEM_KEYS = (source("跑焦"), source("抖动"), source("过曝"), source("死黑"), source("读取失败"))


def _problem_kind(reason: str) -> str | None:
    for k in _PROBLEM_KEYS:
        if k in reason:
            return k
    return None


def shoot_review(shots: list[dict], picks: list[dict], selected: list[int], tech: dict,
                 history_rate: float | None = None, crop_factor: float = 1.5) -> dict:
    """shots: 每张的 id / shot_time / focal / fnum / exposure；picks: 选片结果；tech: id → 技术指标。"""
    by_id = {s["id"]: s for s in shots}
    sel = [i for i in selected if i in by_id]
    n, k = len(shots), len(sel)
    sec = []

    # 1. 数量
    lines = [t("这次拍了 {n} 张，分成 {m} 个场景，你留下了 {k} 张（{extra}）。", n=n, m=len({p['group'] for p in picks}), k=k, extra=f"{k / max(n, 1):.0%}")]
    if history_rate:
        r = k / max(n, 1)
        cmp = t("差不多") if abs(r - history_rate) < 0.03 else (t("更多") if r > history_rate else t("更少"))
        lines.append(t("你以往大约留下 {history_rate}，这次留得{cmp}。", history_rate=f"{history_rate:.0%}", cmp=cmp))
    sec.append(dict(title=t("数量"), lines=lines))

    # 2. 技术问题
    kinds = Counter()
    for p in picks:
        for r in p.get("reasons", []):
            if p["status"] == "reject" or r.startswith(TECH_WARNING_PREFIX):
                kk = _problem_kind(r)
                if kk:
                    kinds[kk] += 1
    if kinds:
        lines = [t("、").join(t("{kk} {v} 张", kk=t(kk), v=v) for kk, v in kinds.most_common()) + t("。")]
        lines.append(t("这些只是客观的技术提示；有意为之的虚化、剪影不算问题。"))
    else:
        lines = [t("没有发现明显的技术问题。")]

    # 手持安全快门：慢于 1/(等效焦距) 的照片里，抖动的比例是否明显更高
    slow, fast = [], []
    for s in shots:
        metrics = tech.get(s["id"], {})
        if not s.get("exposure") or not s.get("focal") or "motion" not in metrics:
            continue
        shaky = metrics["motion"] > 0.6
        (slow if s["exposure"] > 1 / (s["focal"] * crop_factor) else fast).append(shaky)
    if len(slow) >= 8 and len(fast) >= 8:
        a, b = float(np.mean(slow)), float(np.mean(fast))
        if a - b > 0.1:
            lines.append(t("快门慢于「1/等效焦距」的 {n} 张里有 {a} 可能抖动，快于的只有 {b}。下次光线不够时可以试试提高 ISO 或者靠稳再拍。", n=len(slow), a=f"{a:.0%}", b=f"{b:.0%}"))
    sec.append(dict(title=t("技术问题"), lines=lines))

    # 3. 器材习惯（留下的照片）
    lines = []
    foc = Counter(round(by_id[i]["focal"]) for i in sel if by_id[i].get("focal"))
    # 不写等效焦距：画幅不一定知道，全画幅按半画幅换算就是错的
    if foc:
        top = foc.most_common(3)
        if len(foc) == 1 and top[0][1] == k:
            lines.append(t("留下的照片全部是 {n}mm。", n=top[0][0]))
        else:
            lines.append(t("留下的照片最常用的焦段：") + t("、").join(t("{f}mm（{c} 张）", f=f, c=c) for f, c in top) + t("。"))
    fn = [by_id[i]["fnum"] for i in sel if by_id[i].get("fnum")]
    if fn:
        lo, hi = np.percentile(fn, [10, 90], method="nearest")       # 用真实存在的光圈值
        lines.append(t("光圈多在 f/{lo}–f/{hi}。", lo=f"{lo:.1f}", hi=f"{hi:.1f}") if hi - lo > 0.3 else t("光圈基本都是 f/{n}。", n=f"{np.median(fn):.1f}"))
    if lines:
        sec.append(dict(title=t("器材习惯"), lines=lines))

    # 4. 时间
    times = {s["id"]: parse_shot_time(s.get("shot_time")) for s in shots}
    ts = sorted(times[i] for i in sel if times[i] is not None)
    all_ts = sorted(t for t in times.values() if t is not None)
    if all_ts:
        span = all_ts[-1] - all_ts[0]
        days = (all_ts[-1].date() - all_ts[0].date()).days + 1
        lines = [t("从 {n} 拍到 {m}", n=f"{all_ts[0]:%H:%M}", m=f"{all_ts[-1]:%H:%M}") +
                 (t("（跨 {days} 天）。", days=days) if days > 1 else t("，共 {n} 小时 {m} 分钟。", n=span.seconds // 3600, m=span.seconds % 3600 // 60))]
        if len(ts) >= 4:
            h = Counter(t.hour for t in ts).most_common(1)[0]
            lines.append(t("留下的照片最多来自 {n}:00–{m}:00（{k} 张）。", n=h[0], m=h[0] + 1, k=h[1]))
        sec.append(dict(title=t("时间"), lines=lines))

    # 5. 连拍习惯
    groups: dict[int, list] = {}
    for p in picks:
        groups.setdefault(p["group"], []).append(p["id"])
    multi = [g for g in groups.values() if len(g) > 1]
    if multi:
        order = {i: t.isoformat() if t else "" for i, t in times.items()}
        last = sum(1 for g in multi if max(g, key=lambda i: (order[i], i)) in sel)
        first = sum(1 for g in multi if min(g, key=lambda i: (order[i], i)) in sel)
        lines = [t("{n} 个场景拍了不止一张，平均每个场景 {m} 张。", n=len(multi), m=f"{np.mean([len(g) for g in multi]):.1f}")]
        if last + first >= 4:
            lines.append(t("这些场景里，你留下了最后一张的有 {last} 个，留下第一张的有 {first} 个。", last=last, first=first))
        sec.append(dict(title=t("连拍习惯"), lines=lines))
    return dict(sections=sec, n=n, kept=k)
