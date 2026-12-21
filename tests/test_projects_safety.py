"""项目、调色版本和后台任务的并发与归属检查。只在临时目录生成测试数据。"""
import io
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, redirect_stdout
from unittest.mock import patch

import numpy as np

from attune import versions as V
from attune.cli import main
from attune.config import Config
from attune.intent import SyncJob
from attune.projects import Projects
from attune.server import App
from test_api import _import, _server, _wait


@contextmanager
def _app(tmp):
    app = App(Config(tmp), "测试")
    try:
        yield app
    finally:
        app.cat.close()


def _project(root, ids=(1, 2)):
    ps = Projects(root)
    rec = ps.create(list(ids))
    rec.update(picks=[], selected=[], profile="测试")
    ps.save(rec)
    return rec["id"]


def test_rename_during_selection(tmp):
    with _app(tmp) as app, ThreadPoolExecutor(2) as pool:
        pid = _project(tmp)
        read, selected = threading.Event(), threading.Event()
        get = app.projects.get

        def pause_rename(pid):
            rec = get(pid)
            if not read.is_set():
                read.set()
                selected.wait(0.3)  # 正确加锁时，选片要等改名结束
            return rec

        def select():
            app.toggle(pid, 1, True)
            selected.set()

        with patch.object(app.projects, "get", pause_rename):
            rename = pool.submit(app.projects.rename, pid, "新名字")
            assert read.wait(2)
            pool.submit(select).result(timeout=3)
            rename.result(timeout=3)
        rec = get(pid)
        assert rec["name"] == "新名字" and rec["selected"] == [1]


def test_sync_pins_version_and_crop(tmp):
    with _app(tmp) as app:
        pid = _project(tmp)
        rec = app.projects.get(pid)
        V.set_edit(rec, 1, dict(tweak={"temp": 0.2}))
        V.set_edit(rec, 2, dict(crop={"x": 0.1}))
        app.projects.save(rec)
        job = SyncJob(app, pid, 1, [2])
        other = V.create(rec, "另一个版本")
        app.projects.save(rec)
        with patch.object(job, "_base", return_value=np.zeros((8, 8, 3), np.float32)):
            job._run()
        assert job.state["stage"] == "完成", job.state
        rec = app.projects.get(pid)
        assert rec["active_version"] == other["id"] and not V.get(rec)["edits"]
        edit = V.edit_of(rec, 2, "v1")
        assert edit["crop"] == {"x": 0.1} and edit["tweak"] == {"temp": 0.2}


def test_sync_deleted_version(tmp):
    with _app(tmp) as app:
        pid = _project(tmp)
        rec = app.projects.get(pid)
        old = V.create(rec, "即将删除")
        app.projects.save(rec)
        job = SyncJob(app, pid, 1, [2])

        def render(*args):
            V.delete(rec, old["id"])
            V.create(rec, "替代版本")
            app.projects.save(rec)
            return np.zeros((8, 8, 3), np.float32)

        with patch.object(job, "_base", render):
            job._run()
        assert job.state["stage"] == "出错" and "版本" in job.state["error"]
        assert all(not v["edits"] for v in app.projects.get(pid)["versions"])


def test_choose_explicit_and_legacy_version():
    with _server() as (request, root):
        pid = _project(root)
        active = request("/api/version/create", dict(project=pid, name="新版本"))["active"]
        body = dict(project=pid, shot=1, style="本色")
        request("/api/look/choose", dict(body, version="v1", strength=0.2))
        request("/api/look/choose", dict(body, strength=0.8))
        rec = Projects(root).get(pid)
        assert rec["active_version"] == active
        assert V.edit_of(rec, 1, "v1")["strength"] == 0.2
        assert V.edit_of(rec, 1, active)["strength"] == 0.8


def test_choose_missing_version():
    with _server() as (request, root), patch("attune.prefs.Profile.log") as log:
        pid = _project(root)
        for vid in ("v99", ""):
            body = dict(project=pid, shot=1, style="本色", version=vid)
            assert "版本" in request("/api/look/choose", body, status=409)["error"]
        assert not V.get(Projects(root).get(pid))["edits"]
        log.assert_not_called()


def test_empty_project_review(tmp):
    with _app(tmp) as app:
        pid = app.create_project("0")["id"]
        rec = app.projects.get(pid)
        assert rec["picks"] == rec["selected"] == []
        assert app.review(pid) == dict(sections=[], n=0, kept=0)


def test_empty_project_cli(tmp):
    out = io.StringIO()
    with redirect_stdout(out):
        main(["--data", str(tmp), "new-project", "--day", "2000-01-01"])
    assert "没有" in out.getvalue() and "照片" in out.getvalue()


def test_job_ids_and_retention(tmp):
    with _app(tmp) as app:
        with patch("time.time", return_value=1), patch("attune.nine.NineJob.start", lambda j: j):
            running = app.start_nine("测试", 1, False, "本色", 1)
            other = app.start_nine("测试", 1, False, "本色", 1)
        assert running != other and len(app.jobs) == 2
        with patch("attune.nine.NineJob._run", lambda j: j.state.update(stage="出错")):
            for _ in range(201):
                last = app.start_nine("测试", 1, False, "本色", 1)
                app.jobs[last].thread.join(2)
            assert len(app.jobs) == 200 and {running, other, last} <= app.jobs.keys()
            app.jobs[last].finished_at -= 3601
            new = app.start_nine("测试", 1, False, "本色", 1)
            app.jobs[new].thread.join(2)
            assert last not in app.jobs and {running, other, new} <= app.jobs.keys()


def test_idle_job_expiry(tmp):
    from attune.server import _Server
    with _app(tmp) as app, _Server(("127.0.0.1", 0), app) as server:
        with patch("attune.nine.NineJob._run", lambda j: j.state.update(stage="完成")):
            jid = app.start_nine("测试", 1, False, "本色", 1)
            app.jobs[jid].thread.join(2)
        app.jobs[jid].finished_at -= 3601
        server.service_actions()
        assert jid not in app.jobs


def test_job_limit_preserves_running_tasks(tmp):
    with _app(tmp) as app, patch("attune.nine.NineJob.start", lambda j: j):
        running = {app.start_nine("测试", 1, False, "本色", 1) for _ in range(200)}
        try:
            app.start_nine("测试", 1, False, "本色", 1)
            assert False, "所有名额都在使用时不能继续登记任务"
        except ValueError as e:
            assert "任务" in str(e)
        assert app.jobs.keys() == running


def test_migrate_start_failure_releases_slot(tmp):
    cards, finals = tmp / "原片", tmp / "成片"
    cards.mkdir()
    finals.mkdir()
    with _app(tmp) as app, patch("attune.migrate.MigrateJob.start", side_effect=RuntimeError("启动失败")):
        try:
            app.start_migrate(str(cards), str(finals), False)
            assert False
        except RuntimeError:
            assert not app.jobs


def test_migrate_register_before_start(tmp):
    cards, finals = tmp / "原片", tmp / "成片"
    cards.mkdir()
    finals.mkdir()
    started, release = threading.Event(), threading.Event()

    def pause(job):
        started.set()
        release.wait(2)
        return job

    with _app(tmp) as app, ThreadPoolExecutor(2) as pool, patch("attune.migrate.MigrateJob.start", pause):
        args = str(cards), str(finals), False
        first = pool.submit(app.start_migrate, *args)
        assert started.wait(2)
        try:
            app.start_migrate(*args)
            assert False, "重复启动了迁移"
        except ValueError as e:
            assert "迁移" in str(e)
        finally:
            release.set()
        assert first.result(timeout=3) in app.jobs and len(app.jobs) == 1


def test_foreign_shots_rejected():
    with _server() as (request, root), patch("attune.prefs.Profile.log") as log:
        pid = _project(root)
        _project(root, [3])
        before = Projects(root).get(pid)
        for path, body in [
            ("toggle", dict(id=3, on=True)),
            ("look/choose", dict(shot=3, style="本色")),
            ("sync", dict(src=3, targets=[1])),
            ("sync", dict(src=1, targets=[2, 3])),
        ]:
            assert request("/api/" + path, dict(body, project=pid), status=400)["error"]
        assert Projects(root).get(pid) == before
        log.assert_not_called()


def test_nine_export_ownership():
    with _server() as (request, root):
        pid = _import(request, root)
        job = request("/api/nine", dict(project=pid, n=1))["job"]
        ids = _wait(request, job)["ids"]
        body = dict(folder=str(root / "导出"), nine=job, xmp=False)
        other = _project(root, ids)
        request("/api/export", dict(body, project=other), status=400)
        request("/api/export", dict(body, project=pid, nine="已过期"), status=400)
        ok = request("/api/export", dict(body, project=pid))
        _wait(request, ok["job"])
        request("/api/export", dict(body, project=pid, nine=ok["job"]), status=400)
        request("/api/profile/switch", dict(name="另一个档案"))
        request("/api/export", dict(body, project=pid), status=400)
        request("/api/profile/switch", dict(name="测试"))
        ps = Projects(root)
        rec = ps.get(pid)
        rec["shots"] = []
        ps.save(rec)
        request("/api/export", dict(body, project=pid), status=400)


def test_new_project_has_own_versions():
    with _server() as (request, root):
        pid = _import(request, root)
        ps = Projects(root)
        sid = ps.get(pid)["shots"][0]
        request("/api/look/choose", dict(project=pid, shot=sid, style="本色", tweak={"temp": 0.7}))
        with _app(root) as app:
            new = app.create_project("s.id=?", (sid,))
        saved = ps.get(new["id"])
        assert saved["active_version"] == "v1" and saved["versions"] == [V.DEFAULT]
        assert V.edit_of(saved, sid)["tweak"] == {}
        with patch("attune.exporter.choices", side_effect=AssertionError("新项目不该查历史调色")):
            body = dict(project=new["id"], folder=str(root / "导出"), ids=[sid], xmp=False)
            job = request("/api/export", body)
            assert _wait(request, job["job"])["done"] == 1
        assert list((root / "导出").glob("*.jpg"))


def test_automatic_date_names_follow_language():
    import tempfile
    from datetime import date
    from pathlib import Path

    from attune.i18n import language
    from attune.projects import Projects, _date_range
    ps = Projects(Path(tempfile.mkdtemp()))
    days = [(date(2026, 11, 30), date(2026, 12, 13)), (date(2026, 12, 1), date(2026, 12, 1)),
            (date(2026, 12, 1), date(2026, 12, 9)), (date(2026, 12, 30), date(2027, 1, 2))]
    try:
        for a, b in days:
            for suffix in (("", ""), ("（2）", " (2)")):
                language.set("zh")
                zh = _date_range(a, b) + suffix[0]
                pid = ps.create([], zh)["id"]
                language.set("en")
                en = _date_range(a, b) + suffix[1]
                assert ps.get(pid)["name"] == en, (zh, ps.get(pid)["name"])
                ps.update(pid, lambda rec: None)              # 在英文界面下保存过，也要能变回来
                language.set("zh")
                assert ps.get(pid)["name"] == zh
        ps.rename(pid, "2026年5月1日")                           # 自己起的名字不翻译
        language.set("en")
        assert ps.get(pid)["name"] == "2026年5月1日"
        assert ps.get(ps.create([], "黄山日出")["id"])["name"] == "黄山日出"
    finally:
        language.set("zh")
