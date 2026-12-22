"""第四轮复测。照片、旁车、档案都只用临时生成的数据。"""
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

import test_retest as first
from test_retest import _api, _infer
from test_retest2 import _activate, _done, _edit, _end, _export, _model
from test_retest3 import _vision
from attune import ai_denoise as ai, lensdb
from attune.exporter import ExportJob
from attune.importer import ImportJob
from attune.server import App
from attune.vision_model import VisionJob


@contextmanager
def _album(raw=False):
    root = Path(__file__).resolve().parents[1] / "tmp-retest" / "round4"
    root.mkdir(parents=True, exist_ok=True)
    with patch.object(first, "TMP", root), first._album(raw) as group:
        yield group


def _switch(app):
    _api(app, "/api/profile/create", {"name": "乙"})
    assert not _api(app, "/api/projects")["projects"]


def test_previous_edit_actions():
    with _album() as (app, pid, ids, path):
        before = app.projects.get(pid)
        _switch(app)
        for route in ("stars", "toggle", "rotate", "export", "sync", "hdr", "look/choose"):
            code, res = _api(app, "/api/" + route, dict(project=pid, id=ids[0], shot=ids[0], style="本色",
                            n=4, on=False, q=1, ids=ids, folder=str(app._dl), src=ids[0], targets=ids[1:]), status=None)
            assert 400 <= code < 500 and "R1" in res["error"], (route, code, res)
        assert app.projects.get(pid) == before and not app._dl.exists()


def test_nine_after_media_returns():
    with _album() as (app, pid, ids, path):
        extra = path.parent / "补拍.jpg"
        extra.write_bytes(path.read_bytes())
        _done(ImportJob(app, items=[str(extra)], into=pid).start())
        app.toggle(pid, app.projects.get(pid)["shots"][-1], True)
        data = path.read_bytes()
        path.unlink()
        with _vision(app):
            _done(VisionJob(app, False).start())
            assert app.project_view(pid)["missing"] == 1
            path.write_bytes(data)
            view = app.project_view(pid)
            assert view["missing"] == 0 and len(view["selected"]) == 4
            st = _end(app.get_job(app.start_nine(pid, 3, True, "本色", 1)))
            assert st["stage"] == "完成" and len(st["ids"]) == 3, st


def test_nine_rejects_changed_model():
    with _album(True) as (app, pid, ids, _):
        jid = app.start_nine(pid, 3, False, "本色", 1)
        _done(app.get_job(jid))
        _activate(app, _model(app, ids))
        code, res = _api(app, "/api/export", dict(project=pid, nine=jid, folder=str(app._dl)), status=None)
        assert code == 400 and "九图" in res["error"] and not app._dl.exists()


def test_review_unknown_lens():
    with _album() as (app, pid, ids, path):
        ex = Image.Exif()
        ex[0x8769] = {37386: 50, 41989: 50}
        Image.new("RGB", (160, 100), "white").save(path, exif=ex)
        _done(ImportJob(app, str(path.parent), into=pid).start())
        review = app.review(pid)
        text = "\n".join(line for sec in review["sections"] for line in sec["lines"])
        assert review["kept"] == 3 and "50mm" in text
        assert "全部" not in text and "75mm" not in text, text


def test_old_tone_on_legacy_export():
    with _album(True) as (app, pid, ids, _):
        app.toggle(pid, ids[1], False)
        app.profile.log("export", project=pid, n=2, fmt="jpeg")
        app.delete_project(pid)
        (app.cfg.data / "old_tone.json").unlink()
        old = App(app.cfg, app.profile.name)
        try:
            old.projects.restore(pid)
            assert [old.old_tone(i) for i in ids] == [True, False, True]
            old.toggle(pid, ids[1], True)
            assert not old.old_tone(ids[1])
        finally:
            old.cat.close()


def test_old_adjustment_after_rotation():
    with _album() as (app, pid, ids, path):
        sid = ids[0]
        # 旧版只有调色事件，还没有分版本的项目记录。
        app.projects.update(pid, lambda r: (r.pop("versions", None), r.pop("active_version", None)))
        app.profile.log("style_choice", shot=sid, style="本色", strength=1., tweak={"exposure": -.7})
        _export(app, pid, [sid], fmt="png")
        with Image.open(next(app._dl.glob("*.png"))) as im:
            before = np.asarray(im, float)
        _api(app, "/api/rotate", dict(id=sid, project=pid, q=1))
        _api(app, "/api/rotate", dict(id=sid, project=pid, q=-1))
        _export(app, pid, [sid], fmt="png")
        with Image.open(next(app._dl.glob("*（1）.png"))) as im:
            diff = np.abs(before - np.asarray(im, float)).mean()
        assert diff < 1, diff


def test_wrote_adapt_version():
    with _album() as (app, pid, ids, _):
        _edit(app, pid, ids[0], {"exposure": .5})
        _api(app, "/api/version/create", {"project": pid, "name": "备用"})
        body = dict(project=pid, src=ids[0], version="v1", targets=ids, adapt=True)
        jid = _api(app, "/api/sync", body)["job"]
        _done(app.get_job(jid))
        st = _api(app, "/api/import/status?job=" + jid)
        rec = app.project_view(pid)
        assert not rec["edits"]
        assert set(st["wrote"]) == set(map(str, ids[1:]))
        for key, item in st["wrote"].items():
            saved = rec["vedits"]["v1"]["edits"][key]
            assert item == {k: saved[k] for k in ("style", "strength", "tweak")}


def test_vision_rest_and_review():
    with _album() as (app, pid, ids, path), _vision(app):
        for f in sorted(path.parent.glob("*.jpg"))[1:]:
            f.unlink()
        _done(VisionJob(app, False).start())
        rec = app.projects.get(pid)
        picks = {p["id"]: p for p in rec["picks"]}
        assert set(picks) == set(ids) and rec["selected"] == ids
        assert picks[ids[1]]["group"] == picks[ids[2]]["group"] != picks[ids[0]]["group"]
        assert all(picks[i]["status"] == "rest" for i in ids[1:])
        assert app.review(pid)["kept"] == 3


def test_ai_truncated_data_and_rebuild():
    with _album(True) as (app, pid, ids, path):
        with patch.object(ai, "_session", return_value=_infer):
            p = ai.compute(path)
            full = p.read_bytes()
            p.write_bytes(full[:-2])
            assert ai.cached(path) is None
            assert ai.compute(path).read_bytes() == full
            assert ai.cached(path) == p


def test_lens_old_and_partial():
    from test_lensdb import XML
    with _album(True) as (app, pid, ids, path):
        dest = lensdb.folder()
        for suffix, data in ((".old", XML), (".part", XML[:11])):
            folder = dest.with_name(dest.name + suffix)
            folder.mkdir(exist_ok=True)
            (folder / "a.xml").write_bytes(data)
        lensdb.use(dest)
        assert (dest / "a.xml").read_bytes() == XML and lensdb.database().lenses
        lensdb.use(dest)
        assert lensdb.available() and app.lens_state(ids[0]) == "none"


def test_merge_rejects_duplicates_and_mixed():
    with _album() as (app, pid, ids, path):
        folder = path.parent.parent / "竖拍与横拍"
        folder.mkdir()
        for i, size in enumerate(((128, 192), (192, 128))):
            Image.new("RGB", size, "red").save(folder / f"{i}.jpg")
        new = _done(ImportJob(app, str(folder)).start())["project"]
        before = app.projects.get(new)
        a, b = before["shots"]
        for op in ("pano", "hdr", "stack"):
            for which in ([a, a], [a, b], [a, ids[1]]):
                code, res = _api(app, "/api/" + op, dict(project=new, ids=which), status=None)
                assert 400 <= code < 500 and res.get("error"), (op, which, code, res)
        assert app.projects.get(new) == before and not (app.cfg.data / "merged").exists()


def test_merge_slipped_media():
    with _album() as (app, pid, ids, path):
        before = app.projects.get(pid)
        path.unlink()
        for start in (app.start_pano, app.start_hdr, app.start_stack):
            st = _end(app.get_job(start(pid, ids)))
            assert st["stage"] == "出错" and "原片" in st["error"], st
        assert before == app.projects.get(pid)
        assert not (app.cfg.data / "merged").exists()


def test_rotate_reply_all_versions():
    with _album() as (app, pid, ids, path):
        sid = ids[0]
        _api(app, "/api/look/choose", dict(project=pid, shot=sid, style="本色",
                                          crop=dict(x=.1, y=.2, w=.4, h=.65), version="v1"))
        _api(app, "/api/version/create", dict(project=pid, name="副本", copy_from="v1"))
        data = path.read_bytes()
        for q, w in ((1, .65), (-1, .4)):
            out = _api(app, "/api/rotate", dict(project=pid, id=sid, q=q))["project"]
            assert out["vedits"] == app.project_view(pid)["vedits"]
            for v in out["vedits"].values():
                assert abs(v["edits"][str(sid)]["crop"]["w"] - w) < .0001
        assert data == path.read_bytes()


def test_disabled_learning_after_delete():
    with _album(True) as (app, pid, ids, path):
        other = _done(ImportJob(app, str(path.parent)).start())["project"]
        _api(app, "/api/profile/learning", {"on": False})
        _edit(app, pid, ids[0], {"contrast": .3})
        app.delete_project(pid)
        _api(app, "/api/profile/learning", {"on": True})
        _activate(app, _model(app, ids))
        app.projects.restore(pid)
        from attune.color_learn import pinned
        assert pinned(app.profile, app.active_slot(), ids[0])[0]
        assert not pinned(app.profile, app.active_slot(), ids[1])[0]
        assert other != pid


def test_merges_repeated_names():
    from test_stack import _texture
    with _album() as (app, pid, ids, path):
        x = _texture()
        folder = path.parent.parent / "包围 曝光"
        folder.mkdir()
        for i, f in enumerate((.7, 1., 1.3)):
            Image.fromarray(np.clip(x * f * 255, 0, 255).astype("uint8")).save(folder / f"{i}.jpg")
        pid = _done(ImportJob(app, str(folder)).start())["project"]
        ids = app.projects.get(pid)["shots"]
        before = {p: p.read_bytes() for p in folder.iterdir()}
        results = []
        for _ in range(2):
            st = _done(app.get_job(app.start_hdr(pid, ids)))
            results.append(st["shot"])
            file = Path(app.path_of(st["shot"]))
            assert file not in before and file.stat().st_size > 0
            before[file] = file.read_bytes()
        assert len(set(results)) == 2 and set(results) <= set(app.projects.get(pid)["selected"])
        assert all(p.read_bytes() == b for p, b in before.items())


def test_remove_and_restore_shot():
    """选片页右键删除：只离开这个项目，原片不动；撤销后分组、选中、星级、调整、顺序都和原来一样。"""
    with _album() as (app, pid, ids, path):
        data = path.read_bytes()
        app.set_stars(pid, ids[1], 4)
        _edit(app, pid, ids[1], {"exposure": .3})
        before = app.project_view(pid)
        body = dict(project=pid, id=ids[1])
        _api(app, "/api/shot/remove", body)
        view = app.project_view(pid)
        assert [i["id"] for i in view["items"]] == [ids[0], ids[2]] and ids[1] not in view["selected"]
        assert app.review(pid)["kept"] == 2
        assert _api(app, "/api/shot/remove", body, status=None)[0] >= 400          # 已经不在了
        assert _api(app, "/api/shot/reveal", body, status=None)[0] >= 400
        files = _done(ExportJob(app, pid, str(app._dl), fmt="none", originals="all").start())
        assert files["saved"] == 2
        for _ in range(2):                                                         # 多点一次撤销也没事
            _api(app, "/api/shot/restore", body)
        assert app.project_view(pid) == before and path.read_bytes() == data
        for i in ids:
            _api(app, "/api/shot/remove", dict(project=pid, id=i))
        assert not app.project_view(pid)["items"] and app.project_summary(app.projects.get(pid))["n"] == 0
        # 删掉以后再导入同一个文件夹：回到项目里，星级和调整还在
        _done(ImportJob(app, str(path.parent), into=pid).start())
        view = app.project_view(pid)
        assert len(view["items"]) == 3 and view["edits"][str(ids[1])]["tweak"]["exposure"] == .3


def test_remove_shot_waits_for_jobs():
    from types import SimpleNamespace
    with _album() as (app, pid, ids, _):
        app.jobs["busy"] = SimpleNamespace(pid=pid, finished_at=None)
        try:
            code, res = _api(app, "/api/shot/remove", dict(project=pid, id=ids[0]), status=None)
        finally:
            del app.jobs["busy"]
        assert code == 400 and res["error"] and app.projects.get(pid)["shots"] == ids
