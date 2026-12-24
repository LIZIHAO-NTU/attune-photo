"""「本色」（相机 RAW）：颜色对齐相机直出，光影按需要调，不设固定上限。"""
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np

from attune import color_learn as C
from attune.autolook import used
from attune.benshe import Bias, linear_to_srgb, luminance
from attune.benshe_learn import BASE, SceneBias
from attune.config import Config
from attune.server import App
from attune.truecolor import Look

from test_auto_learn import _import, _server


def _scene(level=.18, spread=1.0, seed=3, size=(400, 600)):
    """一块一块的颜色和明暗，像照片。"""
    rng = np.random.default_rng(seed)
    x = level * np.exp(rng.normal(0, spread, (10, 15, 1))) * rng.uniform(.6, 1.4, (10, 15, 3))
    return np.maximum(cv2.resize(x, size[::-1], interpolation=cv2.INTER_CUBIC), 1e-4).astype(np.float32)


def _camera(x):
    """假的相机直出：颜色串一点、反差大一点。"""
    M = np.array([[1.25, -.2, -.05], [-.08, 1.2, -.12], [.02, -.3, 1.28]], np.float32)
    return linear_to_srgb(np.clip(x @ M.T, 0, None) ** 1.1 * 1.15)


def _apart(a, b):
    return np.linalg.norm(cv2.cvtColor(a, cv2.COLOR_RGB2LAB) - cv2.cvtColor(b, cv2.COLOR_RGB2LAB), axis=-1).mean()


def test_colours_follow_the_camera():
    x = _scene()
    cam = _camera(x)
    plain, matched = Look(x).render(x, light=False), Look(x, cam).render(x, light=False)
    assert _apart(matched, cam) < .5 * _apart(plain, cam)


def test_unusable_camera_preview_is_ignored():
    x = _scene()
    other = _camera(_scene(seed=99))
    for ref in (other, _camera(x)[:, ::-1], np.zeros((40, 60, 3), np.float32)):       # 别的照片、左右颠倒、太小
        assert np.allclose(Look(x, np.ascontiguousarray(ref)).render(x), Look(x).render(x))
    wide = _camera(x)[31:-31]                                    # 机内 16:9：直出是中间一块
    assert Look(x, np.ascontiguousarray(wide)).table is not None


def test_light_goes_as_far_as_the_photo_needs():
    ev = {}
    for name, level in (("fine", .18), ("over", 1.6), ("far over", 3.0), ("under", .02)):
        x = _scene(level, .5)
        k = Look(x, white=1e3, ev100=14)
        out = k.render(x)
        ev[name] = k.ev
        L = cv2.cvtColor(out, cv2.COLOR_RGB2LAB)[..., 0].mean()
        assert 24 < L < 83, (name, L)
    assert 0 <= ev["fine"] <= .15 and ev["far over"] < ev["over"] < 0 < ev["under"], ev
    dark = _scene(.02, .5)
    assert 0 <= Look(dark, ev100=2).ev < Look(dark, ev100=14).ev              # 夜景保持暗


def test_blown_areas_stay_white_and_grey_stays_grey():
    x = _scene(1.0, .5)
    x[:120] = 4.0                                                 # 传感器溢出：没有细节
    out = Look(x, white=4.0).render(x)
    assert out[20:100, 50:-50].min() > .93
    grey = np.repeat(_scene()[..., 1:2], 3, 2)
    assert np.ptp(Look(grey).render(grey), axis=-1).max() < .01


def test_big_export_matches_the_preview():
    rng = np.random.default_rng(0)
    big = cv2.resize(_scene(.03, .8), (3000, 2000), interpolation=cv2.INTER_CUBIC)
    big = np.maximum(big + rng.normal(0, .012, big.shape), 0).astype(np.float32)          # 噪点很多的夜景
    small = cv2.resize(big, (1400, 933), interpolation=cv2.INTER_AREA)
    k = Look(small)
    a, b = k.render(small), cv2.resize(k.render(big), (1400, 933), interpolation=cv2.INTER_AREA)
    assert np.abs(cv2.GaussianBlur(a - b, (0, 0), 8)).mean() < .006


def test_sliders_only_show_what_was_moved():
    x = _scene(1.2, .5)
    k = Look(x, white=1e3)
    assert used(k, None)["exposure"] == (-1, 0) and "temp" not in used(k, None) and "shadows" not in used(k, None)
    assert "temp" in used(k, Bias(temp=.1))
    dim, warm = k.render(x, bias=Bias(ev=-.5)), k.render(x, bias=Bias(temp=.3))
    base = k.render(x)
    assert luminance(dim).mean() < luminance(base).mean()
    assert (warm[..., 0] - warm[..., 2]).mean() > (base[..., 0] - base[..., 2]).mean()


def test_finished_photos_keep_the_previous_look():
    with _server() as (request, root):
        pid = _import(request, root)
        a, b = [i["id"] for i in request("/api/project?id=" + pid)["items"]][:2]
        request("/api/look/choose", {"project": pid, "shot": a, "style": "本色", "ops": {"exposure": 0.2}})
        (root / "old_base.json").unlink()                         # 旧版本留下的数据：没有这份记录
        app = App(Config(root, cpu=True), "测试")
        with closing(app.cat):
            assert app.old_base(a) and not app.old_base(b)
            assert app.find_style("港风", a).ops["hsl"]["Red"][1] == .2 and app.find_style("港风", b) is app.find_style("港风")
            assert app.find_style("黑白", a) is app.find_style("黑白", b)
            seen = []
            with patch("attune.benshe.develop", lambda *k, **kw: (seen.append(kw["old"]), 1 / 0)):
                for i in (a, b):
                    try:
                        app.base_render(i, 300)
                    except ZeroDivisionError:
                        pass
            assert seen == [True, False]


def _model(base):
    m = SceneBias()
    m.med, m.mu, m.W, m.base = np.array([.5, 0, 0, 0, 0]), np.zeros(4), np.zeros((4, 5)), base
    return m


def test_taste_learned_on_the_previous_look_is_not_mixed_in(tmp):
    old, new = _model(1), _model(BASE)
    assert C.fits(old, True) and not C.fits(old, False) and C.fits(new, False) and not C.fits(new, True)
    assert C.fits(None, True) is None
    for m in (old, new):
        m.save(tmp / "m.npz")
        assert SceneBias.load(tmp / "m.npz").base == m.base
    np.savez(tmp / "before.npz", med=old.med, mu=old.mu, W=old.W, lam=3.0)       # 0.3.1 以前存的，没有这一项
    assert SceneBias.load(tmp / "before.npz").base == 1


def test_offer_to_measure_old_samples_again_only_once():
    with _server() as (request, root):
        _import(request, root)
        app = App(Config(root, cpu=True), "测试")
        with closing(app.cat):
            slot, stat = app.active_slot(), dict(L50=50, L5=5, L95=95, a=0, b=0, C=10, Lstd=20)
            C.update(app.profile, slot, lambda d: d["samples"].update({str(i): dict(n=stat, f=stat, t=1.0) for i in range(900, 930)}))
            assert C.offer(app) is None                           # 没启用过偏好：不打扰
            _model(1).save(app.profile.slot_dir(slot) / "benshe_scene.npz")
            assert C.offer(app)["n"] == 30
            job = C.ColorLearnJob(app)
            job._again = lambda cat, sid, sample: dict(sample, n=dict(stat, L50=40), v=BASE)
            job._run()
            d = C.read(app.profile, slot)
            assert job.state["error"] is None and all(s["v"] == BASE and s["n"]["L50"] == 40 and s["f"] == stat for s in d["samples"].values())
            assert C.offer(app) is None


def test_again_keeps_the_finished_half():
    job = SimpleNamespace()
    x = _scene()
    row = [dict(raw="a.nef")]
    with patch.object(C, "prepare", return_value=(x, True, Look(x))):
        s = C.ColorLearnJob._again(job, SimpleNamespace(shots=lambda q: row), 1, dict(n={}, f={"L50": 1}, t=5.0, tweak={"exposure": 1}))
    assert s["f"] == {"L50": 1} and s["t"] == 5.0 and s["v"] == BASE and s["n"]["L50"] > 0


def test_big_pictures_use_a_fine_table_with_the_same_colours():
    """大图按细表查色相，和逐点插值的结果看不出差别。"""
    from attune import truecolor as T
    rng = np.random.default_rng(5)
    table = np.stack([rng.uniform(-12, 12, (T.HUES, T.LEVELS)), rng.uniform(-.3, .3, (T.HUES, T.LEVELS)),
                      rng.uniform(-6, 6, (T.HUES, T.LEVELS))], -1).astype(np.float32)
    lab = np.stack([rng.uniform(0, 100, (200, 300)), rng.uniform(-60, 60, (200, 300)), rng.uniform(-60, 60, (200, 300))],
                   -1).astype(np.float32)
    a, b = lab.copy(), lab.copy()
    T._apply_hues(a, table)
    T._apply_hues(b, T._fine(table))
    assert np.abs(a - b).max() < .5 and np.abs(a - b).mean() < .05
