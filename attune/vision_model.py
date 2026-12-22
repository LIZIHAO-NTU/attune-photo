"""画面分析模型（选片的核心）：点了才下载，下载后给已经导入、但当时没法自动推荐的项目补上推荐。

模型是谷歌官方 SigLIP so400m-patch14-384（Apache-2.0）的图像部分，用 tools/export_siglip.py 导出后
做了 int8 量化（约 428 MB）。2026-12-22 在开发者的 48 张照片上和半精度版（817 MB）比：同一张照片两版特征的
相似度中位 0.991，「最像的那张」94% 一致；CPU 上快一倍（0.63 秒 / 张，对 1.27 秒）。所以用 int8 版。
"""
from __future__ import annotations

import time
from contextlib import closing
from pathlib import Path

from .download import Cancelled, fetch_file
from .jobs import Job

FILE = Path("models") / "siglip.onnx"            # 安装版启动时就到这里找（见 packaging/windows/launcher.py）
URL = "https://github.com/LIZIHAO-NTU/attune-photo/releases/download/models-1/siglip-so400m-384-int8.onnx"
SHA256 = "32cdc505aade3ce5e078c55e1b0c96028273a7f5f8e197be0be83a8dd15557d8"
SIZE = 448182243


def path(data: Path) -> Path:
    return Path(data) / FILE


def ready(cfg) -> bool:
    return bool(cfg.model and Path(cfg.model).is_file())


def download(data: Path, progress=None, cancel=None, fetch=None) -> Path:
    return fetch_file(URL, path(data), SIZE, SHA256, progress, cancel, fetch)


def waiting(app) -> list[dict]:
    """当时没有模型、所以没有自动推荐的项目（只看当前使用者的）。"""
    out = []
    for rec in app.projects.all():
        if rec.get("auto_cull") is False and rec.get("profile", app.profile.name) == app.profile.name:
            out.append(rec)
    return out


def use(app, model: Path) -> None:
    """换上新模型：以后的导入都用它。"""
    app.cfg.model = Path(model)
    from . import importer
    with importer._emb_lock:
        importer._emb_cache.clear()


class VisionJob(Job):
    """download=True：先下载再分析；False：模型已经有了，只分析还没推荐的项目。"""

    def __init__(self, app, download: bool):
        from .i18n import source
        from .server import job_app
        self.app, self.download, self.cancelled = job_app(app), download, False
        self.state = dict(stage=source("排队中"), done=0, total=1, eta=None, error=None, kind="vision",
                          projects=0, started=time.time())
        super().__init__()

    def cancel(self):
        self.cancelled = True

    def _tick(self, done, total):
        st = self.state
        el = time.time() - st["t0"]
        st.update(done=done, total=total, eta=round(el / done * (total - done), 1) if done and el > 0.5 else None)

    def _run(self):
        from .i18n import source, t
        try:
            self.fetching = self.download
            if self.download:
                self.state.update(stage=source("下载中"), t0=time.time())
                use(self.app, download(self.app.cfg.data, self._tick, lambda: self.cancelled))
            self.fetching = False
            self._analyze()
            self.state["stage"] = source("完成")
        except Cancelled:
            self.state["stage"] = source("已取消")
        except Exception as e:
            from .feedback import note
            note(e, "vision")
            self.state["stage"] = source("出错")
            self.state["error"] = (t("模型没有下载成功，请检查网络后再试。") if self.fetching
                                   else t("分析照片时出错了。")) + f"（{type(e).__name__}）"

    def _analyze(self):
        """给这些项目的照片提取画面特征，再按新特征重新分组和推荐。你已经手动选上的照片保留。"""
        import json
        from .catalog import Catalog
        from .cull import Pick
        from .embed import extract
        from .i18n import source
        from .importer import _embedder
        recs = waiting(self.app)
        ids = sorted({i for r in recs for i in r["shots"]})
        self.state.update(stage=source("分析画面"), done=0, total=max(len(ids), 1), eta=None, t0=time.time())
        where, args = "s.id IN (SELECT value FROM json_each(?))", (json.dumps(ids),)
        if ids:
            with closing(Catalog(self.app.cfg.catalog)) as cat, cat.db:
                cat.db.execute(f"DELETE FROM features WHERE length(emb)<=2 AND id IN "
                               f"(SELECT s.id FROM shots s WHERE {where})", args)
                cat.commit()

                def tick(d, total):
                    if self.cancelled:
                        raise Cancelled()
                    self._tick(d, max(total, 1))
                extract(cat, _embedder(self.app.cfg), where, args, log=lambda *a: None, progress=tick)
        with self.app.cat.lock:
            good = {r[0] for r in self.app.cat.db.execute(
                f"SELECT s.id FROM shots s JOIN features f ON f.id=s.id AND length(f.emb)>2 WHERE {where}", args)}
        self.state.update(stage=source("自动选片"))
        for rec in recs:
            valid = [i for i in rec["shots"] if i in good]
            bad = [i for i in rec["shots"] if i not in good]
            if not valid:                         # 一张都读不出来（比如移动硬盘没插）：先不动，下次再试
                continue

            def start(p):
                p["auto_cull"] = True
                if not p.get("selected"):          # 一张都还没选：按推荐选上；选过的保留你的选择
                    p.pop("selected", None)
            rec = self.app.projects.update(rec["id"], start)
            self.app.compute(dict(rec, shots=valid))

            def keep_bad(p):
                # 读不出来的照片不参加推荐，但留在项目里，单独一组
                g = 1 + max((x["group"] for x in p.get("picks", [])), default=-1)
                have = {x["id"] for x in p.get("picks", [])}
                p["picks"] = p.get("picks", []) + [Pick(i, g, 0.0, "rest", []).__dict__ for i in bad if i not in have]
                p.setdefault("selected", [])
            self.app.projects.update(rec["id"], keep_bad)
        self.state["projects"] = sum(1 for r in recs if r["id"] not in {x["id"] for x in waiting(self.app)})
