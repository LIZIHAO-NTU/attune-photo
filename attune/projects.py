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
from .i18n import language, month_name, t
from .imageio import parse_shot_time

# Windows 上读文件期间不能替换它。更新也会调用 get，共用同一把可重入锁。
_UPDATE_LOCK = threading.RLock()
_PID = re.compile(r"\d{8}-\d{6}(-\d{1,3})?")


def require_shots(rec: dict, ids):
    if not set(ids).issubset(rec["shots"]):
        raise ValueError(t("有照片不属于这个项目"))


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


class Projects:
    def __init__(self, root: Path):
        self.dir = Path(root) / "projects"
        self.dir.mkdir(parents=True, exist_ok=True)

    def all(self) -> list[dict]:
        out = []
        for p in sorted(self.dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            with _UPDATE_LOCK:
                # 独占创建后、写入 {} 前，其他请求可能看到空文件。
                data = p.read_text("utf-8")
            if not data:
                continue
            rec = json.loads(data)
            if rec.get("id"):              # 刚占住编号、还没写完的项目先跳过
                rec["name"] = shown_name(rec)
                out.append(rec)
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
            try:
                with open(self.dir / f"{pid}.json", "x", encoding="utf-8") as f:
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
            rec = versions.current_names(json.loads(self._path(pid).read_text("utf-8")))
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
        tmp.write_text(json.dumps(rec, ensure_ascii=False), "utf-8")
        tmp.replace(p)

    def update(self, pid: str, change) -> dict:
        """读到写共用一把锁。老项目改名、选片时保留原来的调色格式。"""
        with _UPDATE_LOCK:
            rec = self.get(pid)
            change(rec)
            self._write(rec)
            return rec

    def rename(self, pid: str, name: str):
        self.update(pid, lambda rec: rec.update(name=name, user_named=True))
