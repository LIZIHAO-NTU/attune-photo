"""项目：每次导入自动建立一个项目，默认用导入日期命名；同一天再导入依次加（1）（2）。"""
from __future__ import annotations

import json
import time
from datetime import date
from pathlib import Path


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
            out.append(json.loads(p.read_text("utf-8")))
        return out

    def names(self) -> set[str]:
        return {p["name"] for p in self.all()}

    def create(self, shot_ids: list[int], name: str | None = None, source: str = "") -> dict:
        name = name or default_name(self.names())
        pid = time.strftime("%Y%m%d-%H%M%S")
        rec = dict(id=pid, name=name, source=source, created=time.strftime("%Y-%m-%d %H:%M:%S"),
                   shots=shot_ids, state={})
        self.save(rec)
        return rec

    def get(self, pid: str) -> dict:
        return json.loads((self.dir / f"{pid}.json").read_text("utf-8"))

    def save(self, rec: dict):
        p = self.dir / f"{rec['id']}.json"
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(rec, ensure_ascii=False), "utf-8")
        tmp.replace(p)

    def rename(self, pid: str, name: str):
        rec = self.get(pid)
        rec["name"] = name
        self.save(rec)
