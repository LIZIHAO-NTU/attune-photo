"""画面分析模型点了才下载：没有模型时导入的项目，下载后补上推荐；读不出的照片留在项目里；已选的保留。"""
from pathlib import Path
from unittest.mock import patch

from attune import vision_model as V
from test_api import _TestEmbedder, _server, _wait
from test_import_robust import _timed_photo


def _manual_project(request, root):
    src = root / "照片"
    src.mkdir()
    for minute in range(30, 36):
        _timed_photo(src / f"p{minute}.jpg", f"2026:01:02 10:{minute}:00")
    job = request("/api/import", {"folder": str(src), "by_shoot_date": True})
    state = _wait(request, job["job"])
    return state["project"]


def test_download_then_analyze_projects_imported_without_model():
    with _server(with_model=False) as (request, root):
        pid = _manual_project(request, root)
        assert request("/api/project?id=" + pid)["auto_cull"] is False
        v = request("/api/vision")
        assert v == dict(ready=False, mb=round(V.SIZE / 2 ** 20), waiting=1, photos=6)
        got = []

        def fake_download(data, progress=None, cancel=None):
            p = V.path(data)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"model")
            got.append(p)
            return p
        with patch.object(V, "download", fake_download), patch("attune.importer._embedder", return_value=_TestEmbedder()):
            job = request("/api/vision/start", {})["job"]
            state = _wait(request, job)
        assert state["projects"] == 1 and got
        project = request("/api/project?id=" + pid)
        assert project["auto_cull"] is True and len(project["items"]) == 6
        assert any(i["status"] == "pick" for i in project["items"])
        assert project["selected"], "一张都没选过：按推荐选上"
        assert request("/api/vision") == dict(ready=True, mb=round(V.SIZE / 2 ** 20), waiting=0, photos=0)


def test_analyze_keeps_your_selection_and_unreadable_photos():
    with _server(with_model=False) as (request, root):
        pid = _manual_project(request, root)
        project = request("/api/project?id=" + pid)
        mine = project["items"][2]["id"]
        request("/api/toggle", {"project": pid, "id": mine, "on": True})       # 没有推荐时自己选了一张
        broken = project["items"][4]
        (root / "照片" / (broken["name"] + ".jpg")).write_bytes(b"not a jpeg any more")
        (root / "test.onnx").write_bytes(b"model")          # 模型已经有了：只分析，不下载
        with patch("attune.importer._embedder", return_value=_TestEmbedder()), \
                patch.object(V, "download", side_effect=AssertionError("不该下载")):
            state = _wait(request, request("/api/vision/start", {})["job"])
        assert state["projects"] == 1
        project = request("/api/project?id=" + pid)
        assert project["auto_cull"] and len(project["items"]) == 6
        assert project["selected"] == [mine]
        assert any(i["id"] == broken["id"] and i["status"] == "rest" for i in project["items"])
