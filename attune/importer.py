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
from .imageio import IMG_EXT, JPG_EXT, RAW_EXT
from .jobs import Cancelled, Job
from .scan import _shot_key, collect, scan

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


def _kind(p: Path) -> str:
    return "raw" if p.suffix.lower() in RAW_EXT else "jpg"


def check_items(items, kind: str | None = None) -> list[tuple[Path, frozenset | None]]:
    """拖进来的一批文件和文件夹 → 要扫描的单元：(文件夹, None) 扫整个文件夹；(文件夹, 文件名主干) 只扫这一层里这些照片。

    拖进来一张照片时，同一文件夹里同名的 RAW / XMP 也算同一次拍摄，一起导入。"""
    if not isinstance(items, list) or not items or not all(isinstance(x, str) for x in items):
        raise ValueError(t("找不到这个文件夹"))
    folders, files = [], {}
    for raw in items:
        p = Path(raw.strip().strip('"')).expanduser()
        if p.is_dir():
            folders.append(check_folder(str(p)))
        elif p.is_file():
            if p.suffix.lower() not in IMG_EXT | {".xmp"}:     # 同名的 .txt 不能把旁边的照片带进来
                continue
            if kind and _kind(p) != kind:                      # 只要 RAW（或只要 JPG）：没拖进来的同名文件不能被带进来
                continue
            files.setdefault(p.parent, set()).add(p.stem.lower())
        else:
            raise ValueError(t("找不到这个文件：{name}", name=p.name))
    units = [(f, None) for f in dict.fromkeys(folders)]
    for d, stems in files.items():
        if not any(d == f or f in d.parents for f in folders):   # 已经在拖进来的文件夹里了
            units.append((d, frozenset(stems)))
    if not units:
        raise ValueError(t("这里面没有可以导入的照片"))
    return units


def formats(folder: str | None, items=None) -> dict:
    """导入前看一眼里面有哪些格式：RAW 几张、其他图片几张、同名的合起来一共几张。只看文件名，不打开照片。"""
    raw, jpg, other = set(), set(), False
    if items:
        check_items(items)
    paths = [Path(x.strip().strip('"')).expanduser() for x in items] if items else [check_folder(folder or "")]
    for p in paths:
        if p.is_dir():
            for k, v in collect(p).items():
                if "raw" in v:
                    raw.add(k)
                if "jpg" in v:
                    jpg.add(k)
                    other = other or v["jpg"].suffix.lower() not in JPG_EXT
        elif p.suffix.lower() in IMG_EXT:
            (raw if _kind(p) == "raw" else jpg).add(_shot_key(p))
            other = other or p.suffix.lower() not in RAW_EXT | JPG_EXT
    return dict(raw=len(raw), jpg=len(jpg), all=len(raw | jpg), other=other)


class ImportJob(Job):
    """后台导入任务。界面轮询 state 看进度。"""

    def __init__(self, app, folder: str | None = None, by_shoot_date: bool = False, into: str | None = None,
                 items: list[str] | None = None, name: str | None = None, kind: str | None = None):
        from .server import job_app
        self.app = job_app(app)
        self.kind = kind if kind in ("raw", "jpg") else None      # 只导入 RAW / 只导入 JPG；None 都导入
        self.units = check_items(items, self.kind) if items else [(check_folder(folder or ""), None)]
        self.folder = self.units[0][0]
        self.name = (name or "").strip()[:80] or None      # 用户填的项目名；不填就按导入日期命名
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

    def _not_there(self, cat, keys: list[str]) -> list[str]:
        """同一张照片可能以「只要 RAW」「都要」两种方式记过两条。项目里已经有其中一条，就不再加另一条。"""
        def rows(where, args):
            return cat.db.execute(f"SELECT id, key, folder, stem FROM shots WHERE {where}", args).fetchall()

        ids = json.dumps(self.app.projects.get(self.into).get("shots", []))
        have = {(r["folder"], r["stem"].lower()): r["id"] for r in rows("id IN (SELECT value FROM json_each(?))", (ids,))}
        return [r["key"] for r in rows("key IN (SELECT value FROM json_each(?))", (json.dumps(keys),))
                if have.get((r["folder"], r["stem"].lower()), r["id"]) == r["id"]]

    def _check_there(self):
        """读到一半硬盘断开时，剩下的照片都会「读不出来」。这不是照片坏了，也不该留下一个残缺的项目。"""
        if not all(root.is_dir() for root, _ in self.units):
            raise ValueError(t("照片所在的硬盘或存储卡断开了，这次没有导入。接好以后再导入一次就行，读过的照片会很快。"))

    def _run(self):
        cfg = self.app.cfg
        try:
            auto_cull = bool(cfg.model and Path(cfg.model).is_file())
            notice = "" if auto_cull else _NO_MODEL
            if notice:
                self.state.update(message=notice)
            keys = []
            with closing(Catalog(cfg.catalog)) as cat, cat.db:  # 独立连接，不和界面线程抢
                self.tick(stage=source("读取照片信息"))
                for root, stems in self.units:
                    only = (lambda p, s=stems: p.stem.lower() not in s) if stems else (lambda p: False)
                    scan(cat, root, "import", tag_of=lambda p, r=root: f"导入:{r}", log=lambda *a: None,
                         skip=only, recursive=stems is None, on_skip=self._skip, readable_keys=keys, kind=self.kind,
                         progress=lambda d, t: self.tick(done=d, total=t))
                self._check_there()
                if self.into:
                    keys = self._not_there(cat, keys)
                # 只选本次读得出的照片，目录里的旧记录可能已经读不出来。
                where, args = "s.key IN (SELECT value FROM json_each(?))", (json.dumps(keys),)
                if auto_cull and keys:
                    self.tick(stage=source("分析画面"), done=0, total=0)
                    # 上次分析失败的照片只存了一个占位值，这次扫描成功后可以重试。
                    cat.db.execute(f"DELETE FROM features WHERE length(emb)<=2 AND id IN "
                                   f"(SELECT s.id FROM shots s WHERE {where})", args)
                    cat.commit()  # 加载模型前先释放删除占位记录时取得的写锁。
                    extract(cat, _embedder(cfg), where, args, log=lambda *a: None,
                            progress=lambda d, t: self.tick(done=d, total=t))
                    for row in cat.db.execute(f"SELECT s.jpg, s.raw FROM shots s JOIN features f ON f.id=s.id "
                                              f"WHERE length(f.emb)<=2 AND {where}", args):
                        self._skip(Path(row["jpg"] or row["raw"]), source("分析时读不出图片，可能已损坏或被移走"))
                    self._check_there()
            self.app._lens_states.clear()                     # 只有 JPG 的照片可能刚补上 RAW
            self.tick(stage=notice or source("自动选片"))
            self.final = True                                 # 开始写项目，不再取消
            self.check_cancel()
            if self.into:
                rec = self.app.add_to_project(self.into, where, args, manual_notice=notice)
                self.state.update(stage=source("完成"), project=rec["id"], n=len(rec["shots"]),
                                  added=rec.get("_added", 0))
                return
            name = self.name
            if self.by_shoot_date and not name:
                from .projects import shoot_date_name
                with self.app.cat.lock:
                    ts = [r[0] for r in self.app.cat.db.execute(f"SELECT shot_time FROM shots s WHERE {where}", args)]
                name = shoot_date_name(ts)
            rec = self.app.create_project(where, args, name, str(self.folder), manual_notice=notice)
            self.state.update(stage=source("完成"), project=rec["id"], n=len(rec["shots"]))
        except Cancelled:
            self.state.update(stage=source("已取消"))
        except Exception as e:  # 界面上显示原因，不让线程悄悄死掉
            from . import feedback
            feedback.note(e, "import")
            self.state.update(stage=source("出错"), error=str(e))
