import shutil

from PIL import Image, ImageDraw

from test_api import _TestEmbedder, _import, _server, _wait
from unittest.mock import patch


def _card(root, name, k):
    src = root / name
    src.mkdir()
    for i in range(k):
        im = Image.new("RGB", (480, 320), (100 + 30 * i, 125, 115))
        ImageDraw.Draw(im).ellipse((40 + 60 * i, 30, 200 + 60 * i, 240), fill="darkred")
        exif = Image.Exif()
        exif[0x8769] = {36867: f"2026:01:02 11:0{i}:00"}
        im.save(src / f"card2_{i}.jpg", exif=exif)
    return src


def _run(request, folder, **more):
    with patch("attune.importer._embedder", return_value=_TestEmbedder()):
        job = request("/api/import", dict(folder=str(folder), **more))
        return _wait(request, job["job"])


def test_second_card_goes_into_the_same_project():
    with _server() as (request, root):
        pid = _import(request, root)
        before = request("/api/project?id=" + pid)
        keep = before["items"][0]["id"]
        request("/api/toggle", dict(project=pid, id=keep, on=True))
        request("/api/stars", dict(project=pid, id=keep, n=3))
        s = _run(request, _card(root, "第二张卡", 3), into=pid)
        assert s["project"] == pid and s["added"] == 3 and s["n"] == 5
        after = request("/api/project?id=" + pid)
        assert len(after["items"]) == 5 and keep in after["selected"]
        assert {i["id"]: i["stars"] for i in after["items"]}[keep] == 3
        times = [i["time"] for i in after["items"]]
        assert len(request("/api/projects")["projects"]) == 1
        again = _run(request, root / "第二张卡", into=pid)           # 再导一次同一张卡：不重复
        assert again["added"] == 0 and len(request("/api/project?id=" + pid)["items"]) == 5


def test_into_missing_project_is_refused():
    with _server() as (request, root):
        _import(request, root)
        try:
            _run(request, root / "原片", into="20990101-000000")
        except Exception as e:
            assert "404" in str(e) or "没有这个项目" in str(e), e
        else:
            raise AssertionError("should refuse")
