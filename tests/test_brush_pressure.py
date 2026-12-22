"""数位笔压感：越轻笔越细；鼠标画的（没有压力）和以前一样。"""
import numpy as np

from attune.masks import clean, paint


def _stroke(**more):
    xs = np.linspace(0.1, 0.9, 41)
    p = [v for x in xs for v in (round(float(x), 4), 0.5)]
    return dict(e=0, r=0.05, h=0.8, f=1.0, a=0, p=p, **more)


def _height(a, x):
    return int((a[:, x] > 0.5).sum())


def test_light_pressure_paints_thinner():
    H, W = 300, 600
    w = [round(float(v), 2) for v in np.linspace(1.0, 0.2, 41)]       # 一笔从重到轻
    a = paint([_stroke(w=w)], H, W)
    heavy, light = _height(a, int(0.15 * W)), _height(a, int(0.85 * W))
    assert heavy > 2.5 * light > 0, (heavy, light)
    b = paint([_stroke()], H, W)                                      # 鼠标：粗细不变
    assert abs(_height(b, int(0.15 * W)) - _height(b, int(0.85 * W))) <= 1
    assert abs(_height(b, int(0.15 * W)) - heavy) <= 2                # 按满时和鼠标一样粗


def test_clean_keeps_pressure_only_when_it_matches_the_points():
    m = lambda s: [dict(id="m1", parts=[dict(kind="brush", strokes=[s])], ops={})]
    ok = clean(m(_stroke(w=[0.5] * 41)), lambda o: {})[0]["parts"][0]["strokes"][0]
    assert ok["w"] == [0.5] * 41
    bad = clean(m(_stroke(w=[0.5] * 3)), lambda o: {})[0]["parts"][0]["strokes"][0]
    assert "w" not in bad
    odd = clean(m(_stroke(w=[7, -1] + [0.5] * 39)), lambda o: {})[0]["parts"][0]["strokes"][0]
    assert odd["w"][:2] == [1.0, 0.0]