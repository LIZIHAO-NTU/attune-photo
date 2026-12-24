"""读取 EXIF 摘要与预览图。RAW 用内嵌的全尺寸 JPEG 预览，只读、不解码 RAW 数据。"""
from __future__ import annotations

import io
import math
import threading
import re
import struct
from contextlib import contextmanager
from datetime import datetime
from fractions import Fraction
from pathlib import Path

from PIL import Image, ImageCms, ImageOps

from .i18n import t

RAW_EXT = {".nef", ".nrw", ".dng", ".arw", ".cr2", ".cr3", ".raf", ".rw2", ".orf", ".pef", ".srw"}
JPG_EXT = {".jpg", ".jpeg"}
IMG_EXT = RAW_EXT | JPG_EXT | {".png", ".tif", ".tiff", ".heic", ".heif", ".hif", ".webp"}
try:            # 苹果手机（和部分相机）的 HEIC / HEIF：用 pillow-heif 解码，装了就能像 JPG 一样读
    from pillow_heif import register_heif_opener
    register_heif_opener()
    HEIC_OK = True
except Exception:
    HEIC_OK = False
_SRGB = ImageCms.createProfile("sRGB")
EXIF_FIELDS = ("shot_time", "subsec", "model", "serial", "lens", "focal", "fnum", "exposure", "iso", "width", "height")


def parse_shot_time(value) -> datetime | None:
    if not value:
        return None
    t = str(value).strip("\x00 ")
    if t[4:5] == ":" and t[7:8] == ":":
        t = t.replace(":", "-", 2)
    try:
        return datetime.strptime(t, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def _num(v):
    try:
        return float(Fraction(str(v))) if v not in (None, "") else None
    except (ValueError, ZeroDivisionError):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None


def _exif_summary(im: Image.Image) -> dict:
    """拍摄时间、相机、镜头和曝光参数。不读取 GPS。"""
    out = dict.fromkeys(EXIF_FIELDS)
    out.update(width=im.width, height=im.height)
    try:
        e = im.getexif()
        d = e.get_ifd(0x8769)
        if e.get(0x0112, 1) in (5, 6, 7, 8):
            out.update(width=im.height, height=im.width)
        out.update(_exif_fields(e, d))
    except Exception:
        pass
    return out


def _exif_fields(e, d) -> dict:
    """e 是机身那一段，d 是拍摄那一段。"""
    t = parse_shot_time(d.get(36867) or d.get(36868) or e.get(306))
    return dict(
        shot_time=t.isoformat(sep=" ") if t else None,
        subsec=str(d.get(37521) or d.get(37520) or "").strip("\x00 ") or None,
        model=str(e.get(272) or "").strip("\x00 ") or None,
        serial=str(d.get(42033) or "").strip("\x00 ") or None,
        lens=str(d.get(42036) or "").strip("\x00 ") or None,
        focal=_num(d.get(37386)), fnum=_num(d.get(33437)), exposure=_num(d.get(33434)),
        iso=int(d.get(34855)) if d.get(34855) else None)


def _head_exif(path) -> dict:
    """没有 JPEG 预览的 RAW：直接读文件头里的 EXIF。CR3 分成 CMT1（机身）、CMT2（拍摄）两段，其余当普通 TIFF 读。"""
    out = dict.fromkeys(EXIF_FIELDS)
    try:
        with open(path, "rb") as f:
            buf = f.read(1 << 20)
        parts = [buf[i + 4:] for i in (buf.find(b"CMT1"), buf.find(b"CMT2")) if i > 0] if buf[4:8] == b"ftyp" else [buf]
        for i, b in enumerate(parts):
            e = Image.Exif()
            e.load(b"Exif\0\0" + b)
            if i:                                  # CMT2 整段就是拍摄信息
                sub = dict(e)
                e = {}
            else:
                sub = e.get_ifd(0x8769)
            got = _exif_fields(e, sub)
            out.update({k: v for k, v in got.items() if v is not None})
    except Exception:
        pass
    return out


def exif_summary(path: str | Path) -> dict:
    """按路径读 EXIF 摘要（只读文件头）。读不出时返回全是 None 的摘要。"""
    try:
        with Image.open(path) as im:
            return _exif_summary(im)
    except Exception:
        return dict.fromkeys(EXIF_FIELDS)


def iso_of(path: str | Path) -> int | None:
    """RAW 的感光度。文件头读不出来的格式（CR3、RAF）看内嵌的 JPEG。"""
    iso = exif_summary(path)["iso"]
    if iso is None:
        try:
            with Image.open(io.BytesIO(_raw_thumb(Path(path))[0])) as im:
                iso = _exif_summary(im)["iso"]
        except Exception:
            pass
    return iso or _head_exif(path)["iso"]


def model_of(path: str | Path) -> str | None:
    """RAW 是哪台相机拍的。"""
    m = exif_summary(path)["model"]
    if m is None:
        try:
            with Image.open(io.BytesIO(_raw_thumb(Path(path))[0])) as im:
                m = _exif_summary(im)["model"]
        except Exception:
            pass
    return m or _head_exif(path)["model"]


def light_of(path: str | Path) -> float | None:
    """拍摄现场有多亮（ISO 100 的曝光值）：晴天约 15，室内约 7，夜景 5 以下。参数不全时返回 None。"""
    def value(e):
        n, s, iso = e["fnum"] or 5.6, e["exposure"], e["iso"]         # 手动镜头不记光圈：按 f/5.6 估，分得清白天夜里就够
        return math.log2(n * n / s * 100 / iso) if s and iso and min(n, s, iso) > 0 else None
    ev = value(exif_summary(path))
    if ev is None and Path(path).suffix.lower() in RAW_EXT:        # CR3、RAF：看内嵌的 JPEG
        try:
            with Image.open(io.BytesIO(_raw_thumb(Path(path))[0])) as im:
                ev = value(_exif_summary(im))
        except Exception:
            ev = value(_head_exif(path))
    return ev


class OriginalError(OSError):
    """原片读不了。说明是给用户看的，不是底层库的原话。"""


class OriginalMissing(OriginalError, FileNotFoundError):
    """原片不在。"""


def check_original(path) -> None:
    if not Path(path).exists():
        raise OriginalMissing(t("原片找不到了（移动硬盘没插上，或者文件被移走了）"))


def open_raw(path):
    """打开 RAW。文件不在、是空的或读到一半断开时，LibRaw 都只说 b'Input/output error'，这里换成看得懂的话。"""
    import rawpy
    try:
        return rawpy.imread(str(path))
    except rawpy.LibRawError as e:
        check_original(path)
        raise OriginalError(t("打不开 {name}：文件可能损坏了、没有拷贝完整，或者还不支持这台相机的格式。", name=Path(path).name)) from e


def nikon_he(path) -> bool:
    """Z8、Z9、Zf 等的「高效率」「高效率★」压缩：旧版 LibRaw 解不开（Windows 安装包带的新版可以）。看厂商信息 0x51 里的压缩方式（13、14）。"""
    try:
        with open(path, "rb") as f:
            b = f.read(2 << 20)
        base = b.index(b"Nikon\0\x02") + 10
        E = "<" if b[base:base + 2] == b"II" else ">"
        at = base + struct.unpack_from(E + "I", b, base + 4)[0]
        for i in range(struct.unpack_from(E + "H", b, at)[0]):
            tag, _, _, v = struct.unpack_from(E + "HHII", b, at + 2 + 12 * i)
            if tag == 0x51:
                return struct.unpack_from(E + "H", b, base + v + 10)[0] in (13, 14)
    except (OSError, ValueError, struct.error):
        pass
    return False


@contextmanager
def reading(path):
    """打开以后读像素时也可能断开或读到坏数据：底层库的原话换成看得懂的说明。"""
    try:
        yield
    except OriginalError:
        raise
    except Exception as e:
        import rawpy
        if isinstance(e, (rawpy.LibRawNoThumbnailError, rawpy.LibRawUnsupportedThumbnailError)) or \
                not isinstance(e, (OSError, SyntaxError, rawpy.LibRawError)):
            raise
        check_original(path)
        if rawpy.libraw_version < (0, 23) and nikon_he(path):
            raise OriginalError(t("{name} 用的是尼康的「高效率」压缩，目前只能选片，不能修图。以后拍摄时把相机里的 RAW 记录改成「无损压缩」就可以了。", name=Path(path).name)) from e
        raise OriginalError(t("打不开 {name}：文件可能损坏了，或者没有拷贝完整。", name=Path(path).name)) from e


def _raw_thumb(path: Path, paired: bool = False):
    import rawpy
    with open_raw(path) as r, reading(path):
        try:
            return r.extract_thumb().data, r.sizes.flip
        except (rawpy.LibRawNoThumbnailError, rawpy.LibRawUnsupportedThumbnailError, NotImplementedError):
            if paired:
                return None, 0  # 同名 JPG 可以提供预览
            # 佳能开了 HDR PQ（预览是 HEVC）、有些 DNG 没有预览：用 RAW 自己显一张小图，方向已经转正
            return r.postprocess(half_size=True, use_camera_wb=True), 0


_READ_ONE = threading.Lock()  # 机械硬盘上几个线程同时读大文件会来回寻道，逐个读反而快


def scan_exif(path: Path, paired: bool = False) -> dict:
    """确认图片或 RAW 预览能解码，再读 EXIF。"""
    source = path
    if path.suffix.lower() in RAW_EXT:
        data, flip = _raw_thumb(path, paired)
        if data is None:
            return {}
        if not isinstance(data, (bytes, bytearray)):
            w, h = Image.fromarray(data).size
            return dict(_head_exif(path), **(dict(width=h, height=w) if flip in (5, 6) else dict(width=w, height=h)))
        source = io.BytesIO(data)
    elif path.suffix.lower() in (".jpg", ".jpeg"):
        with _READ_ONE:
            data = path.read_bytes()
        source = io.BytesIO(data)
    with Image.open(source) as im:
        ex = _exif_summary(im)
        im.draft("RGB", (1024, 1024))
        im.load()  # 只打开文件头查不出图像数据被截断的情况
    if path.suffix.lower() in RAW_EXT and not ex["shot_time"]:  # 内嵌预览里没写拍摄信息
        ex.update({k: v for k, v in _head_exif(path).items() if v is not None and not ex[k]})
    if path.suffix.lower() in RAW_EXT and not ex["lens"]:       # 索尼等内嵌的预览里不写镜头名，去 RAW 的文件头里找
        from .lensdb import _raw_exif
        ex["lens"] = (_raw_exif(str(path)) or (None,) * 3)[2]
    return ex


def _wide_gray(im: Image.Image) -> Image.Image:
    """16 位 / 32 位单通道（黑白 TIFF、16 位灰度 PNG）：Pillow 直接转 RGB 会把 255 以上全截成白，要先按位深缩到 8 位。"""
    if im.mode not in ("I;16", "I;16L", "I;16B", "I;16N", "I", "F"):
        return im
    import numpy as np                      # 很少用到：只在这里才导入
    a = np.asarray(im, np.float32)
    top = 65535.0 if im.mode.startswith("I;16") or (im.mode == "I" and a.max(initial=0) > 255) else 255.0
    if im.mode == "F" and np.percentile(a, 99) <= 1.0:            # 看大多数像素：别的软件存的高光可以略超过 1
        top = 1.0
    return Image.fromarray(np.clip(a * (255.0 / top) + 0.5, 0, 255).astype(np.uint8), "L")


def load_preview(path: str | Path, size: int = 1024) -> Image.Image:
    """返回长边约为 size 的 sRGB 预览（已按 EXIF 方向转正）。"""
    p = Path(path)
    check_original(p)
    with reading(p):
        return _load_preview(p, size)


def _load_preview(p: Path, size: int) -> Image.Image:
    if p.suffix.lower() in RAW_EXT:
        data, flip = _raw_thumb(p)
        im = Image.open(io.BytesIO(data)) if isinstance(data, (bytes, bytearray)) else Image.fromarray(data)
        if not im.getexif().get(0x0112) and flip in (3, 5, 6):
            im = im.rotate({3: 180, 5: 90, 6: -90}[flip], expand=True)
    else:
        im = Image.open(p)
    im.draft("RGB", (size, size))
    try:
        im.load()
    except Exception:
        im.close()                         # 读到一半出错也要放开文件，不然删不掉、弹不出硬盘
        raise
    im = ImageOps.exif_transpose(im)
    icc = im.info.get("icc_profile")
    im = _wide_gray(im).convert("RGB")
    if icc:
        try:
            im = ImageCms.profileToProfile(im, ImageCms.ImageCmsProfile(io.BytesIO(icc)), _SRGB, outputMode="RGB")
        except Exception:
            pass
    if max(im.size) > size:
        im.thumbnail((size, size), Image.Resampling.LANCZOS)
    from . import orient
    return orient.apply_pil(im, p)          # 用户补转的 90°（相机记错方向时）


_DATE_RE = re.compile(r"(20\d\d)[.\-_ ](\d{1,2})(?:[.\-_ ](\d{1,2}))?")


def folder_date(name: str) -> str | None:
    """从「2025.12.17 大棠枫香林」这类文件夹名里读日期。"""
    m = _DATE_RE.search(name)
    if not m:
        return None
    return f"{m[1]}-{int(m[2]):02d}" + (f"-{int(m[3]):02d}" if m[3] else "")
