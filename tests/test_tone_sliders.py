"""曝光、高光、阴影、清晰度：规律和 Camera Raw 一致（系数是逐档比对出来的），纹理和颜色不能坏。"""
import cv2
import numpy as np

from attune.styles import _luma, apply_ops

GREY = np.linspace(0, 1, 1021, dtype=np.float32)[None, :, None].repeat(4, 0).repeat(3, 2)


def _scene(key=1.0):
    """左边一片暗的带纹理，右边一片亮的带纹理，中间是硬边。"""
    rng = np.random.default_rng(3)
    x = np.full((400, 600, 3), 0.12, np.float32)
    x[:, 300:] = 0.75
    x *= 1 + 0.25 * cv2.GaussianBlur(rng.normal(0, 1, (400, 600)).astype(np.float32), (0, 0), 1.2)[..., None]
    return np.clip(x * key, 0, 1)


def _texture(x, part):
    L = np.log2(_luma(x) + 1e-3)
    return float(np.std((L - cv2.GaussianBlur(L, (0, 0), 6))[20:-20][part]))


def test_exposure_steps_add_up_and_white_stays_white():
    one = apply_ops(GREY, dict(exposure=1.0))
    assert np.abs(apply_ops(one, dict(exposure=1.0)) - apply_ops(GREY, dict(exposure=2.0))).max() < 2e-3
    assert np.abs(apply_ops(one, dict(exposure=-1.0)) - GREY).max() < 4e-3               # 加了再减，回到原样
    for ev in (-2.0, -0.5, 0.5, 2.0):
        y = apply_ops(GREY, dict(exposure=ev))[1, :, 1]
        assert y[0] == 0 and y[-1] == 1 and np.diff(y).min() >= 0
    # 和 Camera Raw 18.1 加 1 档时量到的灰阶对得上（0–255）
    for a, b in ((30, 53), (75, 117), (128, 180), (180, 220), (230, 247)):
        assert abs(one[1, a * 4, 1] * 255 - b) < 3, a


def test_bright_color_does_not_clip_to_another_hue():
    x = np.full((40, 40, 3), (0.95, 0.6, 0.45), np.float32)                              # 日落的橙色
    y = apply_ops(x, dict(exposure=1.0))[0, 0]
    assert y[0] > y[1] > y[2] and y.max() <= 1
    assert abs((y[1] - y[2]) / (y[0] - y[2]) - (0.6 - 0.45) / (0.95 - 0.45)) < 0.02      # 三个通道的次序和比例没变


def test_shadows_lift_an_area_without_flattening_it():
    x = _scene()
    y = apply_ops(x, dict(shadows=1.0))
    dark, light = np.s_[:, 20:270], np.s_[:, 330:580]
    assert _luma(y)[dark].mean() > 1.3 * _luma(x)[dark].mean()
    assert abs(_luma(y)[light].mean() - _luma(x)[light].mean()) < 0.02                   # 亮的那片不跟着变
    assert _texture(y, dark) > 0.75 * _texture(x, dark)                                  # 以前只剩三成
    assert _luma(apply_ops(x, dict(shadows=-1.0)))[dark].mean() < 0.75 * _luma(x)[dark].mean()


def test_what_counts_as_dark_follows_the_whole_photo():
    grey = np.s_[180:220, 280:320]
    snow, night = np.full((400, 600, 3), 0.85, np.float32), np.full((400, 600, 3), 0.05, np.float32)
    snow[100:300, 200:400] = night[100:300, 200:400] = 0.35
    up = [float(apply_ops(x, dict(shadows=1.0))[grey].mean()) - 0.35 for x in (snow, night)]
    assert up[0] > 0.08 and up[1] < 0.03                                                 # 同一堵灰墙：雪景里提，夜景里不提


def test_a_gradient_never_turns_around():
    ramp = np.geomspace(0.004, 1, 1200, dtype=np.float32)
    for back in (0.02, 0.1, 0.3):                                                        # 暗背景里的一条渐变：最容易反转
        x = np.full((600, 1200, 3), back, np.float32)
        x[200:400] = ramp[None, :, None]
        for o in (dict(highlights=-1.0), dict(highlights=1.0), dict(shadows=1.0), dict(shadows=-1.0),
                  dict(highlights=-1.0, shadows=1.0)):
            y = _luma(apply_ops(x, o))[300]
            assert (np.maximum.accumulate(y) - y).max() < 1.5 / 255, (back, o)


def test_highlights_do_not_blotch_nearly_blown_skin():
    skin = np.array([0.985, 0.90, 0.84], np.float32)
    x = np.full((300, 300, 3), 0.1, np.float32)
    x[80:220, 80:220] = skin
    y = apply_ops(x, dict(highlights=-1.0))[150, 150]
    assert _luma(y[None])[0] < 0.88
    assert (y.max() - y.min()) < 2.6 * (skin.max() - skin.min())                         # 不会一下子变成大红


def test_clarity_leaves_no_ring_beside_a_hard_edge():
    x = np.full((400, 600, 3), 0.3, np.float32)
    x[:, 300:] = 0.7
    y = _luma(apply_ops(x, dict(clarity=0.6)))[200]
    plain = _luma(x)[200]
    assert np.abs(y - plain).max() < 0.08                                                # 普通模糊是 0.15
    assert _texture(apply_ops(_scene(), dict(clarity=0.6)), np.s_[:, 330:580]) > 1.2 * _texture(_scene(), np.s_[:, 330:580])


def test_dark_noise_and_tiny_images_are_safe():
    for shape in ((1, 1, 3), (3, 700, 3), (40, 2, 3), (1, 3000, 3)):
        x = np.random.default_rng(1).random(shape, np.float32)
        for o in (dict(shadows=1.0, highlights=-1.0), dict(clarity=1.0), dict(exposure=2.0)):
            y = apply_ops(x, o)
            assert y.shape == shape and np.isfinite(y).all() and y.min() >= 0 and y.max() <= 1
    for v in (0.0, 1.0):
        x = np.full((60, 60, 3), v, np.float32)
        assert np.array_equal(apply_ops(x, dict(shadows=1.0, highlights=-1.0, exposure=1.0)), x)   # 纯黑、纯白原样


def test_color_sliders_leave_brightness_alone():
    # 加减颜色时，亮度不该跟着变
    x = np.random.default_rng(1).uniform(0.05, 0.95, (120, 160, 3)).astype(np.float32)
    w = np.array([0.2126, 0.7152, 0.0722], np.float32)
    for o in ({"saturation": 0.8}, {"saturation": -0.6}, {"vibrance": 0.8}, {"vibrance": -0.8}, {"hsl": {"Blue": [0, 0.8, 0]}}):
        assert np.abs(apply_ops(x, o) @ w - x @ w).max() < 2e-3, o


def test_vibrance_is_gentle_on_skin():
    skin, sky = np.array([[[0.80, 0.62, 0.53]]], np.float32), np.array([[[0.53, 0.66, 0.80]]], np.float32)
    grown = [float(np.ptp(apply_ops(x, {"vibrance": 0.6})) / np.ptp(x)) for x in (skin, sky)]
    assert 1.02 < grown[0] < 1 + 0.75 * (grown[1] - 1)


def test_pure_color_lamps_still_react_to_exposure():
    # 纯红、纯蓝的灯最亮的通道已经到头：压暗时也要跟着暗
    for lamp in ([1, 0, 0], [0, 0, 1], [1, 0, 1]):
        x = np.full((8, 8, 3), lamp, np.float32)
        assert apply_ops(x, {"exposure": -1.0}).max() < 0.93, lamp
