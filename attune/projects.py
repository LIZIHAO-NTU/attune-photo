"""项目：每次导入自动建立一个项目，默认用导入日期命名；同一天再导入依次加（1）（2）。"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import date
from pathlib import Path

_PID = re.compile(r"\d{8}-\d{6}(-\d{1,3})?")


def default_name(existing: set[str], today: date | None = None) -> str:
    d = today or date.today()
    base = f"{d.year}年{d.month}月{d.day}日"
    if base not in existing:
        return base
    i = 1
    while f"{base}（{i}）" in existing:
        i += 1
    return f"{base}（{i}）"


def shoot_date_name(times: list[str]) -> str | None:
    """可选：按拍摄日期命名，跨多天时写成「2026年12月19日–21日」。"""
    ds = sorted({t[:10] for t in times if t})
    if not ds:
        return None
    a, b = ds[0], ds[-1]
    ya, ma, da = map(int, a.split("-"))
    yb, mb, db = map(int, b.split("-"))
    if a == b:
        return f"{ya}年{ma}月{da}日"
    if ya == yb and ma == mb:
        return f"{ya}年{ma}月{da}日–{db}日"
    if ya == yb:
        return f"{ya}年{ma}月{da}日–{mb}月{db}日"
    return f"{ya}年{ma}月{da}日–{yb}年{mb}月{db}日"


class Projects:
    def __init__(self, root: Path):
        self.dir = Path(root) / "projects"
        self.dir.mkdir(parents=True, exist_ok=True)

    def all(self) -> list[dict]:
        out = []
        for p in sorted(self.dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            rec = json.loads(p.read_text("utf-8"))
            if rec.get("id"):              # 刚占住编号、还没写完的项目先跳过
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
            raise RuntimeError("项目编号分配失败")
        rec["id"] = pid
        self.save(rec)
        return rec

    def _path(self, pid: str) -> Path:
        # 只接受系统生成的编号（20261221-035310 或 20261221-035310-2），防止路径穿越
        if not isinstance(pid, str) or not _PID.fullmatch(pid):
            raise FileNotFoundError(f"没有这个项目：{pid}")
        return self.dir / f"{pid}.json"

    def get(self, pid: str) -> dict:
        return json.loads(self._path(pid).read_text("utf-8"))

    def save(self, rec: dict):
        p = self._path(rec["id"])
        tmp = p.with_name(f"{p.stem}.{threading.get_ident()}.{os.getpid()}.tmp")   # 并发保存不争同一个临时文件
        tmp.write_text(json.dumps(rec, ensure_ascii=False), "utf-8")
        tmp.replace(p)

    def rename(self, pid: str, name: str):
        rec = self.get(pid)
        rec["name"] = name
        self.save(rec)
