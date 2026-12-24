"""扫描用户「主动指定」的文件夹，建立拍摄记录。不会扫描指定范围以外的任何位置。"""
from __future__ import annotations

import os
import re
from collections import defaultdict
from pathlib import Path

from PIL import UnidentifiedImageError

from . import imageio
from .i18n import source
from .catalog import Catalog, file_stamp
from .imageio import IMG_EXT, JPG_EXT, RAW_EXT
from .jobs import pool

_RATING = re.compile(rb'xmp:Rating(?:\s*=\s*["\']|>\s*)(-?\d)')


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


def collect(root: Path, skip=lambda p: False, recursive: bool = True, kind: str | None = None) -> dict[str, dict]:
    """把同一文件夹下同名的 JPG / RAW / XMP / ACR 合成一次拍摄。recursive=False 时只看这一层。

    kind：只要 "raw" 或 "jpg"（RAW 以外的图片都算 jpg）。同名的另一种格式也在时，换一个键另记一条：
    照片记录是各项目共用的，直接去掉其中一个文件，会让别的项目里那张也少了 RAW 或 JPG。"""
    shots: dict[str, dict] = defaultdict(dict)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")] if recursive else []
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
    # 照片删掉后 Lightroom 常留下孤零零的 .xmp。它不是照片，不算「读不了」，不用告诉用户
    if kind is None:
        return {k: v for k, v in shots.items() if "jpg" in v or "raw" in v}
    other = "jpg" if kind == "raw" else "raw"
    return {f"{k}|{kind}" if other in v else k: {n: p for n, p in v.items() if n != other}
            for k, v in shots.items() if kind in v}


def _photo_stat(path: Path, allow_empty: bool = False):
    try:
        str(path).encode("utf-8")
    except UnicodeEncodeError:
        return None, source("文件名含有无法识别的字符")
    try:
        st = path.stat()
    except OSError:
        return None, source("打不开文件，可能已移走或没有读取权限")
    if not allow_empty and st.st_size == 0:
        return None, source("文件是空的（可能没拷完整）")
    return st, None


def _read_photo(path: Path, paired: bool = False):
    try:
        return imageio.scan_exif(path, paired), None
    except UnidentifiedImageError:
        if path.suffix.lower() in (".heic", ".heif", ".hif") and not imageio.HEIC_OK:
            # 苹果手机默认的格式；解码器没装上时，告诉用户怎么绕过去
            return None, source("HEIC（苹果手机的照片格式）暂时读不了。可以在手机「设置 › 相机 › 格式」里选「兼容性最佳」拍 JPG，或者传到电脑时让它自动转成 JPG。")
        return None, source("不是能识别的图片")
    except Exception:
        if path.suffix.lower() in RAW_EXT:
            return None, source("读不出 RAW 文件，可能已损坏，或者相机太新还不支持")
        return None, source("读不出图片，可能没拷完整或文件已损坏")


def scan(cat: Catalog, root: str | Path, source: str, tag_of=None, skip=lambda p: False, workers: int = 8,
         log=print, *, on_skip=None, readable_keys: list[str] | None = None,
         readable_ids: list[int] | None = None, progress=None, recursive: bool = True,
         kind: str | None = None) -> int:
    root = Path(root)
    shots = collect(root, skip, recursive, kind)
    known = cat.known()
    upgrade = []

    def known_entry(k, main):
        if os.name != "nt" and k not in known and not (kind and k.endswith(f"|{kind}")):
            # 旧目录只在路径和文件名完全相符时换键，保留已有项目引用的照片编号。
            folder, stem = str(main.parent), main.stem
            legacy = f"{folder.lower()}|{stem.lower()}"
            if legacy in known:
                changed = cat.db.execute("UPDATE shots SET key=? WHERE key=? AND folder=? AND stem=?",
                                         (k, legacy, folder, stem))
                if changed.rowcount:
                    known[k] = known.pop(legacy)
        return known.get(k)

    def readable(k, sid):
        if readable_keys is not None:
            readable_keys.append(k)
        if readable_ids is not None:
            readable_ids.append(sid)

    def reuse(k, main, old):
        readable(k, old["id"])
        if source != "import":
            tag = tag_of(main) if tag_of else root.name
            upgrade.append((source, tag, k))

    todo = []
    for k, v in shots.items():
        stamps = {}
        for kind in ("jpg", "raw", "xmp"):
            path = v.get(kind)
            if path is None:
                continue
            st, why = _photo_stat(path, allow_empty=kind == "xmp")
            if st is not None:
                stamps[kind] = (str(path), st.st_size, st.st_mtime_ns)
            elif on_skip:
                on_skip(path, why)
        main = next((v[kind] for kind in ("jpg", "raw") if kind in stamps), None)
        if main is None:
            continue
        old = known_entry(k, main)
        previous = {kind: file_stamp(old, kind) for kind in ("jpg", "raw", "xmp")} if old else {}
        acr = int("acr" in v)
        if old and acr == old["acr"] and all(stamps.get(kind) == stamp for kind, stamp in previous.items()):
            reuse(k, main, old)
            continue
        todo.append((k, v, stamps, old, previous, acr))

    def work(item):
        k, v, stamps, old, previous, acr = item
        previous_main = previous.get("jpg") or previous.get("raw")
        legacy_main = None
        if previous_main and previous_main[2] is None:
            # 旧库只有秒级时间。主图仍匹配旧记录时，只补版本，不重算特征。
            name = "jpg" if previous.get("jpg") else "raw"
            st = stamps.get(name)
            if st and (st[0], st[1], st[2] // 10**9) == (previous_main[0], old["size"], old["mtime"]):
                legacy_main = st
        valid, info, issues = {}, {}, []
        for kind in ("jpg", "raw"):  # JPG 先校验，只有能读时才用它给同名 RAW 提供预览。
            stamp = stamps.get(kind)
            if stamp is None:
                continue
            same = stamp == previous.get(kind) or stamp == legacy_main
            if same and not (kind == "raw" and previous.get("jpg") and "jpg" not in valid):
                valid[kind] = stamp
                continue
            ex, why = _read_photo(v[kind], paired="jpg" in valid)
            if why:
                issues.append((v[kind], why))
            else:
                valid[kind], info[kind] = stamp, ex
        if not valid:
            return k, old, None, None, False, issues
        kind = "jpg" if "jpg" in valid else "raw"
        main = v[kind]
        valid["xmp"] = stamps.get("xmp")
        if old and acr == old["acr"] and all(valid.get(name) == stamp for name, stamp in previous.items()):
            return k, old, main, None, False, issues
        xmp = valid["xmp"]
        rating = None
        if xmp:
            rating = old["rating"] if xmp == previous.get("xmp") else _xmp_rating(v["xmp"])
        _, size, mtime_ns = valid[kind]
        rec = dict(key=k, source=source, folder=str(main.parent), stem=main.stem,
                   xmp=int(xmp is not None), acr=acr, rating=rating, size=size, mtime=mtime_ns // 10**9)
        for name in ("jpg", "raw", "xmp"):
            path, size, ns = valid.get(name) or (None, None, None)
            rec.update({"xmp_path" if name == "xmp" else name: path,
                        f"{name}_size": size, f"{name}_mtime_ns": ns})
        main_changed = valid[kind] != (legacy_main or previous_main)
        if main_changed:
            # RAW 预览可能没有 EXIF，换主图时清掉上一张的旧值。
            rec.update(dict.fromkeys(imageio.EXIF_FIELDS))
            rec.update(info[kind])
        elif legacy_main and old["shot_time"] and imageio.parse_shot_time(old["shot_time"]) is None:
            rec["shot_time"] = None
        return k, old, main, rec, main_changed, issues

    n = 0
    with pool(workers) as ex:
        for i, (k, old, main, rec, main_changed, issues) in enumerate(ex.map(work, todo), 1):
            if progress:
                progress(i, len(todo))
            if on_skip:
                for path, why in issues:
                    on_skip(path, why)
            if rec is None:
                if main is not None:
                    reuse(k, main, old)
                continue
            rec["tag"] = tag_of(main) if tag_of else root.name
            sid = cat.upsert_shot(rec)
            readable(k, sid)
            if old and main_changed:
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
