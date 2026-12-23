import numpy as np

from attune.intent import explain, measure, sync
from attune.styles import apply_ops


def _scene(gain=1.0, seed=0):
    rng = np.random.default_rng(seed)
    h, w = 120, 180
    y = np.linspace(0, 1, h)[:, None, None]
    sky = np.array([0.45, 0.6, 0.85]) * (1 - y) + np.array([0.5, 0.45, 0.35]) * y
    x = np.broadcast_to(sky, (h, w, 3)).copy()
    x[70:] = [0.25, 0.32, 0.18]                              # 地面
    x += rng.normal(0, 0.02, x.shape)
    return np.clip(x * gain, 0, 1).astype(np.float32)


def test_sync_matches_brightness_intent_not_parameters():
    a = _scene(0.5)                                          # A 欠曝
    b = _scene(1.0, seed=1)                                  # B 曝光正常
    a_ops = {"exposure": 1.0, "temp": 0.2, "hsl": {"Blue": [0, 0.2, 0]}}
    target = measure(apply_ops(a, a_ops))
    copy = measure(apply_ops(b, a_ops))
    b_ops = sync(a, a_ops, b)
    smart = measure(apply_ops(b, b_ops))
    want = target["L"] - measure(a)["L"]                     # A 亮了多少，B 也该亮多少；照搬会提过头
    got = [m["L"] - measure(b)["L"] - want for m in (copy, smart)]
    assert got[0] > 2 and abs(got[1]) < 0.6 * got[0]
    assert b_ops.get("exposure", 0) < a_ops["exposure"]
    assert b_ops["hsl"] == a_ops["hsl"]                       # 创意调整原样保留
    assert smart["b"] > measure(b)["b"]                       # 「更暖」的意图保留下来


def test_sync_same_photo_is_close_to_copy():
    a = _scene(0.8)
    a_ops = {"exposure": 0.3, "contrast": 0.2, "saturation": 0.1}
    b_ops = sync(a, a_ops, a.copy())
    m1, m2 = measure(apply_ops(a, a_ops)), measure(apply_ops(a, b_ops))
    assert abs(m1["L"] - m2["L"]) < 2 and abs(m1["contrast"] - m2["contrast"]) < 3


def test_explain():
    a = _scene(0.5)
    said = explain(a, {"exposure": 1.0, "temp": 0.3, "vignette": -0.3})
    assert "整体更亮" in said and "更暖" in said and any("创意" in s for s in said)
    assert explain(a, {}) == ["变化很小"]
    said = explain(_scene(1.0), {"exposure": 0.3, "contrast": -0.4})
    assert "反差更柔" in said and "反差更大" not in said and "更暖" not in said
