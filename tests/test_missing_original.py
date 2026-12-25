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
        assert request("/api/project?id=" + pid)["missing"] == 0
        for f in src.iterdir():
            f.unlink()                                                                      # 拔掉硬盘
        assert request("/api/project?id=" + pid)["missing"] == 2                           # 选片页顶上提示
        small = request(f"/thumb/{ids[0]}?s=200", mime="image/jpeg")                          # 没看过的尺寸：用缓存缩
        assert small[:2] == b"\xff\xd8"
        request(f"/thumb/{ids[1]}?s=200", status=404)                                       # 从没看过的：404，界面换占位图
        r = request(f"/look/{ids[0]}?style=%E6%9C%AC%E8%89%B2&s=1&w=1400", status=404)
        assert r["missing"] is True and r["error"]
        request(f"/orig/{ids[0]}?w=1400", status=404)


def test_relink_after_drive_letter_changed():
    import os
    import sqlite3
    import string
    import sys
    if sys.platform != "win32":                                      # 只有 Windows 有盘符
        return
    with _server() as (request, root):
        src = root / "卡"
        src.mkdir()
        exif = Image.Exif()
        exif[0x8769] = {36867: "2026:01:02 10:00:00"}
        Image.fromarray(np.full((200, 300, 3), 128, np.uint8)).save(src / "a.jpg", exif=exif)
        with patch("attune.importer._embedder", return_value=_TestEmbedder()):
            pid = _wait(request, request("/api/import", {"folder": str(src)})["job"])["project"]
        sid = request("/api/project?id=" + pid)["items"][0]["id"]
        gone = next(c for c in reversed(string.ascii_uppercase) if not os.path.exists(f"{c}:\\"))
        db = sqlite3.connect(str(next(root.glob("*.sqlite"))), timeout=30)
        real = db.execute("SELECT jpg FROM shots WHERE id=?", (sid,)).fetchone()[0]
        with db:                                                     # 上次插的时候是另一个盘符
            db.execute("UPDATE shots SET jpg=? WHERE id=?", (gone + ":" + os.path.splitdrive(real)[1], sid))
        db.close()
        request(f"/look/{sid}?style=%E6%9C%AC%E8%89%B2&s=1&w=600", status=404)
        assert request("/api/project?id=" + pid)["missing"] == 1
        assert request("/api/relink", {"project": pid}) == {"fixed": 1, "still": 0}
        assert request("/api/project?id=" + pid)["missing"] == 0
        assert request(f"/look/{sid}?style=%E6%9C%AC%E8%89%B2&s=1&w=600", mime="image/jpeg")[:2] == b"\xff\xd8"
        assert request("/api/relink", {"project": pid}) == {"fixed": 0, "still": 0}
