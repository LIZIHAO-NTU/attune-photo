"""通过本机接口验证项目写入、后台任务和档案隔离。"""
import threading
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from attune.exporter import ExportJob
from attune.intent import SyncJob
from attune.prefs import Profile
from attune.projects import Projects
from test_api import _import, _server, _wait


def test_project_concurrent_rename_toggle_sync_export():
    with _server() as (request, root):
        pid = _import(request, root)
        src, dst = Projects(root).get(pid)["shots"]
        request("/api/toggle", dict(project=pid, id=dst, on=False))
        request("/api/look/choose", dict(project=pid, shot=src, version="v1", style="本色", strength=0.6))
        # 等两个任务的线程都已启动，再让它们和改名、选片同时操作项目。
        ready = threading.Barrier(4, timeout=5)

        def together(fn):
            def run(*args):
                ready.wait()
                return fn(*args)
            return run

        folder = root / "导出"
        with patch.object(SyncJob, "_run", together(SyncJob._run)), \
             patch.object(ExportJob, "_run", together(ExportJob._run)), ThreadPoolExecutor(2) as pool:
            sync = request("/api/sync", dict(project=pid, src=src, targets=[dst]))["job"]
            export = request("/api/export", dict(project=pid, folder=str(folder), ids=[src], xmp=False,
                                                  version="v1", plan={"size": 1200}))["job"]
            rename = pool.submit(together(request), "/api/rename", dict(id=pid, name="改名后"))
            toggle = pool.submit(together(request), "/api/toggle", dict(project=pid, id=dst, on=True))
            assert rename.result(timeout=10)["ok"]
            assert dst in toggle.result(timeout=10)["selected"]
            assert _wait(request, sync)["done"] == _wait(request, export)["done"] == 1
        project = request("/api/project?id=" + pid)
        assert project["name"] == "改名后" and dst in project["selected"]
        edit = project["edits"][str(dst)]
        assert edit["synced_from"] == src and edit["strength"] == 0.6
        assert len(list(folder.glob("*.jpg"))) == 1


def test_deleted_version_save_after_recreation_returns_409():
    with _server() as (request, root):
        pid = _import(request, root)
        name = dict(project=pid, name="试调")
        old = request("/api/version/create", name)["active"]
        shot = request("/api/project?id=" + pid)["items"][0]["id"]
        request("/api/version/delete", dict(project=pid, id=old))
        new = request("/api/version/create", name)["active"]
        assert old != new
        body = dict(project=pid, version=old, shot=shot, style="本色", strength=0.5,
                    tweak={}, crop=None, log=True)
        assert "版本" in request("/api/look/choose", body, status=409)["error"]
        fresh = request("/api/project?id=" + pid)
        assert fresh["active_version"] == new and not fresh["edits"]
        assert not any(e["kind"] == "style_choice" for e in Profile(root / "profiles", "测试").read_events())


def test_nine_export_finishes_in_original_profile():
    with _server() as (request, root):
        pid = _import(request, root)
        preview = request("/api/nine", dict(project=pid, n=1, style="本色", unify=True, strength=1))["job"]
        _wait(request, preview)
        started, resume = threading.Event(), threading.Event()
        render = ExportJob._render

        def paused(job, *args):
            started.set()
            assert resume.wait(10)
            return render(job, *args)

        folder = root / "九图"
        with patch.object(ExportJob, "_render", paused):
            job = request("/api/export", dict(project=pid, nine=preview, folder=str(folder), xmp=False))["job"]
            try:
                assert started.wait(5)
                assert request("/api/profile/switch", dict(name="乙"))["current"] == "乙"
            finally:
                resume.set()
            assert _wait(request, job)["done"] == 1
        assert (folder / "01.jpg").stat().st_size > 0
        events = Profile(root / "profiles", "测试").read_events()
        assert [e["kind"] for e in events if e.get("project") == pid][-2:] == ["nine", "export"]
        assert not Profile(root / "profiles", "乙").read_events()


def test_project_readers_during_rename(tmp):
    projects = Projects(tmp)
    pid = projects.create([1, 2], "原名")["id"]
    ready = threading.Barrier(4, timeout=5)

    def read():
        ready.wait()
        for _ in range(40):
            assert projects.get(pid)["shots"] == [1, 2]
            assert projects.all()[0]["id"] == pid

    # Windows 下打开的项目文件会阻止改名时的原子替换。
    with ThreadPoolExecutor(3) as pool:
        readers = [pool.submit(read) for _ in range(3)]
        ready.wait()
        for i in range(30):
            projects.rename(pid, str(i))
        for reader in readers:
            reader.result(timeout=5)
    assert projects.get(pid)["name"] == "29"
