"""导入：只分析用户亲手选的文件夹（从不在后台扫描整个图库），导入完自动建一个项目。

流程：扫描这个文件夹 → 提取新照片的特征 → 按导入日期（或拍摄日期）命名建项目 → 自动选片。
原图只读；所有结果写在本地数据目录。
"""
from __future__ import annotations

import threading
import time
from pathlib import Path, PureWindowsPath

from .catalog import Catalog
from .embed import Embedder, extract
from .scan import scan

_emb_lock = threading.Lock()
_emb_cache: dict = {}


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
        raise ValueError("找不到这个文件夹")
    if p.parent == p:
        raise ValueError("不能直接导入整个磁盘，请选择具体的照片文件夹")
    return p


class ImportJob:
    """后台导入任务。界面轮询 state 看进度。"""

    def __init__(self, app, folder: str, by_shoot_date: bool = False):
        self.app = app
        self.folder = check_folder(folder)
        self.by_shoot_date = by_shoot_date
        self.state = dict(stage="排队中", done=0, total=0, project=None, error=None, started=time.time())
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self.thread.start()
        return self

    def _run(self):
        cfg = self.app.cfg
        try:
            cat = Catalog(cfg.catalog)            # 独立连接，不和界面线程抢
            self.state.update(stage="读取照片信息")
            scan(cat, self.folder, "import", tag_of=lambda p: f"导入:{self.folder}", log=lambda *a: None)
            where, args = folder_where(self.folder)   # 只要这个文件夹（含子文件夹）
            if cfg.model:
                self.state.update(stage="分析画面")
                extract(cat, _embedder(cfg), where, args, log=lambda *a: None,
                        progress=lambda d, t: self.state.update(done=d, total=t))
            cat.close()
            self.state.update(stage="自动选片")
            name = None
            if self.by_shoot_date:
                from .projects import shoot_date_name
                with self.app.cat.lock:
                    ts = [r[0] for r in self.app.cat.db.execute(f"SELECT shot_time FROM shots s WHERE {where}", args)]
                name = shoot_date_name(ts)
            with self.app.cat.lock:
                rec = self.app.create_project(where, args, name, str(self.folder))
            self.state.update(stage="完成", project=rec["id"], n=len(rec["shots"]))
        except Exception as e:  # 界面上显示原因，不让线程悄悄死掉
            self.state.update(stage="出错", error=str(e))
