"""通过本机 HTTP 服务测试选片、调色和导出，只使用临时生成的照片。"""
import io
import json
import tempfile
import threading
import time
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

import numpy as np
from PIL import Image, ImageDraw

from attune.config import Config
from attune.server import App, make_handler


@contextmanager
def _server():
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        app = App(Config(root, model=root / "test.onnx", cpu=True), "测试")
        app.jobs = {}
        app._base_cache = {}
        app._dl = root / "下载"
        opener = build_opener(ProxyHandler({}))

        def request(path, body=None, *, status=200, mime="application/json"):
            if body is not None and not isinstance(body, bytes):
                body = json.dumps(body).encode()
            req = Request(f"http://127.0.0.1:{server.server_port}{path}", data=body,
                          headers={"Content-Type": "application/json"})
            try:
                response = opener.open(req, timeout=10)
            except HTTPError as e:
                response = e
            with response:
                data = response.read()
                assert response.code == status, (path, response.code, data[:300])
                assert response.headers.get_content_type() == mime
                return json.loads(data) if mime == "application/json" else data

        try:
            with ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app)) as server:
                thread = threading.Thread(target=server.serve_forever, args=(0.02,))
                thread.start()
                try:
                    yield request, root
                finally:
                    server.shutdown()
                    thread.join()
        finally:
            for job in app.jobs.values():
                job.thread.join(timeout=5)
            app.cat.close()


def _wait(request, job):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        state = request("/api/import/status?job=" + job)
        assert not state.get("error"), state
        if state["stage"] == "完成":
            return state
        time.sleep(0.05)
    raise AssertionError(f"任务超时：{state}")


class _TestEmbedder:
    # 建项目需要特征向量。只替换模型推理，保留照片解码和画质测量。
    provider = "测试"

    def __call__(self, images):
        return np.zeros(len(images)), np.eye(len(images), 8)


def _import(request, root):
    src = root / "原片"
    src.mkdir()
    for i in range(2):
        im = Image.new("RGB", (480, 320), (135, 125, 115))
        ImageDraw.Draw(im).rectangle((20 + i * 300, 30, 130 + i * 300, 240), fill="navy")
        exif = Image.Exif()
        exif[0x8769] = {36867: f"2026:01:02 10:0{i}:00"}
        im.save(src / f"photo{i}.jpg", exif=exif)
    with patch("attune.importer._embedder", return_value=_TestEmbedder()):
        job = request("/api/import", {"folder": str(src), "by_shoot_date": True})
        result = _wait(request, job["job"])
    assert result["n"] == 2, result
    return result["project"]


def test_project_toggle_and_export():
    with _server() as (request, root):
        assert request("/api/projects")["projects"] == []
        pid = _import(request, root)
        summary, = request("/api/projects")["projects"]
        assert summary["id"] == pid and summary["day"] == "2026-01-02"
        path = "/api/project?id=" + pid
        project = request(path)
        assert project["id"] == pid and len(project["items"]) == 2
        sid = project["items"][0]["id"]
        selected = set(project["selected"])
        for on in ((False, True) if sid in selected else (True, False, True)):
            if on:
                selected.add(sid)
            else:
                selected.discard(sid)
            result = request("/api/toggle", dict(project=pid, id=sid, on=on))
            assert result["selected"] == request(path)["selected"] == sorted(selected)
            assert request("/api/projects")["projects"][0]["selected"] == len(selected)

        dest = root / "导出"
        job = request("/api/export", dict(project=pid, folder=str(dest), fmt="jpeg", xmp=False))
        state = _wait(request, job["job"])
        assert state["done"] == state["total"] == len(selected)
        files = list(dest.rglob("*.jpg"))
        assert {p.stem for p in files} == {s["name"] for s in project["items"] if s["id"] in selected}
        for path in files:
            with Image.open(path) as im:
                assert im.format == "JPEG"
                im.load()


def test_crop_wb_and_look():
    with _server() as (request, root):
        pid = _import(request, root)
        sid = request("/api/project?id=" + pid)["items"][0]["id"]
        result = request(f"/api/crop/suggest?id={sid}&aspect=1")
        assert result["aspect"] == 1.5 and result["crops"]
        for crop in result["crops"]:
            for pos, size in (("x", "w"), ("y", "h")):
                assert 0 <= crop[pos] < crop[pos] + crop[size] <= 1.00001
        wb = request(f"/api/wb?id={sid}&x=0.5&y=0.5")
        assert np.isfinite([wb["temp"], wb["tint"]]).all()
        data = request(f"/look/{sid}?w=240", mime="image/jpeg")
        with Image.open(io.BytesIO(data)) as im:
            assert im.format == "JPEG" and im.size == (240, 160)
            im.load()


def test_export_plans():
    with _server() as (request, root):
        path = "/api/export/plans"
        assert request(path)["saved"] == []
        plan = dict(fmt="jpeg", size=1600, quality=87)
        saved = request(path, dict(action="save", name="小图", plan=plan))
        assert saved["saved"] == request(path)["saved"]
        item, = saved["saved"]
        assert item["name"] == "小图" and plan.items() <= item["plan"].items()
        assert request(path, dict(action="delete", name="小图"))["saved"] == []
        assert request(path)["saved"] == []


def test_invalid_requests():
    with _server() as (request, root):
        for path, body, status in [
            ("/api/project?id=missing", None, 404),
            ("/api/toggle", dict(project="missing", id=1, on=True), 404),
            ("/api/project", None, 400),
            ("/api/toggle", {}, 400),
            ("/api/toggle", b"{", 400),
            ("/api/toggle", [], 400),
        ]:
            assert request(path, body, status=status)["error"]
            assert request("/api/projects")["projects"] == []


def test_shutter_text():
    from attune.server import _shutter
    assert _shutter(1 / 250) == "1/250s" and _shutter(0.5) == "1/2s"
    assert _shutter(2) == "2s" and _shutter(30) == "30s" and _shutter(1.3) == "1.3s"   # 长曝光不能写成 1/0s
    assert _shutter(None) == "?s"
