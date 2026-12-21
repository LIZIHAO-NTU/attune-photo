"""迁移向导：老用户把「原片文件夹」和「成片文件夹」各指一次，就能从过去的选片和调色里学到偏好，
不用从零开始做题。

只分析这两个文件夹（从不扫描整个图库）；原图只读；学到的东西只写进当前档案。
步骤：扫描 → 分析画面 → 按拍摄时间配对「哪些原片进了成片」→ 训练选片偏好 →（可选）学「本色」偏好。
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

import numpy as np

from .catalog import Catalog
from .importer import _embedder, check_folder
from .scan import scan

MIN_KEPT = 30          # 至少要有这么多张「留下的」才训练


from .importer import folder_where as _folder_where


class MigrateJob:
    def __init__(self, app, cards: str, finals: str, learn_color: bool = True):
        self.app = app
        self.cards, self.finals = check_folder(cards), check_folder(finals)
        a, b = self.cards.resolve(), self.finals.resolve()
        if a == b or a in b.parents or b in a.parents:
            raise ValueError("原片文件夹和成片文件夹不能相同，也不能一个包含另一个")
        if app.profile.settings.get("read_only"):
            raise ValueError("这是只读的参考档案：请先切换到你自己的档案")
        self.learn_color = learn_color
        self.tag = f"迁移:{self.cards}"
        self.state = dict(stage="排队中", done=0, total=0, error=None, result=None, started=time.time())
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self.thread.start()
        return self

    def _run(self):
        cfg, quiet = self.app.cfg, (lambda *a, **k: None)
        try:
            if not cfg.model:
                raise ValueError("还没有配置图像分析模型，无法学习选片偏好")
            cat = Catalog(cfg.catalog)
            self.state.update(stage="读取原片")
            scan(cat, self.cards, "card", tag_of=lambda p: self.tag, log=quiet)
            self.state.update(stage="读取成片")
            scan(cat, self.finals, "final", tag_of=lambda p: f"迁移成片:{self.finals}", log=quiet)
            wc, ac = _folder_where(self.cards)
            wf, af = _folder_where(self.finals)
            self.state.update(stage="分析画面")
            from .embed import extract
            extract(cat, _embedder(cfg), f"({wc} OR {wf})", ac + af, log=quiet,
                    progress=lambda d, t: self.state.update(done=d, total=t))
            self.state.update(stage="配对原片和成片", done=0, total=0)
            from .history import pair
            pair(cat, log=quiet)
            res = dict(cards=cat.db.execute(f"SELECT count(*) FROM shots s WHERE {wc}", ac).fetchone()[0],
                       finals=cat.db.execute(f"SELECT count(*) FROM shots s WHERE {wf}", af).fetchone()[0])
            if not res["cards"] or not res["finals"]:
                raise ValueError(("原片" if not res["cards"] else "成片") + "文件夹里没有找到照片（支持 JPG / HEIC / 常见 RAW）")
            res["matched"] = cat.db.execute(
                f"SELECT count(DISTINCT p.card_id) FROM pairs p JOIN shots s ON s.id=p.card_id WHERE {wc}", ac).fetchone()[0]

            self.state.update(stage="学习选片偏好")
            from .evaluate import load_dataset
            from .prefs import Head
            rows, parts, y, gid = load_dataset(cat)
            in_folder = {r[0] for r in cat.db.execute(f"SELECT id FROM shots s WHERE {wc}", ac)}
            mine = np.array([r["id"] in in_folder for r in rows])      # 按文件夹选，不靠标签
            res["kept"] = int(y[mine].sum()) if mine.any() else 0
            if res["kept"] < MIN_KEPT:
                res["head"] = (f"只找到 {res['kept']} 张进了成片的原片，少于 {MIN_KEPT} 张，先不训练选片偏好。"
                               "请确认成片是从这些原片导出的（拍摄时间要一致）。")
            else:
                # 最后 20% 的拍摄日留出来检验，新偏好不如旧的就不启用
                days = sorted({r["day"] for r, m in zip(rows, mine) if m})
                cut = days[int(len(days) * 0.8)] if len(days) >= 5 else None
                train = np.flatnonzero(mine & np.array([cut is None or r["day"] < cut for r in rows]))
                test = np.flatnonzero(mine & np.array([cut is not None and r["day"] >= cut for r in rows]))
                h = Head().fit(parts, y, gid, sample=train)
                score = _group_top1(h, parts, y, gid, test) if len(test) else None
                h = Head().fit(parts, y, gid, sample=np.flatnonzero(mine))
                h.meta["migrated_from"] = str(self.cards)
                self.app.profile.save_head(h, score)
                res["head"] = (f"用 {int(mine.sum())} 张原片（其中 {res['kept']} 张进了成片）学好了你的选片偏好"
                               + (f"；在最近几天的照片上，每组第一名猜中 {score:.0%}" if score is not None else "") + "。")
            cat.close()

            if self.learn_color:
                self.state.update(stage="学习「本色」偏好（较慢）", done=0, total=0)
                from .benshe_learn import scene_run
                cw, ca = _folder_where(self.cards, "c")
                try:
                    cat2 = Catalog(cfg.catalog)
                    s = scene_run(cat2, cfg, n=300, profile=self.app.profile.name, render_n=10, log=quiet,
                                  card_where=cw, args=ca,
                                  progress=lambda m="", *a: self._count(m))
                    cat2.close()
                    if s["saved"]:
                        res["color"] = f"学好了「本色」偏好：{s['真实渲染更接近比例']:.0%} 的检验照片比默认「本色」更接近你的成片。"
                    else:
                        res["color"] = "试着学了「本色」偏好，但检验下来没有比默认「本色」更接近你的成片，所以先不启用。"
                    self.app._base_cache.clear()
                except ValueError as e:
                    res["color"] = str(e)
            self.app.profile.log("migrate", cards=str(self.cards), finals=str(self.finals),
                                 kept=res["kept"], matched=res["matched"])
            self.state.update(stage="完成", result=res)
        except Exception as e:
            self.state.update(stage="出错", error=str(e))

    def _count(self, msg):
        m = str(msg).strip()
        if "/" in m and m.split("/")[0].isdigit():
            d, t = m.split("/")
            self.state.update(done=int(d), total=int(t))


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
