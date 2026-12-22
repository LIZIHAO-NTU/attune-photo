"""在历史数据上评测「选片排序」：只看排名前多少张，能覆盖你最终留下的照片？

评测方式：按存储卡分组做留一法（用其他卡训练，在这张卡上测试），模拟「用过去学到的偏好处理新的一次拍摄」。
"""
from __future__ import annotations

import json
from collections import defaultdict

import numpy as np

from .catalog import Catalog
from .group import scene_groups
from .history import labels
from .prefs import Head, assemble


def load_dataset(cat: Catalog, *, card_ids=None, final_ids=None):
    rows = labels(cat, card_ids=card_ids, final_ids=final_ids)
    have = {r[0] for r in cat.db.execute("SELECT id FROM features WHERE length(emb) > 2")}
    rows = [r for r in rows if r["id"] in have]
    if not rows:
        return rows, None, np.empty(0, dtype=int), np.empty(0, dtype=np.int64)
    rows.sort(key=lambda r: (r["time"], r["subsec"], r["stem"]))
    ids = [r["id"] for r in rows]
    E, tech_json = cat.features(ids)
    tech = [json.loads(t) for t in tech_json]
    gid = np.zeros(len(rows), np.int64)
    off = 0
    by_day = defaultdict(list)
    for i, r in enumerate(rows):
        by_day[r["day"]].append(i)
    for day, idx in by_day.items():
        g = scene_groups([rows[i]["time"] for i in idx], E[idx])
        gid[idx] = g + off
        off = gid[idx].max() + 1
    parts = assemble(E, tech, gid, [r["time"] for r in rows])
    y = np.array([r["kept"] for r in rows])
    return rows, parts, y, gid


# ---------------------------------------------------------------- 指标

def review_fraction(score, y, recall=0.95):
    """按分数从高到低看，至少要看多大比例的照片才能覆盖 recall 比例的「留下」。"""
    if y.sum() == 0:
        return np.nan
    order = np.argsort(-score, kind="stable")
    hits = np.cumsum(y[order])
    k = int(np.searchsorted(hits, np.ceil(recall * y.sum()))) + 1
    return k / len(y)


def auc(score, y):
    pos, neg = score[y == 1], score[y == 0]
    if len(pos) == 0 or len(neg) == 0:
        return np.nan
    # 分数并列的取平均名次（算猜对一半），不然并列会全算成猜错
    _, inv, n = np.unique(np.concatenate([pos, neg]), return_inverse=True, return_counts=True)
    r = (np.cumsum(n) - (n - 1) / 2)[inv]
    return (r[: len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg))


def group_top1(score, y, gid):
    """在「有留下、且不止一张」的组里，排第一的那张是不是你留下的。返回 (命中率, 随机基线)。"""
    hit, base, n = 0.0, 0.0, 0
    for g in np.unique(gid):
        m = np.flatnonzero(gid == g)
        if len(m) < 2 or y[m].sum() == 0 or y[m].sum() == len(m):
            continue
        hit += y[m[np.argmax(score[m])]]
        base += y[m].mean()
        n += 1
    return (hit / n if n else np.nan), (base / n if n else np.nan), n


def per_day(score, y, days, fn):
    vals, w = [], []
    for d in np.unique(days):
        m = days == d
        v = fn(score[m], y[m])
        if np.isfinite(v):
            vals.append(v)
            w.append(m.sum())
    return float(np.average(vals, weights=w)) if vals else np.nan


# ---------------------------------------------------------------- 模型

MODELS = {
    "随机": None,
    "冷启动（无个人数据）": "cold",
    "只用技术指标": dict(use=("T", "R")),
    "个人偏好（图像特征）": dict(use=("E",)),
    "个人偏好（完整）": dict(use=("E", "T", "R")),
    "只用拍摄行为": dict(use=("B",)),
    "个人偏好（完整+拍摄行为）": dict(use=("E", "T", "R", "B")),
}


def _score(name, spec, parts, y, gid, train, test, rng):
    if spec is None:
        return rng.random(test.sum())
    if spec == "cold":   # 和 cull.py 里没有个人偏好时的排序一致
        from .cull import cold_score
        return cold_score(parts)[test]
    h = Head(use=spec["use"]).fit(parts, y, gid, sample=np.flatnonzero(train))
    sub = {k: v[test] for k, v in parts.items()}
    return h.score(sub)


def run(cat: Catalog, cfg, out=None, log=print):
    rows, parts, y, gid = load_dataset(cat)
    tags = np.array([r["tag"] for r in rows])
    days = np.array([r["day"] for r in rows])
    log(f"dataset: {len(y)} shots on curated days, kept {y.sum()} ({y.mean():.1%}), "
        f"{len(np.unique(days))} days, {len(np.unique(gid))} scene groups, cards {len(np.unique(tags))}")
    rng = np.random.default_rng(0)
    results = defaultdict(lambda: defaultdict(list))
    for tag in np.unique(tags):
        test = tags == tag
        train = ~test
        if y[test].sum() < 5:
            continue
        for name, spec in MODELS.items():
            s = _score(name, spec, parts, y, gid, train, test, rng)
            yt, gt, dt = y[test], gid[test], days[test]
            top1, base, ng = group_top1(s, yt, gt)
            results[name]["卡"].append(tag)
            results[name]["n"].append(int(test.sum()))
            results[name]["AUC"].append(auc(s, yt))
            results[name]["每天看前X%覆盖95%"].append(per_day(s, yt, dt, review_fraction))
            results[name]["每天看前X%覆盖80%"].append(per_day(s, yt, dt, lambda a, b: review_fraction(a, b, .8)))
            results[name]["组内第一命中"].append(top1)
            results[name]["组内随机基线"].append(base)
            results[name]["组数"].append(ng)
    summary = {}
    for name, r in results.items():
        w = np.array(r["n"], float)
        summary[name] = {k: float(np.nansum(np.array(v, float) * w) / w[np.isfinite(np.array(v, float))].sum())
                         for k, v in r.items() if k not in ("卡", "n", "组数")}
        summary[name]["组数"] = int(np.sum(r["组数"]))
    for name, s in summary.items():
        log(f"{name:14s} " + "  ".join(f"{k}={v:.3f}" if isinstance(v, float) else f"{k}={v}" for k, v in s.items()))
    res = dict(dataset=dict(n=int(len(y)), kept=int(y.sum()), days=int(len(np.unique(days))),
                            groups=int(len(np.unique(gid)))),
               summary=summary, per_card={k: {kk: list(map(lambda x: x if isinstance(x, str) else float(x), vv))
                                               for kk, vv in v.items()} for k, v in results.items()})
    path = out or (cfg.reports / "evaluate.json")
    # 用户指定的路径只允许新建，避免计算期间出现同名原片。
    with open(path, "x" if out else "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    log(f"saved {path}")
    return res


def learning_curve(cat: Catalog, cfg, sizes=(5, 10, 20, 40, 80, 160, 320), reps=5, log=print):
    """模拟新用户：只回答 N 道「这组里你选哪张」，模型能学到多少？在最新一张卡上测试。"""
    rows, parts, y, gid = load_dataset(cat)
    tags = np.array([r["tag"] for r in rows])
    order = sorted(np.unique(tags), key=lambda t: max(r["time"] for r in rows if r["tag"] == t))
    test = tags == order[-1]
    train_idx = np.flatnonzero(~test)
    # 可作为「题目」的组：不止一张、并且有留下也有淘汰
    cand = [g for g in np.unique(gid[train_idx])
            if (m := gid == g).sum() > 1 and 0 < y[m].sum() < m.sum()]
    rng = np.random.default_rng(1)
    sub = {k: v[test] for k, v in parts.items()}
    out = {}
    for n in sizes:
        vals = []
        for _ in range(reps):
            pick = rng.choice(cand, size=min(n, len(cand)), replace=False)
            sample = np.flatnonzero(np.isin(gid, pick))
            h = Head().fit(parts, y, gid, sample=sample, pointwise=0.2)
            s = h.score(sub)
            vals.append(group_top1(s, y[test], gid[test])[0])
        out[n] = float(np.mean(vals))
        log(f"  {n:4d} 道题 -> 组内第一命中 {out[n]:.3f}")
    full = Head().fit(parts, y, gid, sample=train_idx)
    top1, base, _ = group_top1(full.score(sub), y[test], gid[test])
    out["全部历史"] = float(top1)
    out["随机基线"] = float(base)
    log(f"  全部历史 -> {top1:.3f}   随机 -> {base:.3f}")
    with open(cfg.reports / "learning_curve.json", "w", encoding="utf-8") as f:
        json.dump(dict(test_card=order[-1], curve=out), f, ensure_ascii=False, indent=2)
    return out
