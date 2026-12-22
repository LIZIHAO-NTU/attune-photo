"""原片读不到（移动硬盘拔了、文件被挪走）时：缩略图用缓存接着选片，调整页说清楚原因。"""
from unittest.mock import patch

import numpy as np
from PIL import Image

from test_api import _TestEmbedder, _server, _wait


def test_unplugged_drive_keeps_thumbs_and_explains_edits():
    with _server() as (request, root):
        src = root / "移动硬盘"
        src.mkdir()
        rng = np.random.default_rng(0)
        for i in range(2):
            exif = Image.Exif()
            exif[0x8769] = {36867: f"2026:01:02 10:00:0{i}"}
            Image.fromarray((rng.random((300, 450, 3)) * 255).astype(np.uint8)).save(src / f"p{i}.jpg", exif=exif)
        with patch("attune.importer._embedder", return_value=_TestEmbedder()):
            pid = _wait(request, request("/api/import", {"folder": str(src)})["job"])["project"]
        ids = [i["id"] for i in request("/api/project?id=" + pid)["items"]]
        assert request(f"/thumb/{ids[0]}?s=440", mime="image/jpeg")[:2] == b"\xff\xd8"      # 插着硬盘时看过
        for f in src.iterdir():
            f.unlink()                                                                      # 拔掉硬盘
        small = request(f"/thumb/{ids[0]}?s=200", mime="image/jpeg")                          # 没看过的尺寸：用缓存缩
        assert small[:2] == b"\xff\xd8"
        request(f"/thumb/{ids[1]}?s=200", status=404)                                       # 从没看过的：404，界面换占位图
        r = request(f"/look/{ids[0]}?style=%E6%9C%AC%E8%89%B2&s=1&w=1400", status=404)
        assert r["missing"] is True and r["error"]
        request(f"/orig/{ids[0]}?w=1400", status=404)
