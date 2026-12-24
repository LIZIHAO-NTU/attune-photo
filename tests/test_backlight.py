"""人物补光、灰蒙蒙的提亮、不洗白的风格、自动压颜色噪点。"""
import sys
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from attune import backlight  # noqa: E402
from attune.denoise import split  # noqa: E402
from attune.server import App, _clean_ops  # noqa: E402
from attune.styles import _luma, apply_ops, before, builtin  # noqa: E402
from attune.truecolor import Look  # noqa: E402


def _person(skin=(.22, .15, .12), sky=.9, size=(600, 900)):
    """一片亮背景，中间站着一个人。返回 (照片, people.find 的结果)。"""
    h, w = size
    x = np.full((h, w, 3), sky, np.float32)
    x[:, :, 2] *= 1.02
    a = np.zeros((h, w), np.float32)
    cv2.ellipse(a, (w // 2, h // 3), (70, 95), 0, 0, 360, 1, -1)
    a[h // 3 + 60:, w // 2 - 130:w // 2 + 130] = 1
    a = cv2.GaussianBlur(a, (0, 0), 1)
    who = np.full_like(x, .08)
    cv2.ellipse(who, (w // 2, h // 3), (70, 95), 0, 0, 360, skin, -1)
    x = np.clip(x * (1 - a[..., None]) + who * a[..., None], 0, 1).astype(np.float32)
    return x, (a.astype(np.float16), _luma(x).astype(np.float16))


def test_only_backlit_people_are_lifted():
    x, hit = _person()
    ev = backlight.auto(x, hit)
    assert .4 < ev <= backlight.MOST and backlight.maybe(x)
    assert backlight.auto(*_person((.75, .58, .48))) == 0                       # 脸本来就亮
    assert backlight.auto(*_person(sky=.12)) == 0 and backlight.auto(x, None) == 0       # 背景也暗、没有人
    y = backlight.apply(x, backlight.where(hit, x), ev)
    assert y is not x and y[200, 450].mean() > x[200, 450].mean() * 1.4          # 脸亮了
    assert np.abs(y[:, :250] - x[:, :250]).max() < .004                          # 背景没动
    edge = y[200, 340:450].max(-1)                                               # 从天空到脸：一路变暗，没有亮边
    assert np.diff(edge).max() < .02 and edge.max() < .93


def test_preview_and_export_lift_the_same():
    x, hit = _person(size=(933, 1400))
    big = cv2.resize(x, (4200, 2799), interpolation=cv2.INTER_CUBIC)
    a = backlight.apply(x, backlight.where(hit, x), 1.2)
    b = backlight.apply(big, backlight.where(hit, big), 1.2)
    b = cv2.resize(b, (1400, 933), interpolation=cv2.INTER_AREA)
    assert np.abs(cv2.GaussianBlur(a - b, (0, 0), 4)).max() < .05


def test_automatic_part_can_be_changed_and_switched_off():
    app = SimpleNamespace(extra=lambda sid, wait=True: dict(fill=1.2, denoise_color=.3))
    noise, rest = App.split(app, 1, dict(exposure=.2))
    assert noise == (0, .3, 0, 1.2) and rest == dict(exposure=.2)
    off = _clean_ops(dict(fill=-1.2, denoise_color=-.3))
    assert App.split(app, 1, off) == ((0, 0), {})
    assert App.split(app, 1, dict(fill=2))[0][3] == 2
    app.extra = lambda sid, wait=True: {}
    assert App.split(app, 1, dict(ai_denoise=.5)) == split(dict(ai_denoise=.5))


def test_missing_or_broken_model_only_skips_the_light():
    x, hit = _person()
    app = SimpleNamespace(_fill_cache={})

    def broken(sid):
        raise OSError("坏了")
    app.people_in = broken
    assert App.filled(app, 1, x, 1.0, 1400) is x and not app._fill_cache
    app.people_in = lambda sid: hit                              # 模型修好以后照常补
    y = App.filled(app, 1, x, 1.0, 1400)
    assert y[200, 450].mean() > x[200, 450].mean() * 1.3
    app.people_in = broken                                       # 拖滑块时人的位置已经记住，不用再认
    assert np.array_equal(App.filled(app, 1, x, 1.0, 1400), y)


def test_silhouettes_and_far_away_people_stay_dark():
    x, (a, _) = _person()
    small = np.full((600, 900, 3), .85, np.float32)
    small[400:550, 400:466] = cv2.resize(x[40:590, 320:580], (66, 150), interpolation=cv2.INTER_AREA)
    b = np.zeros((600, 900), np.float32)
    b[400:550, 400:466] = cv2.resize(a.astype(np.float32)[40:590, 320:580], (66, 150), interpolation=cv2.INTER_AREA)
    assert backlight.auto(small, (b.astype(np.float16), _luma(small).astype(np.float16))) == 0


def test_dull_day_gets_a_little_lighter():
    rng = np.random.default_rng(3)
    x = cv2.GaussianBlur(rng.random((400, 600, 3), np.float32), (0, 0), 25)
    x = np.clip((x - .5) * .5 + .11, .01, .2).astype(np.float32)
    old, new, night = Look(x, ev100=13, lively=False), Look(x, ev100=13), Look(x, ev100=3)
    assert old.vivid == 1 and new.ev > old.ev and new.render(x).mean() > old.render(x).mean()
    assert night.vivid == 1


def test_bright_photos_are_not_washed_out():
    s = builtin("日系清新")
    x = np.full((200, 300, 3), .93, np.float32)
    x[120:] = .3
    plain = {k: v for k, v in s.ops.items() if k != "keep_white"}
    washed = (apply_ops(x.copy(), plain).min(-1) > .97).mean()
    assert washed > .4 and (apply_ops(x.copy(), s.ops).min(-1) > .97).mean() < .06
    sky = np.linspace(.958, 1, 46)[:, None, None]
    deep = np.concatenate([np.broadcast_to(sky, (46, 400, 3)), np.full((194, 400, 3), .28)]).astype(np.float32)
    a, b = (apply_ops(v.copy(), s.ops)[150, 200].mean() for v in (deep, np.rint(deep * 255).astype(np.uint8).astype(np.float32) / 255))
    assert abs(a - b) < .02                                                              # 8 位预览和 16 位导出判得一样
    dark = x * .4
    assert np.allclose(apply_ops(dark.copy(), s.ops), apply_ops(dark.copy(), plain))      # 不会洗白的照片和以前一样
    assert before(s, False).ops == plain and before(builtin("港风"), False).ops == builtin("港风").ops


def test_photos_edited_before_stay_the_same():
    from test_truecolor import _import, _server
    from attune.config import Config
    with _server() as (request, root):
        pid = _import(request, root)
        a, b = [i["id"] for i in request("/api/project?id=" + pid)["items"]][:2]
        request("/api/look/choose", {"project": pid, "shot": a, "style": "本色", "ops": {"exposure": 0.2}})
        (root / "old_light.json").unlink()
        app = App(Config(root, cpu=True), "测试")
        with closing(app.cat):
            assert app.old_light(a) and not app.old_light(b)
            assert app.extra(a) == {} and "keep_white" not in app.find_style("日系清新", a).ops
            assert "keep_white" in app.find_style("日系清新", b).ops
