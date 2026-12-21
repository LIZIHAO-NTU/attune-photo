"""导入：只分析用户亲手选的文件夹（从不在后台扫描整个图库），导入完自动建一个项目。

流程：扫描这个文件夹 → 提取新照片的特征 → 按导入日期（或拍摄日期）命名建项目 → 自动选片。
原图只读；所有结果写在本地数据目录。
"""
from __future__ import annotations

import json
import threading
import time
from contextlib import closing
from pathlib import Path, PureWindowsPath

from .i18n import source, t
from .catalog import Catalog
from .embed import Embedder, extract
from .jobs import Job
from .scan import scan

_emb_lock = threading.Lock()
_emb_cache: dict = {}
_NO_MODEL = source("没有找到分析模型，这次没法自动推荐")


def _embedder(cfg) -> Embedder:
    with _emb_lock:
        if "e" not in _emb_cache:
            _emb_cache["e"] = Embedder(cfg.model, cfg.accel, cfg.cpu)
        return _emb_cache["e"]


def folder_where(folder: Path, alias: str = "s") -> tuple[str, tuple]:
    """SQL 条件：这个文件夹本身或它的子文件夹。"""
    # 按路径类型选分隔符，逐字比较前缀，避免 LIKE 忽略大小写或把 % 和 _ 当通配符。
    name = str(folder)
    sep, collation = ("\\", "NOCASE") if isinstance(folder, PureWindowsPath) else ("/", "BINARY")
    prefix = name if name.endswith(sep) else name + sep
    column = f"{alias}.folder"
    return (f"({column} COLLATE {collation} = ? OR substr({column}, 1, length(?)) COLLATE {collation} = ?)",
            (name, prefix, prefix))


def check_folder(path: str) -> Path:
    p = Path(path.strip().strip('"')).expanduser()
    if not p.is_dir():
        raise ValueError(t("找不到这个文件夹"))
    if p.parent == p:
        raise ValueError(t("不能直接导入整个磁盘，请选择具体的照片文件夹"))
    return p


class ImportJob(Job):
    """后台导入任务。界面轮询 state 看进度。"""

    def __init__(self, app, folder: str, by_shoot_date: bool = False, into: str | None = None):
        from .server import job_app
        self.app = job_app(app)
        self.folder = check_folder(folder)
        self.by_shoot_date = by_shoot_date
        self.into = into or None              # 放进已有的项目（例如同一次出门的第二张卡）
        if self.into:
            self.app.projects.get(self.into)  # 项目不存在时马上报错，不等扫描完
        self.state = dict(stage=source("排队中"), done=0, total=0, project=None, error=None, started=time.time(),
                          skipped=[], skipped_total=0)
        super().__init__()

    def _skip(self, path: Path, why: str):
        skipped = self.state["skipped"]
        if len(skipped) < 50:
            name = path.name.encode("utf-8", "replace").decode("utf-8")
            skipped = [*skipped, dict(file=name, why=why)]
        self.state.update(skipped=skipped, skipped_total=self.state["skipped_total"] + 1)

    def _run(self):
        cfg = self.app.cfg
        try:
            auto_cull = bool(cfg.model and Path(cfg.model).is_file())
            notice = "" if auto_cull else _NO_MODEL
            if notice:
                self.state.update(message=notice)
            keys = []
            with closing(Catalog(cfg.catalog)) as cat, cat.db:  # 独立连接，不和界面线程抢
                self.state.update(stage=source("读取照片信息"))
                scan(cat, self.folder, "import", tag_of=lambda p: f"导入:{self.folder}", log=lambda *a: None,
                     on_skip=self._skip, readable_keys=keys,
                     progress=lambda d, t: self.state.update(done=d, total=t))
                # 只选本次读得出的照片，目录里的旧记录可能已经读不出来。
                where, args = "s.key IN (SELECT value FROM json_each(?))", (json.dumps(keys),)
                if auto_cull and keys:
                    self.state.update(stage=source("分析画面"), done=0, total=0)
                    # 上次分析失败的照片只存了一个占位值，这次扫描成功后可以重试。
                    cat.db.execute(f"DELETE FROM features WHERE length(emb)<=2 AND id IN "
                                   f"(SELECT s.id FROM shots s WHERE {where})", args)
                    cat.commit()  # 加载模型前先释放删除占位记录时取得的写锁。
                    extract(cat, _embedder(cfg), where, args, log=lambda *a: None,
                            progress=lambda d, t: self.state.update(done=d, total=t))
                    for row in cat.db.execute(f"SELECT s.jpg, s.raw FROM shots s JOIN features f ON f.id=s.id "
                                              f"WHERE length(f.emb)<=2 AND {where}", args):
                        self._skip(Path(row["jpg"] or row["raw"]), source("分析时读不出图片，可能已损坏或被移走"))
            self.state.update(stage=notice or source("自动选片"))
            if self.into:
                rec = self.app.add_to_project(self.into, where, args, manual_notice=notice)
                self.state.update(stage=source("完成"), project=rec["id"], n=len(rec["shots"]),
                                  added=rec.get("_added", 0))
                return
            name = None
            if self.by_shoot_date:
                from .projects import shoot_date_name
                with self.app.cat.lock:
                    ts = [r[0] for r in self.app.cat.db.execute(f"SELECT shot_time FROM shots s WHERE {where}", args)]
                name = shoot_date_name(ts)
            rec = self.app.create_project(where, args, name, str(self.folder), manual_notice=notice)
            self.state.update(stage=source("完成"), project=rec["id"], n=len(rec["shots"]))
        except Exception as e:  # 界面上显示原因，不让线程悄悄死掉
            from . import feedback
            feedback.note(e, "import")
            self.state.update(stage=source("出错"), error=str(e))
