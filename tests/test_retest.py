"""坏照片、坏记录、取消时机的回归测试。样本都是临时生成的，不监听端口。"""
import io
import json
import re
import struct
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from attune import ai_denoise as ai, i18n, imageio, jobs, outfmt
from attune.config import Config
from attune.exporter import ExportJob
from attune.hdr import HdrJob
from attune.importer import ImportJob
from attune.intent import SyncJob
from attune.migrate import MigrateJob
from attune.nine import NineJob
from attune.panorama import PanoJob
from attune.server import App, make_handler
from attune.stack import StackJob

TMP = Path(tempfile.gettempdir()) / "attune-retest"


def _dng(path):
    """单条带、无压缩的 16 位拜耳 DNG。保留文件头就能单测像素读到一半的情况。"""
    pixels = np.arange(128 * 128, dtype="<u2").tobytes()
    tags = {256: 128, 257: 128, 258: 16, 259: 1, 262: 32803, 273: 1024, 277: 1,
            278: 128, 279: len(pixels), 284: 1, 33421: (3, 2, b"\2\0\2\0"),
            33422: (1, 4, b"\0\1\1\2"), 50706: (1, 4, b"\1\4\0\0"),
            50707: (1, 4, b"\1\1\0\0"), 50708: (2, 4, b"R1X\0"), 50717: 16383,
            50721: (10, 9, struct.pack("<I", 512)), 50778: 21}
    data = bytearray(b"II*\0\10\0\0\0" + struct.pack("<H", len(tags)))
    for tag, value in sorted(tags.items()):
        if isinstance(value, int):
            value = (3, 1, struct.pack("<I", value))
        data.extend(struct.pack("<HHI4s", tag, *value))
    data.extend(bytes(512 - len(data)))
    for i in range(9):
        data.extend(struct.pack("<ii", int(i % 4 == 0), 1))
    path.write_bytes(data.ljust(1024, b"\0") + pixels)


def _api(app, path, body=None, status=200):
    # 走实际路由、解析和错误处理，只替换套接字。
    cls = make_handler(app)
    h = object.__new__(cls)
    data = json.dumps(body).encode()
    h.path = path
    h.headers = {"Host": "localhost", "Content-Type": "application/json", "Content-Length": str(len(data))}
    h.rfile = io.BytesIO(data)
    replies = []
    h._send = lambda code, buf, *a, **kw: replies.append((code, buf))
    h.do_GET() if body is None else h.do_POST()
    [(code, buf)] = replies
    value = buf if buf.startswith(b"\xff\xd8") else json.loads(buf)
    if status is None:
        return code, value
    assert code == status, (path, code, buf[:250])
    return value


def _join(job):
    job.thread.join(90)          # GitHub 的机器只有两核，大图要慢得多
    assert not job.thread.is_alive() and job.finished_at is not None, job.state
    return job.state


@contextmanager
def _album(raw=False, lang="zh"):
    TMP.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=TMP) as folder:
        root = Path(folder)
        src = root / "相机 卡"
        src.mkdir()
        rng = np.random.default_rng(3)
        for i in range(3):
            im = Image.fromarray(rng.integers(0, 256, (128, 128, 3), dtype=np.uint8))
            im.save(src / f"{i} 样本.jpg")
        if raw:
            _dng(src / "0 样本.dng")
        data = root / "数据"
        data.mkdir()
        tok = i18n.language.set(lang)
        app = App(Config(data, cpu=True), "R1")
        app._dl = root / "输出"
        try:
            st = _join(ImportJob(app, str(src)).start())
            assert st.get("n") == 3, st
            pid = st["project"]
            ids = app.projects.get(pid)["shots"]
            app.projects.update(pid, lambda r: r.update(selected=ids))
            first = app._shot_files(ids[0])
            path = Path(first["raw" if raw else "jpg"])
            assert path.stem == "0 样本"
            yield app, pid, ids, path
        finally:
            for job in app.jobs.values():
                _join(job)
            app.cat.close()
            i18n.language.reset(tok)


def _errors(app, pid, ids):
    sid = ids[0]
    errors = {}
    for url in (f"/look/{sid}", f"/orig/{sid}", f"/thumb/{sid}"):
        code, res = _api(app, url, status=None)
        if code >= 400:
            errors[url] = res["error"]
    for job in (NineJob(app, pid), SyncJob(app, pid, sid, ids[1:]),
                HdrJob(app, pid, ids), StackJob(app, pid, ids), PanoJob(app, pid, ids)):
        st = _join(job.start())
        errors[type(job).__name__] = st.get("error")
    return errors


def _zh(s):
    return s and re.search("[一-鿿]", s) and not re.search(
        "error|cannot|truncated|failed|no such|unpack|unsupported|unexpected", s, re.I)


def test_truncated_jpg_entries():
    with _album() as (app, pid, ids, path):
        data = path.read_bytes()
        path.write_bytes(data[:len(data)//2])
        errors = _errors(app, pid, ids)
        assert len(errors) == 8 and all(map(_zh, errors.values())), errors


def test_empty_jpg_adjust():
    with _album() as (app, _, ids, path):
        path.write_bytes(b"")
        code, r = _api(app, f"/look/{ids[0]}", status=None)
        assert code >= 400 and _zh(r["error"]), r


def test_lost_jpg_after_check():
    with _album() as (app, _, ids, path):
        real = Image.open

        def gone(p, *a, **kw):
            if p == path:
                path.unlink()
            return real(p, *a, **kw)

        with patch.object(Image, "open", gone):
            code, r = _api(app, f"/look/{ids[0]}", status=None)
        assert not path.exists() and code >= 400 and "原片" in r["error"], r


def test_missing_no_cached_thumb():
    with _album() as (app, _, ids, path):
        path.unlink()
        for page in ("look", "orig", "thumb"):
            r = _api(app, f"/{page}/{ids[0]}", status=404)
            assert "原片" in r["error"], (page, r)


def test_raw_open_bilingual():
    with _album() as (_, _, _, path):
        raw = path.with_name("test raw.nef")
        for lang in ("en", "zh"):
            raw.unlink(missing_ok=True)
            tok = i18n.language.set(lang)
            try:
                for data in (None, b"", path.read_bytes(), b"not a raw" * 500):
                    if data is not None:
                        raw.write_bytes(data)
                    try:
                        imageio.open_raw(raw)
                    except imageio.OriginalError as e:
                        assert isinstance(e, imageio.OriginalMissing) == (data is None)
                        assert "Input/output" not in str(e)
                        assert bool(re.search("[一-鿿]", str(e))) == (lang == "zh"), str(e)
                    else:
                        assert False, "坏文件被接受"
            finally:
                i18n.language.reset(tok)


def test_dng_pixel_read():
    with _album(raw=True) as (app, pid, ids, path):
        with imageio.open_raw(path) as r:
            assert r.raw_image_visible.shape == (128, 128)
        path.write_bytes(path.read_bytes()[:17000])
        errors = _errors(app, pid, ids)
        assert all(map(_zh, errors.values())), errors


def test_import_skips_and_learning():
    for lang in ("zh", "en"):
        with _album(lang=lang) as (app, _, _, path):
            src = path.parent
            (src / "bad.nef").write_bytes(b"wrong" * 200)
            (src / "zero.jpg").touch()
            path.write_bytes(path.read_bytes()[:3000])
            jid = app.start_import(str(src), False)
            _join(app.get_job(jid))
            st = _api(app, "/api/import/status?job=" + jid)
            assert st["n"] == 2 and st["skipped_total"] == 3, st
            labels = [i["why"] for i in st["skipped"]] + [st["stage_label"], st["message"]]
            bad = src.parent / "bad"
            bad.mkdir()
            (bad / "bad.arw").write_bytes(b"fake")
            app.cfg.model = app.cfg.data / "unused.onnx"
            for a, b in [(bad, src), (src, bad)]:
                s = _join(MigrateJob(app, str(a), str(b)).start())
                assert s["stage"] == "出错"
                labels.append(s["error"])
            assert all(bool(re.search("[一-鿿]", s)) == (lang == "zh") for s in labels), labels


def test_export_formats():
    with _album() as (app, pid, ids, path):
        path.unlink()
        Path(app.path_of(ids[1])).write_bytes(b"")
        results = {}
        for fmt, (_, ext, _) in outfmt.FORMATS.items():
            dest = app._dl / fmt
            s = _join(ExportJob(app, pid, str(dest), fmt=fmt, xmp=True).start())
            if s.get("failed_total") != 2 or sorted(p.suffix for p in dest.iterdir()) != sorted([ext, ".xmp"]):
                results[fmt] = s
                continue
            with Image.open(next(dest.glob("*" + ext))) as im:
                im.load()
                assert im.size == (128, 128)
        assert not results, results


def test_export_originals_missing():
    with _album() as (app, pid, ids, path):
        path.unlink()
        results = {}
        for mode in ("raw", "all"):
            dest = app._dl / mode
            s = _join(ExportJob(app, pid, str(dest), fmt="none", originals=mode).start())
            files = list(dest.glob("*.jpg"))
            results[mode] = s["stage"], s["error"], len(files)
            assert all(p.read_bytes() == (path.parent / p.name).read_bytes() for p in files)
        assert all(v == ("完成", None, 2) for v in results.values()), results


def test_export_originals_empty():
    with _album() as (app, pid, _, path):
        path.write_bytes(b"")
        s = _join(ExportJob(app, pid, str(app._dl), fmt="none", originals="all").start())
        assert not (app._dl / path.name).exists() and s.get("failed_total") == 1, s


def test_dng_export_continues():
    with _album(raw=True) as (app, pid, _, path):
        path.write_bytes(path.read_bytes()[:17000])
        bad = {}
        for fmt in outfmt.FORMATS:
            dest = app._dl / fmt
            s = _join(ExportJob(app, pid, str(dest), fmt=fmt, xmp=False).start())
            if s.get("failed_total") != 1 or len(list(dest.iterdir())) != 2:
                bad[fmt] = s["error"], s["done"]
        assert not bad, bad


def test_ai_bad_input():
    with _album(raw=True) as (app, _, ids, path):
        path.write_bytes(path.read_bytes()[:17000])
        with patch.object(ai, "ready", return_value=True), patch.object(ai, "gpu", return_value=False), \
                patch.object(ai, "_session", return_value=_infer):
            r = _api(app, "/api/aidn/run", {"id": ids[0]})
            if "job" in r:
                r = _join(app.get_job(r["job"]))
            assert re.search("文件|损坏|原片|完整", r["error"]), r


def _infer(tile):
    return np.ones((1, 3, ai.T * 2, ai.T * 2), np.float32)


def test_ai_clear_while_saving():
    with _album(raw=True) as (app, _, _, path):
        save = np.save
        seen = []

        def clear(tmp, array):
            save(tmp, array)
            app.clear_cache(["ai"])
            seen.append(tmp.exists())

        with patch.object(ai, "_session", return_value=_infer), patch.object(np, "save", clear):
            st = _join(ai.AiJob(app, "run", path).start())
        assert st["stage"] == "完成" and seen == [True], st
        assert np.load(ai.cached(path)).shape == (128, 128)
        assert not list(ai._cache_dir().glob("*.part.npy"))


def test_ai_clear_during_trim():
    with _album(raw=True) as (app, _, _, path):
        # 完成枚举和排序后，统计总大小前清缓存。
        real = sorted
        seen = []

        def after_list(*args, **kw):
            paths = real(*args, **kw)
            if paths and isinstance(paths[0], tuple):
                seen.append(app.clear_cache(["ai"])["freed"])
            return paths

        with patch.object(ai, "sorted", after_list, create=True), patch.object(ai, "_session", return_value=_infer):
            st = _join(ai.AiJob(app, "run", path).start())
        with patch.object(ai, "_session", return_value=_infer):
            assert _join(ai.AiJob(app, "run", path).start())["stage"] == "完成"
        assert seen[-1] > 0 and st["stage"] == "完成", (seen, st)


def test_thumb_clear_during_render():
    with _album() as (app, _, ids, path):
        src = path.read_bytes()
        cache = ai._cache_dir()
        cache.mkdir(parents=True)
        keep = cache / "other.npy"
        keep.write_bytes(b"stable")
        original = app.thumb(ids[0], 72)

        def render(*args):
            assert app.clear_cache(["thumbs"])["freed"] == len(original)
            return imageio.load_preview(*args)

        with patch("attune.server.load_preview", render):
            result = app.thumb(ids[0], 96)
        with Image.open(io.BytesIO(result)) as im:
            im.load()
        assert result == app.thumb(ids[0], 96) and not list(app.thumbs.glob("*.tmp"))
        assert path.read_bytes() == src and keep.read_bytes() == b"stable"


def test_cache_boundary():
    with _album() as (app, _, _, path):
        data = app.cfg.data
        allowed = data / "cache" / "thumbs"
        allowed.mkdir(parents=True, exist_ok=True)
        (allowed / "1_72_sample.jpg").write_bytes(path.read_bytes())
        outside = data / "thumbs" / path.name
        pid = app.projects.all()[0]["id"]
        st = _join(ExportJob(app, pid, str(outside.parent), fmt="none", originals="all").start())
        assert st["copied"] == 3 and outside.read_bytes() == path.read_bytes()
        _api(app, "/api/cache/clear", {"kinds": ["thumbs"]})
        assert outside.exists() and outside.read_bytes() == path.read_bytes(), outside


def test_cache_bad_objects():
    with _album() as (app, _, ids, _):
        app.thumb(ids[0], 80)
        before = app.cache_info()
        for kinds in (["../", "other"], "thumbs", [], None, {"thumbs": False}):
            code, r = _api(app, "/api/cache/clear", {"kinds": kinds}, status=None)
            assert app.cache_info() == before, (kinds, code, r)


def test_cache_bad_types():
    with _album() as (app, _, ids, _):
        app.thumb(ids[0], 80)
        before = app.cache_info()
        responses = [_api(app, "/api/cache/clear", {"kinds": k}, status=None) for k in (1, [["ai"]], [{}])]
        assert app.cache_info() == before
        assert all(c < 500 for c, _ in responses), responses


def test_cancel_before_and_after():
    with _album() as (app, pid, ids, path):
        before = app.projects.get(pid)
        for job in (ImportJob(app, str(path.parent)), SyncJob(app, pid, ids[0], ids[1:]),
                    NineJob(app, pid), ExportJob(app, pid, str(app._dl)), StackJob(app, pid, ids)):
            job.cancel()
            job.cancel()
            assert _join(job.start())["stage"] == "已取消", job.state
        assert app.projects.all() == [before] and not list(app._dl.rglob("*"))
        jid = app.start_export(pid, str(app._dl), False)
        assert _join(app.get_job(jid))["stage"] == "完成"
        for key in (jid, jid, "unknown"):
            _api(app, "/api/job/cancel", {"job": key})
        assert _api(app, "/api/import/status?job=" + jid)["status"] == "done"
        assert len(list(app._dl.glob("*.jpg"))) == 3


def test_cancel_waiters_and_delete_busy():
    with _album() as (app, pid, ids, path):
        with jobs.HEAVY:
            queue = [HdrJob(app, pid, ids), StackJob(app, pid, ids), PanoJob(app, pid, ids),
                     ai.AiJob(app, "run", path)]
            keys = [app._start_job(job) for job in queue]
            _api(app, "/api/project/delete", {"id": pid}, status=400)
            for jid in keys * 2:
                _api(app, "/api/job/cancel", {"job": jid})
            assert all(_join(job)["stage"] == "已取消" for job in queue)
        with patch.object(ai, "compute", return_value=None) as compute:
            assert _join(ai.AiJob(app, "run", path).start())["stage"] == "完成"
            compute.assert_called_once()
        assert not jobs.HEAVY.locked() and app.projects.get(pid)["shots"] == ids


def test_cancel_last_render():
    with _album() as (app, pid, ids, _):
        job = ExportJob(app, pid, str(app._dl), xmp=False)
        real = job._result

        def last(f):
            if job.state["done"] == 2:
                job.cancel()
            return real(f)

        with patch.object(job, "_result", last):
            st = _join(job.start())
        files = list(app._dl.iterdir())
        for file in files:
            with Image.open(file) as im:
                im.load()
        assert st["stage"] == "已取消" and len(files) == 2, (st, len(files))


def test_cancel_import_waiting_for_write():
    with _album() as (app, pid, _, path):
        job = ImportJob(app, str(path.parent))
        entered, resume = threading.Event(), threading.Event()
        create = app.projects.create

        def delayed(*a, **kw):
            entered.set()
            assert resume.wait(8)
            return create(*a, **kw)

        with patch.object(app.projects, "create", delayed):
            jid = app._start_job(job)
            try:
                assert entered.wait(8)
                _api(app, "/api/job/cancel", {"job": jid})
                during = _api(app, "/api/import/status?job=" + jid)
            finally:
                resume.set()
            st = _join(job)
        assert not during["cancelling"] or (st["stage"] == "已取消" and len(app.projects.all()) == 1), (during, st)


def test_deleted_tabs_restore_and_paths():
    with _album() as (app, pid, ids, path):
        st = _join(ExportJob(app, pid, str(app._dl)).start())
        assert st["stage"] == "完成"
        originals = list(path.parent.iterdir()) + list(app._dl.iterdir())
        before = {p: p.read_bytes() for p in originals}
        for action in ("delete", "restore"):
            for key in ("../" + pid, "deleted/" + pid, "..", "..\\" + pid, pid + "/"):
                _api(app, "/api/project/" + action, {"id": key}, status=404)
        _api(app, "/api/project/delete", {"id": pid})
        _api(app, "/api/project/delete", {"id": pid}, status=404)
        _api(app, "/api/rename", {"id": pid, "name": "旧窗口"}, status=404)
        _api(app, "/api/toggle", {"project": pid, "id": ids[0], "on": False}, status=404)
        assert not app.projects.all()
        live = app.projects.dir / (pid + ".json")
        live.write_bytes(b"another")
        _api(app, "/api/project/restore", {"id": pid}, status=400)
        assert live.read_bytes() == b"another"
        live.unlink()
        _api(app, "/api/project/restore", {"id": pid})
        assert app.projects.get(pid)["selected"] == ids
        assert all(p.read_bytes() == b for p, b in before.items())


def test_deleted_id_reuse():
    with _album() as (app, _, ids, _):
        def fixed(fmt):
            return "20301231-235959" if fmt == "%Y%m%d-%H%M%S" else "2030-12-31 23:59:59"

        with patch("attune.projects.time.strftime", fixed):
            old = app.projects.create(ids, name="旧")["id"]
            app.delete_project(old)
            new = app.projects.create(ids, name="新")["id"]
            code, _ = _api(app, "/api/rename", {"id": old, "name": "过期标签"}, status=None)
            actual = app.projects.get(new)["name"]
            app.delete_project(new)
            app.projects.restore(old)
            restored = app.projects.get(old)["name"]
            assert code == 404 and actual == "新" and restored == "旧", (old, new, code, actual, restored)


def test_home_bad_structure():
    with _album() as (app, pid, _, _):
        path = app.projects.dir / "20000101-000000.json"
        content = json.dumps(dict(id=path.stem, name="坏记录", shots=None))
        path.write_text(content, "utf8")
        code, r = _api(app, "/api/projects", status=None)
        assert path.read_text("utf8") == content
        assert code == 200 and r["broken"] == 1 and r["projects"][0]["id"] == pid, (code, r)


def test_project_wrong_id():
    with _album() as (app, pid, _, _):
        good = app.projects.dir / (pid + ".json")
        before = good.read_bytes()
        other = app.projects.dir / "20000101-000000.json"
        other.write_bytes(before)
        code, r = _api(app, "/api/rename", {"id": other.stem, "name": "另一个项目"}, status=None)
        assert good.read_bytes() == before and other.read_bytes() == before, (code, r, app.projects.get(pid)["name"])


def test_project_empty_and_partial():
    with _album() as (app, pid, _, _):
        paths = [app.projects.dir / f"20000101-00000{i}.json" for i in range(2)]
        data = [b"", b'{"id": "\xe4\xb8']
        for p, b in zip(paths, data):
            p.write_bytes(b)
        r = _api(app, "/api/projects")
        assert [p.read_bytes() for p in paths] == data
        assert r["broken"] == 2 and r["projects"][0]["id"] == pid, r


def test_events_survive_corruption():
    with _album() as (app, pid, _, _):
        p = app.profile
        p.log("export", project=pid)
        with p.events.open("ab") as f:
            f.write(b'null\n[]\n{"t":1}\n{"kind":"bad\n\xff')
        before = p.events.read_bytes()
        p.log("keep", shot=7)
        assert p.events.read_bytes().startswith(before)
        assert p.read_events()[-1]["shot"] == 7
        assert _api(app, "/api/projects")["projects"][0]["exported"]


def test_compose_partial_read():
    with _album() as (app, _, ids, _):
        p = app.profile.dir / "compose.json"
        p.write_bytes(b'{"weights": [')
        code, res = _api(app, f"/api/crop/suggest?id={ids[0]}", status=None)
        assert p.read_bytes() == b'{"weights": ['
        assert code == 200 or _zh(res["error"]), (code, res)


def test_compose_partial_write():
    with _album() as (app, _, _, _):
        p = app.profile.dir / "compose.json"
        p.write_bytes(b'{"weights": [')
        code, res = _api(app, "/api/quiz", {"answers": [{"chosen": None}] * 5}, status=None)
        assert b'{"weights": [' in [f.read_bytes() for f in p.parent.glob("compose*")], (code, res)


def test_export_plan_truncated():
    with _album() as (app, _, _, _):
        p = app.export_plans().path
        p.write_bytes(b'{"last":')
        for body in (None, {"action": "save", "name": "新", "plan": {}}):
            code, r = _api(app, "/api/export/plans", body, status=None)
            assert code >= 400 and _zh(r["error"]) and p.read_bytes() == b'{"last":', r
        assert len(_api(app, "/api/projects")["projects"]) == 1


def test_export_plan_missing_name():
    with _album() as (app, _, _, _):
        p = app.export_plans().path
        bad = b'{"saved":[{"plan":{"size":1440}}]}'
        p.write_bytes(bad)
        code, res = _api(app, "/api/export/plans", {"action": "save", "name": "新", "plan": {}}, status=None)
        assert p.read_bytes() == bad, (code, res)


def test_export_plan_bad_list():
    with _album() as (app, _, _, _):
        p = app.export_plans().path
        p.write_bytes(b'{"saved":[null]}')
        code, r = _api(app, "/api/export/plans", status=None)
        assert p.read_bytes() == b'{"saved":[null]}'
        assert code >= 400 and _zh(r["error"]), (code, r)


def test_local_preview_sequence():
    with _album() as (app, pid, ids, _):
        sid = ids[0]
        base = f"/look/{sid}?w=440"
        plain = _api(app, base)
        local = base + f"&p={pid}&ver=v1"
        assert _api(app, local) == plain
        spot = dict(id="s", p=[.5, .5], dx=.2, dy=.2, r=.08)
        mask = dict(id="m", ops=dict(exposure=-1), parts=[dict(id="p", kind="all")])
        outputs = set()
        for masks, spots in [([], [spot]), ([mask], [spot]), ([mask], []), ([], [])]:
            edit = dict(project=pid, shot=sid, style="本色", masks=masks, heal=spots)
            _api(app, "/api/look/choose", edit)
            token = app.mask_draft(masks, spots, sid)["token"]
            preview = _api(app, local)
            assert preview == _api(app, base + "&m=" + token)
            outputs.add(preview)
        assert len(outputs) == 4 and preview == plain


def test_event_wrong_fields():
    with _album() as (app, _, ids, _):
        p = app.profile
        p.log("style_choice", shot=ids[0], style="本色")
        with p.events.open("ab") as f:
            f.write(b'{"kind":"style_choice","shot":null}\n')
        p.log("style_choice", shot=ids[1], style="本色")
        before = p.events.read_bytes()
        code, r = _api(app, f"/api/style_hint?id={ids[2]}", status=None)
        assert p.events.read_bytes() == before
        assert code == 200 and isinstance(r, list), (code, r)


def test_home_delete_after_listing():
    with _album() as (app, pid, ids, _):
        other = app.projects.create(ids, name="保留")["id"]
        real = sorted

        def after_listing(*a, **kw):
            paths = real(*a, **kw)
            if paths and isinstance(paths[0], Path):
                app.delete_project(pid)
            return paths

        with patch("attune.projects.sorted", after_listing, create=True):
            code, r = _api(app, "/api/projects", status=None)
        assert code == 200 and [p["id"] for p in r["projects"]] == [other], (code, r)


def test_ai_deleted_after_support():
    with _album(raw=True) as (app, _, ids, path):
        with patch.object(ai, "ready", return_value=True), patch.object(ai, "gpu", return_value=False):
            assert app.ai_state(ids[0])["supported"]
            with jobs.HEAVY:
                jid = app.start_ai("run", ids[0])
                path.unlink()
            st = _join(app.get_job(jid))
        assert st["stage"] == "出错" and "原片" in st["error"] and "Error" not in st["error"], st


def test_cancel_during_write():
    with _album() as (app, pid, _, path):
        job = ExportJob(app, pid, str(app._dl))
        save = outfmt.save

        def saving(*a, **kw):
            job.cancel()
            job.cancel()
            return save(*a, **kw)

        with patch.object(outfmt, "save", saving):
            st = _join(job.start())
        assert st["stage"] == "已取消" and st["saved"] == 1, st
        assert sorted(p.suffix for p in app._dl.iterdir()) == [".jpg", ".xmp"]
        with Image.open(app._dl / path.name) as im:
            im.load()
        assert _join(ExportJob(app, pid, str(app._dl)).start())["stage"] == "完成"
        assert len(list(app._dl.glob("*.jpg"))) == 4


def test_cancel_migrate():
    with _album() as (app, pid, _, path):
        app.cfg.model = app.cfg.data / "unused.onnx"
        app._dl.mkdir()
        before = app.projects.get(pid)
        job = MigrateJob(app, str(path.parent), str(app._dl))
        job.cancel()
        assert _join(job.start())["stage"] == "已取消", job.state
        assert app.projects.all() == [before]


def test_cancel_vision_with_cached_features():
    from attune.embed import extract
    from attune.vision_model import VisionJob

    class Model:
        provider = "测试"

        def __call__(self, images):
            return np.eye(len(images), 8)

    with _album() as (app, pid, _, _):
        extract(app.cat, Model(), log=lambda *a: None)
        before = app.projects.get(pid)
        with patch("attune.importer._embedder", return_value=Model()):
            job = VisionJob(app, download=False)
            job.cancel()
            st = _join(job.start())
        after = app.projects.get(pid)
        assert st["stage"] == "已取消" and before == after, (st, before["auto_cull"], after["auto_cull"])


def test_drop_unrelated_extension():
    with _album() as (app, _, _, path):
        note = path.with_suffix(".txt")
        note.write_text("说明", "utf8")
        code, r = _api(app, "/api/import", {"items": [str(note)]}, status=None)
        if "job" in r:
            r = _join(app.get_job(r["job"]))
        assert not r.get("n"), (code, r)


def test_raw_disappears_after_check():
    with _album(raw=True) as (app, _, ids, path):
        original = imageio.open_raw
        seen = []

        def unplug(p):
            path.unlink()
            seen.append(True)
            return original(p)

        with patch("attune.benshe.open_raw", unplug):
            code, r = _api(app, f"/look/{ids[0]}", status=None)
        assert seen and code >= 400 and "原片" in r["error"], (code, r)


def test_cancel_before_model_open():
    from attune.vision_model import VisionJob
    with _album() as (app, _, _, _):
        # 模型路径已经选过，任务排上以后文件丢了。取消后不应再去初始化推理。
        app.cfg.model = app.cfg.data / "gone.onnx"
        app.cfg.model.touch()
        job = VisionJob(app, download=False)
        job.cancel()
        app.cfg.model.unlink()
        with patch.dict("attune.importer._emb_cache", {}, clear=True):
            st = _join(job.start())
        assert st["stage"] == "已取消", st


def test_jpg_disconnect_after_header():
    with _album() as (app, _, ids, path):
        opened = Image.open
        seen = []

        class Interrupted(io.BytesIO):
            def read(self, n=-1):
                if self.tell() > 1024:
                    seen.append(True)
                    raise OSError("Input/output error")
                return super().read(min(n, 1024))

        def interrupt(p, *a, **kw):
            if p == path:
                p = Interrupted(path.read_bytes())
            return opened(p, *a, **kw)

        with patch.object(Image, "open", interrupt):
            code, r = _api(app, f"/look/{ids[0]}", status=None)
        assert seen and code >= 400 and _zh(r["error"]), (seen, code, r if code != 200 else None)


def test_language_jobs():
    for lang in ("zh", "en"):
        with _album(lang=lang) as (app, pid, ids, path):
            name = _api(app, "/api/projects")["projects"][0]["name"]
            jid = app.start_nine(pid, 3, True, "本色", 1)
            _join(app.get_job(jid))
            st = _api(app, "/api/import/status?job=" + jid)
            assert st["status"] == "done", st
            path.unlink()
            missing = _api(app, f"/look/{ids[0]}", status=404)
            unknown = _api(app, "/api/import/status?job=unknown")
            labels = [name, missing["error"], unknown["error"], st["stage_label"], *st["captions"]]
            assert all(bool(re.search("[一-鿿]", s)) == (lang == "zh") for s in labels), labels


def test_page_races():
    """请求回来得晚、连点两下、放错地方、断线：用假页面跑 retest*.js 里的场景。"""
    import shutil
    import subprocess
    node = shutil.which("node")
    if node is None:
        print("SKIP test_page_races（需要本机已有的 Node.js 执行网页脚本）")
        return
    for name in ("retest.js", "retest2.js", "retest3.js", "retest4.js", "retest_r7.js"):
        r = subprocess.run([node, str(Path(__file__).with_name(name))], capture_output=True, encoding="utf-8")
        assert r.returncode == 0, r.stderr


def test_partly_missing_originals_are_reported():
    """RAW 不在、JPG 还在：JPG 照样复制，并说明这张有文件没读到。"""
    with _album(raw=True) as (app, pid, _, path):
        path.unlink()
        s = _join(ExportJob(app, pid, str(app._dl), fmt="none", originals="all").start())
        assert s["stage"] == "完成" and s["copied"] == 3 and s["saved"] == 3 and s["failed_total"] == 1, s
