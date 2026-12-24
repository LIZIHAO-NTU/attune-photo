"""项目：每次导入自动建立一个项目，默认用导入日期命名；同一天再导入依次加（1）（2）。"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import date
from pathlib import Path

from . import versions
from .exportfiles import write_text
from .i18n import language, month_name, t
from .imageio import parse_shot_time

# Windows 上读文件期间不能替换它。更新也会调用 get，共用同一把可重入锁。
_UPDATE_LOCK = threading.RLock()
_PID = re.compile(r"\d{8}-\d{6}(-\d{1,3})?")


def require_shots(rec: dict, ids):
    if not set(ids).issubset(rec["shots"]):
        raise ValueError(t("有照片不属于这个项目"))


def in_shot_order(rec: dict, ids) -> list:
    """按拍摄先后排（rec["shots"] 就是这个顺序）。编号是按文件名入库的：相机从 9999 数回 0001、
    或者两张卡一起导入时，编号的先后不是拍摄的先后。"""
    order = {i: k for k, i in enumerate(rec.get("shots", []))}
    return sorted(ids, key=lambda i: order.get(i, len(order)))


def default_name(existing: set[str], today: date | None = None) -> str:
    d = today or date.today()
    base = _date_range(d, d)
    suffix = " ({})" if language.get() == "en" else "（{}）"
    if base not in existing:
        return base
    i = 1
    while base + suffix.format(i) in existing:
        i += 1
    return base + suffix.format(i)


def shoot_date_name(times: list[str]) -> str | None:
    """可选：按拍摄日期命名，跨多天时写成「2026年12月19日–21日」。"""
    ds = sorted({t.date() for s in times if (t := parse_shot_time(s)) is not None})
    if not ds:
        return None
    return _date_range(ds[0], ds[-1])


def _date_range(a, b):
    ya, ma, da = a.year, a.month, a.day
    yb, mb, db = b.year, b.month, b.day
    if language.get() == "en":
        left, right = month_name(ma), month_name(mb)
        if ya != yb:
            return f"{left} {da}, {ya}–{right} {db}, {yb}"
        if ma != mb:
            return f"{left} {da}–{right} {db}, {ya}"
        days = str(da) if a == b else f"{da}–{db}"
        return f"{left} {days}, {ya}"
    if a == b:
        return f"{ya}年{ma}月{da}日"
    if ya == yb and ma == mb:
        return f"{ya}年{ma}月{da}日–{db}日"
    if ya == yb:
        return f"{ya}年{ma}月{da}日–{mb}月{db}日"
    return f"{ya}年{ma}月{da}日–{yb}年{mb}月{db}日"


_MONTHS = "January February March April May June July August September October November December".split()
_M = "(" + "|".join(_MONTHS) + ")"
_ZH = re.compile(r"(\d{4})年(\d{1,2})月(\d{1,2})日(?:–(?:(?:(\d{4})年)?(\d{1,2})月)?(\d{1,2})日)?(?:（(\d+)）)?")
_EN = re.compile(rf"{_M} (\d{{1,2}})(?:, (\d{{4}}))?(?:–(?:{_M} )?(\d{{1,2}}))?, (\d{{4}})(?: \((\d+)\))?")


def shown_name(rec: dict) -> str:
    """自动生成的日期名跟着界面语言变；你自己起的名字原样保留。"""
    name = rec["name"]
    if rec.get("user_named"):
        return name
    try:
        if m := _ZH.fullmatch(name):
            ya, ma, da, yb, mb, db, n = (int(v) if v else None for v in m.groups())
        elif m := _EN.fullmatch(name):
            ma, da, ya, mb, db, yb, n = (_MONTHS.index(v) + 1 if v in _MONTHS else int(v) if v else None for v in m.groups())
            ya = ya or yb
        else:
            return name
        a = date(ya, ma, da)
        base = _date_range(a, date(yb or ya, mb or ma, db) if db else a)
    except ValueError:
        return name
    return base + ("" if n is None else f" ({n})" if language.get() == "en" else f"（{n}）")


def _load(text: str) -> dict:
    from .styles import renamed
    return json.loads(text, object_hook=renamed if '"blacks"' in text else None)


def _mtime(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0


def _valid(rec, pid: str) -> bool:
    """记录至少要有这些才能用。编号和文件名对不上（复制出来的文件）也不能用，否则会改到另一个项目。"""
    return (isinstance(rec, dict) and rec.get("id") == pid and isinstance(rec.get("name"), str)
            and all(isinstance(rec.get(k, []), list) for k in ("shots", "picks", "selected")) and "shots" in rec)


class Projects:
    def __init__(self, root: Path):
        self.dir = Path(root) / "projects"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.broken = []

    def all(self) -> list[dict]:
        out, broken = [], []
        for p in sorted(self.dir.glob("*.json"), key=_mtime, reverse=True):
            try:
                with _UPDATE_LOCK:
                    data = p.read_text("utf-8", errors="replace")
                rec = _load(data)
                if rec == {}:              # 刚占住编号、还没写完的项目先跳过
                    continue
                if not _valid(rec, p.stem):
                    raise ValueError(p.name)
            except FileNotFoundError:      # 列出来以后刚被删掉
                continue
            except (OSError, ValueError):  # 一个项目的文件坏了，不连累其他项目；文件原样留着
                broken.append(p.stem)
                continue
            rec["name"] = shown_name(rec)
            out.append(rec)
        self.broken = broken
        return out

    def names(self) -> set[str]:
        return {p["name"] for p in self.all()}

    def create(self, shot_ids: list[int], name: str | None = None, source: str = "") -> dict:
        name = name or default_name(self.names())
        base = time.strftime("%Y%m%d-%H%M%S")
        rec = dict(id=base, name=name, source=source, created=time.strftime("%Y-%m-%d %H:%M:%S"),
                   shots=shot_ids, state={})
        # 同一秒建两个项目时编号会撞：用独占创建占住文件名，撞了就加后缀 -2、-3…
        for n in range(1, 1000):
            pid = base if n == 1 else f"{base}-{n}"
            if (self.dir / "deleted" / f"{pid}.json").exists():      # 删掉的项目还能撤销，编号留给它
                continue
            try:
                with _UPDATE_LOCK, open(self.dir / f"{pid}.json", "x", encoding="utf-8") as f:
                    f.write("{}")
                break
            except FileExistsError:
                continue
        else:
            raise RuntimeError(t("项目编号分配失败"))
        rec["id"] = pid
        self.save(rec)
        return rec

    def _path(self, pid: str) -> Path:
        # 只接受系统生成的编号（20261221-035310 或 20261221-035310-2），防止路径穿越
        if not isinstance(pid, str) or not _PID.fullmatch(pid):
            raise FileNotFoundError(t("没有这个项目：{pid}", pid=pid))
        return self.dir / f"{pid}.json"

    def get(self, pid: str) -> dict:
        with _UPDATE_LOCK:
            rec = _load(self._path(pid).read_text("utf-8"))
            if rec and not _valid(rec, pid):
                raise ValueError(t("这个项目的记录损坏了，打不开。其他项目和原片不受影响。"))
            rec = versions.current_names(rec)
            if "name" in rec:
                rec["name"] = shown_name(rec)
            return rec

    def save(self, rec: dict):
        """新项目第一次落盘就有自己的本色版本，不能继承同一张照片的历史调色。"""
        versions.ensure(rec)
        if not rec["shots"]:
            rec.update(picks=[], selected=[])
        with _UPDATE_LOCK:
            self._write(rec)

    def _write(self, rec: dict):
        p = self._path(rec["id"])
        tmp = p.with_name(f"{p.stem}.{threading.get_ident()}.{os.getpid()}.tmp")   # 并发保存不争同一个临时文件
        write_text(tmp, p, json.dumps(rec, ensure_ascii=False))

    def update(self, pid: str, change) -> dict:
        """读到写共用一把锁。老项目改名、选片时保留原来的调色格式。"""
        with _UPDATE_LOCK:
            rec = self.get(pid)
            change(rec)
            self._write(rec)
            return rec

    def rename(self, pid: str, name: str):
        if not isinstance(name, str) or not name.strip():
            raise ValueError(t("名字不能是空的"))
        self.update(pid, lambda rec: rec.update(name=name, user_named=True))

    def delete(self, pid: str):
        """从列表里拿掉：项目文件挪进 deleted 文件夹，点「撤销」还能放回来。原片和导出的照片都不碰。"""
        p = self._path(pid)
        with _UPDATE_LOCK:
            trash = self.dir / "deleted"
            trash.mkdir(exist_ok=True)
            p.replace(trash / p.name)

    def restore(self, pid: str):
        p = self._path(pid)
        with _UPDATE_LOCK:
            if p.exists():
                raise ValueError(t("这个项目已经在列表里了"))
            (self.dir / "deleted" / p.name).replace(p)
