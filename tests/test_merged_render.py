import tempfile
from pathlib import Path

import cv2
import numpy as np

from attune.benshe import decode_linear, is_merged


def test_merged_tiff_is_developed_like_raw_but_other_tiffs_are_not():
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        a = (np.random.default_rng(0).random((60, 90, 3)) * 65535).astype(np.uint16)
        for p in (d / "merged" / "pano_x_3.tif", d / "merged" / "hdr_x_3.tif", d / "exports" / "pano_x_3.tif"):
            p.parent.mkdir(exist_ok=True)
            assert cv2.imwrite(str(p), a)
        assert decode_linear(d / "merged" / "pano_x_3.tif", 200)[1] is True
        assert decode_linear(d / "merged" / "hdr_x_3.tif", 200)[1] is True
        assert decode_linear(d / "exports" / "pano_x_3.tif", 200)[1] is False   # 别处导出的 TIFF 已经调过色
        assert not is_merged(d / "merged" / "photo.tif")
