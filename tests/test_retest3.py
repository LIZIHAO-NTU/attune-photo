"""第三轮独立复测。只在工作副本内创建临时相册，不监听端口。"""
import io
import threading
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

import test_retest as first
from test_retest import _api, _infer
from test_retest2 import _activate, _done, _edit, _end, _export, _model
from test_api import _TestEmbedder
from attune import ai_denoise as ai, color_learn as color, lensdb, outfmt, xmp
from attune.exporter import ExportJob
from attune.importer import ImportJob
from attune.server import App
from attune.vision_model import VisionJob


@contextmanager
def _album(raw=False):
    with first._album(raw) as group:
        yield group


def _sent(app):
    return [e["shots"] for e in app.profile.read_events() if e["kind"] == "export"]


def test_memory_during_encoding():
    with _album() as (app, pid, ids, path):
        orig = outfmt.save
        calls = []

        def encode(pixels, dst, *args):
            calls.append(dst.name)
            if len(calls) == 2:
                dst.write_bytes(b"partial")
                raise MemoryError()
            return orig(pixels, dst, *args)

        with patch.object(outfmt, "save", encode):
            st = _end(ExportJob(app, pid, str(app._dl)).start())
        names = sorted(p.name for p in app._dl.iterdir())
        # 写到一半内存不够：半个文件清掉，最后自己再导一次就成了
        assert st["saved"] == 3 and not st["low_memory"] and not st["failed_total"] and not st["left"], st
        assert len(names) == 6 and all((app._dl / n).stat().st_size > 100 for n in names), names
        assert [sorted(x) for x in _sent(app)] == [sorted(ids)]


def test_export_retry_button_keeps_numbers_and_skips_finished():
    with _album() as (app, pid, ids, _):
        calls = []

        def broken(self, row, *args):
            calls.append(row["id"])
            if row["id"] == ids[1]:
                raise MemoryError()
            return real(self, row, *args)

        real = ExportJob._render
        with patch.object(ExportJob, "_render", broken):
            jid = app.start_export(pid, str(app._dl), False, ids=ids, naming="seq")
            st = _end(app.get_job(jid))
        assert st["saved"] == 2 and st["left"] == 1 and st["low_memory"] and not st["retry"], st
        assert calls.count(ids[1]) == 3 and calls.count(ids[0]) == 1          # 自己又试了两次，别的不重做
        new = _api(app, "/api/export/retry", dict(job=jid))["job"]
        st = _end(app.get_job(new))
        assert st["saved"] == st["total"] == 1 and st["left"] == 0, st
        assert sorted(p.name[-7:] for p in app._dl.iterdir()) == ["001.jpg", "002.jpg", "003.jpg"]


def test_missing_original_copy_is_added_later():
    from attune.imageio import OriginalError
    with _album() as (app, pid, ids, _):
        real, away = ExportJob._copy_originals, [True]

        def copy(self, r, *args):
            if away[0] and r["id"] == ids[1]:
                raise OriginalError("盘不在")
            return real(self, r, *args)

        with patch.object(ExportJob, "_copy_originals", copy):
            jid = app.start_export(pid, str(app._dl), False, ids=ids, originals="raw")
            st = _end(app.get_job(jid))
            assert (st["saved"], st["failed_total"], st["left"], st["copied"]) == (3, 1, 1, 2), st
            away[0] = False
            st = _end(app.get_job(_api(app, "/api/export/retry", dict(job=jid))["job"]))
        assert (st["left"], st["failed_total"], st["copied"]) == (0, 0, 1), st
        files = [p.name for p in app._dl.rglob("*.jpg")]
        assert len(files) == 6 and not any("（" in n for n in files), files


def test_export_disk_error_can_continue_later():
    with _album() as (app, pid, ids, _):
        orig = outfmt.save

        def full(pixels, dst, *args):
            if dst.name.startswith("1"):
                raise OSError(28, "满了")
            return orig(pixels, dst, *args)

        with patch.object(outfmt, "save", full):
            jid = app.start_export(pid, str(app._dl), False, ids=ids)
            st = _end(app.get_job(jid))
        assert "空间不够" in st["error"] and st["left"] == 2 and st["saved"] == 1, st
        st = _end(app.get_job(_api(app, "/api/export/retry", dict(job=jid))["job"]))
        assert st["saved"] == 2 and len(list(app._dl.iterdir())) == 3, st


def test_render_memory_and_delivery():
    with _album() as (app, pid, ids, _):
        j = ExportJob(app, pid, str(app._dl))
        real = j._render

        def fail(row, *args):
            if row["id"] != ids[1]:
                raise MemoryError()
            return real(row, *args)

        with patch.object(j, "_render", fail):
            st = _done(j.start())
        assert st["low_memory"] and st["failed_total"] == 2 and _sent(app) == [[ids[1]]]
        with patch.object(ExportJob, "_render", side_effect=MemoryError()):
            st = _end(ExportJob(app, pid, str(app._dl)).start())
        assert "内存" in st["error"] and _sent(app) == [[ids[1]]], st


def test_xmp_incomplete_sibling():
    with _album() as (app, pid, ids, path):
        pics = sorted(path.parent.glob("*.jpg"))
        bad = pics[1].with_suffix(".XMP")
        bad.write_bytes(b"<x:xmpmeta><rdf:RDF>")
        before = {p: p.read_bytes() for p in [*pics, bad]}
        st = _end(ExportJob(app, pid, str(app._dl), fmt="none", originals="all").start())
        assert all(p.read_bytes() == b for p, b in before.items())
        names = sorted(p.name for p in app._dl.iterdir())
        assert st["saved"] == 3 and (app._dl / pics[-1].name).exists(), (st, names)
        # 坏的旁车照原样带走，不往里写
        assert (app._dl / (pics[1].stem + ".xmp")).read_bytes() == before[bad]


def test_import_preserves_sidecar_rating():
    with _album() as (app, pid, ids, path):
        side = path.with_suffix(".XMP")
        # 合法的单引号属性，读写函数本身也接受这种形式。
        side.write_text(xmp.TEMPLATE.replace("<rdf:Description", f"<rdf:Description xmlns:xmp='{xmp.XMP}' xmp:Rating='5'"), "utf8")
        ET.parse(side)
        assert xmp.read_rating(side) == 5
        before = side.read_bytes()
        new = _done(ImportJob(app, str(path.parent)).start())["project"]
        stars = app.project_view(new)["items"][0]["stars"]
        _done(ExportJob(app, new, str(app._dl), fmt="none", originals="all", ids=ids[:1]).start())
        out = xmp.read_rating(next(app._dl.glob("*.xmp")))
        assert side.read_bytes() == before
        assert (stars, out) == (5, 5), (stars, out)


def test_sidecar_pair_roundtrip():
    with _album(True) as (app, pid, ids, path):
        side = xmp.write_rating(path, 2, "Red")
        text = side.read_text("utf8").replace("<rdf:Description", '<rdf:Description xml:lang="zh-CN"')
        side.write_text(text, "utf8")
        before = side.read_bytes()
        app.set_stars(pid, ids[0], 5)
        for _ in range(2):
            st = _done(ExportJob(app, pid, str(app._dl), fmt="none", originals="all", ids=ids[:1]).start())
            assert st["copied"] == 2
        assert len(list(app._dl.iterdir())) == 6 and side.read_bytes() == before
        for p in app._dl.glob("*.xmp"):
            ET.parse(p)
            assert xmp.read_rating(p) == 5 and "zh-CN" in p.read_text("utf8")
            for suffix in (".dng", ".jpg"):
                assert p.with_suffix(suffix).read_bytes() == path.with_suffix(suffix).read_bytes()


def test_export_while_learning():
    with _album(True) as (app, pid, ids, _):
        sid = ids[0]
        _edit(app, pid, sid, {"exposure": .3})
        _export(app, pid, [sid])
        sample = color.ColorLearnJob._sample
        entered, resume = threading.Event(), threading.Event()

        def pause(*args):
            result = sample(*args)
            entered.set()
            assert resume.wait(20)
            return result

        with patch.object(color.ColorLearnJob, "_sample", pause):
            job = app.get_job(app.start_color_learn())
            try:
                assert entered.wait(10)
                _edit(app, pid, sid, {"exposure": -.2})
                _export(app, pid, [sid])
            finally:
                resume.set()
            _done(job)
        d = color.read(app.profile, app.active_slot())
        assert not d["samples"] and d["pending"] == {str(sid): {"exposure": -.2}}
        _done(app.get_job(app.start_color_learn()))
        assert color.read(app.profile, app.active_slot())["samples"][str(sid)]["tweak"]["exposure"] == -.2


def test_warm_cache_corrupt_recover():
    with _album(True) as (app, pid, ids, _):
        sid = ids[0]
        base = app.base_render(sid)
        path = app.profile.slot_dir() / "benshe_scene.npz"
        _model(app, ids).save(path)
        warm = app.base_render(sid)
        assert np.abs(warm - base).mean() > .01
        path.write_bytes(path.read_bytes()[:35])
        assert app.profile_info()["damaged"] and np.array_equal(base, app.base_render(sid))
        _activate(app, _model(app, ids, -.7))
        assert not app.profile_info()["damaged"] and np.abs(warm - app.base_render(sid)).mean() > .01
        assert path.with_name(path.name + ".broken").stat().st_size == 35


def test_color_backup_twice():
    with _album(True) as (app, pid, ids, _):
        path = color._path(app.profile, app.active_slot())
        path.parent.mkdir(exist_ok=True)
        for bad in (b'{"samples":', b'{"pins":null}'):
            path.write_bytes(bad)
            _export(app, pid, ids[:1])
        copies = {p.read_bytes() for p in path.parent.glob("*.broken*")}
        assert copies == {b'{"samples":', b'{"pins":null}'}


def test_restore_upgraded_deleted_shot():
    with _album(True) as (app, pid, ids, path):
        _edit(app, pid, ids[0], {"contrast": .3})
        _export(app, pid, ids[:1])
        before = {p: p.read_bytes() for p in [path, *app._dl.iterdir()]}
        saved = app.projects.get(pid)
        app.delete_project(pid)
        (app.cfg.data / "old_tone.json").unlink()
        other = App(app.cfg, app.profile.name)
        try:
            assert other.old_tone(ids[0]) and not other.old_tone(ids[1])
            other.projects.restore(pid)
            assert other.projects.get(pid) == saved
            assert all(p.read_bytes() == data for p, data in before.items())
        finally:
            other.cat.close()


def test_restore_after_learning_during_delete():
    with _album(True) as (app, pid, ids, _):
        sid = ids[0]
        model = _model(app, ids)
        # 批量同步为目标照片保存了调整，不会对每个目标单记风格事件。
        _edit(app, pid, ids[1], {"contrast": .4})
        job = _api(app, "/api/sync", dict(project=pid, version="v1", src=ids[1], targets=[sid]))
        _done(app.get_job(job["job"]))
        assert app.project_view(pid)["edits"][str(sid)]["tweak"] == {"contrast": .4}
        before = _api(app, f"/look/{sid}?t=%7B%22contrast%22%3A0.4%7D")
        app.delete_project(pid)
        _activate(app, model)
        app.projects.restore(pid)
        after = _api(app, f"/look/{sid}?t=%7B%22contrast%22%3A0.4%7D")
        a, b = [np.asarray(Image.open(io.BytesIO(x)), float) for x in (before, after)]
        assert np.abs(a - b).mean() < 1, np.abs(a - b).mean()


def test_profile_change_while_recording_stars():
    with _album() as (app, pid, ids, _):
        old = app.profile
        app.toggle(pid, ids[0], False)
        # 第二个标签页换人，第一个仍打开原项目。
        _api(app, "/api/profile/create", {"name": "乙"})
        code, _ = _api(app, "/api/stars", dict(project=pid, id=ids[0], n=5), status=None)
        if code in (400, 404, 409):
            return
        events = [e["kind"] for e in old.read_events() if e.get("shot") == ids[0]]
        wrong = [e["kind"] for e in app.profile.read_events() if e.get("project") == pid]
        assert events[-2:] == ["add", "stars"] and not wrong, (events, wrong)


@contextmanager
def _vision(app):
    app.cfg.model = app.cfg.data / "test.onnx"
    app.cfg.model.touch()
    with patch("attune.importer._embedder", return_value=_TestEmbedder()):
        yield


def test_add_after_partial_vision():
    with _album() as (app, pid, ids, path), _vision(app):
        pics = sorted(path.parent.glob("*.jpg"))
        pics[-1].unlink()
        _done(VisionJob(app, False).start())
        assert len(app.project_view(pid)["items"]) == 3
        extra = path.parent / "补拍.jpg"
        extra.write_bytes(pics[0].read_bytes())
        one = _end(ImportJob(app, items=[str(extra)], into=pid).start())
        two = _end(ImportJob(app, items=[str(extra)], into=pid).start())
        rec = app.projects.get(pid)
        shown = [r["id"] for r in app.project_view(pid)["items"]]
        assert one["stage"] == "完成" and len(shown) == 4, (one, two, rec["shots"], shown)


def test_vision_cancel_during_grouping():
    with _album() as (app, pid, ids, path):
        second = _done(ImportJob(app, str(path.parent)).start())["project"]
        job = VisionJob(app, False)
        compute = job.app.compute
        seen = []

        def cancel(rec, **kw):
            seen.append(rec["id"])
            job.cancel()
            return compute(rec, **kw)

        with _vision(app), patch.object(job.app, "compute", cancel):
            st = _end(job.start())
        assert st["stage"] == "已取消" and len(seen) == 1, (st, seen)
        with _vision(app):
            _done(VisionJob(app, False).start())
        assert all(app.projects.get(p)["auto_cull"] for p in (pid, second))


def test_nine_does_not_switch_base_before_export():
    with _album(True) as (app, pid, ids, _):
        sid = ids[0]
        _activate(app, _model(app, ids))
        jid = app.start_nine(pid, 3, False, "本色", 1)
        order = _done(app.get_job(jid))["ids"]
        ref = app.base_render(sid, 900).copy()
        _api(app, "/api/profile/new_slot", {"name": "备用"})
        assert np.abs(ref - app.base_render(sid, 900)).mean() > .01
        code, res = _api(app, "/api/export", dict(project=pid, folder=str(app._dl), fmt="png",
                                                    xmp=False, nine=jid), status=None)
        if code in (400, 409):
            assert res["error"]
            return
        assert _done(app.get_job(res["job"]))["saved"] == 3
        png = app._dl / f"{order.index(sid) + 1:02d}.png"
        diff = np.abs(np.asarray(Image.open(png), float) - ref * 255).mean()
        assert diff < 1, diff


def test_nine_unified_and_originals():
    from attune.nine import apply_delta
    with _album(True) as (app, pid, ids, _):
        jid = app.start_nine(pid, 3, True, "本色", 1)
        st = _done(app.get_job(jid))
        _done(app.get_job(app.start_export(pid, str(app._dl), False, fmt="png", nine=jid)))
        for k, sid in enumerate(st["ids"], 1):
            expected = apply_delta(app.base_render(sid, 900), np.array(st["deltas"][str(sid)], np.float32))
            with Image.open(app._dl / f"{k:02d}.png") as img:
                assert np.abs(np.asarray(img, float) - expected * 255).mean() < 1
        assert _sent(app) == [st["ids"]]


def test_ai_cache_corrupt_and_retry():
    with _album(True) as (app, pid, ids, path):
        sid = ids[0]
        with patch.object(ai, "_session", return_value=_infer), patch.object(ai, "ready", return_value=True):
            p = ai.compute(path)
            raw = path.read_bytes()
            _edit(app, pid, sid, {"ai_denoise": 1})
            p.write_bytes(p.read_bytes()[:44])
            _done(app.get_job(app.start_ai("run", sid)))
            _export(app, pid, [sid], fmt="png")
            img = np.asarray(Image.open(next(app._dl.glob("*.png"))))
            bad_size = p.stat().st_size
            app.clear_cache(["ai"])
            _export(app, pid, [sid], fmt="png")
            recovered = np.asarray(Image.open(next(app._dl.glob("*（1）.png"))))
            assert path.read_bytes() == raw
            diff = np.abs(img.astype(float) - recovered).mean()
            assert diff < 1, (bad_size, p.stat().st_size, diff)


def test_ai_failed_write_clear():
    with _album(True) as (app, pid, ids, path):
        def out_of_space(tmp, data):
            Path(tmp).write_bytes(b"x" * 8192)
            raise OSError(28, "空间不足")

        with patch.object(ai, "_session", return_value=_infer), patch.object(np, "save", out_of_space):
            st = _end(ai.AiJob(app, "run", path).start())
        assert st["stage"] == "出错" and ai.cached(path) is None
        cleared = app.clear_cache(["ai"])
        left = [p.name for p in ai._cache_dir().iterdir()]
        assert not left, (left, cleared)


def test_clear_only_thumbs_preserves_ai_and_model():
    with _album(True) as (app, pid, ids, path):
        model = app.profile.slot_dir() / "benshe_scene.npz"
        _model(app, ids).save(model)
        with patch.object(ai, "_session", return_value=_infer):
            hit = ai.compute(path)
        app.thumb(ids[0], 72)
        before = {p: p.read_bytes() for p in (path, hit, model)}
        assert app.clear_cache(["thumbs", "thumbs"])["freed"] > 0
        assert all(p.read_bytes() == b for p, b in before.items())
        assert app.clear_cache(["ai"])["freed"] == len(before[hit])
        assert not hit.exists() and app.thumb(ids[0], 72)


def test_lens_refresh_and_interrupted_download():
    from test_lensdb import XML, _tar
    with _album(True) as (app, pid, ids, _):
        fetch = lensdb.download
        data = _tar([("a.xml", XML, "file")])
        assert app.lens_state(ids[0]) == "nodb"
        with patch.object(lensdb, "download", lambda: fetch(lambda url: data)):
            assert app.download_lensdb() > 0
        assert app.lens_state(ids[0]) == "none"
        count, stamp = len(lensdb.database().lenses), lensdb.stamp()
        try:
            fetch(lambda url: data[:15])
        except Exception:
            pass
        else:
            assert False, "意外接受了截断的镜头库"
        assert lensdb.stamp() == stamp and len(lensdb.database().lenses) == count
        assert (lensdb.folder() / "a.xml").read_bytes() == XML


def test_lens_failure_while_installing():
    from test_lensdb import XML, _tar
    with _album() as (app, pid, ids, _):
        data = _tar([("a.xml", XML, "file")])
        lensdb.download(lambda url: data)
        dest = lensdb.folder()
        rename = Path.rename

        def busy(src, dst):
            if dst == dest:
                raise PermissionError("文件夹正在使用")
            return rename(src, dst)

        with patch.object(Path, "rename", busy):
            try:
                lensdb.download(lambda url: data)
            except PermissionError:
                pass
        lensdb.use(dest)
        assert lensdb.available() and lensdb.database().lenses, [p.name for p in dest.parent.glob("lensfun*")]


def test_lens_after_jpg_then_raw():
    with _album() as (app, pid, ids, path):
        assert app.lens_state(ids[0]) == "camera"
        first._dng(path.with_suffix(".dng"))
        _done(ImportJob(app, items=[str(path.with_suffix(".dng"))], into=pid).start())
        assert app._shot_files(ids[0])["raw"]
        shown = app.lens_state(ids[0])
        other = App(app.cfg, app.profile.name)
        try:
            fresh = other.lens_state(ids[0])
            assert shown == fresh, (shown, fresh)
        finally:
            other.cat.close()


def test_quiz_skip_repair_and_review():
    with _album() as (app, pid, ids, path):
        f = app.profile.dir / "compose.json"
        f.write_bytes(b'{"w":[')
        qs = app.quiz_questions(pid, 3)
        assert qs and app.profile_info()["damaged"]
        answers = [dict(options=[o["feats"] for o in q["options"]], chosen=None) for q in qs]
        _api(app, "/api/quiz", {"answers": answers}, status=400)
        assert f.read_bytes() == b'{"w":['
        answers[0]["chosen"] = 1
        assert _api(app, "/api/quiz", {"answers": answers})["n"] == 1
        assert not app.profile_info()["damaged"]
        assert f.with_name("compose.broken.json").read_bytes() == b'{"w":['
        app.toggle(pid, ids[-1], False)
        review = app.review(pid)
        assert (review["n"], review["kept"]) == (3, 2)


def test_merge_jobs_then_delete_and_restore():
    from test_panorama import _frames, _scene
    from test_stack import _texture
    import cv2
    with _album() as (app, _, _, path):
        x = _texture()
        blur = cv2.GaussianBlur(x, (0, 0), 4)
        focus = [np.concatenate([x[:230], blur[230:]]), np.concatenate([blur[:90], x[90:]])]
        for name, frames, start in (("全景", _frames(_scene()), app.start_pano),
                                    ("曝光", [x * .55, x, x * 1.35], app.start_hdr),
                                    ("景深", focus, app.start_stack)):
            src = path.parent.parent / name
            src.mkdir()
            for i, a in enumerate(frames):
                Image.fromarray(np.clip(a * 255, 0, 255).astype("uint8")).save(src / f"素材 {i}.jpg", quality=98)
            before = {p: p.read_bytes() for p in src.iterdir()}
            pid = _done(ImportJob(app, str(src)).start())["project"]
            ids = app.projects.get(pid)["shots"]
            st = _done(app.get_job(start(pid, ids)))
            sid = st["shot"]
            assert sid in app.projects.get(pid)["selected"]
            merged = Path(app.path_of(sid))
            assert cv2.imdecode(np.fromfile(merged, np.uint8), -1).dtype == np.uint16
            _export(app, pid, [sid], fmt="png")
            before.update({p: p.read_bytes() for p in (merged, *app._dl.iterdir())})
            app.delete_project(pid)
            app.clear_cache(["thumbs", "ai"])
            app.projects.restore(pid)
            assert sid in app.projects.get(pid)["shots"] and all(p.read_bytes() == b for p, b in before.items())


def test_merge_while_deleting():
    from attune.stack import StackJob
    from attune.hdr import HdrJob
    from attune.panorama import PanoJob
    with _album() as (app, pid, ids, _):
        for cls in (HdrJob, PanoJob, StackJob):
            job = cls(app, pid, ids)
            entered, resume = threading.Event(), threading.Event()

            def pause(*args):
                entered.set()
                assert resume.wait(10)
                job.check_cancel()

            with patch("attune.benshe.decode_linear", pause):
                app._start_job(job)
                try:
                    assert entered.wait(10)
                    _api(app, "/api/project/delete", {"id": pid}, status=400)
                    job.cancel()
                finally:
                    resume.set()
                assert _end(job)["stage"] == "已取消"
            assert app.projects.get(pid)["shots"] == ids and not (app.cfg.data / "merged").exists()


def test_stale_album_export_after_switch():
    with _album(True) as (app, pid, ids, _):
        _edit(app, pid, ids[0], {"exposure": .45})
        _api(app, "/api/profile/create", {"name": "乙"})
        assert _api(app, "/api/projects")["projects"] == []
        code, reply = _api(app, "/api/export", dict(project=pid, ids=ids[:1], xmp=False,
                                                     folder=str(app._dl)), status=None)
        if code in (400, 404, 409):
            return
        st = _done(app.get_job(reply["job"]))
        if st.get("learn"):
            _done(app.get_job(st["learn"]))
        pending = color.read(app.profile, app.active_slot())["pending"]
        assert not pending and not _sent(app), (pending, _sent(app))


def test_close_during_real_export():
    from test_auto_learn import _choice
    with _album() as (app, pid, ids, path):
        job = ExportJob(app, pid, str(app._dl))
        entered, resume = threading.Event(), threading.Event()
        save = outfmt.save

        def hold(*args):
            if job.kept == 1:
                entered.set()
                assert resume.wait(15)
            return save(*args)

        with patch.object(outfmt, "save", hold):
            app._start_job(job)
            try:
                assert entered.wait(10)
                c, calls, click = _choice(app.cfg.data, app=app)
                c.close_mode("quit")
                assert click() is False and calls == ["ask"]
                c.close_choice("min")
                assert not job.cancelled
                c.close_choice("quit")
                assert calls[-1] == "destroy" and job.cancelled
            finally:
                resume.set()
            st = _end(job)
        assert st["stage"] == "已取消" and st["saved"] == 2, st
        assert len(list(app._dl.iterdir())) == 4
        for jpg in app._dl.glob("*.jpg"):
            with Image.open(jpg) as im:
                im.load()
            assert xmp.read_rating(jpg.with_suffix(".xmp")) in (3, 4)
        assert not c.busy()


def test_close_waits_for_page_save():
    from test_auto_learn import _choice
    with _album() as (app, pid, ids, _):
        c, calls, click = _choice(app.cfg.data, app=app)
        c.close_mode("quit")
        scripts = []
        evaluate = c.window.evaluate_js

        def script(s):
            scripts.append(s)
            return evaluate(s)

        c.window.evaluate_js = script
        assert click() is False and "attuneSave" in scripts[0] and calls == ["ask"]
        _edit(app, pid, ids[0], {"temp": .6})
        c.close_choice("quit")
        assert calls[-1] == "destroy" and app.project_view(pid)["edits"][str(ids[0])]["tweak"]["temp"] == .6


def test_partial_export_retained_after_cancel():
    with _album(True) as (app, pid, ids, path):
        model = _model(app, ids)
        job = ExportJob(app, pid, str(app._dl), fmt="png", xmp=False)
        save = outfmt.save

        def stop(*args):
            save(*args)
            job.cancel()

        with patch.object(outfmt, "save", stop):
            st = _end(job.start())
        assert st["stage"] == "已取消" and st["saved"] == 1
        file = app._dl / (path.stem + ".png")
        with Image.open(file) as img:
            before = np.asarray(img, float)
        _activate(app, model)
        _export(app, pid, ids[:1], fmt="png")
        with Image.open(next(app._dl.glob("*（1）.png"))) as img:
            diff = np.abs(before - np.asarray(img, float)).mean()
        assert diff < 1, diff


def test_vision_added_between_extract_and_group():
    with _album() as (app, pid, ids, path), _vision(app):
        job = VisionJob(app, False)
        extra = path.parent / "补拍.jpg"
        extra.write_bytes(path.read_bytes())
        compute = job.app.compute

        def delayed(rec, **kw):
            _done(ImportJob(app, items=[str(extra)], into=pid).start())
            return compute(rec, **kw)

        with patch.object(job.app, "compute", delayed):
            _done(job.start())
        view = app.project_view(pid)
        assert len(view["items"]) == 4 and set(ids) <= set(view["selected"])
        assert len({i["id"] for i in view["items"]}) == 4


def test_bad_head_after_warmup():
    from test_profiles import _head
    with _album() as (app, pid, ids, path), _vision(app):
        head = app.profile.save_head(_head(1), .8)
        assert not app.profile_info()["damaged"]
        broken = head.read_bytes()[:41]
        head.write_bytes(broken)
        assert "选片偏好" in app.profile_info()["damaged"]
        st = _done(ImportJob(app, str(path.parent)).start())
        assert len(app.project_view(st["project"])["items"]) == 3
        assert head.read_bytes() == broken


def test_undo_mixed_after_sync():
    with _album() as (app, pid, ids, _):
        name = app.style_list()[0][0].name
        _edit(app, pid, ids[-1], {"temp": .25})
        done = app.apply_style(pid, ids[:2], name, 1, "v1")
        result = _api(app, "/api/sync", dict(project=pid, src=ids[-1], targets=ids[:1], version="v1"))
        _done(app.get_job(result["job"]))
        undone = _api(app, "/api/recommend/restore", dict(project=pid, version="v1", before=done["before"],
                                                           logged=done["logged"], applied=[name, 1]))
        edits = app.project_view(pid)["edits"]
        assert undone["kept"] == 1 and str(ids[1]) not in edits
        assert edits[str(ids[0])]["tweak"] == {"temp": .25}


def test_background_preview_leaves_the_open_photo_alone():
    with _album() as (app, pid, ids, _):
        app.look(ids[0], "港风", 1.0)
        keep, style = dict(app._base_cache), app._style_cache
        got = [app.aside().look(i, "港风", 1.0) for i in ids[1:]]
        assert app._base_cache.keys() == keep.keys() and app._style_cache is style
        assert got == [app.look(i, "港风", 1.0) for i in ids[1:]]
