import numpy as np

from attune.styles import apply_ops
from attune.tweak import merge, parse


def test_parse_basic_and_degree():
    o, ok, bad = parse("再暖一点")
    assert 0 < o["temp"] < 0.15 and ok and not bad
    o, _, _ = parse("暖很多")
    assert o["temp"] > 0.15
    o, _, _ = parse("不要那么暖")
    assert o["temp"] < 0
    o, _, _ = parse("太亮了")
    assert o["exposure"] < 0


def test_parse_special_cases():
    o, ok, _ = parse("别那么灰")
    assert o["contrast"] > 0 and o["black"] < 0           # 去灰，不是加灰
    o, _, _ = parse("天空更蓝，高光太亮")
    assert o["hsl"]["Blue"][1] > 0 and o["highlights"] < 0
    o, ok, bad = parse("暗部提一提然后加点胶片感，再来点魔法")
    assert o["shadows"] > 0 and o["grain"] > 0 and bad == ["再来点魔法"]


def test_clean_ops_whitelist():
    from attune.server import _clean_ops
    o = _clean_ops({"temp": 9, "curve": [[0, 1]] * 9999, "hsl": {"Blue": [0, 5, 0], "Evil": [1, 1, 1], "Red": "x"},
                    "exposure": float("nan")})
    assert o == {"temp": 5.0, "hsl": {"Blue": [0.0, 1.0, 0.0]}}
    assert _clean_ops({"blacks": 0.6}) == {"black": -0.6}     # 0.2.4 以前「黑色」的方向是反的
    assert _clean_ops("nope") == {} and _clean_ops(None) == {}


def test_merge_and_apply():
    a, _, _ = parse("天空更蓝")
    b, _, _ = parse("天空更蓝")
    m = merge(a, b)
    assert abs(m["hsl"]["Blue"][1] - 2 * a["hsl"]["Blue"][1]) < 1e-9
    assert a["hsl"]["Blue"][1] == parse("天空更蓝")[0]["hsl"]["Blue"][1]   # merge 不改原对象
    x = np.random.default_rng(0).random((16, 16, 3)).astype(np.float32)
    y = apply_ops(x, parse("再暖一点，亮一点")[0])
    assert y.shape == x.shape and y[..., 0].mean() > x[..., 0].mean()


def test_he_inside_words_not_split():
    from attune.tweak import parse
    assert parse("柔和一点")[0].get("contrast", 0) < 0
    assert parse("再饱和一点")[0].get("vibrance", 0) > 0
    assert parse("低饱和")[0].get("saturation", 0) < 0
    ops, ok, _ = parse("暖一点和亮一点")                     # 真正的连接词「和」照样切开
    assert ops.get("temp", 0) > 0 and ops.get("exposure", 0) > 0
