"""集成复核。只用临时目录和生成的照片。"""
import os
import stat
import threading
import time
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from attune.catalog import Catalog
from attune.cli import main
from attune.config import Config
from attune.exportplan import Plans
from attune.prefs import Profile
from attune.projects import Projects
from attune.scan import scan
from attune.server import App
from attune.xmp import read_rating, write_rating
from test_api import _import, _server, _TestEmbedder
from test_export_edges import _job, _photo
from test_windows_package import launcher


def test_windows_readonly_copy_rolls_back(tmp):
    if os.name != "nt":
        return
    src = _photo(tmp / "卡" / "A.jpg")
    src.chmod(stat.S_IREAD)
    folder = tmp / "导出"
    try:
        job = _job(folder, src, fmt="none", originals="all", xmp=True)
        with patch("attune.exporter.write_rating", side_effect=OSError("模拟写入失败")):
            job._run()
        assert job.state["error"] == "模拟写入失败" and not list(folder.iterdir()), job.state
        assert not src.stat().st_mode & stat.S_IWRITE
    finally:
        src.chmod(stat.S_IWRITE)
        for p in folder.glob("*"):
            p.chmod(stat.S_IWRITE)


def test_project_response_releases_catalog_before_send(tmp):
    from attune.server import make_handler
    app = App(Config(tmp), "甲")
    app._dl = tmp / "下载"
    try:
        pid = app.projects.create([])["id"]
        handler = make_handler(app)
        req = object.__new__(handler)
        req.headers = {"Host": "127.0.0.1"}
        req.path = "/api/project?id=" + pid
        sending, release = threading.Event(), threading.Event()

        def slow_send(*args):
            sending.set()
            release.wait(3)

        req._send = slow_send
        t = threading.Thread(target=req.do_GET)
        t.start()
        try:
            assert sending.wait(2)
            acquired = app.cat.lock.acquire(timeout=0.2)
            if acquired:
                app.cat.lock.release()
            assert acquired, "等待浏览器接收数据时仍占用目录库锁"
        finally:
            release.set()
            t.join(4)
    finally:
        app.cat.close()


def test_same_name_style_imports_keep_both(tmp):
    from concurrent.futures import ThreadPoolExecutor
    from attune.sharing import save_style, load_styles
    from attune.styles import Style

    profile = Profile(tmp, "甲")
    first, second = Style("同名"), Style("同名")
    entered, release = threading.Event(), threading.Event()
    serialize = first.to_json

    def slow():
        entered.set()
        release.wait(2)
        return serialize()

    with patch.object(first, "to_json", slow), ThreadPoolExecutor(2) as pool:
        a = pool.submit(save_style, profile, first)
        assert entered.wait(2)
        b = pool.submit(save_style, profile, second)
        try:
            b.result(timeout=0.3)
        except TimeoutError:
            pass
        finally:
            release.set()
        names = {a.result(), b.result()}
    assert len(names) == 2 and names == {s.name for s in load_styles(profile)}


def test_empty_project_reservation_does_not_break_list(tmp):
    projects = Projects(tmp)
    old = projects.create([1], "已有项目")
    # 独占创建与写入占位内容之间，文件已经存在但仍是空的。
    pending = projects.dir / "20000101-000000.json"
    pending.touch()
    assert projects.all() == [old]
    assert pending.read_bytes() == b""


def test_invalid_neighbor_profile_does_not_hide_old_profile(tmp):
    from attune.prefs import list_profiles
    old = Profile(tmp, "原有")
    broken = tmp / "未写完"
    broken.mkdir()
    settings = broken / "settings.json"
    settings.write_bytes(b"{")
    assert list_profiles(tmp) == ["原有"]
    assert Profile(tmp, "原有").dir == old.dir
    assert settings.read_bytes() == b"{"


def test_model_inference_releases_sqlite_writer(tmp):
    import sqlite3
    from attune.importer import ImportJob

    model = tmp / "test.onnx"
    model.touch()
    app = App(Config(tmp, model=model), "甲")
    folder = tmp / "照片"
    for i in range(9):
        _photo(folder / f"{i}.jpg")
    calls = []

    class Probe(_TestEmbedder):
        def __call__(self, images):
            # 第二个连接模拟同时开始的迁移。推理期间不应一直占着写事务。
            with closing(sqlite3.connect(app.cfg.catalog, timeout=0.1)) as other:
                try:
                    other.execute("BEGIN IMMEDIATE")
                except sqlite3.OperationalError as e:
                    calls.append(str(e))
                else:
                    calls.append("可写")
            return super().__call__(images)

    try:
        with patch("attune.importer._embedder", return_value=Probe()):
            job = ImportJob(app, str(folder))
            job._run()
        assert job.state["stage"] == "完成", job.state
        assert calls == ["可写", "可写"], calls
    finally:
        app.cat.close()


def test_failed_bias_write_preserves_previous_model(tmp):
    import numpy as np
    from attune.benshe_learn import SceneBias

    path = tmp / "benshe_scene.npz"
    bias = SceneBias()
    bias.med, bias.mu, bias.W = np.zeros(5), np.zeros(2), np.zeros((2, 5))
    bias.save(path)
    before = path.read_bytes()

    def fail(*args, **kwargs):
        raise OSError("模拟磁盘空间不足")

    with patch("zipfile.ZipFile.open", fail):
        try:
            bias.save(path)
        except OSError:
            pass
        else:
            assert False
    assert path.read_bytes() == before
    assert SceneBias.load(path).W.shape == (2, 5)


def test_learning_does_not_block_catalog_during_grouping(tmp):
    from concurrent.futures import ThreadPoolExecutor
    from attune.learn import update_from_events, scene_groups
    from attune.importer import ImportJob

    model = tmp / "test.onnx"
    model.touch()
    app = App(Config(tmp, model=model), "甲")
    folder = tmp / "照片"
    started, release = threading.Event(), threading.Event()

    def slow(*args):
        started.set()
        assert release.wait(5)
        return scene_groups(*args)

    try:
        for i in range(5):
            _photo(folder / f"{i}.jpg")
        with patch("attune.importer._embedder", return_value=_TestEmbedder()):
            job = ImportJob(app, str(folder))
            job._run()
        for i, sid in enumerate(app.projects.get(job.state["project"])["shots"]):
            app.profile.log("add" if i % 2 else "remove", shot=sid)
        with ThreadPoolExecutor(1) as pool, patch("attune.learn.scene_groups", slow):
            work = pool.submit(update_from_events, app)
            try:
                assert started.wait(3)
                acquired = app.cat.lock.acquire(timeout=0.2)
                if acquired:
                    app.cat.lock.release()
                assert acquired, "学习分组时仍占用界面的目录库锁"
            finally:
                release.set()
            assert work.result(timeout=5)
    finally:
        app.cat.close()


def test_cli_overwrite_other_catalog_original(tmp):
    src = _photo(tmp / "输入" / "A.jpg")
    dst = _photo(tmp / "另一次拍摄" / "B.jpg", "blue")
    before = dst.read_bytes()
    with closing(Catalog(tmp / "catalog.sqlite")) as cat:
        scan(cat, dst.parent, "card", log=lambda *a: None)
    with patch("attune.benshe.develop", return_value=(Image.new("RGB", (8, 8)), {}, False)):
        try:
            main(["--data", str(tmp), "develop", str(src), "--out", str(dst), "--overwrite"])
        except SystemExit as e:
            assert "原片" in str(e)
    assert dst.read_bytes() == before


def test_evaluate_cannot_truncate_photo(tmp):
    dst = _photo(tmp / "拍摄" / "A.jpg")
    before = dst.read_bytes()
    try:
        main(["--data", str(tmp), "evaluate", "--out", str(dst)])
    except SystemExit as e:
        assert "已存在" in str(e)
    assert dst.read_bytes() == before


def test_windows_readonly_sidecar_copy(tmp):
    if os.name != "nt":
        return
    src = _photo(tmp / "卡" / "A.jpg")
    side = write_rating(src, 1)
    before = side.read_bytes()
    side.chmod(stat.S_IREAD)
    folder = tmp / "导出"
    try:
        job = _job(folder, src, fmt="none", originals="all", xmp=True)
        job._run()
        assert side.read_bytes() == before and not side.stat().st_mode & stat.S_IWRITE
        assert job.state["stage"] == "完成", job.state
        assert read_rating(folder / side.name) == 3
    finally:
        side.chmod(stat.S_IWRITE)
        for p in folder.glob("*"):
            p.chmod(stat.S_IWRITE)


def test_unreadable_plans_never_erased(tmp):
    plans = Plans(tmp)
    plans.save("保留", {"size": 900})
    before = plans.path.read_bytes()
    with patch.object(Path, "read_text", side_effect=PermissionError("文件被占用")):
        try:
            plans.set_last({"size": 800})
        except (OSError, ValueError):
            pass
    assert plans.path.read_bytes() == before


def test_desktop_idle_cleanup(tmp):
    app = App(Config(tmp), "甲")
    try:
        with launcher.DesktopServer(app, 0) as srv:
            app.jobs["旧"] = SimpleNamespace(finished_at=time.monotonic() - 3700)
            app.jobs["运行中"] = SimpleNamespace(finished_at=None)
            srv.service_actions()
            assert list(app.jobs) == ["运行中"]
    finally:
        app.cat.close()


def test_import_does_not_lock_catalog_while_culling(tmp):
    model = tmp / "test.onnx"
    model.touch()
    app = App(Config(tmp, model=model), "甲")
    src = _photo(tmp / "入库" / "A.jpg")
    started, release = threading.Event(), threading.Event()
    from attune.server import cull

    def slow(*args):
        started.set()
        assert release.wait(5)
        return cull(*args)

    try:
        with patch("attune.importer._embedder", return_value=_TestEmbedder()), patch("attune.server.cull", slow):
            job = app.get_job(app.start_import(str(src.parent), False))
            try:
                assert started.wait(5), job.state
                acquired = app.cat.lock.acquire(timeout=0.3)
                if acquired:
                    app.cat.lock.release()
                assert acquired, "自动选片期间目录库被锁住了"
            finally:
                release.set()
                job.thread.join(5)
            assert job.state["stage"] == "完成", job.state
    finally:
        app.cat.close()


def test_review_old_project_after_rescan_without_features():
    with _server() as (request, root):
        pid = _import(request, root)
        src = root / "原片" / "photo0.jpg"
        _photo(src, "green")
        with closing(Catalog(root / "catalog.sqlite")) as cat:
            scan(cat, src.parent, "import", log=lambda *a: None)
        assert request("/api/review?project=" + pid)["n"] == 2


def test_sync_uses_version_displayed_in_editor():
    with _server() as (request, root):
        pid = _import(request, root)
        src, dst = Projects(root).get(pid)["shots"]
        request("/api/look/choose", dict(project=pid, shot=src, version="v1", style="本色", strength=0.4))
        new = request("/api/version/create", dict(project=pid, name="另一个窗口"))["active"]
        from test_api import _wait
        job = request("/api/sync", dict(project=pid, src=src, targets=[dst], version="v1"))["job"]
        _wait(request, job)
        versions = request("/api/project?id=" + pid)["vedits"]
        assert not versions[new]["edits"]
        assert versions["v1"]["edits"][str(dst)]["strength"] == 0.4
