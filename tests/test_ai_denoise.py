import numpy as np

from attune import ai_denoise as A


def fake_model(t):
    """假的「模型」：最近邻去马赛克，亮度乘一个任意的 3 倍（真模型的输出增益也是任意的）。"""
    x = t[0]
    rgb = np.stack([x[0], (x[1] + x[2]) / 2, x[3]])
    return (3.0 * rgb.repeat(2, 1).repeat(2, 2))[None]


def _bayer(h=300, w=420, pattern="RGGB", seed=0):
    rng = np.random.default_rng(seed)
    code = {"R": 0, "G": 1, "B": 2}
    p = [[code[pattern[0]], code[pattern[1]]], [code[pattern[2]], code[pattern[3]]]]
    p[1][1] = 3 if p[1][1] == 1 else p[1][1]
    p[0][0] = 3 if p[0][0] == 1 and p[1][1] == 1 else p[0][0]
    colors = np.tile(np.array(p, np.uint8), (h // 2, w // 2))
    raw = (rng.random((h, w)) * 4000 + 600).astype(np.uint16)
    return raw, colors


def test_pack_normalises_and_finds_rggb_in_other_patterns():
    raw, colors = _bayer(pattern="GRBG")
    packed, (dy, dx) = A.pack(raw, colors, [600, 600, 600, 600], 4600)
    assert (dy, dx) == (0, 1)
    assert packed.shape == (4, 150, 209)
    assert packed.min() >= 0 and packed.max() <= 1
    assert np.isclose(packed[0, 0, 0], (raw[0, 1] - 600) / 4000)     # 错开一列以后左上角是 R


def test_tiles_join_without_seams():
    raw, colors = _bayer(1300, 1700)
    packed, _ = A.pack(raw, colors, [600] * 4, 4600)
    out = A.infer(packed, fake_model)
    whole = fake_model(packed[None])[0]
    assert out.shape == (3, 1300, 1700)
    assert np.allclose(out, whole, atol=1e-6)


def test_gain_matching_undoes_arbitrary_model_gain():
    raw, colors = _bayer()
    packed, _ = A.pack(raw, colors, [600] * 4, 4600)
    cam = A.match_gain(A.infer(packed, fake_model), packed)
    assert np.allclose(cam.reshape(3, -1).mean(1), [packed[0].mean(), packed[1:3].mean(), packed[3].mean()], rtol=1e-4)


def test_colour_and_orientation():
    cam = np.ones((3, 4, 6), np.float32) * np.array([0.5, 1.0, 0.25], np.float32)[:, None, None]
    x = A.to_linear_srgb(cam, [2.0, 1.0, 4.0, 0], np.linalg.inv(A.XYZ_RGB))   # 「相机」就是 sRGB；白平衡把灰色还原成灰色
    assert x.shape == (4, 6, 3) and np.allclose(x, 1.0)
    a = np.arange(6).reshape(2, 3)
    assert A.orient(a, 6).tolist() == np.rot90(a, -1).tolist() and A.orient(a, 0) is a
