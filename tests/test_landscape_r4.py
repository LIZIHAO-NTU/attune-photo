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


def test_paste_crop_across_aspects():
    # 从 4:3 的照片复制「裁剪与拉直」，粘到 2.5:1 全景：成片里不能有画面外镜像出来的内容
    c = G.clean(G.fit(dict(x=0, y=0, w=1, h=1, angle=8), 1400, 1050))
    want = G.fit(c, 1400, 560)
    assert not G.valid(c, 1400, 560)
    out = G.apply(_ridge(1400, 560), c)
    assert abs(out.shape[1] - want["w"] * 1400) <= 4 and abs(out.shape[0] - want["h"] * 560) <= 4
    ok = G.clean(want)                     # 本来就在画面里的裁剪一点都不能动
    assert G.settle(ok, 1400, 560) == ok
    # 缩略图、预览、导出：同一个框
    a, b = (G.settle(c, w, w * .4) for w in (440, 6000))
    assert all(abs(a[k] - b[k]) < 1e-3 for k in "xywh")


def test_defringe_sky_precision():
    v = np.linspace(.31, .7, 32768, dtype=np.float32).reshape(256, 128)
    x = np.tile(np.stack([v*.8, v, v+.2], -1), (1, 4, 1))
    x[220:] = .02
    x[220] = [.6, .1, .7]
    x[216:220] = 1
    with _project([x]) as (app, pid, ids):
        losses = []
        for k in (0, .01, .65):
            _edit(app, pid, ids[0], dict(defringe=k))
            b = _read(_export(app, pid, ids[0]))
            v = b[:190, :128, 1].astype(int).ravel()
            print("去紫边、级数、最小和最大步长、边缘", k, len(np.unique(v)), np.diff(v).min(),
                  np.diff(v).max(), b[220, 40])
            if not k:
                a = b
            else:
                losses.append(np.abs(a[:190].astype(int)-b[:190]).max())
                print("远处误差、变动比例", losses[-1], np.mean(a[:190] != b[:190]))
        assert b[220, 40, 1] > a[220, 40, 1]
        assert max(losses) <= 1, losses


def test_backlit_branches():
    w, h = 2800, 1866
    x = _ridge(w, h)
    branch = np.zeros((h, w), np.uint8)
    for i in range(8):
        cv2.line(branch, (int((.15+i*.1)*w), int(.09*w)), (int((.07+i*.1)*w), int(.35*w)),
                 1, i%4+1)
    x[branch > 0] = .065
    sky = x[:, :, 2] > .7
    near = cv2.dilate(branch, np.ones((5, 5), np.uint8)).astype(bool) & sky
    twig = (branch > 0) & (np.arange(h)[:, None] < .23*w)
    with _project([x]) as (app, pid, ids):
        ms = _mask(dict(kind="sky"), ev=1.5)
        _edit(app, pid, ids[0], masks=ms)
        b = _read(_export(app, pid, ids[0])) / 65535
        a = M.Picture(x, app.finder).alpha(ms[0])
        print("枝条像素、被选一半以上、明显提亮、枝间漏选", twig.sum(),
              (a[twig] > .5).sum(), (b[twig, 1] > .095).sum(), (a[near] < .5).sum(), near.sum())
        assert (b[twig, 1] > .095).mean() < .1


def test_dehaze_ridge():
    x = np.full((700, 1400, 3), [.55, .69, .88], np.float32)
    x[350:] = [.22, .24, .26]
    x[30:130, 100:280] = [.95, .96, .97]
    with _project([x]) as (app, pid, ids):
        widths = []
        for k in (0, .4, .6):
            _edit(app, pid, ids[0], dict(dehaze=k))
            b = _read(_export(app, pid, ids[0]))[:, 700].astype(float)/257
            widths.append(int((np.abs(b[240:350, 0]-b[240, 0]) > 5).sum()))
            print("去雾、山脊上方比远处亮多少、亮带宽度", k, (b[349]-b[240]).round(2), widths[-1])
        assert max(widths) < 10, widths


def test_black_and_white_tiff_keeps_depth():
    from attune.benshe import decode_linear, linear_to_srgb
    from attune.imageio import load_preview
    v = np.linspace(.07, .65, 512 * 384).reshape(384, 512).astype(np.float32)
    with tempfile.TemporaryDirectory() as d:
        a, b = Path(d) / "a.tif", Path(d) / "b.tif"
        Image.fromarray(np.rint(v * 65535).astype(np.uint16)).save(a)
        x = linear_to_srgb(decode_linear(a, 9999)[0])
        assert x.shape == (384, 512, 3) and np.abs(x[..., 1] - v).max() < 1e-3
        assert len(np.unique(np.rint(x[..., 1] * 65535))) > 20000
        v[:4, :4] = 1.04                      # 一小片高光超过 1，不能让整张变黑
        Image.fromarray(v).save(b)
        assert abs(np.asarray(load_preview(b, 9999)).mean() / 255 - v.mean()) < .01


def test_wide_panorama_can_be_straightened():
    # 分块变换和一次变换的结果要一样；超过上限的宽图不能报错
    x = np.random.default_rng(3).random((90, 130, 3)).astype(np.float32)
    x = cv2.resize(x, (5200, 900), interpolation=cv2.INTER_CUBIC)
    for c in (dict(x=.05, y=.1, w=.9, h=.8, angle=.4), dict(x=.1, y=.2, w=.7, h=.6, angle=1, pv=8, ph=3)):
        whole = G.apply(x, c)
        with patch.object(G, "WARP_MAX", 1000):
            assert np.abs(G.apply(x, c) - whole).max() < .01
    wide = np.full((64, 33000, 3), .4, np.float32)
    assert G.apply(wide, dict(x=.05, y=.4, w=.05, h=.1, angle=.01)).shape[1] == 1650


def test_turning_while_rendering_never_caches_the_old_direction():
    with _project([_ridge(900, 600)]) as (app, pid, ids):
        sid, real, thumb = ids[0], benshe.develop, app.thumb(ids[0], 300)
        turned = []

        def slow(*a, **k):
            out = real(*a, **k) if turned else None
            if out is None:                   # 渲染读原片之前，用户点了旋转
                turned.append(app.rotate(sid, 1))
                out = real(*a, **k)
            return out

        with patch.object(benshe, "develop", slow):
            assert app.base_render(sid, 700).shape[:2] == (700, 467)
        app.rotate(sid, -1)
        assert app.base_render(sid, 700).shape[:2] == (467, 700)
        turned.clear()

        def there_and_back(*a, **k):          # 转过去、按那个方向算完、又转回来
            if turned:
                return real(*a, **k)
            turned.append(app.rotate(sid, 1))
            out = real(*a, **k)
            app.rotate(sid, -1)
            return out

        with patch.object(benshe, "develop", there_and_back):
            assert app.base_render(sid, 710).shape[:2] == (473, 710)
        assert app.base_render(sid, 710).shape[:2] == (473, 710)
        import attune.server as S
        load, done = S.load_preview, []

        def late(*a):
            if not done:
                done.append(app.rotate(sid, 1))
            return load(*a)

        with patch.object(S, "load_preview", late):
            app.thumb(sid, 310)
        app.rotate(sid, -1)
        with Image.open(io.BytesIO(app.thumb(sid, 310))) as im:
            assert im.width > im.height


def _dusk():
    # 高感光度的黄昏：天空渐变、地平线上一条亮带、一根烟囱，加很强的噪点
    H, W = 900, 1350
    y = np.linspace(0, 1, H, dtype=np.float32)[:, None, None]
    x = np.repeat(np.array([.36, .40, .55], np.float32) + y * np.array([.25, .06, -.08], np.float32), W, 1)
    x[500:560] = (.95, .62, .38)
    x[560:] = (.05, .05, .06)
    x[250:560, 700:730] = (.10, .10, .12)
    x += np.random.default_rng(5).normal(0, .06, x.shape).astype(np.float32)
    return np.clip(x, 0, 1)


def test_noisy_dusk_sky_has_no_specks():
    from attune import segment
    a = segment.sky(_dusk())
    sky = np.zeros(a.shape, bool)
    sky[20:480, 20:660] = True
    assert (a[sky] > .9).mean() > .995 and a[620:].max() < .1 and a[300:450, 706:724].mean() < .15


def test_model_sky_snaps_to_edges():
    from attune import segment
    from attune.masks import Unavailable
    x = _dusk()
    truth = np.zeros(x.shape[:2], np.float32)
    truth[:560] = 1
    truth[250:560, 700:730] = 0
    p = cv2.GaussianBlur(cv2.resize(truth, (96, 64), interpolation=cv2.INTER_AREA), (0, 0), 1.5)     # 模型给的边很粗
    a = segment.sky_from(x, cv2.resize(p, (1350, 900)))
    assert np.abs(a - truth).mean() < .02
    assert a[505:545, 50:650].mean() > .95                 # 贴着地平线的亮带也是天空
    try:
        segment.sky_from(x, np.zeros_like(truth))
    except Unavailable:
        pass
    else:
        raise AssertionError("没有天空时要说没找到")


def test_new_model_finds_the_sky_again():
    calls = []

    def find(kind, img, strokes=None):
        calls.append(kind)
        return np.zeros(img.shape[:2], np.float32)

    with _project([_ridge(900, 600)]) as (app, pid, ids):
        m = _mask(dict(kind="sky"))[0]
        x = app.base_render(ids[0], 900)
        M.Picture(x, find).alpha(m)
        M.Picture(x, find).alpha(m)
        assert calls == ["sky"]
        app.models_changed()
        M.Picture(x, find).alpha(m)
        assert calls == ["sky", "sky"]


def test_skyglow_is_not_redone_for_other_sliders():
    from attune import astro
    x, done = _dusk(), []
    real = astro._glow
    with patch.object(astro, "_glow", lambda *a: done.append(1) or real(*a)):
        a = astro.skyglow(x, .5)
        keep = a.copy()
        a[:] = 0                                       # 后面的步骤会改
        assert np.array_equal(astro.skyglow(x, .5), keep) and len(done) == 1
        y = x.copy()
        y[:300] *= .9
        assert not np.array_equal(astro.skyglow(y, .5), keep) and len(done) == 2
        more = astro.skyglow(x, .6)                    # 只改强度：接着用，结果和从头算一样
        assert len(done) == 2
        astro._DONE.clear()
        assert np.array_equal(astro.skyglow(x, .6), more)
