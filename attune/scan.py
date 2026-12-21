"""扫描用户「主动指定」的文件夹，建立拍摄记录。不会扫描指定范围以外的任何位置。"""
from __future__ import annotations

import os
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import UnidentifiedImageError

from . import imageio
from .catalog import Catalog
from .imageio import IMG_EXT, JPG_EXT, RAW_EXT

_RATING = re.compile(rb'xmp:Rating(?:="|>)(-?\d)')


def _shot_key(p: Path) -> str:
    # 保留 Windows 旧目录键，其他平台保留路径大小写，避免覆盖仅大小写不同的照片。
    if os.name == "nt":
        return f"{str(p.parent).lower()}|{p.stem.lower()}"
    return f"posix:{p.with_suffix('')}"


def _xmp_rating(p: Path) -> int | None:
    try:
        with p.open("rb") as f:
            m = _RATING.search(f.read(200_000))
        return int(m[1]) if m else None
    except OSError:
        return None


def collect(root: Path, skip=lambda p: False, on_skip=None) -> dict[str, dict]:
    """把同一文件夹下同名的 JPG / RAW / XMP / ACR 合成一次拍摄。"""
    shots: dict[str, dict] = defaultdict(dict)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for fn in filenames:
            if fn.startswith(".") or fn.lower() in {"thumbs.db", "desktop.ini"}:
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
    photos = {k: v for k, v in shots.items() if "jpg" in v or "raw" in v}
    if on_skip:
        for k, v in shots.items():
            if k not in photos and "xmp" in v:
                on_skip(v["xmp"], "只有 XMP，没找到同名照片")
    return photos


def _photo_stat(path: Path):
    try:
        str(path).encode("utf-8")
    except UnicodeEncodeError:
        return None, "文件名含有无法识别的字符"
    try:
        st = path.stat()
    except OSError:
        return None, "打不开文件，可能已移走或没有读取权限"
    if st.st_size == 0:
        return None, "文件是空的（可能没拷完整）"
    return st, None


def _read_photo(path: Path, paired: bool = False):
    try:
        return imageio.scan_exif(path, paired), None
    except UnidentifiedImageError:
        return None, "不是能识别的图片"
    except Exception:
        if path.suffix.lower() in RAW_EXT:
            return None, "读不出 RAW 文件，可能已损坏或没有可用的预览"
        return None, "读不出图片，可能没拷完整或文件已损坏"


def scan(cat: Catalog, root: str | Path, source: str, tag_of=None, skip=lambda p: False, workers: int = 8,
         log=print, *, on_skip=None, readable_keys: list[str] | None = None) -> int:
    root = Path(root)
    shots = collect(root, skip, on_skip)
    known = cat.known()
    upgrade = []

    def known_entry(k, main, match=None):
        if os.name != "nt" and k not in known:
            # 旧目录只在路径和文件名完全相符时换键，保留已有项目引用的照片编号。
            folder, stem = str(main.parent), main.stem
            legacy = f"{folder.lower()}|{stem.lower()}"
            if legacy in known and (match is None or known[legacy] == match):
                changed = cat.db.execute("UPDATE shots SET key=? WHERE key=? AND folder=? AND stem=?",
                                         (k, legacy, folder, stem))
                if changed.rowcount:
                    known[k] = known.pop(legacy)
        return known.get(k)

    def reuse(k, main):
        if readable_keys is not None:
            readable_keys.append(k)
        if source != "import":
            tag = tag_of(main) if tag_of else root.name
            upgrade.append((source, tag, k))

    todo = []
    for k, v in shots.items():
        paths = {kind: v[kind] for kind in ("jpg", "raw") if kind in v}
        stats = {}
        for kind, path in paths.items():
            st, why = _photo_stat(path)
            if st is not None:
                stats[kind] = st
            elif on_skip:
                on_skip(path, why)
        if not stats:
            continue
        kind = "jpg" if "jpg" in stats else "raw"
        if len(stats) == len(paths):
            st = stats[kind]
            jpg, raw = (str(v[name]) if name in v else None for name in ("jpg", "raw"))
            current = (st.st_size, int(st.st_mtime), jpg, raw)
            if known_entry(k, v[kind], current) == current:
                reuse(k, v[kind])
                continue
        todo.append((k, v, stats))

    def work(item):
        k, v, stats = item
        valid, issues = {}, []
        for kind in stats:  # JPG 先校验，只有能读时才用它给同名 RAW 提供预览。
            info, why = _read_photo(v[kind], paired="jpg" in valid)
            if why:
                issues.append((v[kind], why))
            else:
                valid[kind] = info
        if not valid:
            return None, issues
        kind = "jpg" if "jpg" in valid else "raw"
        main = v[kind]
        st, ex = stats[kind], valid[kind]
        return dict(key=k, source=source, folder=str(main.parent), stem=main.stem,
                    jpg=str(v["jpg"]) if "jpg" in valid else None, raw=str(v["raw"]) if "raw" in valid else None,
                    xmp=int("xmp" in v), acr=int("acr" in v), rating=_xmp_rating(v["xmp"]) if "xmp" in v else None,
                    size=st.st_size, mtime=int(st.st_mtime), **ex), issues

    n = 0
    with ThreadPoolExecutor(workers) as ex:
        for rec, issues in ex.map(work, todo):
            if on_skip:
                for path, why in issues:
                    on_skip(path, why)
            if rec is None:
                continue
            k, main = rec["key"], Path(rec["jpg"] or rec["raw"])
            old = known_entry(k, main)
            current = (rec["size"], rec["mtime"], rec["jpg"], rec["raw"])
            if old == current:
                reuse(k, main)
                continue
            if readable_keys is not None:
                readable_keys.append(k)
            rec["tag"] = tag_of(main) if tag_of else root.name
            sid = cat.upsert_shot(rec)
            if old and (old[:2], old[2] or old[3]) != (current[:2], current[2] or current[3]):
                cat.db.execute("DELETE FROM features WHERE id=?", (sid,))
            n += 1
            if n % 2000 == 0:
                cat.commit()
                log(f"  {root.name}: {n}/{len(shots)}")
    if upgrade:
        cat.db.executemany("UPDATE shots SET source=?, tag=? WHERE key=? AND source='import'", upgrade)
    cat.commit()
    log(f"scan {root}: {len(shots)} shots, {n} new/changed")
    return n
