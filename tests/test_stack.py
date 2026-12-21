import cv2
import numpy as np

from attune import stack as S


def _row(i, sec, exp=1 / 100, focal=24):
    return dict(id=i, time=f"2026-05-01 10:00:{sec:02d}", exposure=exp, fnum=8, iso=100, focal=focal, model="Z 30")


def test_candidates_are_identical_settings_in_quick_succession():
    rows = [_row(1, 0), _row(2, 1), _row(3, 2), _row(4, 30), _row(5, 31, exp=1 / 50), _row(6, 50), _row(7, 59)]
    assert S.candidates(rows) == [[1, 2, 3]]


def _texture(h=320, w=480, seed=0):
    rng = np.random.default_rng(seed)
    x = rng.random((h, w, 3)).astype(np.float32) * 0.6 + 0.1
    return cv2.GaussianBlur(x, (0, 0), 0.7)


def _lap(a):
    return float(np.abs(cv2.Laplacian(a.mean(-1), cv2.CV_32F)).mean())


def test_fuse_keeps_the_sharp_half_of_each_frame():
    x = _texture()
    blur = cv2.GaussianBlur(x, (0, 0), 5)
    top, bottom = x.copy(), x.copy()
    top[160:], bottom[:160] = blur[160:], blur[:160]          # 一张上半清楚，一张下半清楚
    out = S.fuse([top, bottom])
    for r in (slice(10, 140), slice(180, 310)):
        assert _lap(out[r]) > 0.8 * _lap(x[r])
    assert np.abs(out[10:140] - x[10:140]).mean() < 0.02


def test_focus_spread_tells_a_stack_from_a_burst():
    x = _texture()
    blur = cv2.GaussianBlur(x, (0, 0), 5)
    a, b = x.copy(), x.copy()
    a[160:], b[:160] = blur[160:], blur[:160]
    maps = lambda fs: [S.sharpness(f.mean(-1), 6) for f in fs]
    assert S.focus_spread(maps([a, b])) > S.SPREAD
    assert S.focus_spread(maps([x, x + 0.001])) < 0.1


def test_median_removes_a_walker_and_mean_smooths_it():
    bg = _texture()
    frames = []
    for k in range(5):
        f = bg.copy()
        f[100:160, 40 + 80 * k:100 + 80 * k] = 0.0          # 一个人从左走到右
        frames.append(f)
    med = S.average(frames, median=True)
    assert np.abs(med - bg).max() < 1e-6
    mean = S.average(frames, median=False)
    walk = mean[100:160, 40:420]
    assert walk.min() > 0.6 * bg[100:160, 40:420].min()      # 只剩淡淡的痕迹
    assert np.abs(mean[:90] - bg[:90]).max() < 1e-6
