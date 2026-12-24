"""「本色」（相机 RAW）：先把颜色和明暗还原到相机直出的样子，再按这张照片的需要调光影。

第一步 还原：每张照片都和它自己的内嵌预览（相机直出）比，量出颜色矩阵、影调曲线、各个色相剩下的差别。
            不做自动白平衡，不加风格。
第二步 光影：曝光、高光、阴影、反差、一点点自然饱和度。力度不设固定上限，调到看着舒服为止；
            曝光准的照片几乎不动。传感器上已经溢出、没有细节的地方仍然是白的，不压成灰。

129 张风光 RAW 上，和相机直出的色差中位数：以前的「本色」3.74 → 只还原 2.49 → 加上光影 2.92。
所有数值都在固定大小的小图上算，预览和导出得到同一组。
"""
from __future__ import annotations

from copy import copy

import cv2
import numpy as np

from .benshe import _POOL, HILIGHT, MID, PREF_FLOOR, Bias, _glow, _tone, by_rows, linear_to_srgb, luminance, srgb_to_linear

HIGH, LOW = 1.25, -1.9          # 亮部、暗部从哪里开始管（相对中灰的档数）
WORK, SMALL = 700, 360          # 分析用的小图长边
HUES, LEVELS = 24, 3            # 色相 × 明暗分格
STRENGTHS = (None, .4, .1)      # 颜色矩阵收得多紧。None = 不用矩阵；夜景噪点多，收紧些才不会把颜色带偏
VIEW = 1400                     # 预览的长边。更大的图（导出、100%）整体颜色对齐到这个尺寸的结果
MATCH = 0.8                     # 预览和 RAW 的明暗对不上（被别的软件换过、裁过）就不拿它当颜色标准
PLAIN_SAT = 1.15                # 没有直出可比时：RAW 的矩阵输出偏淡，补到接近现场（和以前的「本色」一样）


# Lab 从线性 RGB 直接换算。OpenCV 从 sRGB 换算时查的是粗表，来回一趟只剩五百多级，平滑的天空会断层。

def _lab_of(linear):
    return cv2.cvtColor(np.clip(linear, 0, 1).astype(np.float32), cv2.COLOR_LRGB2LAB)


def _lab(x):
    return _lab_of(srgb_to_linear(x))


def _rgb(lab):
    return linear_to_srgb(cv2.cvtColor(lab.astype(np.float32), cv2.COLOR_LAB2LRGB))


def _fit_size(v, n):
    h, w = v.shape[:2]
    k = n / max(h, w)
    size = max(1, round(w * k)), max(1, round(h * k))
    return cv2.resize(np.ascontiguousarray(v), size, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_LINEAR)


def _hue_chroma(lab):
    return np.degrees(np.arctan2(lab[..., 2], lab[..., 1])) % 360, np.hypot(lab[..., 1], lab[..., 2])


def _soften(x):
    return cv2.GaussianBlur(x, (0, 0), 1.0)


# ---------------------------------------------------------------- 第一步：对齐相机直出

def _matrix(x, c, lam: float) -> np.ndarray:
    """颜色矩阵：RAW 的线性颜色 → 直出的线性颜色。每行加起来是 1，灰的还是灰的。"""
    size = (200, max(1, 200 * x.shape[0] // x.shape[1]))
    x, c = (cv2.resize(v, size, interpolation=cv2.INTER_AREA) for v in (x, c))
    t = srgb_to_linear(c)
    yx, yt = luminance(x), luminance(t)
    m = (c.max(-1) < .94) & (c.min(-1) > .03) & (yx > 1e-3)
    if m.sum() < 300:
        return np.eye(3, dtype=np.float32)
    a, b = x[m] / yx[m][:, None], t[m] / yt[m][:, None]
    # 每种颜色一样重要：大片的天空不能盖过小块的花
    _, inv, n = np.unique(np.floor(a[:, [0, 2]] * 8).astype(int), axis=0, return_inverse=True, return_counts=True)
    even = 1 / np.sqrt(n[inv.ravel()])
    w, one = even / even.sum(), np.ones(3)
    for _ in range(4):
        inverse = np.linalg.inv((a * w[:, None]).T @ a + lam * np.eye(3))
        M = np.empty((3, 3))
        for i in range(3):
            v = (a * w[:, None]).T @ b[:, i] + lam * np.eye(3)[i]
            M[i] = inverse @ (v - one * ((one @ inverse @ v - 1) / (one @ inverse @ one)))
        far = np.linalg.norm(a @ M.T - b, axis=1)          # 对不上的（没对齐的边缘、噪点）下一轮少算
        w = even / (1 + (far / .15) ** 2)
        w /= w.sum()
    return M.astype(np.float32)


def _tone_curve(lab, cam):
    """影调：我们的 L → 直出的 L。最多差 12；亮部只跟一半，留住比直出多的层次。"""
    knots = np.linspace(0, 100, 21)
    d = np.clip(cam[..., 0] - lab[..., 0], -25, 25).ravel()
    at = np.clip(np.rint(lab[..., 0].ravel() / 5).astype(int), 0, 20)
    n, m = np.zeros(21), np.zeros(21)
    for k in range(21):
        a = d[at == k]
        n[k], m[k] = len(a), np.median(a) if len(a) > 20 else 0
    g = np.exp(-.5 * ((knots[:, None] - knots) / 6) ** 2)
    t = np.clip(g @ (n * m) / (g @ n + .004 * len(d)), -12, 12)
    t = t * (1 - .5 * np.clip((knots - 72) / 15, 0, 1)) * np.clip(knots / 5, 0, 1) * np.clip((100 - knots) / 6, 0, 1)
    return np.minimum(np.maximum.accumulate(knots + t), 100)


def _hue_table(lab, cam):
    """按色相 × 明暗量剩下的色相差、浓度比、明暗差。照片里很少出现的颜色收回到不动。"""
    h, C = _hue_chroma(lab)
    H, Cc = _hue_chroma(cam)
    m = (C > 5) & (Cc > 4) & (cam[..., 0] > 8) & (cam[..., 0] < 97)
    dh = ((H - h + 180) % 360 - 180)[m]
    dc = np.log(np.clip(Cc[m] / C[m], .5, 2))
    dl = np.clip(cam[..., 0] - lab[..., 0], -20, 20)[m]
    w = np.minimum(C[m], 30) / 30 * np.exp(-(dh / 25) ** 2)
    at, level = h[m] / 360 * HUES, np.clip((lab[..., 0][m] - 20) / 30, 0, LEVELS - 1)
    fine, steps = 10, 41                                   # 先归到细格子里，再从细格子平滑到大格子，比逐点算快很多
    cell = np.minimum((at * fine).astype(int), HUES * fine - 1) * steps + np.rint(level / (LEVELS - 1) * (steps - 1)).astype(int)
    e = np.abs(((np.arange(HUES * fine) + .5) / fine - np.arange(HUES)[:, None] + HUES / 2) % HUES - HUES / 2)
    near_hue = np.exp(-.5 * (e / .9) ** 2)
    near_level = np.exp(-.5 * ((np.linspace(0, LEVELS - 1, steps) - np.arange(LEVELS)[:, None]) / .6) ** 2)

    def gather(v):
        return near_hue @ np.bincount(cell, v, HUES * fine * steps).reshape(HUES * fine, steps) @ near_level.T
    out = np.stack([gather(w * v) for v in (dh, dc, dl)]) / (gather(w) + .0025 * lab.shape[0] * lab.shape[1])
    return np.stack([np.clip(out[0], -14, 14), np.clip(out[1], -.2, .4), np.clip(out[2], -8, 8)], -1).astype(np.float32)


FINE_H, FINE_L = 1440, 160


def _fine(table) -> np.ndarray:
    """把色相表先插值成很细的格子，大图直接查，不用每个像素插一遍。"""
    a = np.arange(FINE_H) / FINE_H * HUES
    i = a.astype(int)
    f = (a - i)[:, None, None]
    t = table[i] * (1 - f) + table[(i + 1) % HUES] * f
    b = np.linspace(0, LEVELS - 1, FINE_L)
    j = np.minimum(b.astype(int), LEVELS - 2)
    g = (b - j)[None, :, None]
    return (t[:, j] * (1 - g) + t[:, j + 1] * g).reshape(-1, 3).astype(np.float32)


def _apply_hues(lab, table):
    """原地改 Lab。table：色相表，或者 _fine 做好的细表。"""
    h, C = _hue_chroma(lab)
    if table.ndim == 2:
        b = np.clip((lab[..., 0] - 20) / 30, 0, LEVELS - 1) * ((FINE_L - 1) / (LEVELS - 1))
        v = table.take((h * (FINE_H / 360) + .5).astype(np.int32) % FINE_H * FINE_L + (b + .5).astype(np.int32), 0)
        return _turn(lab, h, C, v)
    a = h / 360 * HUES
    i = np.floor(a).astype(np.int32)
    f = (a - i).astype(np.float32)[..., None]
    i %= HUES
    i2 = (i + 1) % HUES
    b = np.clip((lab[..., 0] - 20) / 30, 0, LEVELS - 1)
    j = np.minimum(b.astype(np.int32), LEVELS - 2)
    g = (b - j).astype(np.float32)[..., None]
    v = (table[i, j] * (1 - f) + table[i2, j] * f) * (1 - g) + (table[i, j + 1] * (1 - f) + table[i2, j + 1] * f) * g
    _turn(lab, h, C, v)


def _turn(lab, h, C, v):
    k = np.clip((C - 1) / 5, 0, 1)
    turn = np.radians(h + v[..., 0] * k)
    grow = C * np.exp(v[..., 1] * k)
    L = lab[..., 0]
    lift = v[..., 2] * np.clip((C - 6) / 14, 0, 1) * np.clip(L / 15, 0, 1) * np.clip((100 - L) / 12, 0, 1)
    lab[..., 1], lab[..., 2] = grow * np.cos(turn), grow * np.sin(turn)
    lab[..., 0] = np.clip(L + lift, 0, 100)


# ---------------------------------------------------------------- 第二步用到的

def _smooth(l, n=420, r=7, eps=.35):
    """大块的明暗（引导滤波）。返回 (a, b)：a·l + b 就是底层，边缘跟着原图走，不会有白圈。"""
    h, w = l.shape
    g = _fit_size(l, n) if max(h, w) > n else l

    def box(v):
        return cv2.blur(v, (2 * r + 1, 2 * r + 1))
    m = box(g)
    var = box(g * g) - m * m
    a = var / (var + eps)
    b = m - a * m
    return tuple(cv2.resize(box(v), (w, h), interpolation=cv2.INTER_LINEAR) if g.shape != l.shape else box(v) for v in (a, b))


def _sunset(cam) -> float:
    """0..1：晚霞——亮的地方是浓的红橙色。提亮会冲淡它。"""
    H, C = _hue_chroma(cam)
    bright = cam[..., 0] >= np.percentile(cam[..., 0], 85)
    warm = ((H < 85) | (H > 340)) & (C > 28)
    return float(np.clip((warm & bright).sum() / bright.sum() * 1.6 - .3, 0, 1))


def _aligned(x, ref):
    """把 RAW 的小图和直出裁成同样的范围、同样的大小。对不上就返回 None。"""
    if ref is None or max(ref.shape[:2]) < 200:
        return None
    h, w = x.shape[:2]
    want = ref.shape[1] / ref.shape[0]
    if abs(w / h / want - 1) > .01:                        # 机内选了别的画幅：RAW 是全幅，直出是中间一块
        if w / h > want:
            n = round(h * want)
            x = x[:, (w - n) // 2:(w - n) // 2 + n]
        else:
            n = round(w / want)
            x = x[(h - n) // 2:(h - n) // 2 + n]
    a = _fit_size(x, SMALL)
    c = cv2.resize(ref, a.shape[1::-1], interpolation=cv2.INTER_AREA)
    u, v = (cv2.GaussianBlur(np.sqrt(np.clip(luminance(t), 0, 1)), (0, 0), 2).ravel() for t in (a, srgb_to_linear(c)))
    if u.std() > 1e-3 and v.std() > 1e-3 and np.corrcoef(u, v)[0, 1] < MATCH:
        return None
    return x, a, c


class Look:
    """一张照片的「本色」。建立时算好全部数值，render 只管套用。

    x：对齐过亮度的线性图；ref：相机直出（sRGB 0..1），没有就给 None；
    white：RAW 乘过多少（传感器溢出的位置）；ev100：现场有多亮（曝光值），不知道就给 None；
    lively：阴天、树荫下灰蒙蒙的照片提亮一点（0.3.3 以前没有，那时调过的照片给 False）。"""

    def __init__(self, x, ref=None, white: float = 1.0, ev100: float | None = None, lively: bool = True):
        x = _fit_size(x, WORK) if max(x.shape[:2]) > WORK else np.ascontiguousarray(x)
        x = np.maximum(x, 0)
        self.M, self.table, self.sat = np.eye(3, dtype=np.float32), None, PLAIN_SAT
        self.knots = self.curve = np.linspace(0, 100, 21)
        self.black = self.ev = self.high = self.low = self.contrast = 0.0
        self.vivid = 1.0
        self.pivot, self.low_at, self.reach, self.top = 50.0, LOW, None, 0.0
        q = x.max(-1)
        self.clip = white * .97 if (q > white * .93).mean() > .002 else np.inf
        glow, both = 0.0, _aligned(x, ref)
        if both is not None:
            glow = _sunset(_lab(_soften(both[2])))
            self._match(*both)
        small = _fit_size(x, SMALL)
        xm, Y, l = self._light(small)
        if both is None:
            self._set_black(l)
        self._solve(l, _fit_size(q, SMALL), ev100, glow)
        if lively:
            self._liven(small, l, ev100)

    # ---- 还原
    def _match(self, x, small, ref):
        cam = _lab(_soften(ref))
        mono = _hue_chroma(cam)[1].mean() < 1.5            # 机内选了黑白：颜色按 RAW，只对齐明暗
        if not mono:
            self.sat = 1.0

        def attempt(lam):
            t = copy(self)
            t.M = np.eye(3, dtype=np.float32) if lam is None else _matrix(x, ref, lam)
            xm, Y, l = t._light(small)
            t._set_black(l)

            def now():
                return _lab(_soften(_rgb(t._colour(xm, Y, l))))
            t.curve = _tone_curve(now(), cam)
            if not mono:
                t.table = _hue_table(now(), cam)
            return t._apart(now(), cam) + .5 * float(np.abs(t.M - np.eye(3)).max()), t
        best = None
        for e, t in [attempt(None)] if mono else _POOL.map(attempt, STRENGTHS):
            if best is None or e < best[0] - .05:
                best = e, t
        for k in ("M", "curve", "table", "black"):
            setattr(self, k, getattr(best[1], k))

    @staticmethod
    def _apart(lab, cam) -> float:
        """和直出还差多少：每个色相各算一份，面积大的多算一点。"""
        H, C = _hue_chroma(cam)
        d = np.minimum(np.hypot(lab[..., 1] - cam[..., 1], lab[..., 2] - cam[..., 2]), 25).ravel()
        k = np.where(C < 6, 24, H // 15).astype(int).ravel()
        n = np.bincount(k, minlength=25)
        w = np.sqrt(np.where(n > 40, n, 0))
        return float((np.bincount(k, d, 25) / np.maximum(n, 1) * w).sum() / max(w.sum(), 1))

    def _light(self, x):
        xm = np.maximum(x @ self.M.T, 0)
        Y = np.maximum(luminance(xm), 1e-6)
        return xm, Y, np.log2(Y / MID)

    def _set_black(self, l):
        """最暗的 0.2% 压到接近纯黑，去掉曲线带来的发灰。"""
        self.black = 0.0
        self.black = min(float(np.percentile(self._develop(l), .2)) * .9, .05)      # 雾天、过曝的照片本来就没有黑

    def _develop(self, l, contrast=1.0):
        u = np.maximum(l, 0)
        return np.clip((_tone(l + HILIGHT * u * u / (u + 1), contrast) - self.black) / (1 - self.black), 0, 1)

    def _colour(self, xm, Y, l, contrast=1.0, table=None):
        """按亮度 l 显影，再对齐颜色。返回 Lab。"""
        yd = self._develop(l, contrast).astype(np.float32)
        o = xm * (yd / Y)[..., None]
        t = np.clip((yd - .8) / .2, 0, 1)[..., None]       # 接近白的地方向白色收拢，避免溢色
        o = o * (1 - t) + yd[..., None] * t
        if self.sat != 1:
            g = luminance(o)[..., None]
            o = g + (o - g) * self.sat
        _glow(o)
        lab = _lab_of(o)
        L = np.interp(lab[..., 0], self.knots, self.curve).astype(np.float32)
        lab[..., 1:] *= np.clip((L + 4) / (lab[..., 0] + 4), .7, 1.35)[..., None]
        lab[..., 0] = L
        if self.table is not None:
            _apply_hues(lab, self.table if table is None else table)
        return lab

    # ---- 光影
    def _move(self, l, base):
        """l：亮度（相对中灰的档数）；base：大块的明暗。只按大块的明暗决定动多少，细节原样保留。"""
        e = base + self.ev

        def ramp(t):
            t = np.maximum(t, 0)
            return t * t / (t + .6)
        d = self.low * ramp(self.low_at - e) * np.clip((e + 6) / 2.8, 0, 1) - self.high * ramp(e - HIGH)
        if self.reach is not None:                         # 没有细节的地方仍然是白的，中间的层次在两头之间重新分配
            d = d + self.top * np.clip((e - HIGH) / self.reach, 0, 1) ** 2.5
        return l + self.ev + d

    def _keep_white(self):
        self.reach = None
        if not np.isfinite(self.clip):
            return
        w = float(np.log2(self.clip / MID))
        up = 2.7 - float(self._move(np.array([w]), np.array([w]))[0])
        if w + self.ev - HIGH > .1 and up > 0:
            self.reach, self.top = w + self.ev - HIGH, up

    def _level(self, l):
        y = self._develop(l)
        return np.interp(np.where(y > .008856, 116 * np.cbrt(y) - 16, 903.3 * y), self.knots, self.curve)

    def _solve(self, l, peak, ev100, glow):
        """每一项都从 0 开始加，加到看着舒服就停。"""
        a, b = _smooth(l, SMALL, 6)
        base = a * l + b
        usable = peak <= self.clip * .93 if np.isfinite(self.clip) else np.ones(l.shape, bool)
        self._keep_white()
        L0 = self._level(l)
        body = (L0 > 7) & (L0 < 93) & usable               # 主体：不算死黑和白天空
        mean = float(L0[body].mean()) if body.sum() > 200 else 45.0
        seen = usable & (L0 > 7)
        if body.mean() < .03 and seen.sum() > 200:         # 整张都快成白的了：能救的都算主体
            body, mean = seen, float(L0[seen].mean())
        deep = float((L0 < 6).mean())
        night = 1 - np.clip(((11 if ev100 is None else ev100) - 6) / 5, 0, 1)

        def now():
            return self._level(self._move(l, base))

        def middle():
            L = now()[body]
            return L.mean() if L.size else 50.0

        def seek(name, values, good):
            for v in values:
                setattr(self, name, float(v))
                self._keep_white()
                if good():
                    return
        # 1 主体太亮（不只是天白）：降曝光
        if mean > 68:
            seek("ev", -np.arange(0, 5.01, .05), lambda: middle() <= 68 and now()[seen].mean() <= 82)
        # 2 主体太暗：提曝光。大片漆黑（烟花、月亮）不动，夜景和晚霞只提一点，保住气氛
        dark = max(np.clip((deep - .25) / .3, 0, 1), np.clip((15 - mean) / 5, 0, 1) * ((9 if ev100 is None else ev100) < 13))
        if mean < 38:
            room = np.clip((88 - np.percentile(L0, 97)) / 25, 0, 1)
            goal = mean + (38 - mean) * (1 - dark) * (1 - .65 * night) * room * (1 - .75 * glow)
            if goal > mean + .8:
                seek("ev", np.arange(0, 5.01, .05), lambda: middle() >= goal)

        # 3 高光：还有细节、却快成白板的地方，压到看得清
        def white_out():
            return float(((now() > 94) & usable).mean())
        start = white_out()
        if start > .01:
            seek("high", np.arange(0, .73, .03), lambda: white_out() <= max(.01, .2 * start))
        # 4 阴影：大片发黑又不是夜里，或者逆光：提到看得清
        back = float(np.clip(((L0 > 84).mean() - .18) / .25, 0, 1) * np.clip(((L0 < 34).mean() - .1) / .2, 0, 1))
        self.low_at = LOW + 1.5 * back
        shade = (L0 > 2) & (L0 < 24 + 16 * back)
        want = float(np.clip((((L0 > 2) & (L0 < 24)).mean() - .1) / .38, 0, 1)) * (1 - .75 * night) * (1 - .7 * dark) * (1 - .6 * glow)
        want = max(want, .8 * back)
        if want > .03 and shade.any():
            first = float(np.median(now()[shade]))
            aim = first + max(25 + 15 * back - first, 0) * .8 * want
            seek("low", np.arange(0, .56 + .12 * back, .02), lambda: np.median(now()[shade]) >= aim)
        # 5 反差：灰蒙蒙的加一点
        L = now()
        lo, hi = np.percentile(L, [3, 97])
        self.contrast = float(np.clip((60 - (hi - lo)) / 30, 0, 1)) * .14 * (1 - night) * (1 - dark)
        self.pivot = float(np.clip(np.median(L), 35, 62))
        self.night = bool(night > .5)
        self._keep_white()

    def _liven(self, x, l, ev100):
        """白天却灰蒙蒙的（阴天、树荫下）：整张没有真正亮的地方，提亮一点、颜色补一点。晚霞、夜景、本来就亮的不动。"""
        day = float(np.clip(((11 if ev100 is None else ev100) - 7.5) / 3, 0, 1))
        if day <= 0:
            return
        lab = _lab(self.render(x))
        L = lab[..., 0]
        top = float(np.percentile(L, 97))
        calm = 1 - _sunset(lab)
        dull = float(np.clip((90 - top) / 12, 0, 1)) * day * calm * float(np.clip((L > 12).mean() * 3 - 1.4, 0, 1))
        if dull < .05 or L.mean() >= 50:
            return
        a, b = _smooth(l, SMALL, 6)
        base, start, goal = a * l + b, self.ev, top + (90 - top) * .45 * day * calm
        for d in np.arange(.05, 1.5, .05):
            self.ev = start + float(d)
            self._keep_white()
            L = self._level(self._move(l, base))
            L = L + self.contrast * (L - self.pivot) * np.sin(np.pi * L / 100)
            if np.percentile(L, 97) >= goal or L.mean() >= 51:
                break
        self.vivid = 1 + .14 * dull * float(np.clip((22 - _hue_chroma(lab)[1].mean()) / 12, 0, 1))

    def render(self, x, light: bool = True, bias: Bias | None = None) -> np.ndarray:
        """线性图 → sRGB 0..1。light=False：只还原，不调光影（滑块全在 0 时的样子）。bias：学到的个人偏好。"""
        out = self._render(x, light, bias)
        h, w = x.shape[:2]
        if max(h, w) > VIEW * 1.4:
            # 噪点多的夜景，逐点提亮以后整体会偏紫，缩小看就和预览不一样：把大块的颜色拉回预览的样子
            small = _fit_size(x, VIEW)
            d = self._render(small, light, bias) - cv2.resize(out, small.shape[1::-1], interpolation=cv2.INTER_AREA)
            d = cv2.resize(cv2.GaussianBlur(d, (0, 0), 4), (w, h), interpolation=cv2.INTER_LINEAR)
            by_rows(lambda r: np.clip(out[r] + d[r], 0, 1, out=out[r]), h, 64)
        return out

    def _render(self, x, light, bias):
        h, w = x.shape[:2]
        out = np.empty((h, w, 3), np.float32)
        b = bias or Bias()
        a0 = b0 = None
        table = _fine(self.table) if self.table is not None and h * w > 4e6 else None
        if light:
            l = np.empty((h, w), np.float32)
            by_rows(lambda r: l.__setitem__(r, self._light(x[r])[2]), h, 64)
            a0, b0 = _smooth(l)
        wb = np.array([2 ** (b.temp / 2 - b.tint / 3), 2 ** (b.tint * 2 / 3), 2 ** (-b.temp / 2 - b.tint / 3)], np.float32)

        def rows(r):
            xm, Y, l = self._light(x[r])
            if light:
                l = self._move(l, a0[r] * l + b0[r])
            if b.ev:                                       # 偏好的曝光在最亮处减弱，天空不会被压灰
                s = np.clip(l / 3, 0, 1)
                l = l + b.ev * (1 - (1 - PREF_FLOOR) * s * s * (3 - 2 * s))
            if b.temp or b.tint:
                xm = xm * wb
                Y = np.maximum(luminance(xm), 1e-6)
            lab = self._colour(xm, Y, l.astype(np.float32), b.contrast, table)
            if light:
                L = lab[..., 0]
                lab[..., 0] = np.clip(L + self.contrast * (L - self.pivot) * np.sin(np.pi * L / 100), 0, 100)
                H, C = _hue_chroma(lab)                    # 自然饱和度：只补清淡的颜色，肤色几乎不动
                skin = np.exp(-.5 * (((H - 52 + 180) % 360 - 180) / 20) ** 2)
                lab[..., 1:] *= (1 + .12 * np.clip(1 - C / 45, 0, 1) * np.clip(C / 6, 0, 1) * (1 - .7 * skin))[..., None] * self.vivid
            if b.sat != 1:
                lab[..., 1:] *= b.sat
            out[r] = _rgb(lab)

        by_rows(rows, h, 64)
        return out
