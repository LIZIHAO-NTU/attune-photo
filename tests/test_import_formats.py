"""导入前先看格式：RAW 和 JPG 都有时让用户选；只要一种时，不能动到别的项目。"""
from contextlib import nullcontext
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from test_api import _server
from test_import_into import _run


def _card(root):
    """2 组同名的 RAW+JPG、1 张只有 RAW、1 张只有 JPG。RAW 是假的，读的时候换成一张预览。"""
    src = root / "卡"
    src.mkdir()
    for i, name in enumerate(("A.JPG", "A.NEF", "B.JPG", "B.NEF", "C.NEF", "D.JPG")):
        exif = Image.Exif()
        exif[0x8769] = {36867: datetime(2026, 1, 2, 11, i).strftime("%Y:%m:%d %H:%M:%S")}
        with (src / name).open("wb") as f:
            Image.new("RGB", (480, 320), (60 + 30 * i, 120, 110)).save(f, "JPEG", exif=exif)
    return src


def _kinds(request, pid, app_root):
    import sqlite3
    from contextlib import closing
    ids = [i["id"] for i in request("/api/project?id=" + pid)["items"]]
    with closing(sqlite3.connect(next(app_root.rglob("catalog.sqlite")))) as db:
        rows = [db.execute("SELECT stem, raw IS NOT NULL, jpg IS NOT NULL FROM shots WHERE id=?", (i,)).fetchone() for i in ids]
    return sorted(rows)


def test_formats_are_counted_before_import():
    with _server() as (request, root):
        src = _card(root)
        ask = lambda **b: request("/api/import/check", b)
        assert ask(folder=str(src)) == dict(raw=3, jpg=3, all=4, other=False)
        assert ask(items=[str(src / "A.JPG"), str(src / "D.JPG")]) == dict(raw=0, jpg=2, all=2, other=False), "只拖 JPG 不用问"
        assert ask(items=[str(src / "A.JPG"), str(src / "C.NEF")]) == dict(raw=1, jpg=1, all=2, other=False)
        assert "error" in request("/api/import/check", {"folder": str(root / "没有")}, status=400)


def test_one_format_only_and_other_projects_stay_whole():
    with _server() as (request, root):
        src = _card(root)
        preview = (src / "A.JPG").read_bytes()
        raw_file = SimpleNamespace(sizes=SimpleNamespace(flip=0), extract_thumb=lambda: SimpleNamespace(data=preview))
        with patch("rawpy.imread", side_effect=lambda path: nullcontext(raw_file)):
            both = _run(request, src)["project"]
            whole = [("A", 1, 1), ("B", 1, 1), ("C", 1, 0), ("D", 0, 1)]
            assert _kinds(request, both, root) == whole
            raw = _run(request, src, kind="raw")["project"]
            assert _kinds(request, raw, root) == [("A", 1, 0), ("B", 1, 0), ("C", 1, 0)]
            jpg = _run(request, src, kind="jpg")["project"]
            assert _kinds(request, jpg, root) == [("A", 0, 1), ("B", 0, 1), ("D", 0, 1)]
            assert _kinds(request, both, root) == whole, "别的项目里的照片少了文件"
            again = _run(request, src, kind="raw", into=both)
            assert again["added"] == 0, "同一张照片重复加进了项目"
            assert _run(request, src, into=raw)["added"] == 1      # 只差那张只有 JPG 的
            some = _run(request, None, items=[str(src / "A.JPG"), str(src / "C.NEF")], kind="raw")["project"]
            assert _kinds(request, some, root) == [("C", 1, 0)], "没拖进来的 A.NEF 不该被带进来"
