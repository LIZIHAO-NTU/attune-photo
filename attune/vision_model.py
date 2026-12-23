"""画面分析模型（选片的核心）：点了才下载，下载后给已经导入、但当时没法自动推荐的项目补上推荐。

模型是谷歌官方 SigLIP so400m-patch14-384（Apache-2.0）的图像部分，用 tools/export_siglip.py 导出后
做了 int8 量化（约 428 MB）。2026-12-22 在开发者的 48 张照片上和半精度版（817 MB）比：同一张照片两版特征的
相似度中位 0.991，「最像的那张」94% 一致；CPU 上快一倍（0.63 秒 / 张，对 1.27 秒）。所以用 int8 版。
"""
from __future__ import annotations

import errno
import time
from contextlib import closing
from pathlib import Path

from .download import Cancelled, fetch_file
from .jobs import Job

FILE = "siglip.onnx"            # 放在哪个文件夹见 models.py；安装版启动时也到那里找（见 packaging/windows/launcher.py）
URL = "https://github.com/LIZIHAO-NTU/attune-photo/releases/download/models-1/siglip-so400m-384-int8.onnx"
SHA256 = "32cdc505aade3ce5e078c55e1b0c96028273a7f5f8e197be0be83a8dd15557d8"
SIZE = 448182243


def path(data: Path) -> Path:
    from .models import path as where
    return where(data, "cull")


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


def use(app, model: Path | None) -> None:
    """换上新模型：以后的导入都用它。"""
    app.cfg.model = Path(model) if model else None
    from . import importer
    with importer._emb_lock:
        importer._emb_cache.clear()


def _disk_full(e) -> bool:
    return isinstance(e, OSError) and (e.errno == errno.ENOSPC or getattr(e, "winerror", None) in (39, 112))


class VisionJob(Job):
    """先下载 keys 里的模型（见 models.py），再给还没推荐的项目分析画面。
    download=True：只下载画面分析模型；False：模型已经有了，只分析。"""

    def __init__(self, app, download: bool, keys=None):
        from .i18n import source
        from .server import job_app
        self.app, self.cancelled = job_app(app), False
        self.keys = list(keys) if keys is not None else ["cull"] if download else []
        self.main = app                      # 模型换好以后，正在用的软件（不只这个任务）也要知道
        self.state = dict(stage=source("排队中"), done=0, total=1, eta=None, error=None, kind="vision",
                          projects=0, started=time.time(), items={k: 0 for k in self.keys}, failed=[])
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
            if self.keys:
                self._fetch()
            if not self.keys or ("cull" in self.keys and "cull" not in self.state["failed"]):
                self._analyze()
            if self.state["failed"]:
                self.state.update(stage=source("出错"), error=t("磁盘空间不够了，模型没有下载成功。") if self.state.get("full")
                                  else t("模型没有下载成功，请检查网络后再试。"))
            else:
                self.state["stage"] = source("完成")
        except Cancelled:
            self.state["stage"] = source("已取消")
        except Exception as e:
            from .feedback import note
            note(e, "vision")
            self.state["stage"] = source("出错")
            self.state["error"] = t("分析照片时出错了。") + f"（{type(e).__name__}）"

    def _fetch(self):
        """一个一个下载；有一个没成功，别的照样下。"""
        from . import ai_denoise, people
        from .feedback import note
        from .i18n import source
        data = self.app.cfg.data
        get = dict(cull=lambda *a: download(data, *a), people=lambda *a: people.download(data, *a),
                   denoise=lambda *a: ai_denoise.download(*a))
        size = dict(cull=SIZE, people=people.SIZE, denoise=ai_denoise.SIZE)
        total, before = sum(size[k] for k in self.keys), 0
        self.state.update(stage=source("下载中"), done=0, total=total, t0=time.time())
        for key in self.keys:
            self.check_cancel()

            def tick(d, _n, key=key, before=before):
                self.state["items"][key] = min(1, d / size[key])
                self._tick(min(before + d, total), total)
            try:
                p = get[key](tick, lambda: self.cancelled)
                self.state["items"][key] = 1
                if key == "cull":
                    use(self.app, p)
                self.main.models_changed()
            except Cancelled:
                raise
            except Exception as e:
                note(e, "model " + key)
                self.state["failed"].append(key)
                self.state["full"] = _disk_full(e)
            before += size[key]

    def _analyze(self):
        """给这些项目的照片提取画面特征，再按新特征重新分组和推荐。你已经手动选上的照片保留。"""
        import json
        from .catalog import Catalog
        from .embed import extract
        from .i18n import source
        from .importer import _embedder
        self.check_cancel()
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
            self.check_cancel()
            if not any(i in good for i in rec["shots"]):                         # 一张都读不出来（比如移动硬盘没插）：先不动，下次再试
                continue

            def start(p):
                p["auto_cull"] = True
                if not p.get("selected"):          # 一张都还没选：按推荐选上；选过的保留你的选择
                    p.pop("selected", None)
            rec = self.app.projects.update(rec["id"], start)
            self.app.compute(rec)
        self.state["projects"] = sum(1 for r in recs if r["id"] not in {x["id"] for x in waiting(self.app)})
