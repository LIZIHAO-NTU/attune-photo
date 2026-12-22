"""只用临时档案复现切换、重名、只读和并发写入问题。"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import patch

import numpy as np
from PIL import Image

from attune.config import Config
from attune.exporter import ExportJob
from attune.importer import ImportJob
from attune.intent import SyncJob
from attune.migrate import MigrateJob
from attune.nine import NineJob
from attune.prefs import Head, Profile
from attune.server import App
from attune.sharing import export_profile, import_profile, save_style
from attune.styles import Style
from test_api import _TestEmbedder, _server


def _head(value):
    return Head(use=("E",), w=np.array([value]), mean={"E": np.zeros(1)}, std={"E": np.ones(1)})


def _photos(folder):
    folder.mkdir()
    for i in range(2):
        exif = Image.Exif()
        exif[0x8769] = {36867: f"2026:01:02 10:0{i}:00"}
        Image.new("RGB", (320, 240), (120, 100 + 20 * i, 80)).save(folder / f"{i}.jpg", exif=exif)


def test_h12_jobs_keep_profile_and_slot(tmp):
    from attune import color_learn
    app = App(Config(tmp, model=tmp / "test.onnx"), "甲")
    try:
        owner = app.profile
        owner.new_slot("春")
        save_style(owner, Style("甲的风格"))
        cards = tmp / "原片"
        _photos(cards)
        # 导入先检查模型文件是否存在，实际分析仍用下面的测试替身。
        app.cfg.model.touch()
        imp = ImportJob(app, str(cards))
        app.switch_profile("乙")
        with patch("attune.importer._embedder", return_value=_TestEmbedder()):
            imp._run()
        assert imp.state["stage"] == "完成", imp.state
        pid = imp.state["project"]
        rec = app.projects.get(pid)
        assert rec["profile"] == "甲"
        rec["selected"] = rec["shots"]
        app.projects.save(rec)

        app.switch_profile("甲")
        model = owner.slot_dir() / "benshe_scene.npz"
        model.write_bytes(b"test")
        export = ExportJob(app, pid, str(tmp / "导出"), xmp=False)
        nine = NineJob(app, pid, style="甲的风格")
        sync = SyncJob(app, pid, rec["shots"][0], rec["shots"][1:])
        owner.new_slot("夏")
        app.switch_profile("乙")
        with patch("attune.benshe_learn.SceneBias.load") as load:
            load.return_value.predict.return_value = None
            for job in (export, nine, sync):
                load.reset_mock()
                color_learn._models.clear()
                job._run()
                assert job.state["stage"] == "完成", job.state
                assert load.called and all(c.args == (model,) for c in load.call_args_list)
        assert [e["kind"] for e in owner.read_events()[-2:]] == ["export", "sync"]
        assert not app.profile.read_events()
    finally:
        app.cat.close()


def test_h12_migration_keeps_profile_and_slot(tmp):
    app = App(Config(tmp, model=tmp / "test.onnx"), "甲")
    try:
        owner = app.profile
        slot = owner.new_slot("春")
        cards, finals = tmp / "原片", tmp / "成片"
        _photos(cards)
        _photos(finals)
        job = MigrateJob(app, str(cards), str(finals))
        owner.new_slot("夏")
        app.switch_profile("乙")
        with patch("attune.migrate._embedder", return_value=_TestEmbedder()), \
             patch("attune.migrate.MIN_KEPT", 1), \
             patch("attune.benshe_learn.scene_run", return_value={"saved": False}) as scene:
            job._run()
        assert job.state["stage"] == "完成", job.state
        assert scene.call_args.kwargs["profile"] is owner and scene.call_args.kwargs["slot"] == slot
        assert owner.current_head() and owner.read_events()[-1]["kind"] == "migrate"
        assert app.profile.current_head() is None and not app.profile.read_events()
    finally:
        app.cat.close()


def test_rename_and_avatar():
    """改名只改显示的名字，项目和学到的东西不断开；头像缩小后存本机，不带拍摄信息，也不随档案分享。"""
    import base64
    import io
    import json
    import zipfile
    with _server() as (request, root):
        request("/api/profile/create", {"name": "甲"})
        folder = root / "photos"
        _photos(folder)
        (root / "projects").mkdir(exist_ok=True)
        (root / "projects" / "p1.json").write_text(json.dumps(dict(
            id="p1", name="一", source=str(folder), created="2026-01-01 00:00:00", shots=[], state={}, profile="甲",
            versions=[], active_version="v1", picks=[], selected=[], computed={})), "utf-8")
        info = request("/api/profile/rename", {"name": "  小明  "})
        me = next(u for u in info["users"] if u["name"] == info["current"])
        assert info["current"] == "甲" and me["label"] == "小明"
        home = request("/api/projects")
        assert home["user"]["label"] == "小明" and [p["name"] for p in home["projects"]] == ["一"]
        assert "error" in request("/api/profile/rename", {"name": "   "}, status=400)
        # 别人显示成「小明」以后，不能再有第二个；改名前的名字可以给新用户用
        other = request("/api/profile/create", {"name": "甲"})
        assert other["current"] != "甲"
        assert next(u for u in other["users"] if u["name"] == other["current"])["label"] == "甲"
        assert "小明" in request("/api/profile/rename", {"name": "小明"}, status=400)["error"]
        request("/api/profile/switch", {"name": "甲"})

        exif = Image.Exif()
        exif[0x010F] = "SECRET"
        buf = io.BytesIO()
        Image.new("RGB", (900, 500), (200, 90, 30)).save(buf, "JPEG", exif=exif)
        data = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
        info = request("/api/profile/avatar", {"data": data})
        assert next(u for u in info["users"] if u["name"] == "甲")["avatar"]
        prof = Profile(root / "profiles", "甲")
        saved = (prof.dir / "avatar.jpg").read_bytes()
        with Image.open(io.BytesIO(saved)) as im:
            assert im.size == (256, 256) and not im.getexif()
        assert "error" in request("/api/profile/avatar", {"data": "data:x;base64," + base64.b64encode(b"nope").decode()},
                                  status=400)
        assert (prof.dir / "avatar.jpg").read_bytes() == saved
        assert not any("avatar" in n for n in zipfile.ZipFile(io.BytesIO(export_profile(prof))).namelist())
        info = request("/api/profile/avatar", {})
        assert not next(u for u in info["users"] if u["name"] == "甲")["avatar"] and not (prof.dir / "avatar.jpg").exists()


def test_h13_normalized_profile_collision():
    with _server() as (request, root):
        a = request("/api/profile/create", {"name": "A B"})["current"]
        request("/api/settings", {"experience": "expert"})
        b = request("/api/profile/create", {"name": "A_B"})
        assert b["settings"]["experience"] is None and b["current"] != a
        assert request("/api/profile/switch", {"name": a})["settings"]["experience"] == "expert"
        profiles = root / "profiles"
        assert Profile(profiles, a).dir == profiles / "A_B"
        assert Profile(profiles, b["current"]).dir != profiles / "A_B"


def test_m03_restart_always_empty(tmp):
    p = Profile(tmp, "甲")
    names = []
    for _ in range(4):
        names.append(p.new_slot())
        model = p.slot_dir() / "benshe_scene.npz"
        assert not model.exists()
        model.write_bytes(b"test")
    assert len(set(names)) == 4 and set(names) <= set(p.slots())
    for name in names:
        p.use_slot(name)
        assert p.slot_dir().name == name


def test_m03_old_slot_name(tmp):
    p = Profile(tmp, "甲")
    old = "春（1）"
    model = p.slot_dir(old) / "benshe_scene.npz"
    model.write_bytes(b"test")
    p.save_settings(dict(p.settings, active_style=old))
    reopened = Profile(tmp, "甲")
    assert reopened.settings["active_style"] in reopened.slots()
    assert reopened.slot_dir() == model.parent
    assert reopened.new_slot(old) != model.parent.name and model.read_bytes() == b"test"


def test_h16_same_second_heads(tmp):
    p = Profile(tmp, "甲")
    with patch("attune.prefs.time.strftime", return_value="20261221-123456"):
        first = p.save_head(_head(1), 0.9)
        rejected = p.save_head(_head(2), 0.4)
        assert first != rejected and p.current_head().w[0] == 1
        assert p.current_head_meta()["holdout"] == 0.9
        p.save_head(_head(3), 0.95)
        assert p.rollback() == first.name and p.current_head().w[0] == 1


def test_h16_concurrent_heads(tmp):
    profiles = [Profile(tmp, "甲"), Profile(tmp, "甲")]
    with ThreadPoolExecutor(4) as pool:
        saves = [pool.submit(profiles[i % 2].save_head, _head(i), i / 10) for i in (4, 9, 6, 3, 7, 5)]
        assert len({s.result() for s in saves}) == len(saves)
    assert profiles[0].current_head_meta()["holdout"] == 0.9
    assert profiles[1].current_head().w[0] == 9


def test_m02_concurrent_partial_settings():
    with _server() as (request, root):
        other = Profile(root / "profiles", "测试")
        other.new_slot("春")
        other.new_slot("夏")
        started, done = Event(), Event()
        replace = Path.replace

        def paused(path, target):
            if target == other.settings_path and not started.is_set():
                started.set()
                done.wait(0.3)  # 让另一个请求有机会在读、写之间插入
            return replace(path, target)

        with patch.object(Path, "replace", paused), ThreadPoolExecutor(2) as pool:
            first = pool.submit(other.use_slot, "春")
            assert started.wait(3)
            second = pool.submit(request, "/api/settings", {"experience": "expert", "learning": False})
            second.add_done_callback(lambda _: done.set())
            first.result()
            second.result()
        s = other.settings
        assert s["active_style"] == "春" and s["experience"] == "expert" and not s["learning"]


def test_m04_read_only_requests():
    with _server() as (request, root):
        profiles = root / "profiles"
        owner = Profile(profiles, "测试")
        owner.new_slot("春")
        ref = import_profile(export_profile(owner), profiles)
        request("/api/profile/switch", {"name": ref.name})
        for path, body in [
            ("/api/quiz", {"answers": []}), ("/api/learn", {}),
            ("/api/settings", {"learning": True}), ("/api/profile/learning", {"on": True}),
            ("/api/profile/new_slot", {}), ("/api/profile/use_slot", {"name": "春"}),
            ("/api/migrate", {"cards": "", "finals": ""}), ("/api/style/import_code", {"code": ""}),
            ("/api/export/plans", {"action": "save", "name": "方案"}),
        ]:
            assert "只读" in request(path, body, status=400)["error"]
        assert not (ref.dir / "compose.json").exists() and not ref.settings["learning"]


def test_m04_read_only_export_plans(tmp):
    app = App(Config(tmp), "甲")
    try:
        ref = import_profile(export_profile(app.profile), app.cfg.profiles)
        app.switch_profile(ref.name)
        try:
            app.export_plans().set_last({"artist": "测试"})
            assert False, "只读档案不应记住导出设置"
        except ValueError as e:
            assert "只读" in str(e)
        assert not (ref.dir / "export_plans.json").exists()
    finally:
        app.cat.close()


def test_m04_read_only_writes(tmp):
    ref = import_profile(export_profile(Profile(tmp, "甲")), tmp)
    for write in (lambda: ref.save_head(_head(1)), ref.rollback, ref.new_slot,
                  lambda: save_style(ref, Style("春")), lambda: ref.save_settings({"read_only": False})):
        try:
            write()
            assert False, "只读档案不应允许写入"
        except ValueError as e:
            assert "只读" in str(e)


def test_s01_event_snapshot(tmp):
    p, other = Profile(tmp, "甲"), Profile(tmp, "甲")
    started, done = Event(), Event()
    original = Path.open

    def slow_open(path, mode="r", *args, **kwargs):
        f = original(path, mode, *args, **kwargs)
        if path == p.events and mode == "a+b" and not started.is_set():
            write = f.write

            def split(line):
                write(line[:5])
                f.flush()
                started.set()
                done.wait(0.3)
                write(line[5:])

            f.write = split
        return f

    with patch.object(Path, "open", slow_open), ThreadPoolExecutor(3) as pool:
        first = pool.submit(p.log, "keep", shot=1)
        assert started.wait(3)
        read = pool.submit(other.read_events)
        read.add_done_callback(lambda _: done.set())
        second = pool.submit(other.log, "keep", shot=2)
        assert read.result()[0]["shot"] == 1
        first.result()
        second.result()
    assert [e["shot"] for e in p.read_events()] == [1, 2]


def test_last_profile_is_reopened(tmp):
    from types import SimpleNamespace
    from attune.server import App
    cfg = SimpleNamespace(data=tmp, catalog=tmp / "catalog.sqlite", profiles=tmp / "profiles")
    app = App(cfg)
    assert app.profile.name == "default"
    app.switch_profile("甲", create=True)
    app.cat.db.close()
    app = App(cfg)
    assert app.profile.name == "甲"                      # 重启后还是上次的档案
    app.cat.db.close()
    app = App(cfg, "乙")
    assert app.profile.name == "乙"                      # 命令行指定的优先
    app.cat.db.close()
    for bad in ('{"profile": "已经不在"}', "坏的", "[]"):
        (tmp / "last_profile.json").write_text(bad, "utf-8")
        app = App(cfg)
        assert app.profile.name == "default"
        app.cat.db.close()
