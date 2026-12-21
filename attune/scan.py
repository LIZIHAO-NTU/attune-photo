"""扫描用户「主动指定」的文件夹，建立拍摄记录。不会扫描指定范围以外的任何位置。"""
from __future__ import annotations

import os
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .catalog import Catalog
from .imageio import IMG_EXT, JPG_EXT, RAW_EXT, exif_summary, raw_exif_summary

_RATING = re.compile(rb'xmp:Rating(?:="|>)(-?\d)')


def _shot_key(p: Path) -> str:
    # 保留 Windows 旧目录键，其他平台保留路径大小写，避免覆盖仅大小写不同的照片。
    if os.name == "nt":
        return f"{str(p.parent).lower()}|{p.stem.lower()}"
    return f"posix:{p.with_suffix('')}"


def _xmp_rating(p: Path) -> int | None:
    try:
        m = _RATING.search(p.read_bytes()[:200_000])
        return int(m[1]) if m else None
    except OSError:
        return None


def collect(root: Path, skip=lambda p: False) -> dict[str, dict]:
    """把同一文件夹下同名的 JPG / RAW / XMP / ACR 合成一次拍摄。"""
    shots: dict[str, dict] = defaultdict(dict)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for fn in filenames:
            if fn.startswith("._") or fn.startswith("."):   # macOS 资源分叉文件、隐藏文件，不是照片
                continue
            p = Path(dirpath) / fn
            if skip(p):
                continue
            ext = p.suffix.lower()
            k = _shot_key(p)
            if ext in JPG_EXT:
                shots[k]["jpg"] = p
            elif ext in RAW_EXT:
                shots[k]["raw"] = p
            elif ext in IMG_EXT:
                shots[k].setdefault("jpg", p)
            elif ext == ".xmp":
                shots[k]["xmp"] = p
            elif ext == ".acr":
                shots[k]["acr"] = p
    return {k: v for k, v in shots.items() if "jpg" in v or "raw" in v}


def scan(cat: Catalog, root: str | Path, source: str, tag_of=None, skip=lambda p: False, workers: int = 8,
         log=print) -> int:
    root = Path(root)
    shots = collect(root, skip)
    known = cat.known()
    todo, upgrade = [], []
    for k, v in shots.items():
        main = v.get("jpg") or v["raw"]
        st = main.stat()
        if os.name != "nt" and k not in known:
            # 旧目录只在路径和文件名完全相符时换键，保留已有项目引用的照片编号。
            legacy = f"{str(main.parent).lower()}|{main.stem.lower()}"
            if legacy in known:
                changed = cat.db.execute("UPDATE shots SET key=? WHERE key=? AND folder=? AND stem=?",
                                         (k, legacy, str(main.parent), main.stem))
                if changed.rowcount:
                    known[k] = known.pop(legacy)
        if known.get(k) == (st.st_size, int(st.st_mtime)):
            if source != "import":            # 以前「导入」过的照片，现在被指定为原片 / 成片（迁移向导）
                upgrade.append((source, tag_of(main) if tag_of else root.name, k))
            continue
        todo.append((k, v, st))
    if upgrade:
        cat.db.executemany("UPDATE shots SET source=?, tag=? WHERE key=? AND source='import'", upgrade)

    def work(item):
        k, v, st = item
        main = v.get("jpg") or v["raw"]
        ex = exif_summary(main) if "jpg" in v else raw_exif_summary(v["raw"])
        tag = tag_of(main) if tag_of else root.name
        return dict(key=k, source=source, tag=tag, folder=str(main.parent), stem=main.stem,
                    jpg=str(v["jpg"]) if "jpg" in v else None, raw=str(v["raw"]) if "raw" in v else None,
                    xmp=int("xmp" in v), acr=int("acr" in v), rating=_xmp_rating(v["xmp"]) if "xmp" in v else None,
                    size=st.st_size, mtime=int(st.st_mtime), **ex)

    n = 0
    with ThreadPoolExecutor(workers) as ex:
        for rec in ex.map(work, todo):
            cat.upsert_shot(rec)
            n += 1
            if n % 2000 == 0:
                cat.commit()
                log(f"  {root.name}: {n}/{len(todo)}")
    cat.commit()
    log(f"scan {root}: {len(shots)} shots, {n} new/changed")
    return n
