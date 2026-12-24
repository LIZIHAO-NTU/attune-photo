"""第二轮复测：坏掉的偏好文件、并发修改、学习和导出互相影响。用合成照片，直接驱动请求处理器。"""
import errno
import gc
import io
import json
import re
import subprocess
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

import numpy as np
from PIL import Image

import test_retest as first
from test_retest import _api, _dng
from attune import benshe, color_learn as color, outfmt, sharing
from attune.benshe_learn import SceneBias
from attune.exporter import ExportJob
from attune.importer import ImportJob
from attune.server import App

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def _album(raw=False):
    with first._album(raw) as group:
        yield group


def _end(job):
    job.thread.join(90)
    assert not job.thread.is_alive(), job.state
    return job.state


def _done(job):
    st = _end(job)
    assert st["stage"] == "完成", st
    return st


def _edit(app, pid, sid, tweak, version="v1"):
    return _api(app, "/api/look/choose", dict(project=pid, shot=sid, style="本色",
                                               tweak=tweak, version=version))


def _export(app, pid, ids, **kw):
    result = _api(app, "/api/export", dict(project=pid, folder=str(app._dl), ids=ids, xmp=False, **kw))
    st = _done(app.get_job(result["job"]))
    if st.get("learn"):
        _done(app.get_job(st["learn"]))
    return st


def _model(app, ids, ev=.7):
    E = np.eye(len(ids), 8, dtype=np.float32)
    for sid, e in zip(ids, E):
        app.cat.put_features(sid, "R2", e, "{}")
    app.cat.commit()
    return SceneBias().fit(E, [benshe.Bias(ev=ev)] * len(ids))


def _activate(app, model):
    color.activate(app.profile, app.active_slot(), model, app.cat, app.projects)
    app.clear_base_cache()


def test_color_file_truncated_then_export():
    with _album(True) as (app, pid, ids, _):
        _export(app, pid, ids[:1])
        p = color._path(app.profile, app.active_slot())
        data = p.read_bytes()
        p.write_bytes(data[:len(data)//2])
        st = _export(app, pid, ids[:1])
        assert st["saved"] == 1
        assert any(f.read_bytes() == data[:len(data)//2] for f in p.parent.iterdir()), p.read_text("utf8")


def test_color_bad_pins_block_unrelated_photos():
    with _album(True) as (app, pid, ids, _):
        _export(app, pid, ids[:1])
        p = color._path(app.profile, app.active_slot())
        p.write_bytes(b'{"pins":null}')
        code, res = _api(app, f"/look/{ids[-1]}", status=None)
        assert code == 200, (code, res)


def test_broken_model_preview_and_export():
    with _album(True) as (app, pid, ids, _):
        p = app.profile.slot_dir() / "benshe_scene.npz"
        _model(app, ids).save(p)
        p.write_bytes(p.read_bytes()[:40])
        code, r = _api(app, f"/look/{ids[0]}", status=None)
        st = _end(ExportJob(app, pid, str(app._dl)).start())
        gc.collect()  # Windows 上先释放读取坏压缩包时异常栈里的句柄
        assert code == 200 and st.get("saved") == 3, (code, r if code != 200 else None, st)


def test_reexport_after_undo():
    with _album(True) as (app, pid, ids, _):
        sid = ids[0]
        for value in (.2, .9, .2):
            _edit(app, pid, sid, {"exposure": value})
            _export(app, pid, [sid])
            if value == .2 and not color.read(app.profile, app.active_slot())["samples"]:
                _done(app.get_job(app.start_color_learn()))
        _done(app.get_job(app.start_color_learn()))
        sample = color.read(app.profile, app.active_slot())["samples"][str(sid)]
        assert sample["tweak"] == {"exposure": .2}, sample["tweak"]


def test_exported_photo_unselected_then_learn():
    with _album(True) as (app, pid, ids, _):
        sid = ids[0]
        model = _model(app, ids)
        _export(app, pid, [sid], fmt="png")
        before = app.base_render(sid).copy()
        app.toggle(pid, sid, False)
        _activate(app, model)
        diff = np.abs(before - app.base_render(sid)).mean() * 255
        assert diff < 1, (diff, color.read(app.profile, app.active_slot())["pins"])


def test_partial_export_does_not_freeze_others():
    with _album(True) as (app, pid, ids, _):
        model = _model(app, ids)
        _export(app, pid, [ids[1]])
        _activate(app, model)
        pins = color.read(app.profile, app.active_slot())["pins"]
        assert set(pins) == {str(ids[1])}, pins


def test_profile_isolation_after_switch():
    with _album(True) as (app, pid, ids, _):
        model = _model(app, ids)
        _edit(app, pid, ids[0], {"contrast": .4})
        app.switch_profile("乙", create=True)
        st = _done(ImportJob(app, items=[app.path_of(ids[0])]).start())
        assert app.projects.get(st["project"])["shots"] == [ids[0]]
        _activate(app, model)
        assert not color.pinned(app.profile, app.active_slot(), ids[0])[0], "甲的编辑冻结了乙的照片"


def test_color_job_switch_and_share():
    with _album(True) as (app, pid, ids, _):
        prof, slot = app.profile, app.active_slot()
        _edit(app, pid, ids[0], {"exposure": .3})
        s = _export(app, pid, ids)
        d = color.read(prof, slot)
        assert s["learn"] and d["pending"] and not d["samples"]
        entered, resume = threading.Event(), threading.Event()
        sample = color.ColorLearnJob._sample

        def delayed(*args):
            entered.set()
            assert resume.wait(10)
            return sample(*args)

        with patch.object(color.ColorLearnJob, "_sample", delayed):
            job = app.get_job(app.start_color_learn())
            try:
                assert entered.wait(10)
                app.switch_profile("乙", create=True)
            finally:
                resume.set()
            assert not _done(job)["updated"]
        assert not color.read(app.profile, slot)["samples"]
        assert color.read(prof, slot)["samples"][str(ids[0])]["tweak"]["exposure"] == .3
        _model(app, ids).save(prof.slot_dir(slot) / "benshe_scene.npz")
        blob = sharing.export_profile(prof)
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            assert not any(n.startswith("color/") or n.endswith("events.jsonl") for n in z.namelist())
        ref = sharing.import_profile(blob, app.cfg.profiles)
        app.switch_profile(ref.name)
        assert ref.settings["read_only"] and not ref.settings["learning"]
        assert color._model(ref, slot) is not None
        _api(app, "/api/learn/color", {}, status=400)


def test_no_auto_learning_after_switch_off():
    with _album(True) as (app, pid, ids, _):
        _api(app, "/api/profile/learning", {"on": False})
        before = app.profile.read_events()
        _edit(app, pid, ids[0], {"exposure": .5})
        s = _export(app, pid, ids)
        assert "learn" not in s and "color" not in s
        assert not color.read(app.profile, app.active_slot())["pending"]
        assert app.profile.read_events() == before


def test_same_name_failure_preserves_good_sample():
    with _album(True) as (app, pid, ids, raw):
        other = raw.parent / "另一台"
        other.mkdir()
        jpg = raw.with_suffix(".jpg")
        bad = other / jpg.name
        bad.write_bytes(jpg.read_bytes())
        added = _done(ImportJob(app, items=[str(bad)], into=pid).start())
        assert added["added"] == 1
        sid, = set(app.projects.get(pid)["shots"]) - set(ids)
        bad.unlink()
        _edit(app, pid, ids[0], {"exposure": .6})
        st = _export(app, pid, [sid, ids[0]])
        assert st["saved"] == st["failed_total"] == 1, st
        pending = color.read(app.profile, app.active_slot())["pending"]
        assert pending == {str(ids[0]): {"exposure": .6}}, pending


def test_memory_error_in_middle():
    with _album() as (app, pid, ids, _):
        job = ExportJob(app, pid, str(app._dl), xmp=False)
        real = job._render

        def render(row, *args):
            if row["id"] == ids[1]:
                raise MemoryError()
            return real(row, *args)

        with patch.object(job, "_render", render):
            st = _end(job.start())
        files = sorted(p.name for p in app._dl.iterdir())
        assert st.get("saved") == 2 and st["failed_total"] == 1 and len(files) == 2, (st, files)


def test_export_missing_catalog_row():
    with _album() as (app, pid, ids, _):
        app.cat.db.execute("DELETE FROM shots WHERE id=?", [ids[1]])
        app.cat.commit()
        visible = app.project_view(pid)
        assert len(visible["items"]) == 2
        st = _end(app.get_job(app.start_export(pid, str(app._dl), False, ids=ids)))
        assert st.get("saved") == 2 and st["failed_total"] == 1, st


def test_partial_export_inputs():
    with _album() as (app, pid, ids, _):
        bad = dict(project=pid, folder=str(app._dl), ids=[ids[0], 99999])
        _api(app, "/api/export", bad, status=400)
        assert not app._dl.exists()
        st = _export(app, pid, ids[::2], fmt="png")
        assert st["saved"] == 2
        assert {p.stem for p in app._dl.glob("*.png")} == {Path(app.path_of(i)).stem for i in ids[::2]}


def test_write_failures_and_retry():
    with _album() as (app, pid, ids, path):
        before = path.read_bytes()
        save = outfmt.save
        for k, (error, msg) in enumerate([(OSError(errno.ENOSPC, "full"), "空间"),
                                          (PermissionError(), "权限"), (FileNotFoundError(), "文件夹")]):
            folder = app._dl / str(k)
            job = ExportJob(app, pid, str(folder))

            def fault(x, dst, *a):
                if job.state["done"] == 1:
                    dst.write_bytes(b"partial")
                    raise error
                return save(x, dst, *a)

            with patch.object(outfmt, "save", fault):
                s = _end(job.start())
            assert s["stage"] == "出错" and msg in s["error"], s
            assert sorted(p.suffix for p in folder.iterdir()) == [".jpg", ".xmp"]
            with Image.open(folder / path.name) as im:
                im.load()
            assert _done(ExportJob(app, pid, str(folder), ids=ids[1:]).start())["saved"] == 2
        assert path.read_bytes() == before


def test_parallel_exports_edit_and_delete():
    with _album(True) as (app, pid, ids, path):
        original = path.read_bytes()
        gate = threading.Barrier(3)
        resume = threading.Event()
        render = ExportJob._render
        _edit(app, pid, ids[0], {"exposure": .25})

        def hold(job, row, *args):
            if row["id"] == ids[0]:
                gate.wait(15)
                assert resume.wait(15)
            return render(job, row, *args)

        with patch.object(ExportJob, "_render", hold):
            jobs = [app.get_job(app.start_export(pid, str(app._dl), True, ids=ids)) for _ in range(2)]
            try:
                gate.wait(15)
                _api(app, "/api/project/delete", {"id": pid}, status=400)
                _edit(app, pid, ids[0], {"exposure": -.5})
            finally:
                resume.set()
            for job in jobs:
                assert _done(job)["saved"] == 3
        jpg = sorted(app._dl.glob("*.jpg"))
        assert len(jpg) == 6 and len(list(app._dl.iterdir())) == 12
        assert all(p.with_suffix(".xmp").exists() for p in jpg)
        assert len({p.read_bytes() for p in jpg}) == 3
        assert app.project_view(pid)["edits"][str(ids[0])]["tweak"]["exposure"] == -.5
        assert color.read(app.profile, app.active_slot())["pending"][str(ids[0])]["exposure"] == .25
        assert path.read_bytes() == original


def test_stale_style_undo_after_second_tab():
    with _album() as (app, pid, ids, _):
        sid = ids[0]
        _edit(app, pid, sid, {"exposure": .1})
        applied = _api(app, "/api/recommend/apply", dict(project=pid, ids=[sid], version="v1",
                                                        style=app.style_list()[0][0].name))
        _edit(app, pid, sid, {"exposure": .8})
        code, _ = _api(app, "/api/recommend/restore", dict(project=pid, version="v1", before=applied["before"],
                                                           logged=applied["logged"]), status=None)
        after = app.project_view(pid)["edits"][str(sid)]
        assert after["tweak"]["exposure"] == .8, (code, after)


def test_two_tabs_independent_updates():
    with _album() as (app, pid, ids, _):
        vid = _api(app, "/api/version/create", dict(project=pid, name="二"))["active"]
        with ThreadPoolExecutor(4) as ex:
            tasks = [ex.submit(_edit, app, pid, ids[0], {"exposure": .6}),
                     ex.submit(_edit, app, pid, ids[0], {"temp": .5}, vid),
                     ex.submit(app.set_stars, pid, ids[0], 5), ex.submit(app.projects.rename, pid, "新名字")]
            for task in tasks:
                task.result(15)
        rec = app.project_view(pid)
        assert rec["name"] == "新名字" and rec["items"][0]["stars"] == 5
        edits = rec["vedits"]
        assert edits["v1"]["edits"][str(ids[0])]["tweak"] == {"exposure": .6}
        assert edits[vid]["edits"][str(ids[0])]["tweak"] == {"temp": .5}


def test_activate_during_toggle():
    # 只给原始可重入锁增加超时，防止出现互等时把整轮测试卡住。
    with _album(True) as (app, pid, ids, _):
        model = _model(app, ids)
        prof, slot = app.profile, app.active_slot()
        lock = prof.lock
        both = threading.Barrier(2)
        log, listing = prof.log, app.projects.all

        class Bounded:
            def __enter__(self):
                if not lock.acquire(timeout=2):
                    raise TimeoutError("选片持有项目锁，等待学习释放档案锁")

            def __exit__(self, *exc):
                lock.release()

        def logging(*a, **kw):
            both.wait(6)
            return log(*a, **kw)

        def reading():
            both.wait(6)
            return listing()

        with patch.object(prof, "lock", Bounded()), patch.object(prof, "log", logging), \
                patch.object(app.projects, "all", reading), ThreadPoolExecutor(2) as ex:
            learn = ex.submit(color.activate, prof, slot, model, app.cat, app.projects)
            select = ex.submit(app.toggle, pid, ids[0], False)
            learn.result(15)
            assert select.exception() is None, select.exception()


def test_two_parallel_additions():
    from test_api import _TestEmbedder
    with _album() as (app, _, _, path):
        app.cfg.model = app.cfg.data / "mock.onnx"
        app.cfg.model.touch()
        a, b, c = sorted(path.parent.glob("*.jpg"))
        with patch("attune.importer._embedder", return_value=_TestEmbedder()):
            pid = _done(ImportJob(app, items=[str(a)]).start())["project"]
            entered, resume = threading.Event(), threading.Event()
            compute = App.compute

            def delayed(self, rec):
                if len(rec["shots"]) == 2:
                    entered.set()
                    assert resume.wait(20)
                return compute(self, rec)

            with patch.object(App, "compute", delayed):
                one = ImportJob(app, items=[str(b)], into=pid).start()
                try:
                    assert entered.wait(10)
                    _done(ImportJob(app, items=[str(c)], into=pid).start())
                finally:
                    resume.set()
                _done(one)
            rec = app.projects.get(pid)
            shown = [p["id"] for p in app.project_view(pid)["items"]]
            assert set(shown) == set(rec["shots"]) and len(shown) == 3, (rec["shots"], shown, rec["selected"])


def test_large_nested_reimport_and_cancel():
    with _album() as (app, pid, ids, path):
        src = path.parent.parent / "大批量"
        buf = io.BytesIO()
        Image.new("RGB", (32, 32), (88, 99, 111)).save(buf, "JPEG")
        for day in range(4):
            folder = src / str(day) / "相机" / "DCIM"
            folder.mkdir(parents=True)
            for i in range(510):
                (folder / f"DSC_{i:04d}.jpg").write_bytes(buf.getvalue())
        app.toggle(pid, ids[1], False)
        before = app.projects.get(pid)
        job = ImportJob(app, str(src), into=pid)
        real = job.tick

        def stop(**kw):
            if kw.get("done") == 2005:
                job.cancel()
            real(**kw)

        with patch.object(job, "tick", stop):
            assert _end(job.start())["stage"] == "已取消"
        assert app.projects.get(pid) == before
        for n in (2040, 0):
            s = _done(ImportJob(app, str(src), into=pid).start())
            assert s["added"] == n, s
        rec = app.projects.get(pid)
        assert len(set(rec["shots"])) == len(rec["picks"]) == 2043
        assert before["selected"] == rec["selected"] and before["picks"] == rec["picks"][:3]
        subset = [i for i in rec["shots"] if i not in ids][:360]
        exp = ExportJob(app, pid, str(app._dl), ids=subset, fmt="none", originals="all", xmp=False)
        copy = exp._copy_originals

        def enough(*args):
            result = copy(*args)
            if exp.kept == 119:
                exp.cancel()
            return result

        with patch.object(exp, "_copy_originals", enough):
            st = _end(exp.start())
        files = list(app._dl.iterdir())
        assert st["stage"] == "已取消" and st["saved"] == len(files) == 120, st
        assert all(p.read_bytes() == buf.getvalue() for p in files)
        assert _export(app, pid, subset[120:121])["saved"] == 1


def test_separate_jpg_raw():
    with _album() as (app, pid, ids, jpg):
        _edit(app, pid, ids[0], {"temp": .4})
        app.set_stars(pid, ids[0], 5)
        raw = jpg.with_suffix(".dng")
        _dng(raw)
        for item in (raw, jpg):
            st = _done(ImportJob(app, items=[str(item)], into=pid).start())
            assert st["added"] == 0
        row = app._shot_files(ids[0])
        assert Path(row["jpg"]) == jpg and Path(row["raw"]) == raw
        view = app.project_view(pid)
        assert view["items"][0]["stars"] == 5 and view["edits"][str(ids[0])]["tweak"] == {"temp": .4}
        assert _export(app, pid, ids[:1], fmt="none", originals="all")["copied"] == 2


def test_long_folder():
    with _album() as (app, pid, ids, _):
        dst = app._dl.joinpath(*["测试长路径" * 8] * 6)
        st = _end(ExportJob(app, pid, str(dst), ids=ids[:1]).start())
        if st["stage"] == "完成":
            assert len(list(dst.glob("*.jpg"))) == 1
        else:
            assert re.search("[一-鿿]", st["error"]) and "WinError" not in st["error"], st


def test_old_and_new_tone_pixels():
    with _album(True) as (app, pid, ids, raw):
        sid = ids[0]
        before = app.base_render(sid).copy()
        _edit(app, pid, sid, {})
        (app.cfg.data / "old_tone.json").unlink()
        (app.cfg.data / "old_base.json").unlink()
        old = App(app.cfg, app.profile.name)
        old._dl = app._dl
        try:
            assert old.old_tone(sid) and not old.old_tone(ids[-1])
            reference = np.asarray(benshe.develop(raw, legacy=True, old=True)[0], float)
            assert np.mean(np.abs(reference - before * 255)) > 1
            for size in ("440", "1400", "full"):
                jpg = _api(old, f"/look/{sid}?w={size}&p={pid}&ver=v1")
                pixels = np.asarray(Image.open(io.BytesIO(jpg)), float)
                assert np.mean(np.abs(reference - pixels)) < 3
            assert _export(old, pid, [sid], fmt="png")["saved"] == 1
            assert np.array_equal(reference, np.asarray(Image.open(next(old._dl.glob("*.png")))))
            st = _done(old.get_job(old.start_nine(pid, 3, False, "本色", 1)))
            nj = next(j for j in old.jobs.values() if j.state is st)
            _done(old.get_job(old.start_export(pid, str(old._dl / "九图"), False, fmt="png",
                                                nine=next(k for k, j in old.jobs.items() if j is nj))))
            grid = old._dl / "九图" / f"{st['ids'].index(sid)+1:02d}.png"
            assert np.abs(reference - np.asarray(Image.open(grid))).mean() < 1
        finally:
            old.cat.close()


def test_zero_restore_sync_and_version():
    from attune.styles import apply_ops
    real = benshe.load_preview

    def preview(p, size=1024):                # 读不到参考亮度的底片，「本色」才有东西要补
        if Path(p).suffix == ".dng":
            raise OSError
        return real(p, size)
    with _album(True) as (app, pid, ids, _), patch.object(benshe, "load_preview", preview):
        sid = ids[0]
        auto = _api(app, f"/api/auto?id={sid}")
        zero = {k: -v for k, v in auto.items()}
        assert zero and auto == app.auto_ops(sid)
        _edit(app, pid, sid, zero)
        vid = _api(app, "/api/version/create", dict(project=pid, name="副本", copy_from="v1"))["active"]
        _edit(app, pid, sid, {}, vid)
        job = _api(app, "/api/sync", dict(project=pid, version="v1", src=sid, targets=ids[1:]))
        _done(app.get_job(job["job"]))
        view = app.project_view(pid)["vedits"]
        assert all(view["v1"]["edits"][str(i)]["tweak"] == zero for i in ids)
        assert view[vid]["edits"][str(sid)]["tweak"] == {}
        assert _export(app, pid, ids, fmt="png", version="v1")["saved"] == 3
        for i in ids:
            expected = apply_ops(app.base_render(i), zero)
            file = app._dl / (Path(app.path_of(i)).stem + ".png")
            assert np.abs(np.asarray(Image.open(file)) - expected * 255).mean() < 1
        assert auto == app.auto_ops(sid)


def test_slider_undo_in_page():
    # 复用现有假页面构建函数，只在内存内加入场景。
    script = (ROOT / "tests/retest.js").read_text("utf8").split("function scenarios()")[0]
    script += """
function scenarios() {
  P = {id:'A', active_version:'v1', version_default:{}};
  E = {id:1, au:{exposure:.45}, tool:'tone', style:'本色', s:1, m:[], d:[], t:{}, hist:[], redo:[]};
  edLoad = edPanel = saveSoon = () => {};
  $('#sl_exposure').classList.toggle = () => {};
  commit();
  slIn('exposure', {max:2, value:0}, .05, 1);
  commit();
  assert.equal(E.t.exposure, -.45);
  edReset();
  assert.equal(E.t.exposure, undefined);
  undo();
  assert.equal(E.t.exposure, -.45);
  redo();
  assert.equal(E.t.exposure, undefined);
  setT('exposure', -.3);
  setT('exposure', 0);
  assert.equal(autoV('exposure'), .45);
  assert.equal(E.t.exposure, undefined);
}
page();
"""
    import shutil
    if shutil.which("node") is None:
        print("SKIP test_slider_undo_in_page（需要本机已有的 Node.js）")
        return
    result = subprocess.run(["node", "-e", script], cwd=ROOT / "tests", capture_output=True, encoding="utf8")
    assert result.returncode == 0, result.stderr


def test_invalid_strength_not_persisted():
    with _album() as (app, pid, ids, _):
        p = app.projects.dir / (pid + ".json")
        before = p.read_bytes()
        code, r = _api(app, "/api/look/choose", dict(project=pid, shot=ids[0], style="本色",
                                                    strength=float("nan")), status=None)
        returned = _api(app, "/api/project?id=" + pid)
        assert 400 <= code < 500 and p.read_bytes() == before, (code, r, returned["edits"])


def test_invalid_rename_does_not_hide_album():
    with _album() as (app, pid, ids, _):
        p = app.projects.dir / (pid + ".json")
        before = p.read_bytes()
        code, r = _api(app, "/api/rename", {"id": pid, "name": None}, status=None)
        listed = _api(app, "/api/projects")
        assert 400 <= code < 500 and before == p.read_bytes(), (code, r, listed)


def test_rollback_and_slot():
    from test_profiles import _head
    with _album(True) as (app, _, ids, _):
        p = app.profile
        model = _model(app, ids)
        slot = app.active_slot()
        _activate(app, model)
        learned = app.base_render(ids[0]).copy()
        _api(app, "/api/profile/new_slot", {"name": "备用"})
        assert np.abs(learned - app.base_render(ids[0])).mean() > .01
        _api(app, "/api/profile/use_slot", {"name": slot})
        assert np.array_equal(learned, app.base_render(ids[0]))
        p.save_head(_head(1), .8)
        p.save_head(_head(2), .7)
        p.save_head(_head(3), .9)
        assert p.current_head().w[0] == 3
        assert p.rollback() and p.current_head().w[0] == 1
        assert p.rollback() is None


def test_bad_head_import_recovery():
    from test_api import _TestEmbedder
    with _album() as (app, _, _, path):
        p = app.profile.dir / "heads/current.json"
        p.write_bytes(b'{"file":"head-')
        before = app.projects.all()
        app.cfg.model = app.cfg.data / "test.onnx"
        app.cfg.model.touch()
        with patch("attune.importer._embedder", return_value=_TestEmbedder()):
            st = _end(ImportJob(app, str(path.parent)).start())
        after = app.projects.all()
        assert p.read_bytes() == b'{"file":"head-'
        assert st["stage"] == "完成" or before == after, (st, [(r["id"], len(r.get("picks", []))) for r in after])


def test_import_profile_half_settings():
    with _album() as (app, _, _, _):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("manifest.json", '{"format":1,"name":"R2"}')
            z.writestr("settings.json", '{"active_style":')
        file = app.cfg.data / "broken.paprofile"
        file.write_bytes(buf.getvalue())
        before = app.profile_info()["profiles"]
        code, res = _api(app, "/api/style/import_file", {"path": str(file)}, status=None)
        after = app.profile_info()["profiles"]
        assert code >= 400 and before == after, (code, res, after)


def test_undo_keeps_a_style_picked_later():
    with _album() as (app, pid, ids, _):
        a, b = [s.name for s, _ in app.style_list()[:2]]
        done = app.apply_style(pid, ids, a, 1.0, "v1")
        _api(app, "/api/look/choose", dict(project=pid, shot=ids[0], style=b, version="v1"))
        r = _api(app, "/api/recommend/restore", dict(project=pid, version="v1", before=done["before"],
                                                     logged=done["logged"], applied=[a, 1.0]))
        edits = app.project_view(pid)["edits"]
        assert r["kept"] == 1 and set(edits) == {str(ids[0])} and edits[str(ids[0])]["style"] == b


def test_empty_quiz_keeps_old_habits():
    with _album() as (app, _, _, _):
        p = app.profile.dir / "compose.json"
        p.write_text('{"w": [1], "n": 9, "consistency": null}', "utf-8")
        before = p.read_bytes()
        for answers in ([], [dict(options=[], chosen=None)]):
            _api(app, "/api/quiz", {"answers": answers}, status=400)
        assert p.read_bytes() == before


def test_damaged_files_are_named_once_replaced():
    with _album(True) as (app, _, ids, _):
        from test_profiles import _head
        assert app.profile_info()["damaged"] == []
        model = _model(app, ids)
        npz = app.profile.slot_dir() / "benshe_scene.npz"
        head = app.profile.dir / "heads" / "current.json"
        for f in (npz, head, app.profile.dir / "compose.json"):
            f.write_bytes(b"{")
        assert len(app.profile_info()["damaged"]) == 3
        _activate(app, model)
        app.profile.save_head(_head(1), .8)
        assert len(app.profile_info()["damaged"]) == 1
        assert npz.with_name(npz.name + ".broken").exists() and head.with_name("current.json.broken").exists()
