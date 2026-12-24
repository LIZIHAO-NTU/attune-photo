"""导出：把项目里选中的照片导出到用户指定的文件夹。

- 成片：JPEG / TIFF 16 位 / TIFF 8 位 / PNG / WebP / AVIF，统一嵌入 sRGB 色彩配置。
  「本色」（有按画面学到的偏好就叠加），如果你给这张调过，就按你的风格、强度、滑块和裁剪。
- 可选：同时复制原片（RAW、相机 JPG，连同已有的 .xmp），方便之后用别的软件重新修。
  复制完核对大小，原片本身从不移动、从不修改。
- 可选：写 .xmp 星级文件，复制原片时也写入裁剪和拉直；作者、版权（写进 EXIF 和 XMP）。
- 不带任何位置信息（只保留拍摄时间、相机、镜头和曝光参数）。
"""
from __future__ import annotations

from collections import deque
from concurrent.futures import ThreadPoolExecutor, wait
from contextvars import copy_context
import io
import sys
import os
import shutil
import stat
import time
from contextlib import ExitStack, contextmanager
from itertools import count
from pathlib import Path

import numpy as np
from PIL import Image, UnidentifiedImageError

from . import geometry as G
from . import outfmt
from . import feedback
from . import versions as V
from .i18n import source, t
from .exportfiles import atomic_output
from .exportplan import long_side
from .jobs import Cancelled, Job
from .imageio import OriginalError, _raw_thumb, parse_shot_time
from .projects import in_shot_order
from .style_pref import choices
from .xmp import sidecar_path, write_rating

NAMINGS = ("stem", "seq", "date", "custom")
ORIGINALS = ("none", "raw", "all")
SHARPEN = {"none": 0.0, "screen": 0.25, "print": 0.55}
_WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
    f"{prefix}{digit}" for prefix in ("COM", "LPT") for digit in "123456789¹²³"
}


def _exif_without_gps(src: str):
    """只复制拍摄时间、相机、镜头、曝光参数，不复制 GPS 和其他个人信息。"""
    try:
        try:
            im = Image.open(src)
        except UnidentifiedImageError:    # CR3、RAF 等 RAW 打不开，改读内嵌的 JPEG 预览
            im = Image.open(io.BytesIO(_raw_thumb(Path(src))[0]))
        with im:
            ex = im.getexif()
            sub = ex.get_ifd(0x8769)      # RAW 和 TIFF 的子目录要在文件关闭前读
    except Exception:
        return None
    keep = Image.Exif()
    for tag in (0x010F, 0x0110, 0x0132):                 # Make, Model, DateTime
        if tag in ex:
            keep[tag] = ex[tag]
    if sub:
        ifd = keep.get_ifd(0x8769)
        for tag in (0x9003, 0x9011, 0x829A, 0x829D, 0x8827, 0x920A, 0xA434):  # 时间、时区、快门、光圈、ISO、焦距、镜头
            if tag in sub:
                ifd[tag] = sub[tag]
    return keep


def _safe(name: str) -> str:
    """用作文件名 / 文件夹名：替换 Windows 不允许的字符，避开保留名。"""
    cleaned = "".join("_" if ch in '<>:"/\\|?*' or ord(ch) < 32 else ch for ch in name).strip(" .") or t("照片")
    stem, dot, rest = cleaned.partition(".")
    # Windows 判断设备名时也会忽略扩展名前的空格。
    stem = stem.rstrip(" ")
    if stem.upper() in _WINDOWS_RESERVED:
        return f"{stem}_{dot}{rest}"
    return cleaned


@contextmanager
def _reserve(folder: Path, stem: str, extensions: list[str], with_xmp: bool):
    """同一次拍摄的照片和旁车共用编号。冲突或写入失败时只清理自己占用的文件。"""
    stem = _safe(stem)
    for n in count():
        name = f"{stem}（{n}）" if n else stem
        photos = [folder / (name + ext) for ext in extensions]
        side = folder / (name + ".xmp")
        paths = photos + ([side] if with_xmp else [])
        if len(set(paths)) != len(paths):
            raise ValueError(t("同一张照片的原片和旁车文件名重复，无法导出"))
        if any(p.exists() for p in photos) or sidecar_path(photos[0], None).exists():
            continue
        with ExitStack() as rollback:
            try:
                for path in paths:
                    path.open("x").close()
                    rollback.callback(path.unlink, missing_ok=True)
            except FileExistsError:
                continue
            yield photos, side
            rollback.pop_all()
            return


def _copy_to(src: Path, dst: Path):
    from .imageio import check_original
    with atomic_output(dst, ".part") as tmp:
        try:
            shutil.copy2(src, tmp)
        except OSError:
            check_original(src)            # 复制到一半原片的硬盘掉了，不是导出的地方有问题
            raise
        # Windows 的只读属性会阻止写入旁车和失败回滚。只改导出目录里的临时副本。
        if os.name == "nt" and not tmp.stat().st_mode & stat.S_IWRITE:
            tmp.chmod(stat.S_IWRITE)
        if tmp.stat().st_size != src.stat().st_size:
            raise OSError(t("复制 {n} 时大小不一致，已放弃这个文件", n=src.name))


def copy_verified(src: Path, folder: Path, name: str | None = None) -> Path:
    """复制一个原片文件：先写 .part，核对大小后再改名。原文件只读不动。"""
    safe = Path(_safe(name or src.name))       # 原片在其他系统上可能有 Windows 禁用的字符
    with _reserve(folder, safe.stem, [safe.suffix], False) as (photos, _):
        _copy_to(src, photos[0])
        return photos[0]


def _check_folders(cat, targets):
    # 只取每个目录的一条记录，分批检查，避免把所有照片读入内存。
    limit, offset = 512, 0
    while True:
        with cat.lock:
            batch = cat.shots("id IN (SELECT MIN(id) FROM shots WHERE folder IS NOT NULL "
                              f"GROUP BY folder ORDER BY folder LIMIT {limit} OFFSET {offset})")
        for row in batch:
            folder = Path(row["folder"]).resolve()
            if folder in targets or (folder.exists() and any(p.exists() and p.samefile(folder) for p in targets)):
                raise ValueError(t("请选一个新的文件夹：不能导出到原片所在的文件夹（原图永远不动）"))
        if len(batch) < limit:
            return
        offset += len(batch)


def free_memory() -> float:
    """空闲内存（GB）。问不到时按 4 GB 算。"""
    try:
        if os.name == "nt":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("size", ctypes.c_ulong), ("load", ctypes.c_ulong)] + \
                           [(k, ctypes.c_ulonglong) for k in ("total", "free", "tp", "ap", "tv", "av", "ae")]
            s = Status(size=ctypes.sizeof(Status))
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)):
                return min(s.free, s.ap) / 2 ** 30      # ap：还能分配多少（含虚拟内存）。它先用完时，物理内存空着也会报不够
        elif sys.platform == "darwin":
            # macOS 没有「空闲页数」；它会积极用内存做缓存，按总内存的一半估计可用
            return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 2 ** 31
        else:
            return os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 2 ** 30
    except (OSError, ValueError, AttributeError):
        pass
    return 4.0


OUTPUT_SHARPEN_MASK = 0.3


def _has_data(path) -> bool:
    try:
        return os.stat(path).st_size > 0
    except OSError:
        return False


def _pixels(row) -> float:
    """目录里记的像素数；没记（老目录、读不到）按 0 算，也就是按普通照片估内存。"""
    try:
        return float((row["width"] or 0) * (row["height"] or 0))
    except (KeyError, IndexError, TypeError):
        return 0.0


def _no_memory(e: Exception) -> bool:
    """OpenCV、LibRaw、推理库报的都是它们自己的错误，只能看文字。"""
    if isinstance(e, MemoryError) or isinstance(e.__cause__, MemoryError):
        return True
    why = f"{e} {e.__cause__ or ''}".lower()
    return any(k in why for k in ("sufficient memory", "not enough memory", "out of memory", "bad allocation"))


WEBP_MAX = 16383                 # WebP 格式本身的上限


def write_error(e: Exception) -> str:
    """写文件出错时说人话：为什么、怎么办。认不出的原样给出。"""
    import errno
    if isinstance(e, OriginalError):
        return str(e)                       # 是原片的问题，不是导出文件夹的问题
    if _no_memory(e):
        return t("内存不够了。关掉一些别的程序再导出；已经写好的照片都保留着。")
    win = getattr(e, "winerror", None)
    if isinstance(e, PermissionError) or win == 5:
        return t("没有权限写进这个文件夹（系统文件夹、写保护的存储卡都会这样）。换一个文件夹，比如「下载」或「图片」。")
    if win == 123 or (isinstance(e, OSError) and e.errno == errno.EINVAL):
        return t("文件夹名字里有 Windows 不允许的字符（比如 < > : | ? * 或引号）。改一下名字再试。")
    if win in (39, 112) or (isinstance(e, OSError) and e.errno == errno.ENOSPC):
        return t("磁盘空间不够了。清出一些空间，或者导出到别的磁盘。已经写好的照片都保留着。")
    if win in (3, 21, 53, 1167) or isinstance(e, FileNotFoundError):
        return t("找不到要导出到的磁盘或文件夹：移动硬盘、U 盘可能被拔掉了。插上后再导出。")
    return str(e)


class ExportJob(Job):
    def __init__(self, app, pid: str, folder: str, size: int = 3000, xmp: bool = True,
                 ids: list[int] | None = None, overrides: dict | None = None, version: str | None = None,
                 quality: int = 95, naming: str = "stem", fmt: str = "jpeg", originals: str = "none",
                 artist: str = "", copyright: str = "", sharpen: str = "none", prefix: str = ""):
        """ids：只导出这些（默认 = 项目里已选的）。overrides[id]：dict(style, strength, delta, name)，
        九图导出用来指定统一风格、统一色调的调整量和 01–09 的文件名。
        size：长边像素，0 = 原尺寸（RAW 按解码出的最大尺寸）。
        naming：stem 原文件名 / seq 项目名_序号 / date 拍摄日期_原文件名 / custom 自定义文字_序号。
        fmt：outfmt.FORMATS 之一，或 none（只复制原片）。originals：none / raw（有 RAW 复制 RAW，没有就复制 JPG）/ all。"""
        if not folder or not str(folder).strip():
            raise ValueError(t("请填写导出到哪个文件夹"))
        if fmt != "none" and fmt not in outfmt.FORMATS:
            raise ValueError(t("不认识的格式"))
        if originals not in ORIGINALS:
            raise ValueError(t("原片选项不对"))
        if fmt == "none" and originals == "none":
            raise ValueError(t("成片和原片至少要导出一样"))
        from .server import job_app
        self.app, self.pid, self.xmp = job_app(app), pid, xmp
        self.size = long_side(size)
        self.quality = max(60, min(100, int(quality)))
        self.naming = naming if naming in NAMINGS else "stem"
        self.prefix = _safe(outfmt._clean_text(prefix, 60)) if prefix else ""
        self.fmt, self.originals = fmt, originals
        self.artist, self.copyright = outfmt._clean_text(artist), outfmt._clean_text(copyright)
        self.sharpen = SHARPEN.get(sharpen, 0.0)
        self.ids, self.overrides, self.version = ids, overrides or {}, version
        self.folder = Path(folder.strip().strip('"')).expanduser()
        if not self.folder.is_absolute() or not Path(self.folder.anchor).exists():
            raise ValueError(t("请填写完整的文件夹路径，并确认所在的磁盘已连接"))
        both = fmt != "none" and originals != "none"
        self.out_dir = self.folder / t("成片/") if both else self.folder
        self.orig_dir = self.folder / t("原片/") if both else self.folder
        self.state = dict(stage=source("排队中"), done=0, total=0, error=None, folder=str(self.folder))
        self.failed = []             # 读不出来、跳过的照片
        self.kept = 0                # 真的导出了几张
        self.lost = []               # 有蒙版没识别出来的照片
        self.noisy = []              # 开了 AI 降噪却没降成、已经导出的照片（模型删了、磁盘满了）
        self._noisy = set()
        self._turns, self._turned = {}, {}      # 排队时每张转过几次；导出中途转过的照片换成的新裁剪
        self._src = app
        self._again = dict(size=size, xmp=xmp, overrides=overrides, version=version, quality=quality, naming=naming,
                           fmt=fmt, originals=originals, artist=artist, copyright=copyright, sharpen=sharpen, prefix=prefix)
        self._sel = []               # 这次要导出的全部照片，序号按它排
        self._left = []              # 没导出成、可以再试的
        self.only = None             # 再试一次时只做这几张，序号和第一次一样
        self._made = set()           # 成片已经写好的（按序号记），再试时不重复写
        self._skip = set()
        self._tight = False          # 内存紧张过：后面一张一张来
        self.on_done = None          # 导出成功后做的事（学习偏好）
        super().__init__()

    def retry(self):
        """把没导出成的那几张再导出一次，设置、文件夹和序号都和这次一样。"""
        if not self._left:
            raise ValueError(t("没有需要重新导出的照片"))
        job = ExportJob(self._src, self.pid, str(self.folder), ids=self._sel, **self._again)
        job.only, job._made, job.on_done = set(self._left), set(self._made), self.on_done
        return job

    def _set_left(self, sent, bad):
        done = {i for i in sent if bad.get(i) != "original"} | {i for i, why in bad.items() if why in ("gone", "webp", "part")}
        self._left = [i for i in self._sel if i not in done and (self.only is None or i in self.only)]
        self.state.update(left=len(self._left))

    def _make_room(self):
        """修图页为了快留着的画面先放掉，用到时会重新算。"""
        import gc
        from .server import _CACHE_LOCK
        with _CACHE_LOCK:
            for k in ("_base_cache", "_noise_cache", "_heal_cache", "_mask_cache", "_fill_cache"):
                getattr(self.app, k, {}).clear()
            for a in (self.app, self._src):
                a._style_cache = a._style_mid = a._full_style = a._mask_big = None
        gc.collect()

    def _wait_memory(self, need: float, seconds: float):
        """别的程序可能只是忙一阵：等内存空出来，最多等这么久。"""
        end = time.monotonic() + seconds
        while free_memory() < need + 0.5 and time.monotonic() < end:
            self.check_cancel()
            time.sleep(0.25)

    def _name(self, k: int, r: dict, ov: dict, rec: dict) -> str:
        if ov.get("name"):
            return ov["name"]
        if self.naming == "seq":
            return f"{_safe(rec['name'])}_{k + 1:03d}"
        if self.naming == "custom":
            return f"{self.prefix or _safe(rec['name'])}_{k + 1:03d}"
        if self.naming == "date" and "shot_time" in r.keys():
            t = parse_shot_time(r["shot_time"])
            if t:
                return f"{t.date().isoformat().replace('-', '')}_{r['stem']}"
        return r["stem"]

    def _preview_aspect(self, sid: int) -> float:
        with Image.open(io.BytesIO(self.app.thumb(sid, 440))) as t:
            return t.width / t.height

    def _render(self, row, ov: dict, c: dict | None, geo: dict | None):
        """照片方向和裁剪、蒙版要配套：排队以后、读图的时候用户转了照片，就用转好的那份调整重来。"""
        from . import orient
        sid, path = row["id"], row["raw"] or row["jpg"]
        seen = self._turns.get(sid)
        while True:
            with orient.TURNING:
                now = orient.turns(path)
                if seen is not None and now != seen and "style" not in ov:
                    rec = self.app.projects.get(self.pid)
                    if rec.get("versions"):
                        c = V.edit_of(rec, sid, self.version)
                        geo = self._turned[sid] = None if ov else G.clean(c.get("crop"))
            out = self._render_as(row, ov, c, geo)
            if orient.turns(path) == now:
                return out
            seen = now

    def _render_as(self, row, ov: dict, c: dict | None, geo: dict | None):
        app = self.app
        sid = row["id"]
        # 裁剪后还要有目标尺寸：按裁剪框放大解码尺寸
        need = 100000 if not self.size else self.size
        if geo and self.size:
            ar = self._preview_aspect(sid)
            geo = G.settle(geo, ar, 1.0)             # 别的比例的照片粘贴来的框会再缩小一点，按缩小后的算
            wn, hn = (1.0, 1 / ar) if ar >= 1 else (ar, 1.0)          # 以长边 = 1 计
            need = min(100000, int(self.size / max(geo["w"] * wn, geo["h"] * hn, 0.05)) + 1)
        from .denoise import denoise
        noise, tweak = app.split(sid, c.get("tweak") if c else None)
        protect = not tweak.pop("protect_off", 0)
        # AI 降噪：没算过的这里现算（慢，但导出的一定是降过噪的）
        kw = dict(ai=noise[2], ai_compute=True) if len(noise) > 2 and noise[2] else {}
        if row["raw"] or Path(row["jpg"]).suffix.lower() in (".tif", ".tiff"):      # 全程用浮点数算，写文件时才变成 8 位
            x = app.base_render(sid, need, cache=False, raw16=True, **kw)
        else:
            x = app.base_render(sid, need, cache=False, **kw)
        if kw and self._not_denoised(row["raw"]):
            self._noisy.add(sid)
        aspect = x.shape[1] / x.shape[0]
        if any(noise[:2]):
            x = denoise(x, *noise[:2])
        if len(noise) > 3:
            x = app.filled(sid, x, noise[3])
        if c and c.get("heal"):
            from . import heal
            x = heal.apply(x, c["heal"])
        full = x
        x = G.apply(x, geo)   # 先裁剪 / 拉直，和预览一致
        if ov.get("delta") is not None:
            from .nine import apply_delta
            x = apply_delta(x, np.asarray(ov["delta"], np.float32))
        if c and c.get("masks"):
            from . import masks as M
            lost = []
            x = M.apply(x, c["masks"], full, geo, app.finder, lost)
            if lost:
                self.lost.append(row["stem"])
        if c and c["style"] != "本色":
            try:
                x = app.with_style(sid, x, app.find_style(c["style"], sid), c.get("strength", 1.0), full, geo, protect)
            except KeyError:
                pass            # 风格已被删除：按本色导出
        del full
        if tweak:
            from .styles import apply_ops
            x = apply_ops(x, tweak)
        x = self._resize(x)
        return self._output_sharpen(x), aspect

    @staticmethod
    def _not_denoised(raw) -> bool:
        from . import ai_denoise
        return bool(raw) and ai_denoise.cached(raw) is None and ai_denoise.supported_path(raw)

    def _resize(self, x):
        h, w = x.shape[:2]
        if self.size and max(h, w) > self.size:
            s = self.size / max(h, w)
            import cv2
            x = cv2.resize(x, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)
        return x

    def _output_sharpen(self, x):
        if self.sharpen:
            from .styles import _detail_scale, _sharpen
            # 输出锐化：缩小之后做；带一点锐化蒙版，天空这类平坦的地方（和上面的噪点）不锐化
            x = np.clip(_sharpen(x, self.sharpen, radius=1.0 / max(_detail_scale(x), 1e-3), mask=OUTPUT_SHARPEN_MASK), 0, 1)
        return x

    def _copy_originals(self, r, rating, crop):
        """返回 (复制了几个, 有没有读不到的)。"""
        files = [r["raw"], r["jpg"]] if self.originals == "all" else [r["raw"] or r["jpg"]]
        files = [f for f in files if f]
        good = [f for f in files if _has_data(f)]
        bad, files = len(good) < len(files), good
        # 同目录同名的 RAW 和 JPG 共用一个旁车，也要一起避重。
        groups = {}
        for src in map(Path, filter(None, files)):
            groups.setdefault(src.with_suffix(""), []).append(src)
        copied = 0
        for sources in groups.values():
            side = sidecar_path(sources[0], None)
            existing = side.exists()
            extensions = [Path(_safe(src.name)).suffix for src in sources]
            with _reserve(self.orig_dir, sources[0].stem, extensions, existing or self.xmp) as (photos, dst):
                for src, photo in zip(sources, photos):
                    _copy_to(src, photo)
                    copied += 1
                if existing:
                    _copy_to(side, dst)
                if self.xmp:
                    try:
                        write_rating(dst, rating, "Green", crop=crop, new=not existing)
                    except (ValueError, UnicodeError):
                        if not existing:
                            raise                  # 原片旁边的 .xmp 本来就是坏的：照原样复制，不往里写
        return copied, bad

    def _workers(self, pixels: float = 0) -> int:
        """同时处理几张：看空闲内存和处理器，宁可慢一点也不把电脑拖卡。
        原尺寸导出时内存和像素数成正比：2400 万像素约 3 GB，六千万像素的全景要约 7.5 GB。"""
        return max(1, min(3, (os.cpu_count() or 1) // 4, int((free_memory() - 1.5) / self._need(pixels))))

    def _need(self, pixels: float = 0) -> float:
        """渲染一张大约要多少 GB。"""
        return 3.0 * max(1.0, pixels / 24e6) if not self.size or self.size > 4000 else 1.2

    def _rendered(self, jobs, rows):
        """几张同时渲染，按原来的顺序交出去，保存仍然一张一张来（文件名和避重不受影响）。"""
        if self.fmt == "none":
            for sid, ov, _, geo in jobs:
                yield sid, ov, geo, None
            return
        n = self._workers(max((_pixels(rows.get(j[0])) for j in jobs), default=0))
        with ThreadPoolExecutor(n) as pool:
            waiting, rest = deque(), iter(jobs)
            try:
                while True:
                    for job in rest:
                        sid, ov, edit, geo = job
                        waiting.append((sid, ov, geo, None if sid in self._skip else
                                        pool.submit(copy_context().run, self._render, rows[sid], ov, edit, geo)))
                        if len(waiting) >= (1 if self._tight else n):
                            break
                    if not waiting:
                        return
                    sid, ov, geo, f = waiting.popleft()
                    yield sid, ov, geo, f
            finally:
                for w in waiting:
                    if w[3]:
                        w[3].cancel()

    def _result(self, f):
        """等这张渲染完；等的时候也能取消。"""
        while not wait([f], 0.25).done:
            self.check_cancel()
        return f.result()

    def _run(self):
        rendered, sent, logged, bad = None, [], False, {}
        try:
            app = self.app
            rec = app.projects.get(self.pid)
            sel = self.ids if self.ids is not None else in_shot_order(rec, rec.get("selected", []))
            picks = {p["id"]: p for p in rec.get("picks", [])}
            stars = rec.get("stars", {})
            style_of = {}
            if not rec.get("versions"):
                style_of = {c["shot"]: c for c in choices(app.profile.read_events())}
            self._sel = list(sel)
            todo_ids = [i for i in sel if self.only is None or i in self.only]
            self.state.update(stage=source("导出"), total=len(todo_ids))
            with app.cat.lock:
                rows = {r["id"]: r for r in app.cat.shots(f"id IN ({','.join(map(str, sel)) or '0'})")}
            _check_folders(app.cat, {p.resolve() for p in (self.folder, self.out_dir, self.orig_dir)})
            if self.fmt != "none":
                self.out_dir.mkdir(parents=True, exist_ok=True)
            if self.originals != "none":
                self.orig_dir.mkdir(parents=True, exist_ok=True)
            sizes, copied = [], 0
            ext = outfmt.FORMATS[self.fmt][1] if self.fmt != "none" else ""
            jobs = []
            from . import orient
            with orient.TURNING:
                self._turns = {sid: orient.turns(rows[sid]["raw"] or rows[sid]["jpg"]) for sid in sel if sid in rows}
                rec = app.projects.get(self.pid)
            for sid in sel:
                if sid not in rows:           # 照片库里没有这张了（库换过、坏过）：跳过，别的照常
                    bad[sid] = "gone"
                    continue
                ov = self.overrides.get(sid, {})
                # 成片和原片旁车共用所选版本的裁剪。九图有自己的调整，不套用版本裁剪。
                geo = None
                if "style" in ov:
                    edit = ov
                elif rec.get("versions") and (self.fmt != "none" or self.xmp):
                    edit = V.edit_of(rec, sid, self.version)
                    if not ov:
                        geo = G.clean(edit.get("crop"))
                else:
                    edit = style_of.get(sid)  # 老项目按调色记录导出
                jobs.append((sid, ov, edit, geo))
            counted = set()

            def one(k, sid, ov, geo, done):
                """做好一张：成片、旁车、原片。没成的记在 bad 里。"""
                nonlocal copied
                r = rows[sid]
                aspect = None
                old = r["rating"] if "rating" in r.keys() else None        # 原片旁 .xmp 里已有的星级
                rating = stars[str(sid)] if str(sid) in stars else old if (old or 0) > 0 else 0
                rating = rating or (4 if picks.get(sid, {}).get("status") == "pick" else 3)   # 清掉星级的和界面一样，不再用原片的
                if self.fmt != "none" and k not in self._made:
                    try:
                        x, aspect = self._result(done)
                    except Cancelled:
                        raise
                    except Exception as e:             # 这张读不了、内存不够：先跳过，别的照常
                        feedback.note(e, "export")
                        bad[sid] = "memory" if _no_memory(e) else "read"
                        self._tight |= _no_memory(e)
                        return
                    self.check_cancel()                # 等它渲染的时候点了取消
                    name = self._name(k, r, ov, rec)
                    rate = self.xmp and self.originals == "none"
                    if self.fmt == "webp" and max(x.shape[:2]) > WEBP_MAX:      # 只跳过这一张，别的照常
                        bad[sid] = "webp"
                        self.state.update(webp_wide=True)
                        return
                    try:
                        with _reserve(self.out_dir, name, [ext], rate) as (photos, side):
                            outfmt.save(x, photos[0], self.fmt, self.quality, _exif_without_gps(r["jpg"] or r["raw"]),
                                        self.artist, self.copyright)
                            if rate:
                                write_rating(side, rating, "Green", new=True)
                    except Exception as e:
                        if not _no_memory(e):      # 磁盘满了、盘掉了：后面的也写不进去，停下来说清楚
                            raise
                        feedback.note(e, "export")
                        bad[sid], self._tight = "memory", True
                        return
                    self._made.add(k)
                    sizes.append((x.shape[1], x.shape[0]))
                    geo = self._turned.get(sid, geo)
                    if sid in self._noisy:
                        self.noisy.append(r["stem"])
                lost = None
                if self.originals != "none":
                    crop = geo if self.xmp else None
                    if crop and crop["angle"]:
                        # 只复制原片时不渲染。导入尺寸和预览都已按拍摄方向摆正。
                        if aspect is None:
                            row = dict(r)
                            w, h = row.get("width"), row.get("height")
                            aspect = w / h if w and h else self._preview_aspect(sid)
                        crop = dict(crop, aspect=aspect)
                    try:
                        n, miss = self._copy_originals(r, rating, crop)
                    except OriginalError:
                        n, miss = 0, True
                    copied += n
                    if miss:
                        lost = "part" if n else "original"     # part：RAW 和 JPG 只缺一个，再试会把好的那个又复制一份
                        if not n and self.fmt == "none":
                            bad[sid] = "read"
                            return
                bad.pop(sid, None)
                if lost:
                    bad[sid] = lost
                if k not in counted:             # 只是补上原片的，前面已经算过一张
                    counted.add(k)
                    self.kept += 1
                    sent.append(sid)

            def go(todo):
                nonlocal rendered
                self._skip = {j[0] for k, j in todo if k in self._made}
                rendered = self._rendered([j for _, j in todo], rows)
                for i, ((k, _), got) in enumerate(zip(todo, rendered)):
                    self.check_cancel()
                    one(k, *got)
                    self.state.update(done=i + 1)

            jobs = [(k, j) for k, j in enumerate(jobs) if self.only is None or j[0] in self.only]
            go(jobs)
            # 没成的自己再试：先腾出内存，一张一张来。内存还是不够就等一会儿，再试最后一次
            for wait_s, kinds in ((3, ("memory", "read", "original")), (25, ("memory",))):
                again = [(k, j) for k, j in jobs if bad.get(j[0]) in kinds]
                if not again:
                    break
                self._tight = True
                self._make_room()
                self.state.update(retry=True, done=0, total=len(again))
                if any(bad[j[0]] == "memory" for _, j in again):
                    self._wait_memory(self._need(max(_pixels(rows[j[0]]) for _, j in again)), wait_s)
                go(again)
            self.state.update(retry=False, done=len(todo_ids), total=len(todo_ids))
            memory = "memory" in bad.values()
            self.failed = [rows[sid]["stem"] if sid in rows else f"#{sid}" for sid in todo_ids if sid in bad]
            self.lost, self.noisy = list(dict.fromkeys(self.lost)), list(dict.fromkeys(self.noisy))
            if sizes:
                longs = sorted(max(s) for s in sizes)
                self.state.update(long_side=[longs[0], longs[-1]])
            if self.failed and not self.kept:
                if memory:
                    raise MemoryError()
                if self.state.get("webp_wide"):
                    raise ValueError(t("WebP 的长边最多 16383 像素。换成 JPEG，或者选小一点的尺寸。"))
                raise ValueError(t("这些照片都读不出来，请确认原片所在的磁盘已连接"))
            self.state.update(failed=self.failed[:10], failed_total=len(self.failed), saved=self.kept,
                              low_memory=memory)
            self.state.update(copied=copied, mask_lost=self.lost[:10], mask_lost_total=len(self.lost),
                              noisy=self.noisy[:10], noisy_total=len(self.noisy))
            app.profile.log("export", project=self.pid, n=self.kept, fmt=self.fmt, originals=self.originals,
                            shots=[int(i) for i in sent])
            logged = True
            if self.on_done:
                self.on_done(app, rec, sent, self)
            self._set_left(sent, bad)
            self.state.update(stage=source("完成"))
        except Cancelled:               # 已经写好的照片留着，正在写的那张也是写完才停
            self.state.update(stage=source("已取消"), saved=self.kept)
        except Exception as e:
            feedback.note(e, "export")
            self._set_left(sent, bad)
            self.state.update(stage=source("出错"), error=write_error(e), saved=self.kept)
        finally:
            if rendered is not None:
                rendered.close()        # 还没开始渲染的不再做
            if sent and not logged:     # 停在半路：已经给出去的那几张，以后「本色」学了新的也不能变
                try:
                    self.app.profile.log("export_partial", project=self.pid, shots=[int(i) for i in sent])
                except OSError:
                    pass
