"""迁移向导：老用户把「原片文件夹」和「成片文件夹」各指一次，就能从过去的选片和调色里学到偏好，
不用从零开始做题。

只分析这两个文件夹（从不扫描整个图库）；原图只读；学到的东西只写进当前档案。
步骤：扫描 → 分析画面 → 按拍摄时间配对「哪些原片进了成片」→ 训练选片偏好 →（可选）学「本色」偏好。
"""
from __future__ import annotations

import time
from contextlib import closing

import numpy as np

from .i18n import source, t
from .catalog import Catalog, id_scope
from .importer import _embedder, check_folder
from .jobs import Cancelled, Job
from .scan import scan

MIN_KEPT = 30          # 至少要有这么多张「留下的」才训练


class MigrateJob(Job):
    def __init__(self, app, cards: str, finals: str, learn_color: bool = True):
        from .server import job_app
        self.app = job_app(app)
        self.app.profile.require_writable()
        self.cards, self.finals = check_folder(cards), check_folder(finals)
        a, b = self.cards.resolve(), self.finals.resolve()
        if a == b or a in b.parents or b in a.parents:
            raise ValueError(t("原片文件夹和成片文件夹不能相同，也不能一个包含另一个"))
        self.learn_color = learn_color
        self.tag = f"迁移:{self.cards}"
        self.state = dict(stage=source("排队中"), done=0, total=0, error=None, result=None, started=time.time())
        super().__init__()

    def _run(self):
        cfg, quiet = self.app.cfg, (lambda *a, **k: None)
        try:
            if not cfg.model:
                raise ValueError(t("还没有配置图像分析模型，无法学习选片偏好"))
            card_ids, final_ids = [], []
            scope = dict(card_ids=card_ids, final_ids=final_ids)
            with closing(Catalog(cfg.catalog)) as cat:
                self.tick(stage=source("读取原片"), done=0, total=0)
                scan(cat, self.cards, "card", tag_of=lambda p: self.tag, log=quiet, readable_ids=card_ids,
                     progress=lambda d, t: self.tick(done=d, total=t))
                self.tick(stage=source("读取成片"), done=0, total=0)
                scan(cat, self.finals, "final", tag_of=lambda p: f"迁移成片:{self.finals}", log=quiet,
                     readable_ids=final_ids, progress=lambda d, t: self.tick(done=d, total=t))
                res = dict(cards=len(card_ids), finals=len(final_ids))
                if not card_ids or not final_ids:
                    raise ValueError(t("{kind}文件夹里没有找到可读取的照片（支持 JPG / HEIC / 常见 RAW）", kind=t("原片") if not card_ids else t("成片")))
                self.tick(stage=source("分析画面"), done=0, total=0)
                from .embed import extract
                where, args = id_scope("s.id", card_ids + final_ids)
                extract(cat, _embedder(cfg), where, args, log=quiet,
                        progress=lambda d, t: self.tick(done=d, total=t))
                self.tick(stage=source("配对原片和成片"), done=0, total=0)
                from .history import pair
                res["matched"] = pair(cat, log=quiet, **scope)["paired_cards"]
                self.tick(stage=source("学习选片偏好"))
                self._learn_head(cat, res, scope)
            self.state.update(head=res["head"])       # 之后再取消，学好的选片偏好也已经生效，要告诉用户

            if self.learn_color and res["matched"]:
                self.tick(stage=source("学习「本色」偏好（较慢）"), done=0, total=0)
                from .benshe_learn import scene_run
                try:
                    with closing(Catalog(cfg.catalog)) as cat:
                        s = scene_run(cat, cfg, n=300, profile=self.app.profile, slot=self.app.active_slot(),
                                      render_n=10, log=quiet,
                                      progress=lambda m="", *a: self._count(m), **scope)
                    if s["saved"]:
                        res["color"] = t("学好了「本色」偏好：{n} 的检验照片比默认「本色」更接近你的成片。", n=f"{s['真实渲染更接近比例']:.0%}")
                    else:
                        res["color"] = t("试着学了「本色」偏好，但检验下来没有比默认「本色」更接近你的成片，所以先不启用。")
                    self.app.clear_base_cache()
                except ValueError as e:
                    res["color"] = str(e)
            elif self.learn_color:
                res["color"] = t("没有配对，先不学习「本色」偏好。")
            self.app.profile.log("migrate", cards=str(self.cards), finals=str(self.finals),
                                 kept=res["kept"], matched=res["matched"])
            self.state.update(stage=source("完成"), result=res)
        except Cancelled:
            self.state.update(stage=source("已取消"))
        except Exception as e:
            from . import feedback
            feedback.note(e, "migrate")
            self.state.update(stage=source("出错"), error=str(e))

    def _learn_head(self, cat, res, scope):
        from .evaluate import load_dataset
        from .prefs import Head
        rows, parts, y, gid = load_dataset(cat, **scope)
        res["kept"] = int(y.sum())
        if res["kept"] < MIN_KEPT:
            res["head"] = (t("只找到 {n} 张可用于学习的已配对原片，少于 {MIN_KEPT} 张，先不训练选片偏好。请确认成片是从这些原片导出的（拍摄时间要一致）。", n=res['kept'], MIN_KEPT=MIN_KEPT))
            return
        # 最后 20% 的拍摄日留出来检验，新偏好不如旧的就不启用。
        days = sorted({r["day"] for r in rows})
        cut = days[int(len(days) * 0.8)] if len(days) >= 5 else None
        train = np.flatnonzero([cut is None or r["day"] < cut for r in rows])
        test = np.flatnonzero([cut is not None and r["day"] >= cut for r in rows])
        h = Head().fit(parts, y, gid, sample=train)
        score = _group_top1(h, parts, y, gid, test) if len(test) else None
        h = Head().fit(parts, y, gid, sample=np.arange(len(rows)))
        h.meta["migrated_from"] = str(self.cards)
        self.app.profile.save_head(h, score)
        res["head"] = (t("用 {n} 张原片（其中 {m} 张进了成片）学好了你的选片偏好", n=len(rows), m=res['kept'])
                       + (t("；在最近几天的照片上，每组第一名猜中 {score}", score=f"{score:.0%}") if score is not None else "") + t("。"))

    def _count(self, msg):
        m = str(msg).strip()
        if "/" in m and m.split("/")[0].isdigit():
            d, t = m.split("/")
            self.tick(done=int(d), total=int(t))


def _group_top1(h, parts, y, gid, idx) -> float | None:
    s = h.score(parts)
    hits = tot = 0
    for g in np.unique(gid[idx]):
        m = idx[gid[idx] == g]
        if len(m) < 2 or y[m].sum() == 0:
            continue
        tot += 1
        hits += int(y[m[np.argmax(s[m])]] == 1)
    return hits / tot if tot else None
