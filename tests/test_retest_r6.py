"""0.3.4 发布前复测。只用现场合成的画面和假人物模型。"""
import io
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from attune import backlight, color_learn, geometry, sharing, styles, versions
from attune.config import Config
from attune.exporter import ExportJob
from attune.server import App, _clean_ops
from attune.truecolor import Look


@contextmanager
def _folder():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as name:
        yield Path(name)


def _scene(left=True):
    x = np.full((120, 200, 3), .91, np.float32)
    x[15:110, 24:76] = [.22, .15, .12]
    return x if left else x[:, ::-1].copy()


def _person(kind, x):
    return (x[..., 0] < .5).astype(np.float32)


@contextmanager
def _studio():
    with _folder() as root:
        app = App(Config(root, cpu=True), "复测")
        with closing(app.cat):
            pictures = {1: _scene(), 2: _scene(False), 3: _scene()}
            for sid, x in pictures.items():
                p = root / f"{sid}.jpg"
                Image.fromarray(np.rint(x * 255).astype(np.uint8)).save(p, quality=98)
                app.cat.db.execute("INSERT INTO shots(id,stem,raw,jpg,iso) VALUES(?,?,?,?,?)",
                                   (sid, p.stem, str(p.with_suffix(".nef")) if sid != 3 else None,
                                    str(p), 6400 if sid != 1 else 100))
            app.cat.db.commit()
            app.base_render = lambda sid, *a, **kw: {} if kw.get("auto_only") else pictures[sid]
            app.people.ready = lambda: True
            app.people.model = lambda: _person
            yield app


def _export(app, sid=1, style="本色", tweak=None, crop=None, **more):
    job = ExportJob(app, "p", str(app.cfg.data / "成片"), size=0)
    row = dict(app._shot_files(sid), id=sid, stem=str(sid))
    edit = dict(style=style, tweak=tweak, **more)
    return job._render_as(row, {}, edit, crop)[0]


def _pixels(data):
    with Image.open(io.BytesIO(data)) as im:
        return np.asarray(im).astype(np.float32) / 255


def test_auto_later_and_slider_limits():
    with _studio() as app:
        assert app.auto_ops(2, False) == dict(later=1, denoise_color=.3)
        assert app.split(2, None, False) == ((0, .3), {})
        auto = app.auto_ops(2)
        assert 0 < auto["fill"] <= backlight.MOST and "later" not in auto
        off = _clean_ops(dict(fill=-auto["fill"], denoise_color=-.3, later=1))
        assert "later" not in off and app.split(2, off) == ((0, 0), {})
        assert app.split(2, dict(fill=2, denoise_color=1)) == ((0, 1, 0, 2), {})
        assert app.split(2, {})[0] == (0, .3, 0, auto["fill"])
        assert app.extra(3) == {} and app.split(3, off) == ((0, 0), {})


def test_two_photos_in_parallel():
    from threading import Barrier
    with _studio() as app, ThreadPoolExecutor(2) as pool:
        together = Barrier(2)

        def render(sid):
            together.wait(timeout=4)
            noise, _ = app.split(sid, None)
            return app.denoised(sid, 1400, noise)

        for _ in range(3):
            a, b = pool.map(render, (1, 2))
            for sid, x, face, sky in [(1, a, 50, 150), (2, b, 150, 50)]:
                assert x[40, face, 0] > .4 and x[40, sky, 0] > .89
                assert np.allclose(x, _export(app, sid), atol=1e-5)
                assert np.array_equal(app.base_render(sid), _scene(sid == 1))


def test_crop_heal_mask_style_and_full_view():
    with _studio() as app:
        crop = geometry.clean(dict(x=.07, y=.08, w=.82, h=.8, angle=3))
        masks = [dict(id="m", parts=[dict(kind="radial", cx=.75, cy=.3)], ops=dict(exposure=-.25))]
        spots = [dict(id="s", p=[.77, .6], r=.035, dx=.07, dy=.02)]
        token = app.mask_draft(masks, spots)["token"]
        ms, sp = app.drafted(token), app.drafted(token, 1)
        assert ms and sp and crop
        tweak = dict(fill=-.3, denoise_color=-.1, contrast=.1)
        y = _export(app, 2, "日系清新", tweak, crop, strength=.7, masks=ms, heal=sp)
        for size in (1400, 100000):
            x = _pixels(app.look(2, "日系清新", .7, size, tweak, crop, ms, sp))
            assert x.shape == y.shape and np.abs(x - y).mean() < .01


def test_nine_preview_and_export():
    from attune import nine
    with _studio() as app:
        rec = app.projects.create([1, 2])
        rec["selected"] = [1, 2]
        app.projects.save(rec)
        job = nine.NineJob(app, rec["id"], 2, True, "日系清新", .7)
        with patch.object(nine, "grid", wraps=nine.grid) as grid:
            job._run()
        assert not job.state["error"] and job.preview
        export = ExportJob(app, rec["id"], str(app.cfg.data / "九图"), size=0)
        for sid, x in zip(job.state["ids"], grid.call_args.args[0]):
            row = dict(app._shot_files(sid), id=sid)
            ov = dict(style="日系清新", strength=.7, delta=job.state["deltas"][str(sid)])
            y = export._render_as(row, ov, ov, None)[0]
            assert np.allclose(x, y, atol=1e-5)


def test_model_read_failure_keeps_picture_available():
    with _studio() as app:
        def broken():
            raise OSError("模拟人物模型无法读取")

        app.people.model = broken
        assert app.look(1, "本色", 1)
        tweak = dict(fill=.8)
        failures = []
        for render in (lambda: app.look(1, "本色", 1, tweak=tweak), lambda: _export(app, tweak=tweak)):
            try:
                render()
            except OSError as e:
                failures.append(str(e))
        assert not failures, failures


def test_model_removed_after_jpg_fill():
    with _studio() as app:
        del app.base_render  # 这项走实际 JPG 解码和预览缓存
        tweak = dict(fill=.9)
        for ready in (True, False):
            app.people.ready = lambda: ready
            app.models_changed()
            shown = _pixels(app.look(3, "本色", 1, tweak=tweak))[40, 50]
            saved = _export(app, 3, tweak=tweak)[40, 50]
            assert np.allclose(shown, saved, atol=.015), (ready, shown, saved)


def test_mask_sample_includes_auto_fill():
    with _studio() as app:
        noise, _ = app.split(1, None)
        color = app.mask_sample(1, .25, .35, noise)
        part = dict(kind="color", colors=[color], range=.1)
        token = app.mask_draft([dict(id="m", parts=[part])])["token"]
        alpha = _pixels(app.mask_image(1, token, "m", None, 1000, None, noise))[42, 50, 3]
        assert alpha > .9, (color, alpha)


def test_upgrade_profiles_and_saved_recipes():
    from test_retest import _api
    with _studio() as app:
        pid = app.projects.create([1, 2, 3])["id"]
        _api(app, "/api/look/choose", dict(project=pid, shot=1, style="日系清新", log=False))
        app.switch_profile("另一 档案", create=True)
        app.profile.log("export", project=pid, shots=[2])
        path = app.cfg.data / "old_light.json"
        path.unlink()
        # 模拟升级第一次不能写清单，再重试一次
        with patch("attune.exportfiles.write_text", side_effect=PermissionError("只读")):
            old = color_learn.before_new_tone(app.cfg.data, app.cfg.profiles, app.projects, path.name)
            assert old == {1, 2} and not path.exists()
        new = App(app.cfg, "复测")
        with closing(new.cat):
            new.switch_profile("新档案", create=True)
            assert new._old_light == {1, 2}
            assert new.extra(1) == new.extra(2) == {}
            for sid in (1, 3):
                style = new.find_style("日系清新", sid)
                assert bool(style.ops.get("keep_white")) == (sid == 3)
                name = "自存" + str(sid)
                _api(new, "/api/style/save", dict(name=name, style=style.name, shot=sid, strength=.75))
                mine = new.find_style(name, sid)
                shared = sharing.style_from_code(_api(new, "/api/style/code", dict(name=name))["code"])
                assert shared.base == mine.base and shared.base["ops"] == style.ops
                x = _scene()
                assert np.allclose(styles.apply(x, shared, 1), styles.apply(x, style, .75))


def test_sync_versions_restart_learning_and_xmp():
    from attune import xmp
    from attune.intent import SyncJob
    from test_retest import _api
    with _studio() as app:
        pid = app.projects.create([1, 2, 3])["id"]
        tweak = dict(fill=-1.7, denoise_color=-.3, exposure=-.15)
        _api(app, "/api/look/choose", dict(project=pid, shot=2, style="本色", tweak=tweak))
        sync = SyncJob(app, pid, 2, [3], denoise=True)
        sync._run()
        assert not sync.state["error"]
        rec = app.projects.update(pid, lambda r: versions.create(r, "复制", copy_from="v1"))
        assert versions.edit_of(rec, 3)["tweak"] == tweak
        color_learn.queue(app, rec, [2])
        pending = color_learn.read(app.profile, app.active_slot())["pending"]
        assert pending["2"] == dict(exposure=-.15)
        job = ExportJob(app, pid, str(app.cfg.data / "成片"), size=0, ids=[2])
        job._run()
        assert job.state["saved"] == 1 and xmp.read_rating(job.folder / "2.xmp") == 3
        new = App(app.cfg, "复测")
        with closing(new.cat):
            saved = new.projects.get(pid)
            for vid in ("v1", "v2"):
                for sid in (2, 3):
                    assert versions.edit_of(saved, sid, vid)["tweak"] == tweak
            new.base_render, new.people = app.base_render, app.people
            assert new.split(2, tweak) == ((0, 0), dict(exposure=-.15))


def test_jpg_turn_after_manual_fill():
    with _studio() as app:
        del app.base_render
        t = dict(fill=.9)
        path = Path(app._shot_files(3)["jpg"])
        original = path.read_bytes()
        before = _pixels(app.look(3, "本色", 1, tweak=t))
        app.rotate(3, 1)
        after = _pixels(app.look(3, "本色", 1, tweak=t))
        assert np.abs(after - np.rot90(before, -1)).mean() < .01
        assert np.abs(after - _export(app, 3, tweak=t)).mean() < .01
        assert path.read_bytes() == original


def test_liven_extremes_and_panorama():
    with np.errstate(invalid="raise", divide="raise"):
        for shape in ((1, 1), (2, 3), (16, 8192), (4096, 1)):
            for v in (0., .11, .5, 1.):
                x = np.full((*shape, 3), v, np.float32)
                look = Look(x, ev100=12)
                y = look.render(x)
                assert np.isfinite([look.ev, look.vivid]).all()
                assert x.shape == y.shape and np.isfinite(y).all() and 0 <= y.min() <= y.max() <= 1


def test_bright_sky_tiff16_export_matches_preview():
    from attune import outfmt
    with _studio() as app:
        del app.base_render
        app.people.ready = lambda: False
        x = np.full((240, 400, 3), .28, np.float32)
        x[:46] = np.linspace(.958, 1, 400)[None, :, None]
        path = outfmt.save(x, app.cfg.data / "天空.tif", "tiff16")
        app.cat.db.execute("UPDATE shots SET jpg=? WHERE id=3", (str(path),))
        app.cat.db.commit()
        rec = app.projects.create([3])
        style = "日系清新"
        versions.set_edit(rec, 3, dict(style=style, strength=1, tweak={}))
        app.projects.save(rec)
        shown = [_pixels(app.look(3, style, 1, size))[150].mean() for size in (1400, 100000)]
        job = ExportJob(app, rec["id"], str(app.cfg.data / "成片"), size=0, ids=[3], xmp=False)
        job._run()
        assert job.state["saved"] == 1
        saved = _pixels((job.folder / "3.jpg").read_bytes())[150].mean()
        assert np.allclose(shown, saved, atol=.015), (shown, saved)


def _page(body):
    """沿用项目已有的假页面，不启动服务器。"""
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        print("SKIP 需要本机已有的 Node.js 执行网页脚本")
        return
    here = Path(__file__).resolve().parent
    source = (here / "retest6.js").read_text("utf-8").split("function cases()")[0]
    script = source + """
async function cases() {
  PAGE = 'edit';
  P = {id:'A', active_version:'v1', items:[], edits:{}};
  const photo = id => ({id, t:{}, style:'本色', s:1, m:[], d:[], tool:'tone', hist:[], redo:[]});
  E = photo(1);
  let loads = 0;
  edPanel = saveSoon = () => {};
  edLoad = () => {loads++};
""" + body + """
}
page().then(() => console.log("OK"), e => { console.error(e); process.exitCode = 1 });
"""
    result = subprocess.run([node, "-"], input=script, encoding="utf-8", cwd=here,
                            capture_output=True, timeout=60)
    assert result.returncode == 0 and result.stdout.strip() == "OK", result.stderr


def test_web_switch_and_crop():
    _page("""
  let finish;
  api = () => new Promise(resolve => {finish = resolve});
  const old = fillLoad(E);
  E = photo(2);
  finish({fill:1.7});
  await old;
  assert.ok(!E.au && !loads);
  for (const tool of ['crop', 'mask']) {
    const pending = fillLoad(E);
    E.tool = tool;
    E.crop = {x:.1, w:.8};
    E.m = [{id:'笔触'}];
    finish({fill:1.2});
    await pending;
    assert.ok(E.crop.x === .1 && E.m[0].id === '笔触' && E.tool === tool);
    assert.equal(hasFill(), tool !== 'mask');
  }
  const late = fillLoad(E);
  PAGE = 'cull';
  finish({fill:1});
  await late;
  assert.equal(loads, 2);
""")


def test_web_warm_finishes_between_preview_and_auto():
    _page("""
  $('#eimg').src = edURL(false);
  api = async () => ({fill:1.7});
  await autoLoad(E.id);
  await tick();
  assert.ok(hasFill() && loads > 0, '已收到补光，首张预览仍未刷新');
""")


def test_web_mask_later():
    _page("""
  api = async url => url.includes('all=1') ? {fill:1.7} : {later:1};
  E.tool = 'mask';
  await autoLoad(E.id);
  await tick();
  E.tool = 'tone';
  await autoLoad(E.id);
  assert.ok(!E.au.later && E.au.fill === 1.7 && loads > 0, JSON.stringify(E.au));
""")


def test_web_download():
    _page("""
  E.au = {};
  api = async () => ({fill:1.7});
  mdFresh();
  await autoLoad(E.id);
  assert.equal(E.au.fill, 1.7);
""")


def test_web_sliders():
    _page("""
  E.au = {fill:1.7, denoise_color:.3};
  commit();
  const drag = v => {
    slIn('fill', {max:100, value:v}, 1, .02);
    slIn('denoise_color', {max:100, value:v}, 1, .01);
    commit();
  };
  drag(0);
  assert.equal(E.t.fill, -1.7);
  assert.equal(E.t.denoise_color, -.3);
  drag(100);
  assert.equal(E.t.fill, .3);
  assert.equal(E.t.denoise_color, .7);
  undo();
  assert.equal(E.t.fill, -1.7);
  redo();
  assert.equal(E.t.denoise_color, .7);
  setT('fill', 0);
  setT('denoise_color', 0);
  assert.ok(!Object.keys(E.t).length && autoV('fill') === 1.7);
""")


def test_web_mask_ops():
    _page("""
  E.t = {fill:-1.7,denoise_color:-.3};
  assert.equal(noiseOps(E).fill, E.t.fill);
""")


def test_web_save_style():
    _page("""
  E.t = {fill:-1.7,denoise_color:-.3,exposure:.15,protect_off:1};
  api = async () => ({name:'新风格'});
  modalCurrent = () => () => true;
  loadStyles = async () => true;
  closeM = () => {};
  await ownSave();
  assert.equal(E.style, '新风格');
  assert.equal(E.t.fill, -1.7);
  assert.equal(E.t.denoise_color, -.3);
""")


def test_web_clip():
    _page("""
  E.au = {fill:1.7,denoise_color:.3};
  E.t = {fill:-1.7,denoise_color:-.3};
  document.querySelectorAll = () => ['light','detail'].map(clip => ({dataset:{clip},checked:true}));
  closeM = toast = () => {};
  clipCopy();
  E = photo(2);
  E.au = {};
  clipPaste();
  assert.equal(E.t.fill, -1.7);
  for (const [key, scale] of [['fill', .02], ['denoise_color', .01]]) {
    const html = slRow([key, key, 0, 100, 1, scale]);
    assert.ok(html.includes('id="o_' + key + '">0</output>'), html);
  }
""")


def test_web_hi():
    _page("""
  E.au = {};
  api = async () => ({fill:1.7});
  loadHi();
  const old = images[0];
  await fillLoad(E);
  $('#eimg').src = edURL(false);
  if (old.onload) old.onload();
  assert.ok($('#eimg').src === edURL(false) || $('#eimg').src === edURL(true), $('#eimg').src);
""")
