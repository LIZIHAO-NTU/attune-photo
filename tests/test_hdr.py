import cv2
import numpy as np

from attune import hdr as H


def _row(i, sec, exp, focal=24, model="Z 30"):
    return dict(id=i, time=f"2026-05-01 10:00:{sec:02d}", exposure=exp, fnum=8, iso=100, focal=focal, model=model)


def test_candidates_need_real_exposure_steps():
    rows = [_row(1, 0, 1 / 250), _row(2, 1, 1 / 60), _row(3, 1, 1 / 15),       # -2 / 0 / +2 档左右
            _row(4, 20, 1 / 100), _row(5, 21, 1 / 100),                          # 连拍，曝光一样
            _row(6, 40, 1 / 100), _row(7, 41, 1 / 125),                          # 只差 0.3 档：相机自动测光的波动
            _row(8, 60, 1 / 200), _row(9, 61, 1 / 50, focal=50)]                 # 中途变焦
    assert H.candidates(rows) == [[1, 2, 3]]


def _scene(h=360, w=540, seed=0):
    rng = np.random.default_rng(seed)
    tex = cv2.GaussianBlur(rng.random((h, w)).astype(np.float32), (0, 0), 3)
    tex = (tex - tex.min()) / (tex.max() - tex.min())
    x = np.zeros((h, w, 3), np.float32)
    x[: h // 2] = (2.0 + 4.0 * tex[: h // 2, :, None]) * np.array([0.8, 0.9, 1.0], np.float32)   # 很亮、有云纹的天
    x[h // 2:] = (0.02 + 0.2 * tex[h // 2:, :, None]) * np.array([0.6, 0.8, 0.5], np.float32)    # 暗的地面
    return x


def _blocks(h=360, w=540, seed=1):
    rng = np.random.default_rng(seed)
    x = np.full((h, w, 3), 0.2, np.float32)
    for _ in range(120):
        x0, y0 = int(rng.integers(0, w - 20)), int(rng.integers(0, h - 20))
        cv2.rectangle(x, (x0, y0), (x0 + int(rng.integers(6, 40)), y0 + int(rng.integers(6, 40))),
                      tuple(float(v) for v in rng.random(3)), -1)
    return x


def test_alignment_finds_handheld_shift():
    x = _blocks()
    M = np.float32([[1, 0, 6], [0, 1, -4]])
    y = cv2.warpAffine(x, M, x.shape[1::-1], borderMode=cv2.BORDER_REFLECT)
    a, _ = H._gray8(x, float(np.median(x)))
    b, _ = H._gray8(y, float(np.median(y)))
    R = H.shift(a, b)
    assert R is not None and abs(R[0, 2] + 6) < 1 and abs(R[1, 2] - 4) < 1


def test_merge_recovers_sky_that_normal_exposure_clips():
    scene = _scene()
    frames = [np.clip(scene * k, 0, 1) for k in (0.125, 0.5, 2.0)]
    out, ref = H.merge(frames, [0.125, 0.5, 2.0])
    truth = scene * 0.5                                    # 正常那张的亮度
    sky = (slice(20, 160), slice(20, 520))
    assert frames[1][sky].max(-1).min() >= 0.99            # 正常那张天全白了
    err = np.abs(np.log2(out[sky].mean(-1) / truth[sky].mean(-1)))
    assert np.median(err) < 0.1                            # 合成后天上的云纹回来了，亮度对
    ground = (slice(220, 340), slice(20, 520))
    assert np.median(np.abs(np.log2(out[ground].mean(-1) / truth[ground].mean(-1)))) < 0.1


def test_fit_keeps_midtones_and_brings_highlights_under_white():
    x = _scene() * 0.5
    y = H.fit(x)
    assert y.max() <= 1.0 and np.percentile(y, 99) <= 0.951
    g = (slice(220, 340), slice(20, 520))
    assert np.median(np.abs(np.log2(y[g].mean(-1) / x[g].mean(-1)))) < 0.05
    sky = y[20:160, 20:520].mean(-1)
    assert sky.std() > 0.02                                # 天上还有层次，没压成一片


def test_big_merges_wait_for_each_other():
    import threading
    import time
    from attune.jobs import HEAVY
    order = []

    class Fake(H.HdrJob):
        def __init__(self, name):
            self.name = name
            from attune.jobs import Job
            Job.__init__(self)

        def _work(self):
            order.append(("start", self.name))
            time.sleep(0.05)
            order.append(("end", self.name))

    a, b = Fake("a"), Fake("b")
    with HEAVY:                      # 先占住：两个都得排队
        a.start(), b.start()
        time.sleep(0.05)
        assert order == []
    a.thread.join(2), b.thread.join(2)
    assert [k for k, _ in order] == ["start", "end", "start", "end"]
    assert not threading.active_count() > 50


def test_brackets_split_an_hdr_panorama_by_position():
    rows, k = [], 0
    for pos in range(3):
        for e in (1 / 400, 1 / 100, 1 / 25):              # -2、0、+2 档，转到下一个位置再拍一组
            rows.append(dict(id=k, time=f"2025-01-01 10:00:{k:02d}", focal=24, model="Z 30", fnum=8, iso=100, exposure=e))
            k += 1
    g = H.brackets(rows)
    assert [[r["id"] for r in x] for x in g] == [[0, 1, 2], [3, 4, 5], [6, 7, 8]]
    assert H.brackets(rows[:-1]) == []                      # 最后一个位置少一张：分不整齐
    assert H.brackets(rows[:3]) == []                       # 只有一个位置：不是全景
