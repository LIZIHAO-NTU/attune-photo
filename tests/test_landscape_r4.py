"""R4 风光复测。只用现场生成的照片和空资料库，失败断言保留摄影师应得到的结果。"""
import io
from pathlib import Path
import tempfile
from contextlib import contextmanager
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

from attune import benshe, geometry as G, masks as M, outfmt, styles, versions as V
from attune.config import Config
from attune.exporter import ExportJob
from attune.scan import scan
from attune.server import App, _clean_ops


@contextmanager
def _project(images):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        root = Path(d)
        src = root / "input"
        src.mkdir()
        for i, x in enumerate(images):
            outfmt.save(x, src / f"r{i:02}.tif", "tiff16")
        app = App(Config.load(root / "data", cpu=True))
        try:
            scan(app.cat, src, "import", log=lambda *a: None)
            app.cat.commit()
            ids = [r[0] for r in app.cat.db.execute("SELECT id FROM shots ORDER BY stem")]
            assert len(ids) == i + 1
            pid = app.projects.create(ids, "山水")["id"]
            app.projects.update(pid, V.ensure)
            yield app, pid, ids
        finally:
            app.cat.close()


def _edit(app, pid, sid, ops=None, **kw):
    e = dict(style="本色", strength=1, tweak=_clean_ops(ops), **kw)
    app.projects.update(pid, lambda r: V.set_edit(r, sid, e))


def _export(app, pid, sid, size=0):
    path = Path(tempfile.mkdtemp(dir=app.cfg.data.parent))
    job = ExportJob(app, pid, str(path), size=size, ids=[sid], fmt="tiff16", xmp=False)
    job._execute()
    assert job.kept == 1 and not job.state["error"], job.state
    return next(path.glob("*.tif"))


def _read(path):
    a = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_UNCHANGED)
    assert a.dtype == np.uint16
    return a[:, :, ::-1]


def test_curve_sky():
    # 蓝色天空的绿通道跨 0.4，逐点变化，等效精度超过 14 位。
    v = np.linspace(.32, .72, 32768, dtype=np.float32).reshape(128, 256)
    sky = np.stack([v * .8, v, v + .18], -1)
    with _project([sky]) as (app, pid, ids):
        sid = ids[0]
        counts = []
        for ops in ({}, dict(curve=[[0, 0], [.5, .58], [1, 1]])):
            _edit(app, pid, sid, ops)
            a = _read(_export(app, pid, sid))[:, :, 1].ravel()
            counts.append(len(np.unique(a)))
            print("天空绿通道级数、最大步长", counts[-1], np.diff(a.astype(int)).max())
        assert counts[0] > 16000 and counts[1] > counts[0] * .8, counts


def _mask(*parts, ev=-1, invert=False):
    return M.clean([dict(parts=list(parts), ops=dict(exposure=ev), invert=invert)], _clean_ops)


def _ridge(w=960, h=640):
    y, x = np.mgrid[:h, :w].astype(np.float32)
    x /= w
    y /= h
    line = .44 + .06 * np.sin(12 * x) + .02 * np.cos(42 * x)
    sky = np.stack([.25 + y, .46 + .72*y, .84 + .23*y], -1)
    land = np.stack([.065 + .07*y, .075 + .09*y, .09 + .08*y], -1)
    return np.where((y < line)[:, :, None], sky, land)


def test_pressure_edge_export():
    x = _ridge()
    with _project([x]) as (app, pid, ids):
        sid = ids[0]
        stroke = dict(p=[.08, .08, .23, .22, .45, .31], r=.04, a=1, h=.8)
        for s in (stroke, dict(stroke, w=[.5, .8, .9])):
            ms = _mask(dict(kind="brush", strokes=[s]))
            _edit(app, pid, sid, masks=ms)
            try:
                b = _read(_export(app, pid, sid))
                print("压感", "w" in s, "导出", b.shape)
            except AssertionError:
                app.look(sid, "本色", 1, masks=ms)
                raise
            assert b[141, 221, 1] / 65535 < x[141, 221, 1] - .05


def _lake():
    # 共享一幅宽景，按机位取景。岩石、水纹和草丛给对齐算法提供细节。
    x = _ridge(1440, 480)
    rng = np.random.default_rng(410)
    h, w = x.shape[:2]
    y, u = np.mgrid[:h, :w]
    land = x[:, :, 2] < .3
    rock = rng.normal(0, .05, (h, w)).astype(np.float32)
    for k in (4, 12, 25):
        rock += cv2.resize(rng.normal(0, .063, (h//k, w//k)).astype(np.float32), (w, h))
    x[land] += (.24 + rock[land])[:, None]
    water = .36 + .08 * np.sin(.29*y + .013*u) + .04 * rock
    x[350:] = water[350:, :, None] * [1, 1.32, 1.7]
    for _ in range(800):
        cx, cy = rng.integers((0, 354), (w, h))
        cv2.line(x, (cx, cy), (cx+int(rng.integers(3, 26)), cy), (.84, .91, .99), 1)
    return np.clip(x, .04, .99)


def _views(x, n=3):
    return [x[:, i*340:i*340+760].copy() for i in range(n)]


def test_pano_silhouette():
    from attune import panorama as p
    heights = []
    for k in (.04, 0):
        x = _lake()
        edge = np.array([[300, 480], [610, 310], [720, 260], [830, 310], [1050, 480]])
        cv2.fillPoly(x, [edge], (k, k, k))
        row = []
        for n in (2, 3):
            cv2.setRNGSeed(42)
            with patch.object(p, "crop_blank", wraps=p.crop_blank) as crop:
                out, used = p.stitch(_views(x, n))
                print("前景、张数、画布、成片", k, used, crop.call_args.args[0].shape, out.shape)
            assert used == n
            row.append(out.shape[0])
        heights.append(row)
    assert min(np.array(heights[1]) / heights[0]) > .95, heights


def _meta(app, ids, evs, step):
    for i, (sid, ev) in enumerate(zip(ids, evs)):
        stamp = f"2026:01:02 10:00:{i//step*8+i%step:02}"
        app.cat.db.execute("UPDATE shots SET exposure=?,shot_time=? WHERE id=?", (.01*2**ev, stamp, sid))
    app.cat.commit()


def _merge(job):
    job._execute()
    s = job.state
    assert s["stage"] == "完成", s
    assert s["shot"] in job.app.projects.get(job.pid)["selected"]
    return _read(job.app.cfg.data / "merged" / s["file"])


def test_hdr_moving_glints():
    from attune.hdr import HdrJob
    lake = benshe.srgb_to_linear(_views(_lake())[0])
    lake[360:450] = .12
    evs = [-2, 0, 2]
    frames = []
    for i, ev in enumerate(evs):
        a = lake.copy()
        for j in range(8):
            cv2.circle(a, (70+80*j+20*i, 405), 4, (1.6,)*3, -1)
        frames.append(benshe.linear_to_srgb(np.clip(a * 2**ev, 0, 1)))
    with _project(frames) as (app, pid, ids):
        _meta(app, ids, evs, 3)
        job = HdrJob(app, pid, ids)
        a = _merge(job)
        b = _read(_export(app, pid, job.state["shot"]))
        for y in (a, b):
            core = y[405, 90:660:80, 1] / 65535
            rim = y[405, 86:660:80, 1] / 65535
            print("反光中心、外缘、空心数", core.mean(), rim.mean(), (rim > core+.2).sum())
        assert np.max(rim-core) < .2


def _series(kind, n):
    from attune import hdr, panorama, stack
    cv2.setRNGSeed(42)
    views = _views(_lake())
    jobs = {"stack": stack.StackJob, "hdr": hdr.HdrJob, "pano": panorama.PanoJob,
            "hdrpano": panorama.HdrPanoJob, "mean": stack.AverageJob, "median": stack.AverageJob}
    args = [kind == "median"] if kind in ("mean", "median") else []
    if kind in ("hdr", "hdrpano"):
        step = 2 if n in (2, 4) else 3
        evs = ([-1, 1] if step == 2 else [-2, 0, 2]) * (n//step)
    else:
        step = n
        evs = [0.1*(i%3-1) for i in range(n)]
    frames = []
    for i, ev in enumerate(evs):
        pos = i if kind == "pano" else i//step
        a = views[pos].copy()
        if kind == "stack":
            blurred = cv2.GaussianBlur(a, (0, 0), 1.2)
            a[:, :280] = blurred[:, :280] if i else a[:, :280]
            if i != n-1:
                a[:, 500:] = blurred[:, 500:]
        if kind in ("mean", "median"):
            a[355:415, 90+90*i:130+90*i] = [.92, .06, .04]
        a = benshe.linear_to_srgb(benshe.srgb_to_linear(a) * 2**ev)
        shift = np.float32([[1, 0, 2*(i%3-1)], [0, 1, i%2]])
        frames.append(cv2.warpAffine(a, shift, (760, 480), borderMode=cv2.BORDER_REFLECT))
    return frames, evs, step, jobs[kind], args


def test_merge_roundtrip():
    for kind, nums in (("mean", (2, 5)), ("median", (3, 5)), ("stack", (2, 4)),
                       ("hdr", (2, 3)), ("pano", (2, 3)), ("hdrpano", (4, 6))):
        for n in nums:
            frames, evs, step, cls, args = _series(kind, n)
            with _project(frames) as (app, pid, ids):
                _meta(app, ids, evs, step)
                job = cls(app, pid, ids, *args)
                a = _merge(job)
                h, w = a.shape[:2]
                sid = job.state["shot"]
                c = G.clean(dict(x=.1, y=.1, w=.8, h=.8, angle=2))
                _edit(app, pid, sid, dict(exposure=.25), crop=c)
                b = _read(_export(app, pid, sid))
                print(kind, n, job.state["used"], w, h, b.shape, "黑点", (b.max(-1)==0).sum(), flush=True)
                assert job.state["used"] == (n//step if kind == "hdrpano" else n)
                assert b.shape == (round(.9*h)-round(.1*h), round(.9*w)-round(.1*w), 3)
                assert a.max(-1).min() > 0
                edge = np.concatenate((b[0], b[-1], b[:, 0], b[:, -1]))
                assert (edge.max(-1) == 0).mean() < .01
                base = benshe.develop_float(app.cfg.data / "merged" / job.state["file"])[0]
                ref = styles.apply_ops(G.apply(base, c), dict(exposure=.25))
                assert np.abs(b/65535-ref).max() < .0001
                if kind in ("mean", "median"):
                    red = (a[:, :, 0].astype(float) - a[:, :, 1]) > .45*65535
                    assert red.sum() == 0
