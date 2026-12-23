"""保护人物：套风格时人跟得少一点；没模型、没有人、关掉时和以前完全一样。只用生成的画面和假模型。"""
from unittest.mock import patch

import cv2
import numpy as np

from test_retest import _api
from test_retest2 import _done
from test_retest4 import _album
from attune import people as P
from attune.styles import BUILTIN, Style, apply, builtin


def _scene(h=200, w=300):
    x = np.zeros((h, w, 3), np.float32)
    x[:] = (0.3, 0.5, 0.75)
    x[60:, 100:180] = (0.75, 0.55, 0.45)
    a = np.zeros((h, w), np.float32)
    a[60:, 100:180] = 1
    return x, a


def test_ratios():
    o = dict(exposure=-1.0, temp=0.5, vibrance=0.5, saturation=-0.5, vignette=-0.3, grain=0.2, hsl={"Red": [10, 0.5, -0.5]},
             split={"shadow": [180, 0.5], "balance": 0.3}, curve=[[0, 0.1], [1, 1]])
    before = repr(o)
    q = P.ops_for_people(o)
    assert repr(o) == before                                      # 不改原来的风格
    assert np.isclose([q["exposure"], q["temp"], q["vibrance"], q["saturation"]], [-0.6, 0.2, 0.1, -0.3]).all()
    assert (q["vignette"], q["grain"], q["split"]["balance"]) == (-0.3, 0.2, 0.3)
    assert np.allclose(q["hsl"]["Red"], [2, 0.1, -0.1]) and np.allclose(q["split"]["shadow"], [180, 0.2])
    assert np.allclose(q["curve"], [[0, 0.06], [1, 1]])


def test_only_people_change():
    x, a = _scene()
    for st in BUILTIN:
        y, z = apply(x, st, 1.0), P.apply(x, st, 1.0, a)
        assert np.array_equal(y[a == 0], z[a == 0]), st.name
        assert np.array_equal(P.apply(x, st, 1.0, None), y), st.name
    st = builtin("暗调")
    on = a > 0
    skin, full, kept = (v[on].mean() for v in (x, apply(x, st), P.apply(x, st, 1.0, a)))
    assert full < kept < skin                                     # 人也暗一点，但没有背景那么多


def test_black_and_white_stays_gray():
    x, a = _scene()
    assert np.ptp(P.apply(x, builtin("黑白"), 1.0, a), axis=-1).max() < 1e-4
    g = np.linspace(0, 1, 5, dtype=np.float32)
    b, gg, r = np.meshgrid(g, g, g, indexing="ij")
    lut = np.repeat(((b + gg + r) / 3)[..., None], 3, -1)
    assert np.ptp(P.apply(x, Style("灰", lut=lut), 1.0, a), axis=-1).max() < 1e-4


def test_lut_order():
    n = 5
    g = np.linspace(0, 1, n, dtype=np.float32)
    b, gg, r = np.meshgrid(g, g, g, indexing="ij")
    same = np.stack([r, gg, b], -1)
    x, a = _scene()
    assert np.allclose(P.apply(x, Style("原样", lut=same), 1.0, a), x, atol=1e-4)


def test_clean_drops_doubtful():
    p = np.zeros((100, 100), np.float32)
    p[10:30, 10:30] = 0.9                                         # 狗尾巴、雕像：没把握
    p[90, 90] = 1.0                                               # 一个点
    assert P.clean(p) is None
    p[50:80, 50:80] = 0.99
    a = P.clean(p)
    assert a[60, 60] == 1 and a[20, 20] == 0 and a[90, 90] == 0


class _Fake:
    calls = 0

    def __call__(self, kind, img, strokes=None):
        assert kind == "person"
        self.calls += 1
        h, w = img.shape[:2]
        a = np.zeros((h, w), np.float32)
        a[h // 4: h * 3 // 4, w // 4: w * 3 // 4] = 1
        return a


def test_preview_export_and_switch():
    import io
    from PIL import Image
    with _album() as (app, pid, ids, path):
        see = lambda t=None, style="暗调": np.asarray(Image.open(io.BytesIO(app.look(ids[0], style, 1.0, tweak=t))), np.float32)
        plain = see()
        assert _api(app, f"/api/people?id={ids[0]}") == {"people": False}      # 模型没下载
        assert app.finder.kinds()["person"] == "none"
        fake = _Fake()
        with patch.object(P.People, "ready", lambda self: True), patch.object(P.People, "model", lambda self: fake):
            assert _api(app, f"/api/people?id={ids[0]}") == {"people": True}
            assert app.finder.kinds()["person"] == "model" and app.finder.kinds()["water"] == "none"
            on = see()
            assert np.abs(on - plain).max() > 5
            assert np.array_equal(see({"protect_off": 1}), plain)
            assert np.array_equal(see(style="本色"), see({"protect_off": 1}, "本色"))
            fresh = lambda s: np.asarray(Image.open(io.BytesIO(app.look(ids[0], "暗调", s))), np.float32)
            quick = fresh(0.4)                                                 # 只改强度走捷径，和从头算一样
            app._full_style = app._style_cache = None
            assert np.array_equal(quick, fresh(0.4)) and np.array_equal(fresh(0), see(style="本色"))
            assert fake.calls == 1                                             # 同一张只认一次
            sizes = []
            for t in ({}, {"protect_off": 1}):
                _api(app, "/api/look/choose", dict(project=pid, shot=ids[0], style="暗调", strength=1, tweak=t))
                assert app.projects.get(pid)["versions"][0]["edits"][str(ids[0])]["tweak"] == t
                from attune.exporter import ExportJob
                job = ExportJob(app, pid, str(app._dl / f"t{len(t)}"), size=0, ids=[ids[0]], xmp=False).start()
                _done(job)
                f = next((app._dl / f"t{len(t)}").rglob("*.jpg"))
                sizes.append(np.asarray(Image.open(f).convert("RGB"), np.float32))
            soft = lambda v: cv2.blur(v, (15, 15))                     # 样本照片全是噪点：把压缩的差别抹平了再比
            same = lambda u, v: np.abs(soft(u) - soft(v)).mean()
            assert same(sizes[0], on) < 1.5 and same(sizes[0], on) < 0.5 * same(sizes[0], plain)
            assert same(sizes[1], plain) < 1.5 and same(sizes[1], plain) < 0.5 * same(sizes[1], on)
            assert np.abs(sizes[0] - sizes[1]).max() > 5


def test_choice_not_saved_into_style():
    with _album() as (app, pid, ids, path):
        name = _api(app, "/api/style/save", dict(name="我的", style="暗调", strength=1, tweak={"exposure": 0.2, "protect_off": 1}))["name"]
        assert "protect_off" not in app.find_style(name).ops