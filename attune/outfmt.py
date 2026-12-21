"""成片的文件格式：JPEG / TIFF 16 位 / TIFF 8 位 / PNG / WebP / AVIF。

所有格式都嵌入 sRGB 色彩配置（ICC），这样任何看图软件、浏览器、打印店看到的颜色都一样。
作者、版权两个字段可选；写进 EXIF（JPEG / WebP / AVIF / PNG）或 TIFF 标签。
不写任何位置信息。
"""
from __future__ import annotations

import io
import struct
import zlib
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

from .i18n import source, t
from .exportfiles import atomic_output

# key: (名字, 扩展名, 说明)
FORMATS = {
    "jpeg": ("JPEG", ".jpg", source("通用：发朋友圈、给客户、上传图库都可以")),
    "tiff16": (source("TIFF 16 位"), ".tif", source("给 Photoshop 等软件继续修图：色彩过渡最细，文件很大")),
    "tiff8": (source("TIFF 8 位"), ".tif", source("无损，给印刷厂或老软件")),
    "png": ("PNG", ".png", source("无损，适合网页和设计稿")),
    "webp": ("WebP", ".webp", source("网页用：同样清晰，比 JPEG 小三成左右")),
    "avif": ("AVIF", ".avif", source("更新的网页格式：文件最小，老软件可能打不开")),
}


@lru_cache(1)
def srgb_icc() -> bytes:
    from PIL import ImageCms
    return ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


def _clean_text(s: str | None, n: int = 200) -> str:
    s = "".join(ch for ch in (s or "") if ch >= " " and ch != "\x7f").strip()
    return s[:n]


def exif_with(ex: Image.Exif | None, artist: str = "", copyright: str = "") -> Image.Exif:
    """EXIF 的作者 / 版权只能是英文字符：中文名写进 XMP（Lightroom、Bridge、exiftool 都读）和 Windows 的「作者」。"""
    ex = ex if ex is not None else Image.Exif()
    if artist:
        if artist.isascii():
            ex[0x013B] = artist
        ex[0x9C9D] = (artist + "\0").encode("utf-16-le")        # XPAuthor：Windows 文件属性里的「作者」
    if copyright and copyright.isascii():
        ex[0x8298] = copyright
    ex[0x0131] = "Attune Photo"                                  # Software
    return ex


def _xml(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def xmp_packet(artist: str = "", copyright: str = "") -> bytes:
    parts = []
    if artist:
        parts.append(f"<dc:creator><rdf:Seq><rdf:li>{_xml(artist)}</rdf:li></rdf:Seq></dc:creator>")
    if copyright:
        parts.append(f'<dc:rights><rdf:Alt><rdf:li xml:lang="x-default">{_xml(copyright)}</rdf:li></rdf:Alt></dc:rights>')
    return ('<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>'
            '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            '<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/" '
            'xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmp:CreatorTool="Attune Photo">'
            + "".join(parts) + '</rdf:Description></rdf:RDF></x:xmpmeta><?xpacket end="w"?>').encode("utf-8")


def save(x: np.ndarray, path: Path, fmt: str, quality: int = 95, exif: Image.Exif | None = None,
         artist: str = "", copyright: str = "") -> Path:
    """x：float32 0..1 的 sRGB 图。返回实际写入的路径。"""
    artist, copyright = _clean_text(artist), _clean_text(copyright)
    if fmt not in FORMATS:
        raise ValueError(t("不认识的格式：{fmt}", fmt=fmt))
    if fmt in ("tiff16", "tiff8"):
        _write_tiff(x, path, 16 if fmt == "tiff16" else 8, exif, artist, copyright)
        return path
    im = Image.fromarray(np.rint(np.clip(x, 0, 1) * 255).astype(np.uint8))
    ex = exif_with(exif, artist, copyright)
    xmp = xmp_packet(artist, copyright)
    kw = dict(icc_profile=srgb_icc(), exif=ex.tobytes())
    if fmt == "png":
        from PIL.PngImagePlugin import PngInfo
        info = PngInfo()
        info.add_itxt("XML:com.adobe.xmp", xmp.decode("utf-8"))
        im.save(path, "PNG", optimize=False, compress_level=6, pnginfo=info, **kw)
        return path
    kw["xmp"] = xmp
    if fmt == "jpeg":
        im.save(path, "JPEG", quality=quality, subsampling=0 if quality >= 90 else 2, optimize=True, **kw)
    elif fmt == "webp":
        im.save(path, "WEBP", quality=quality, method=2, **kw)
    elif fmt == "avif":
        im.save(path, "AVIF", quality=max(40, quality - 15), **kw)
    return path


# ---------- TIFF：自己写，为了 16 位 RGB + ICC + 作者版权都能带上 ----------
_ASCII, _SHORT, _LONG, _RATIONAL, _UNDEF = 2, 3, 4, 5, 7


def _exif_strings(ex: Image.Exif | None) -> dict[int, str]:
    out = {}
    if ex is None:
        return out
    for tag in (0x010F, 0x0110, 0x0132):                         # Make, Model, DateTime
        v = ex.get(tag)
        if isinstance(v, str) and v.strip():
            out[tag] = _clean_text(v, 120)
    return out


def _compress_strips(d, rps):
    """每条独立压缩。按输入顺序收集结果，保持原来的条带偏移和文件内容。"""
    def compress(row):
        return zlib.compress(np.ascontiguousarray(d[row:row + rps]), 5)

    rows = range(0, len(d), rps)
    if len(rows) < 4:
        return [compress(row) for row in rows]
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(compress, rows))


def _write_tiff(x: np.ndarray, path: Path, bits: int, ex, artist: str, copyright: str):
    h, w = x.shape[:2]
    if bits == 16:
        a = np.rint(np.clip(x, 0, 1) * 65535).astype("<u2")
        d = a.copy()
        d[:, 1:] = a[:, 1:] - a[:, :-1]                          # 水平差分（Predictor 2），压缩率高很多
    else:
        a = np.rint(np.clip(x, 0, 1) * 255).astype(np.uint8)
        d = a.copy()
        d[:, 1:] = a[:, 1:] - a[:, :-1]
    rps = max(1, (1 << 20) // (w * 3 * bits // 8))              # 每条约 1 MB
    strips = _compress_strips(d, rps)

    tags: list[tuple[int, int, int, bytes]] = []               # (tag, type, count, 数据)

    def short(tag, *v):
        tags.append((tag, _SHORT, len(v), struct.pack(f"<{len(v)}H", *v)))

    def long_(tag, *v):
        tags.append((tag, _LONG, len(v), struct.pack(f"<{len(v)}I", *v)))

    def ascii_(tag, s):
        b = s.encode("utf-8") + b"\0"
        tags.append((tag, _ASCII, len(b), b))

    long_(256, w)
    long_(257, h)
    short(258, bits, bits, bits)
    short(259, 8)                                                # Adobe Deflate
    short(262, 2)                                                # RGB
    long_(273, *([0] * len(strips)))                             # StripOffsets：最后再填
    short(277, 3)
    long_(278, rps)
    long_(279, *[len(s) for s in strips])
    tags.append((282, _RATIONAL, 1, struct.pack("<II", 300, 1)))
    tags.append((283, _RATIONAL, 1, struct.pack("<II", 300, 1)))
    short(284, 1)                                                # chunky
    short(296, 2)                                                # 英寸
    short(317, 2)                                                # Predictor
    for tag, s in _exif_strings(ex).items():
        ascii_(tag, s)
    ascii_(305, "Attune Photo")
    if artist and artist.isascii():
        ascii_(315, artist)
    if copyright and copyright.isascii():
        ascii_(33432, copyright)
    xp = xmp_packet(artist, copyright)
    tags.append((700, 1, len(xp), xp))                           # XMP（中文作者名在这里）
    icc = srgb_icc()
    tags.append((34675, _UNDEF, len(icc), icc))
    tags.sort(key=lambda t: t[0])

    n = len(tags)
    ifd_off = 8
    data_off = ifd_off + 2 + 12 * n + 4
    blobs, entries = [], []
    pos = data_off
    for tag, typ, count, val in tags:
        if len(val) <= 4:
            entries.append(struct.pack("<HHI", tag, typ, count) + val.ljust(4, b"\0"))
        else:
            if pos % 2:
                blobs.append(b"\0")
                pos += 1
            entries.append(struct.pack("<HHII", tag, typ, count, pos))
            blobs.append(val)
            pos += len(val)
    if pos % 2:
        blobs.append(b"\0")
        pos += 1
    offsets = []
    for s in strips:
        offsets.append(pos)
        pos += len(s)
    # 把 StripOffsets 填回去
    k = [t[0] for t in tags].index(273)
    off_bytes = struct.pack(f"<{len(offsets)}I", *offsets)
    if len(off_bytes) <= 4:
        entries[k] = struct.pack("<HHI", 273, _LONG, len(offsets)) + off_bytes.ljust(4, b"\0")
    else:
        where = struct.unpack("<I", entries[k][8:12])[0]
        # 找到这段在 blobs 里的位置，原地替换
        cur = data_off
        for i, b in enumerate(blobs):
            if cur == where and len(b) == len(off_bytes):
                blobs[i] = off_bytes
                break
            cur += len(b)
        else:
            raise RuntimeError(t("TIFF 写入出错"))
    with atomic_output(path, ".part") as tmp, tmp.open("wb") as f:
        f.write(b"II*\0" + struct.pack("<I", ifd_off))
        f.write(struct.pack("<H", n) + b"".join(entries) + struct.pack("<I", 0))
        for b in blobs:
            f.write(b)
        for s in strips:
            f.write(s)


def read_back(path: Path) -> tuple[tuple[int, int], bytes | None]:
    """测试用：读回尺寸和 ICC。"""
    with Image.open(path) as im:
        return im.size, im.info.get("icc_profile")
