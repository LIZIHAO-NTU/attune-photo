"""坏文件不连累别的、任务取消、删除项目、清除缓存、导出页小图。"""
import re
import threading
import time
from pathlib import Path
from unittest.mock import patch

from attune.config import Config
from attune.exporter import ExportJob
from attune.importer import ImportJob
from attune.prefs import Profile
from attune.server import App
from test_api import _import, _server, _TestEmbedder


def _stage(request, job, want):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        state = request("/api/import/status?job=" + job)
        if state["status"] != "running":
            assert state["status"] == want, state
            return state
        time.sleep(0.03)
    raise AssertionError(state)


def test_one_broken_project_keeps_home_working():
    with _server() as (request, root):
        pid = _import(request, root)
        bad = root / "projects" / "20200101-000000.json"
        bad.write_bytes(b'{"id": "2020')
        got = request("/api/projects")
        assert [p["id"] for p in got["projects"]] == [pid] and got["broken"] == 1
        assert bad.read_bytes() == b'{"id": "2020'                # 坏文件原样留着
        assert request("/api/project?id=" + pid)["id"] == pid


def test_half_written_event_is_skipped(tmp):
    p = Profile(tmp, "甲")
    p.log("keep", shot=1)
    with p.events.open("ab") as f:
        f.write('{"t": "2026", "kind": "ke中'.encode()[:-1])     # 断电：半行，最后一个字也只写了一半
    assert [e["shot"] for e in p.read_events()] == [1]
    p.log("keep", shot=2)                                        # 新的一条不能接在坏的那行后面
    assert [e["shot"] for e in p.read_events()] == [1, 2]


def test_unanalysed_photo_is_still_cached():
    from attune import color_learn
    with _server() as (request, root):
        _import(request, root)
        app = App(Config(root, cpu=True), "测试")
        try:
            sid = app.projects.all()[0]["shots"][0]
            (app.profile.slot_dir() / "benshe_scene.npz").write_bytes(b"x")
            with patch.object(app.cat, "features", side_effect=KeyError(sid)):
                a = app.base_render(sid)
                assert app.base_render(sid) is a

            class Bias:
                base = 2
                load = load_or_none = classmethod(lambda cls, p: cls())

                def predict(self, e):
                    return None
            color_learn._models.clear()
            with patch("attune.benshe_learn.SceneBias", Bias):
                assert app.base_render(sid) is not a              # 分析完以后要按偏好重做
        finally:
            app.cat.close()


def test_cancel_import_leaves_no_project(tmp):
    from PIL import Image
    src = tmp / "卡"
    src.mkdir()
    for i in range(3):
        Image.new("RGB", (64, 48), (i * 40, 90, 60)).save(src / f"{i}.jpg")
    model = tmp / "m.onnx"
    model.write_bytes(b"x")
    data = tmp / "data"
    data.mkdir()
    app = App(Config(data, model=model, cpu=True), "测试")
    try:
        job = ImportJob(app, str(src))

        def slow(*a, progress, **k):
            progress(1, 3)
            job.cancel()
            progress(2, 3)
            raise AssertionError("取消以后不该继续")
        with patch("attune.importer.extract", slow), patch("attune.importer._embedder", return_value=_TestEmbedder()):
            job._run()
        assert job.state["stage"] == "已取消" and not job.state["error"], job.state
        assert app.projects.all() == [] and len(list(src.iterdir())) == 3
    finally:
        app.cat.close()


def test_cancel_export_keeps_finished_photos():
    with _server() as (request, root):
        pid = _import(request, root)
        ids = [i["id"] for i in request("/api/project?id=" + pid)["items"]]
        go, real = threading.Event(), ExportJob._render

        def render(self, row, *a):
            if row["id"] == ids[1]:
                go.wait(10)
            return real(self, row, *a)
        with patch.object(ExportJob, "_render", render):
            job = request("/api/export", {"project": pid, "folder": str(root / "out"), "ids": ids, "xmp": False})["job"]
            deadline = time.monotonic() + 10
            while request("/api/import/status?job=" + job)["done"] < 1 and time.monotonic() < deadline:
                time.sleep(0.03)
            request("/api/project/delete", {"id": pid}, status=400)   # 还在导出，不能删
            request("/api/job/cancel", {"job": job})
            state = _stage(request, job, "cancelled")
            go.set()
        assert state["saved"] == 1
        assert len(list((root / "out").iterdir())) == 1              # 导出好的留着，没有半个文件


def test_delete_and_restore_project():
    with _server() as (request, root):
        pid = _import(request, root)
        record = root / "projects" / f"{pid}.json"
        before = record.read_bytes()
        request("/api/project/delete", {"id": pid})
        assert request("/api/projects")["projects"] == []
        assert len(list((root / "原片").iterdir())) == 2
        request("/api/project?id=" + pid, status=404)
        request("/api/project/restore", {"id": pid})
        assert record.read_bytes() == before
        request("/api/project/restore", {"id": pid}, status=400)
        request("/api/project/delete", {"id": "deleted/" + pid}, status=404)


def test_clear_cache_only_touches_cache():
    with _server() as (request, root):
        pid = _import(request, root)
        sid = request("/api/project?id=" + pid)["items"][0]["id"]
        first = request(f"/thumb/{sid}?s=200", mime="image/jpeg")
        ai = root / "cache" / "aidenoise"
        ai.mkdir(parents=True)
        (ai / "a.npy").write_bytes(b"x" * 50)
        (ai / "b.part.npy").write_bytes(b"x")                       # 正在写的不碰
        info = request("/api/cache")
        assert info["thumbs"] > 0 and info["ai"] == 50
        others = {p for p in root.rglob("*") if p.is_file() and p.parent.name not in ("thumbs", "aidenoise")}
        got = request("/api/cache/clear", {"kinds": ["thumbs"]})
        assert got["thumbs"] == 0 and got["ai"] == 50 and got["freed"] == info["thumbs"]
        assert request("/api/cache/clear", {"kinds": ["ai"]})["ai"] == 0
        assert (ai / "b.part.npy").exists()
        assert all(p.exists() for p in others if not p.name.endswith(("-wal", "-shm")))
        assert request(f"/thumb/{sid}?s=200", mime="image/jpeg") == first


def test_export_page_preview_uses_saved_masks():
    with _server() as (request, root):
        pid = _import(request, root)
        sid = request("/api/project?id=" + pid)["items"][0]["id"]
        mask = dict(id="m", name="", on=True, invert=False, amount=1, ops={"exposure": -2},
                    parts=[dict(id="p", kind="luma", on=True, invert=False, mode="add", lo=0, hi=1)])
        request("/api/look/choose", {"project": pid, "shot": sid, "style": "本色", "masks": [mask]})
        saved = request("/api/project?id=" + pid)
        edit = saved["edits"][str(sid)]
        assert edit.get("masks"), edit
        plain = f"/look/{sid}?w=440"
        a = request(plain, mime="image/jpeg")
        b = request(plain + f"&p={pid}&ver={saved['active_version']}", mime="image/jpeg")
        assert a != b
        token = request("/api/mask/draft", {"masks": edit["masks"], "shot": sid})["token"]
        assert b == request(plain + "&m=" + token, mime="image/jpeg")   # 和调整页看到的一样


def test_nine_skips_photos_without_originals():
    with _server() as (request, root):
        pid = _import(request, root)
        items = request("/api/project?id=" + pid)["items"]
        for i in items:
            if i["id"] not in request("/api/project?id=" + pid)["selected"]:
                request("/api/toggle", {"project": pid, "id": i["id"], "on": True})
        (root / "原片" / "photo0.jpg").unlink()
        job = request("/api/nine", {"project": pid, "n": 9, "style": "本色"})["job"]
        assert len(_stage(request, job, "done")["ids"]) == 1
        (root / "原片" / "photo1.jpg").unlink()
        job = request("/api/nine", {"project": pid, "n": 9, "style": "本色"})["job"]
        assert "原片找不到了" in _stage(request, job, "error")["error"]


def test_unreadable_original_says_why(tmp):
    """文件不在、空文件、不是 RAW：底层库的 b'Input/output error' 不能给用户看。"""
    from attune import ai_denoise
    from attune.benshe import decode_linear
    from attune.exporter import write_error
    from attune.imageio import OriginalError, OriginalMissing, load_preview
    (tmp / "空.NEF").write_bytes(b"")
    (tmp / "坏.NEF").write_bytes(b"not raw" * 500)
    for name, kind, says in (("没有.NEF", OriginalMissing, "原片找不到了"), ("没有.JPG", OriginalMissing, "原片找不到了"),
                             ("没有.tif", OriginalMissing, "原片找不到了"), ("空.NEF", OriginalError, "空.NEF"),
                             ("坏.NEF", OriginalError, "坏.NEF")):
        for read in (decode_linear, load_preview):
            try:
                read(tmp / name)
            except kind as e:
                assert says in str(e) and "b'" not in str(e), str(e)
                assert write_error(e) == str(e)          # 导出时不能说成「导出的磁盘找不到」
            else:
                raise AssertionError((read.__name__, name))
    try:
        ai_denoise.supported_path(tmp / "没有.NEF")
        raise AssertionError("找不到文件不能说成相机不支持")
    except OriginalMissing:
        pass


def test_pick_file_passes_types():
    from types import SimpleNamespace
    from attune import exportplan
    calls = []

    def run(args, **k):
        calls.append(args)
        return SimpleNamespace(returncode=0, stdout=b"/a/b.cube", stderr=b"")
    with patch.object(exportplan.subprocess, "run", run), patch.object(exportplan.sys, "platform", "win32"):
        exportplan.pick_folder("", "选", "*.cube *.xmp")
        exportplan.pick_folder("", "选")
    assert calls[0][-1] == "*.cube *.xmp" and len(calls[0]) == len(calls[1]) + 1


def test_no_function_is_defined_twice():
    """三个脚本共用一个全局环境，后面的同名函数会悄悄盖掉前面的（右键菜单坏过一次）。"""
    web = Path(__file__).resolve().parents[1] / "attune" / "web"
    code = "\n".join(p.read_text("utf-8") for p in sorted(web.glob("*.js")))
    names = re.findall(r"^(?:async )?function (\w+)", code, re.M)
    assert not {n for n in names if names.count(n) > 1}


def test_folder_window_is_sharp_on_high_dpi_screens():
    import subprocess
    import sys
    from attune.exportplan import _PICK, _SHARP
    assert _PICK.startswith(_SHARP)
    if sys.platform != "win32":
        return
    code = _SHARP + """
u = ctypes.windll.user32
u.GetThreadDpiAwarenessContext.restype = ctypes.c_void_p
print(u.GetAwarenessFromDpiAwarenessContext(ctypes.c_void_p(u.GetThreadDpiAwarenessContext())))
"""
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert r.stdout.strip() == "2", r.stderr
