"""使用中学习：把界面里的增删（反馈事件）并进训练数据，重新训练偏好头。

- 最近一次操作为准：同一张照片先加后删，就按「删」算。
- 导出过的项目里，最后选了哪些、同组没选哪些也算数，但分量比亲手增删轻。
- 新的偏好头要在「旧的没学过的操作」上明显更准才会启用；数据不够检验就继续用旧的。
- 训练只用缓存好的图像特征，几秒完成，不重新读照片。
"""
from __future__ import annotations

import json
from contextlib import closing

import numpy as np

from .i18n import source, t
from .catalog import Catalog, id_scope
from .cull import cold_score
from .evaluate import auc, load_dataset
from .group import scene_groups
from .jobs import Job
from .prefs import Head, assemble

POS = {"add", "keep", "pick_in_group"}
NEG = {"remove", "unselect", "reject"}
EVENT_WEIGHT = 3   # 用户亲手的增删比历史推断的标签更可信
MIN_CHECK = 12     # 至少这么多次新的增删才检验
MIN_EACH = 3       # 加和删各至少这么多次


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


def export_labels(projects, events) -> dict[int, int]:
    """导出过的项目：选中的算「留下」，同组没选的算「没选」。整组都没选的不算，可能只是没翻到。"""
    exported = {e.get("project") for e in events if e.get("kind") == "export"}
    out = {}
    for rec in projects.all():
        if rec["id"] not in exported or rec.get("auto_cull") is False:
            continue
        sel = set(rec.get("selected") or [])
        picks = [(p["id"], p["group"]) for p in rec.get("picks") or []]
        groups = {g for i, g in picks if i in sel}
        for i, g in picks:
            if g in groups:
                out[i] = max(out.get(i, 0), int(i in sel))      # 在任何一个项目里选过，就算留下
    return out


def surely_better(new, old, y, rounds: int = 400) -> bool:
    """两种偏好给同一批照片打的分，哪个更符合用户的选择。样本少时差距可能是碰巧，
    所以反复抽样，95% 的情况都是新的更好才算数。"""
    if not auc(new, y) > auc(old, y):
        return False
    rng = np.random.default_rng(0)
    pos, neg = np.flatnonzero(y == 1), np.flatnonzero(y == 0)
    wins = 0
    for _ in range(rounds):
        i = np.concatenate([rng.choice(pos, len(pos)), rng.choice(neg, len(neg))])
        wins += auc(new[i], y[i]) > auc(old[i], y[i])
    return wins >= rounds * 0.95


def _update(app, result):
    prof = app.profile
    if not prof.require_writable().get("learning", True):
        return t("学习已关闭（可以在「设置」里打开）。")
    events = prof.read_events()
    ev = event_labels(events)
    if len(ev) < 5:
        return t("目前只有 {n} 条增删记录，再多选几张再更新会更准。", n=len(ev))
    exported = export_labels(app.projects, events)
    # 用独立连接读取同一份快照，历史照片分组期间界面仍能访问目录库。
    with closing(Catalog(app.cfg.catalog)) as cat:
        cat.db.execute("BEGIN")
        have = set()
        for part in _chunks([*{*ev, *exported}]):
            where, args = id_scope("id", part)
            have |= {r[0] for r in cat.db.execute(f"SELECT id FROM features WHERE length(emb)>2 AND {where}", args)}
        ev = {sid: vote for sid, vote in ev.items() if sid in have}
        if len(ev) < 5:
            return t("已分析的照片只有 {n} 条增删记录，再多选几张再更新会更准。", n=len(ev))
        try:
            rows, parts, y, gid = load_dataset(cat)     # 有历史选片数据时一起用
        except Exception:
            rows, parts, y, gid = [], None, np.zeros(0, int), np.zeros(0, int)
        at = {r["id"]: i for i, r in enumerate(rows)}
        extra = [sid for sid in {*ev, *exported} if sid in have and sid not in at]
        shots = {}
        for part in _chunks(extra):
            shots.update({r["id"]: r for r in cat.shots(f"id IN ({','.join(map(str, part))})")})
        extra = sorted((s for s in extra if s in shots), key=lambda s: (shots[s]["shot_time"] or "", s))
        if extra:
            E, tj = cat.features(extra)
            times = [shots[s]["shot_time"] or "" for s in extra]
            g = scene_groups(times, E) + (gid.max() + 1 if len(gid) else 0)
            p2 = assemble(E, [json.loads(j) for j in tj], g, times)
            parts = p2 if parts is None else {k: np.concatenate([parts[k], p2[k]]) for k in parts}
            y = np.concatenate([y, np.zeros(len(extra), int)])
            gid = np.concatenate([gid, g])
            for s in extra:
                at[s] = len(at)
    y = y.copy()
    for sid, lab in exported.items():
        if sid in at:
            y[at[sid]] = lab
    ev = {sid: vote for sid, vote in ev.items() if sid in at}
    for sid, (lab, _) in ev.items():                  # 亲手的增删最可信，盖过其他来源
        y[at[sid]] = lab
    hand = np.array([at[s] for s in ev], int)

    old = prof.current_head()
    # 只用现在的偏好没学过的操作来比：它学过的那些对它有利，比不出真实差别
    since = (old.meta.get("trained") or "") if old is not None else ""
    test = np.array([at[s] for s, (_, k) in ev.items() if str(events[k].get("t") or "") >= since], int)
    if len(test) < MIN_CHECK or min(np.sum(y[test] == 1), np.sum(y[test] == 0)) < MIN_EACH:
        return t("新的增删记录还不够检验偏好有没有变准，先继续用现在的。")

    def fit(rows_in):
        mine = hand[np.isin(hand, rows_in)]
        return Head().fit(parts, y, gid, sample=np.concatenate([rows_in] + [mine] * (EVENT_WEIGHT - 1)))

    # 轮流拿出几组照片不学，看新偏好猜得准不准；同一组的照片一起拿出来，免得相似的照片泄题
    every = np.arange(len(y))
    groups = np.unique(gid[test])
    fold = dict(zip(groups, np.random.default_rng(0).permutation(len(groups)) % 5))
    which = np.array([fold[g] for g in gid[test]])
    new_s = np.zeros(len(test))
    for k in np.unique(which):
        m = which == k
        h = fit(every[~np.isin(gid, gid[test][m])])
        new_s[m] = _standard(h, parts, test[m])
    sub = {k: v[test] for k, v in parts.items()}
    old_s = old.score(sub) if old is not None else cold_score(sub)
    a, b = auc(new_s, y[test]), auc(old_s, y[test])
    if not surely_better(new_s, old_s, y[test]):
        return t("新学到的偏好在你最近的 {n} 次操作上没有明显更准（{new_s}，现在的 {old_s}），继续用现在的。",
                 n=len(test), new_s=f"{a:.0%}", old_s=f"{b:.0%}")
    final = fit(every)
    with prof.lock:
        now = prof.current_head()
        if (now.meta if now else None) != (old.meta if old else None):      # 期间换过偏好：这次的比较作废
            return t("新的增删记录还不够检验偏好有没有变准，先继续用现在的。")
        prof.save_head(final, float(a), activate=True)
    result["updated"] = True
    return t("选片偏好已更新：在你最近的 {n} 次操作上，猜中你想要哪张的比例从 {old_s} 提高到 {new_s}。",
             n=len(test), new_s=f"{a:.0%}", old_s=f"{b:.0%}")


def _chunks(ids, n: int = 900):
    return [ids[i:i + n] for i in range(0, len(ids), n)]


def _standard(h, parts, rows):
    """不同轮次的模型打分尺度不一样，换成「超过多少比例的照片」才能放在一起比。"""
    ref = np.sort(h.score(parts))
    return np.searchsorted(ref, h.score({k: v[rows] for k, v in parts.items()})) / len(ref)


class LearnJob(Job):
    """导出以后自动在后台更新选片偏好，几秒钟，不读照片。"""

    def __init__(self, app):
        from .server import job_app
        self.app = job_app(app)
        self.state = dict(stage=source("学习选片偏好"), done=0, total=0, error=None, updated=False)
        super().__init__()

    def _run(self):
        try:
            r = learning_result(self.app)
            self.state.update(stage=source("完成"), updated=r["updated"])
        except Exception as e:
            from . import feedback
            feedback.note(e, "learn")
            self.state.update(stage=source("出错"), error=str(e))
