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
        raw = N(sizes=N(width=120, height=80, flip=0), raw_pattern=np.zeros(pattern), postprocess=post,
                num_colors=3, rgb_xyz_matrix=np.ones((4, 3)), color_matrix=np.ones((3, 4)))
        with patch.object(benshe, "open_raw", lambda q: contextlib.nullcontext(raw)), \
                patch.object(benshe, "reading", lambda q: contextlib.nullcontext()), \
                patch.object(benshe, "read_lens", lambda q: None), patch("attune.lensdb.profile", lambda q: None):
            x = benshe.decode_linear(p, 60)[0]
        assert seen["half_size"] is half and x.shape[:2] == (40, 60)


def test_nikon_high_efficiency_says_what_to_do(tmp):
    """「高效率」压缩解不开：说清楚原因和办法，不说文件损坏。新版解码库能解开，读不了就是真的坏了。"""
    from unittest.mock import patch
    import rawpy

    def nef(kind):
        note = b"II*\0" + struct.pack("<IH", 8, 1) + struct.pack("<HHII", 0x51, 7, 20, 26) + bytes(4) + b"01020501\0\0" + struct.pack("<H", kind) + bytes(8)
        p = tmp / f"{kind}.NEF"
        p.write_bytes(b"II*\0" + bytes(60) + b"Nikon\0\x02\x11\0\0" + note)
        return p
    for kind, he in ((13, True), (14, True), (3, False)):
        assert imageio.nikon_he(nef(kind)) is he
        for version in ((0, 22, 2), (0, 23, 0)):
            try:
                with patch.object(rawpy, "libraw_version", version), imageio.reading(nef(kind)):
                    raise rawpy.LibRawFileUnsupportedError(b"x")
            except imageio.OriginalError as e:
                assert ("无损压缩" in str(e)) is (he and version < (0, 23))
    assert not imageio.nikon_he(tmp / "没有.NEF")


def test_new_cameras_borrow_the_matrix_of_the_same_sensor(tmp):
    """LibRaw 还不认识颜色的新机型：借同款传感器的矩阵，中性灰和白不能变色。"""
    from types import SimpleNamespace

    import numpy as np
    from PIL import Image

    from attune import camcolor
    none, some = np.zeros((4, 3)), np.ones((4, 3))
    raw = lambda n, xyz, own: SimpleNamespace(num_colors=n, rgb_xyz_matrix=xyz, color_matrix=own)
    assert camcolor.missing(raw(3, none, none))
    assert not camcolor.missing(raw(3, some, none))
    assert not camcolor.missing(raw(3, none, some))          # DNG 自己带着
    assert not camcolor.missing(raw(1, none, none))          # 黑白机
    for v in camcolor.SAME_SENSOR.values():
        m = camcolor.to_srgb(v)
        assert np.allclose(m @ np.ones(3), 1, atol=1e-5)
        assert (np.diag(m) > 1.2).all()                      # 颜色变得更鲜明，不是更灰
    for name, known in (("X-E5", True), ("Z5_2", True), ("NIKON Z50_2", True), ("X-T5", False)):
        e = Image.Exif()
        e[272] = name
        p = tmp / f"{name}.jpg"
        Image.new("RGB", (8, 8)).save(p, exif=e)
        assert (camcolor.matrix_for(p) is not None) is known
