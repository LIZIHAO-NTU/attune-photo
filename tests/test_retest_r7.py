"""0.3.5 定向复测。只在工作副本内合成小图。"""
import errno
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from attune import exporter
from test_export_edges import _job, _photo


@contextmanager
def _batch(n=3, **opts):
    root = Path(__file__).resolve().parents[1] / "tmp-retest"
    root.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as d, patch.object(exporter.feedback, "note"), \
            patch.object(exporter, "free_memory", return_value=4):
        photos = [_photo(Path(d) / "卡" / f"{i}.jpg") for i in range(1, n + 1)]
        yield _job(Path(d) / "交付", *photos, naming="seq", **opts)


def test_copy_unavailable_after_render():
    with _batch(originals="all") as job:
        available = exporter._has_data
        with patch.object(exporter, "_has_data", lambda p: Path(p).stem != "2" and available(p)):
            job._run()
        assert len(list(job.out_dir.glob("*.jpg"))) == 3
        assert len(list(job.orig_dir.glob("*.jpg"))) == 2
        assert job.state["left"] == 1, job.state
        again = job.retry()
        again._run()
        assert len(list(job.out_dir.glob("*.jpg"))) == 3
        assert len(list(job.orig_dir.glob("*.jpg"))) == 3


def test_memory_turn_and_sequence():
    with _batch(xmp=True) as job:
        render, save = job.app.base_render, exporter.outfmt.save
        seen = []
        turns = [0]

        def decode(sid, *a, **kw):
            seen.append(sid)
            if sid == 1 and seen.count(1) == 1:
                raise MemoryError()
            x = render(sid, *a, **kw)
            if sid == 3:
                if turns[0]:
                    return x.transpose(1, 0, 2)
                turns[0] += 1
            return x

        def write(x, path, *a):
            if path.stem.endswith("002") and seen.count(2) == 1:
                path.write_bytes(b"partial")
                raise MemoryError()
            save(x, path, *a)

        job.app.base_render = decode
        with patch.object(exporter.outfmt, "save", write), patch("attune.orient.turns", lambda p: turns[0]):
            job._run()
        assert job.state["saved"] == 3 and job.state["left"] == 0, job.state
        assert len(list(job.out_dir.iterdir())) == 6
        assert sorted(seen) == [1, 1, 2, 2, 3, 3]
        for i, p in enumerate(sorted(job.out_dir.glob("*.jpg")), 1):
            assert p.stem.endswith(f"_{i:03d}")
            with exporter.Image.open(p) as im:
                assert im.size == ((8, 12) if i == 3 else (12, 8))
                im.verify()


def test_disk_full_twice():
    with _batch(originals="all") as job:
        copy = exporter._copy_to

        def fail(src, dst):
            if src.stem == "2":
                dst.write_bytes(b"partial")
                raise OSError(errno.ENOSPC, "空间不足")
            copy(src, dst)

        with patch.object(exporter, "_copy_to", fail):
            for _ in range(2):
                job._run()
                assert job.state["left"] == 2 and "空间" in job.state["error"], job.state
                assert len(list(job.out_dir.iterdir())) == 2
                assert len(list(job.orig_dir.iterdir())) == 1
                job = job.retry()
        job._run()
        assert job.state["left"] == 0
        assert len(list(job.out_dir.iterdir())) == len(list(job.orig_dir.iterdir())) == 3


def test_nine_retry():
    overrides = {i: dict(name=f"{i:02d}", style="本色") for i in range(1, 10)}
    with _batch(9, overrides=overrides) as job:
        decode = job.app.base_render

        def unavailable(sid, *a, **kw):
            if sid == 5:
                raise FileNotFoundError()
            return decode(sid, *a, **kw)

        job.app.base_render = unavailable
        job._run()
        assert job.state["left"] == 1 and job.state["saved"] == 8
        again = job.retry()
        again._run()
        assert sorted(p.stem for p in job.out_dir.iterdir()) == [v["name"] for v in overrides.values()]


def test_cancel_first_retry_wait():
    for phase in ("首轮", "重试", "等内存"):
        with _batch() as job:
            decode = job.app.base_render

            def cancel(sid, *a, **kw):
                if sid == 2:
                    if phase == "首轮" or job.state.get("retry"):
                        job.cancel()
                    else:
                        raise MemoryError()
                return decode(sid, *a, **kw)

            job.app.base_render = cancel
            with patch.object(exporter, "free_memory", return_value=0 if phase == "等内存" else 4), \
                    patch("attune.exporter.time.sleep", lambda s: job.cancel()):
                job._run()
            assert job.state["stage"] == "已取消", job.state
            assert job.state["saved"] == len(list(job.out_dir.iterdir())) == (1 if phase == "首轮" else 2)


@contextmanager
def _studio():
    from attune.config import Config
    from attune.server import App
    from attune import versions
    root = Path(__file__).resolve().parents[1] / "tmp-retest"
    root.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as d:
        app = App(Config(Path(d), cpu=True), "复测")
        try:
            for i in range(1, 5):
                p = Path(d) / f"{i}.jpg"
                exporter.Image.new("RGB", (64, 48), (40 * i, 60, 100)).save(p)
                app.cat.db.execute("INSERT INTO shots(id,stem,jpg) VALUES(?,?,?)", (i, p.stem, str(p)))
            app.cat.db.commit()
            pid = app.projects.create([1, 2, 3, 4])["id"]
            app.projects.update(pid, versions.ensure)
            yield app, pid
        finally:
            app.cat.close()


def test_sync_denoise_edit_failure_cancel():
    from attune import ai_denoise as model, versions
    from attune.intent import SyncJob
    with _studio() as (app, pid):
        def edit(i, **values):
            def change(rec):
                versions.get(rec)["edits"][str(i)] = dict(style="本色", tweak=values)
            app.projects.update(pid, change)

        edit(1, exposure=.3, ai_denoise=.8, denoise=.5)
        edit(2, denoise_color=.2)
        edit(3, ai_denoise=.6)
        job = SyncJob(app, pid, 1, [2, 3, 4])
        edit(2, denoise_color=.4)
        job._run()
        assert job.state["stage"] == "完成", job.state
        assert [v["tweak"] for v in job.state["wrote"].values()] == [
            dict(exposure=.3, denoise_color=.4), dict(exposure=.3, ai_denoise=.6), dict(exposure=.3)]

        for stop in (False, True):
            job = SyncJob(app, pid, 1, [2, 3, 4], denoise=True)
            job.app.ai_state = lambda i: dict(supported=True, done=False)
            job.app._shot_files = lambda i: dict(raw=i) if i != 1 else app._shot_files(i)
            seen = []

            def compute(i, progress, cancelled):
                seen.append(i)
                progress(1, 2)
                if i == 2:
                    edit(2, exposure=.7, ai_denoise=.4)
                if i == 3:
                    if stop:
                        job.cancel()
                        assert cancelled()
                        raise model.Cancelled()
                    raise OSError("原片暂时读不到")

            with patch.object(model, "ready", return_value=True), patch.object(model, "compute", compute), \
                    patch.object(exporter.feedback, "note"):
                job._run()
            assert job.state["stage"] == "完成" and job.state["ai_left"] == (2 if stop else 1), job.state
            assert seen == ([2, 3] if stop else [2, 3, 4])
            rec = app.projects.get(pid)
            assert versions.edit_of(rec, 2)["tweak"] == dict(exposure=.7, ai_denoise=.4)
            assert versions.edit_of(rec, 4)["tweak"] == versions.edit_of(rec, 1)["tweak"]



def test_concurrent_mid_full_and_clear():
    from concurrent.futures import ThreadPoolExecutor
    from attune import server, styles
    from test_retest import _api
    with _studio() as (app, _), patch.object(server, "MASK_CACHE_PX", 1000):
        style = styles.Style("试色", ops={"exposure": .5})
        app.find_style = lambda *a: style
        original = app.look(1, "试色", 1, 2780)
        mid = app._style_mid
        assert mid is not None
        bg = app.aside()
        assert bg.look(2, "试色", 1, 2780) != original
        assert app._style_mid is mid and all(k[0] == 1 for k in app._base_cache)
        style.ops["exposure"] = -.5
        changed = app.look(1, "试色", 1, 2780)
        assert changed != original
        paths = [f"/full/{i}" for i in (1, 2)] + [f"/look/{i}?w=2780&bg=1" for i in (1, 2)]
        expected = [_api(app, p) for p in paths]
        assert expected[0] != expected[1] and expected[2] != expected[3]
        app.clear_base_cache()
        with ThreadPoolExecutor(2) as pool:
            assert list(pool.map(lambda p: _api(app, p), paths * 3)) == expected * 3
        assert app.look(1, "试色", 1, 2780) == changed


def test_one_full_base():
    import numpy as np
    from attune import server
    from types import SimpleNamespace

    class Large(np.ndarray):
        # 仅模拟缓存计费，实际仍是 64×48 的小图。
        nbytes = 200_000_000

    with _studio() as (app, _):
        preview = app.base_render(1, 1400)
        fake = SimpleNamespace(float32=np.float32, asarray=lambda *a: np.asarray(*a).view(Large))
        with patch.object(server, "np", fake):
            first = app.base_render(1, 20000)
            second = app.base_render(2, 20000)
        assert not np.array_equal(first, second)
        assert set(k[:2] for k in app._base_cache) == {(1, 1400), (2, 20000)}
        assert app.base_render(1, 1400) is preview
