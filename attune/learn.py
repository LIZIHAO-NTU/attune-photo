"""使用中学习：把界面里的增删（反馈事件）并进训练数据，重新训练偏好头。

- 最近一次操作为准：同一张照片先加后删，就按「删」算。
- 新的偏好头要在「最近的反馈」上不比旧的差，才会启用（防止越学越偏）。
- 训练只用缓存好的图像特征，几秒完成，不重新读照片。
"""
from __future__ import annotations

import json
from contextlib import closing

import numpy as np

from .i18n import t
from .catalog import Catalog, id_scope
from .evaluate import auc, load_dataset
from .group import scene_groups
from .prefs import Head, assemble

POS = {"add", "keep", "pick_in_group"}
NEG = {"remove", "unselect", "reject"}
EVENT_WEIGHT = 3   # 用户亲手的增删比历史推断的标签更可信


def event_labels(events: list[dict]) -> dict[int, tuple[int, int]]:
    """shot -> (label, 时间顺序号)。"""
    out = {}
    for k, e in enumerate(events):
        if "shot" not in e:
            continue
        if e["kind"] in POS:
            out[int(e["shot"])] = (1, k)
        elif e["kind"] in NEG:
            out[int(e["shot"])] = (0, k)
    return out


def update_from_events(app) -> str:
    return learning_result(app)["message"]


def learning_result(app):
    result = {"updated": False}
    result["message"] = _update(app, result)
    return result


def _update(app, result):
    prof = app.profile
    if not prof.require_writable().get("learning", True):
        return t("学习已关闭（可以在设置里打开）。")
    ev = event_labels(prof.read_events())
    if len(ev) < 5:
        return t("目前只有 {n} 条增删记录，再多选几张再更新会更准。", n=len(ev))
    # 用独立连接读取同一份快照，历史照片分组期间界面仍能访问目录库。
    with closing(Catalog(app.cfg.catalog)) as cat:
        cat.db.execute("BEGIN")
        where, args = id_scope("id", ev)
        have = {r[0] for r in cat.db.execute(f"SELECT id FROM features WHERE length(emb)>2 AND {where}", args)}
        ev = {sid: vote for sid, vote in ev.items() if sid in have}
        if len(ev) < 5:
            return t("已分析的照片只有 {n} 条增删记录，再多选几张再更新会更准。", n=len(ev))
        try:
            rows, parts, y, gid = load_dataset(cat)     # 有历史选片数据时一起用
        except Exception:
            rows, parts, y, gid = [], None, np.zeros(0, int), np.zeros(0, int)
        hist_ids = {r["id"]: i for i, r in enumerate(rows)}
        extra = [sid for sid in ev if sid not in hist_ids]
        if extra:
            shots = {r["id"]: r for r in cat.shots(f"id IN ({','.join(map(str, extra))})")}
            extra = [s for s in extra if s in shots]
            extra.sort(key=lambda s: shots[s]["shot_time"] or "")
            E, tj = cat.features(extra)
            g = scene_groups([shots[s]["shot_time"] or "" for s in extra], E) + (gid.max() + 1 if len(gid) else 0)
            p2 = assemble(E, [json.loads(t) for t in tj], g, [shots[s]["shot_time"] or "" for s in extra])
            parts = p2 if parts is None else {k: np.concatenate([parts[k], p2[k]]) for k in parts}
            y = np.concatenate([y, np.zeros(len(extra), int)])
            gid = np.concatenate([gid, g])
            for s in extra:
                hist_ids[s] = len(hist_ids)
    y = y.copy()
    order = sorted(ev.items(), key=lambda kv: kv[1][1])
    for sid, (lab, _) in order:
        y[hist_ids[sid]] = lab
    # 留出最近 20% 的反馈做检验
    recent = [hist_ids[s] for s, _ in order[-max(2, len(order) // 5):]]
    train = np.setdiff1d(np.arange(len(y)), recent)
    ev_rows = np.array([hist_ids[s] for s, _ in order[: -len(recent)]], int)
    sample = np.concatenate([train] + [ev_rows] * (EVENT_WEIGHT - 1))
    new = Head().fit(parts, y, gid, sample=sample)
    sub = {k: v[recent] for k, v in parts.items()}
    yr = y[recent]
    new_s = auc(new.score(sub), yr)
    # 最终版本用全部数据训练
    final = Head().fit(parts, y, gid, sample=np.concatenate([np.arange(len(y))] + [np.array([hist_ids[s] for s, _ in order])] * (EVENT_WEIGHT - 1)))
    score = None if np.isnan(new_s) else float(new_s)
    # 训练期间可能有其他任务启用了新模型。用提交时的当前模型做同一批留出样本的比较。
    with prof.lock:
        old = prof.current_head()
        old_s = auc(old.score(sub), yr) if old is not None else float("nan")
        if old is not None and not np.isnan(old_s) and not np.isnan(new_s) and new_s + 1e-9 < old_s:
            prof.save_head(final, score, activate=False)
            return t("新学到的偏好在你最近的 {n} 次操作上不如旧版本（{new_s} < {old_s}），暂不启用，旧版本继续生效。", n=len(recent), new_s=f"{new_s:.2f}", old_s=f"{old_s:.2f}")
        prof.save_head(final, score, activate=True)
    result["updated"] = True
    if np.isnan(new_s):
        return (t("已用 {n} 条增删记录更新偏好。（最近几次操作都是同一类——全是加或全是删——暂时没法检验新版本是否更准，等你加和删都有了再看。）", n=len(ev)))
    return (t("已用 {n} 条增删记录更新偏好。在最近的 {m} 次操作上，新版本把你想要的排在不想要的前面的比例是 {new_s}", n=len(ev), m=len(recent), new_s=f"{new_s:.0%}")
            + (t("（旧版本 {old_s}）", old_s=f"{old_s:.0%}") if not np.isnan(old_s) else "") + t("。"))
