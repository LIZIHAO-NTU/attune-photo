import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

from attune import outfmt as O
from attune.exportplan import Plans, clean


def _img():
    yy, xx = np.mgrid[0:120, 0:180] / 180
    return np.stack([xx, yy, 0.4 + 0 * xx], -1).astype(np.float32)


def test_every_format_has_srgb_and_author():
    d = Path(tempfile.mkdtemp())
    ex = Image.Exif()
    ex[0x0110] = "TEST CAM"
    for f, (_, ext, _) in O.FORMATS.items():
        p = d / f"{f}{ext}"
        O.save(_img(), p, f, 90, ex, "测试作者", "© 2026 测试")
        with Image.open(p) as im:
            im.load()
            assert im.size == (180, 120), f
            assert im.info.get("icc_profile") == O.srgb_icc(), f
            xmp = im.info.get("xmp") or im.info.get("XML:com.adobe.xmp") or (im.tag_v2.get(700) if f.startswith("tiff") else b"")
            xmp = xmp.decode("utf-8") if isinstance(xmp, bytes) else xmp
            assert "测试作者" in xmp and "© 2026 测试" in xmp, f


def test_tiff16_keeps_precision():
    import cv2
    d = Path(tempfile.mkdtemp())
    x = _img()
    O.save(x, d / "a.tif", "tiff16")
    y = cv2.imread(str(d / "a.tif"), cv2.IMREAD_UNCHANGED)
    assert y.dtype == np.uint16
    assert np.abs(y[..., ::-1] / 65535 - x).max() < 1e-4


def test_tiff_parallel_matches_serial_bytes(tmp):
    import zlib
    from unittest.mock import patch

    def serial(d, rps):
        return [zlib.compress(np.ascontiguousarray(d[r:r + rps]).tobytes(), 5)
                for r in range(0, len(d), rps)]

    # 两种位深都有至少四条，且尾条不足整条。
    x = np.random.default_rng(0).random((1101, 1100, 3), dtype=np.float32)
    for fmt in ("tiff16", "tiff8"):
        with patch.object(O, "_compress_strips", serial):
            expected = O.save(x, tmp / "serial.tif", fmt)
        actual = O.save(x, tmp / "parallel.tif", fmt)
        assert actual.read_bytes() == expected.read_bytes()


def test_ascii_author_goes_to_exif():
    d = Path(tempfile.mkdtemp())
    O.save(_img(), d / "a.jpg", "jpeg", artist="Zhang San", copyright="(c) 2026 Zhang San")
    with Image.open(d / "a.jpg") as im:
        ex = im.getexif()
    assert ex[0x013B] == "Zhang San" and ex[0x8298] == "(c) 2026 Zhang San"


def test_plans_clean_save_delete():
    p = clean({"fmt": "evil", "size": "99999", "quality": 3, "naming": "x", "originals": "raw", "xmp": 0, "hack": 1})
    assert p["fmt"] == "jpeg" and p["size"] == 12000 and p["quality"] == 60 and p["naming"] == "stem"
    assert p["originals"] == "raw" and p["xmp"] is False and "hack" not in p
    P = Plans(Path(tempfile.mkdtemp()))
    assert P.read() == {"last": None, "saved": []}
    P.set_last({"fmt": "tiff16"})
    P.save("印刷", {"fmt": "tiff8", "sharpen": "print"})
    r = P.read()
    assert r["last"]["fmt"] == "tiff16" and r["saved"][0]["name"] == "印刷" and r["saved"][0]["plan"]["sharpen"] == "print"
    P.delete("印刷")
    assert P.read()["saved"] == []
