"""读取 EXIF 摘要与预览图。RAW 用内嵌的全尺寸 JPEG 预览，只读、不解码 RAW 数据。"""
from __future__ import annotations

import io
import re
from fractions import Fraction
from pathlib import Path

from PIL import Image, ImageCms, ImageOps

RAW_EXT = {".nef", ".nrw", ".dng", ".arw", ".cr2", ".cr3", ".raf", ".rw2", ".orf", ".pef", ".srw"}
JPG_EXT = {".jpg", ".jpeg"}
IMG_EXT = RAW_EXT | JPG_EXT | {".png", ".tif", ".tiff", ".heic", ".webp"}
_SRGB = ImageCms.createProfile("sRGB")


def _num(v):
    try:
        return float(Fraction(str(v))) if v not in (None, "") else None
    except (ValueError, ZeroDivisionError):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None


def exif_summary(path: str | Path) -> dict:
    """拍摄时间、相机、镜头、曝光参数。只读文件头，很快。不读取 GPS。"""
    out = dict(shot_time=None, subsec=None, model=None, serial=None, lens=None,
               focal=None, fnum=None, exposure=None, iso=None, width=None, height=None)
    try:
        if Path(path).suffix.lower() in RAW_EXT:
            return out  # RAW 的 EXIF 由同名 JPG 或缩略图提供；见 scan
        with Image.open(path) as im:
            e = im.getexif()
            d = e.get_ifd(0x8769)
            w, h = im.size
            if e.get(0x0112, 1) in (5, 6, 7, 8):
                w, h = h, w
        t = d.get(36867) or d.get(36868) or e.get(306)
        out.update(
            shot_time=str(t).strip("\x00 ").replace(":", "-", 2) if t else None,
            subsec=str(d.get(37521) or d.get(37520) or "").strip("\x00 ") or None,
            model=str(e.get(272) or "").strip("\x00 ") or None,
            serial=str(d.get(42033) or "").strip("\x00 ") or None,
            lens=str(d.get(42036) or "").strip("\x00 ") or None,
            focal=_num(d.get(37386)), fnum=_num(d.get(33437)), exposure=_num(d.get(33434)),
            iso=int(d.get(34855)) if d.get(34855) else None, width=w, height=h)
    except Exception:
        pass
    return out


def raw_exif_summary(path: str | Path) -> dict:
    """RAW 没有同名 JPG 时，从内嵌预览里读 EXIF（Nikon 预览通常保留完整 EXIF）。"""
    try:
        import rawpy
        with rawpy.imread(str(path)) as r:
            th = r.extract_thumb()
        if th.format.name == "JPEG":
            return exif_summary(io.BytesIO(th.data))
    except Exception:
        pass
    return exif_summary("")


def load_preview(path: str | Path, size: int = 1024) -> Image.Image:
    """返回长边约为 size 的 sRGB 预览（已按 EXIF 方向转正）。"""
    p = Path(path)
    if p.suffix.lower() in RAW_EXT:
        import rawpy
        with rawpy.imread(str(p)) as r:
            th = r.extract_thumb()
            flip = r.sizes.flip
        im = Image.open(io.BytesIO(th.data)) if isinstance(th.data, (bytes, bytearray)) else Image.fromarray(th.data)
        if not im.getexif().get(0x0112) and flip in (3, 5, 6):
            im = im.rotate({3: 180, 5: 90, 6: -90}[flip], expand=True)
    else:
        im = Image.open(p)
    im.draft("RGB", (size, size))
    im = ImageOps.exif_transpose(im)
    icc = im.info.get("icc_profile")
    im = im.convert("RGB")
    if icc:
        try:
            im = ImageCms.profileToProfile(im, ImageCms.ImageCmsProfile(io.BytesIO(icc)), _SRGB, outputMode="RGB")
        except Exception:
            pass
    if max(im.size) > size:
        im.thumbnail((size, size), Image.Resampling.LANCZOS)
    return im


_DATE_RE = re.compile(r"(20\d\d)[.\-_ ](\d{1,2})(?:[.\-_ ](\d{1,2}))?")


def folder_date(name: str) -> str | None:
    """从「2025.12.17 大棠枫香林」这类文件夹名里读日期。"""
    m = _DATE_RE.search(name)
    if not m:
        return None
    return f"{m[1]}-{int(m[2]):02d}" + (f"-{int(m[3]):02d}" if m[3] else "")
