"""别的品牌的 RAW：没有 JPEG 预览时自己显一张；拍摄信息从文件头读；X-Trans 的预览不留彩点。"""
import contextlib
import struct
from types import SimpleNamespace as N
from unittest.mock import patch

import numpy as np

from attune import benshe, imageio


def _tiff(rows):
    """rows：[(tag, 类型, 值)]，类型 2 = 文字，3 = 短整数，5 = 分数。"""
    at, blob, out = 8 + 2 + 12 * len(rows) + 4, b"", b""
    for tag, kind, v in rows:
        b = v.encode() + b"\0" if kind == 2 else struct.pack("<HH", v, 0) if kind == 3 else struct.pack("<II", *v)
        n = len(b) if kind == 2 else 1
        out += struct.pack("<HHI", tag, kind, n) + (b.ljust(4, b"\0") if len(b) <= 4 else struct.pack("<I", at + len(blob)))
        blob += b if len(b) > 4 else b""
    return b"II*\0" + struct.pack("<IH", 8, len(rows)) + out + bytes(4) + blob


def _cr3(path):
    box = lambda k, b: struct.pack(">I", len(b) + 8) + k + b
    cmt1 = _tiff([(272, 2, "Canon EOS R8")])
    cmt2 = _tiff([(33434, 5, (1, 100)), (33437, 5, (16, 1)), (34855, 3, 200), (36867, 2, "2023:05:20 15:49:14"), (42036, 2, "EF24-105mm")])
    path.write_bytes(box(b"ftyp", b"crx ") + box(b"CMT1", cmt1) + box(b"CMT2", cmt2) + bytes(64))
    return path


class _Raw:
    sizes = N(flip=5, width=60, height=40)

    def extract_thumb(self):
        raise NotImplementedError("thumb type: 4")

    def postprocess(self, **kw):
        return np.full((30, 20, 3), 90, np.uint8)


def test_raw_without_jpeg_preview_still_opens(tmp):
    """佳能开了 HDR PQ：预览是 HEVC，以前整张导入不了。"""
    p = _cr3(tmp / "a.CR3")
    with patch.object(imageio, "open_raw", lambda q: contextlib.nullcontext(_Raw())):
        e = imageio.scan_exif(p)
        assert (e["model"], e["lens"], e["iso"], e["fnum"], e["shot_time"]) == ("Canon EOS R8", "EF24-105mm", 200, 16, "2023-05-20 15:49:14")
        assert (e["width"], e["height"]) == (20, 30)                      # 显出来的已经转正，不再转一次
        assert imageio.load_preview(p, 64).size == (20, 30)
        assert imageio.iso_of(p) == 200 and abs(imageio.light_of(p) - 13.64) < 0.01
        assert imageio._raw_thumb(p, True) == (None, 0)                   # 有同名 JPG 就不用自己显


def test_xtrans_preview_is_not_binned(tmp):
    """6×6 排列：预览要完整解码再缩小；普通排列照旧用半尺寸。"""
    p = tmp / "a.RAF"
    p.write_bytes(b"raw")
    for pattern, half in (((6, 6), False), ((2, 2), True)):
        seen = {}

        def post(**kw):
            seen.update(kw)
            return np.full((40, 60, 3) if kw["half_size"] else (80, 120, 3), 9000, np.uint16)
        raw = N(sizes=N(width=120, height=80, flip=0), raw_pattern=np.zeros(pattern), postprocess=post)
        with patch.object(benshe, "open_raw", lambda q: contextlib.nullcontext(raw)), \
                patch.object(benshe, "reading", lambda q: contextlib.nullcontext()), \
                patch.object(benshe, "read_lens", lambda q: None), patch("attune.lensdb.profile", lambda q: None):
            x = benshe.decode_linear(p, 60)[0]
        assert seen["half_size"] is half and x.shape[:2] == (40, 60)
