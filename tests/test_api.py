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
def _server(with_model=True):
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        model = root / "test.onnx"
        if with_model:
            model.write_bytes(b"test model")
        app = App(Config(root, model=model, cpu=True), "测试")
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


def test_page_leaving_is_not_an_error():
    """切照片时网页会取消旧请求，这不是出错，不能记进反馈里。"""
    import socket
    import struct
    from attune import feedback
    with _server() as (request, _):
        port = int(request.__closure__[[c for c in request.__code__.co_freevars].index("server")].cell_contents.server_port)
        feedback.RECENT.clear()
        with patch("attune.server._WEB_DIR") as folder:
            slow = folder.__truediv__.return_value
            slow.is_symlink.return_value, slow.is_file.return_value = False, True
            slow.read_bytes.side_effect = lambda: time.sleep(0.2) or b"x" * 8_000_000
            for _ in range(3):
                s = socket.create_connection(("127.0.0.1", port))
                s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh" if __import__("os").name == "nt" else "ii", 1, 0))
                s.sendall(b"GET /web/app.js HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
                time.sleep(0.1)             # 等服务端读到请求再断开
                s.close()
            time.sleep(0.8)
        assert not feedback.RECENT, list(feedback.RECENT)


class _TestEmbedder:
    # 建项目需要特征向量。只替换模型推理，保留照片解码和画质测量。
    provider = "测试"

    def __call__(self, images):
        return np.eye(len(images), 8)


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


def test_quiz_crop_rejects_invalid_bounds_before_crop():
    preview = Image.new("RGB", (900, 600), "navy")
    with _server() as (request, root), patch.object(App, "path_of", return_value=root / "test.jpg"), \
            patch("attune.server.load_preview", return_value=preview) as load, \
            patch.object(Image.Image, "crop", autospec=True, side_effect=Image.Image.crop) as crop:
        for query in ("x=0&y=0&w=2&h=1", "x=.75&y=0&w=.5&h=1", "x=0&y=1&w=1&h=.1",
                      "x=-.1&y=0&w=1&h=1", "x=0&y=0&w=1&h=-.1", "x=0&y=0&w=0&h=1",
                      "x=nan&y=0&w=1&h=1", "x=0&y=0&w=1&h=inf", "x=0&y=0&w=abc&h=1"):
            assert request("/qcrop/1?" + query, status=400)["error"]
        load.assert_not_called()
        assert request("/qcrop/1?x=0&y=0&w=.00001&h=1", status=400)["error"]
        load.return_value = Image.new("RGB", (901, 900))
        assert request("/qcrop/1?x=0&y=0&w=1&h=1", status=400)["error"]
        crop.assert_not_called()

        load.return_value = preview
        data = request("/qcrop/1?x=.1&y=0&w=.9&h=1", mime="image/jpeg")
        with Image.open(io.BytesIO(data)) as im:
            assert im.format == "JPEG" and im.size == (520, 385)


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


def test_export_skips_unreadable_photo_and_keeps_order():
    with _server() as (request, root):
        pid = _import(request, root)
        items = request("/api/project?id=" + pid)["items"]
        for s in items:
            request("/api/toggle", dict(project=pid, id=s["id"], on=True))
        ids = [s["id"] for s in items]
        body = dict(project=pid, fmt="jpeg", xmp=False, naming="custom", prefix="x")
        many = ids * 4
        state = _wait(request, request("/api/export", dict(body, folder=str(root / "many"), ids=many))["job"])
        names = sorted(p.stem for p in (root / "many").rglob("*.jpg"))
        assert state["done"] == 8 and names == [f"x_{i:03d}" for i in range(1, 9)]
        pics = [np.asarray(Image.open(root / "many" / f"{n}.jpg").convert("L"), float) for n in names]
        assert all(np.abs(pics[i] - pics[i + 2]).mean() < 0.1 for i in range(6))       # 并行后顺序没乱
        assert np.abs(pics[0] - pics[1]).mean() > 1
        sorted((root / "原片").iterdir())[0].write_bytes(b"broken")
        state = _wait(request, request("/api/export", dict(body, folder=str(root / "one")))["job"])
        assert state["failed_total"] == 1 and len(list((root / "one").rglob("*.jpg"))) == 1


def test_save_current_look_as_own_style():
    from urllib.parse import quote
    with _server() as (request, root):
        pid = _import(request, root)
        sid = request("/api/project?id=" + pid)["items"][0]["id"]

        def look(style, s=1.0, ops=None):
            data = request(f"/look/{sid}?w=400&style={quote(style)}&s={s}" + (f"&t={quote(json.dumps(ops))}" if ops else ""), mime="image/jpeg")
            return np.asarray(Image.open(io.BytesIO(data)), float)
        ops = {"exposure": 0.4, "contrast": 0.2, "temp": -0.3}
        before = look("港风", 0.6, ops)
        name = request("/api/style/save", dict(name="我的夜景", style="港风", strength=0.6, tweak=ops))["name"]
        assert np.abs(look(name) - before).max() <= 1                       # 存完画面不变
        again = request("/api/style/save", dict(name="我的夜景", style=name, strength=0.5, tweak={"exposure": -0.2}))["name"]
        assert again != name and np.abs(look(again) - look(name, 0.5, {"exposure": -0.2})).max() <= 1   # 可以一层层存
        code = request("/api/style/code", dict(name=again))["code"]
        clash = request("/api/style/import_code", dict(code=code))           # 同名：先问，不直接存
        assert clash["conflict"] == again and clash["can_overwrite"] and clash["suggest"] != again
        shared = request("/api/style/import_code", dict(code=code, name=clash["suggest"]))["name"]
        assert shared == clash["suggest"]
        assert np.abs(look(shared) - look(again)).max() == 0                # 分享码带得走
        assert request("/api/style/import_code", dict(code=code, name=again, overwrite=True))["name"] == again
        request("/api/style/save", dict(name="空", style="本色", tweak={}), status=400)
        request("/api/style/save", dict(name=" ", style="港风"), status=400)
        assert request("/api/style/delete", dict(name=name)) == {"ok": True}
        assert name not in [s["name"] for s in request("/api/styles") + request("/api/profile")["styles"]]
        assert np.abs(look(name) - before).max() <= 1                       # 删掉以后，用过它的照片照旧
