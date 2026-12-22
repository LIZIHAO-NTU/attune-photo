"""内容填充：把一块地方用照片里别处的纹理重新「织」出来（大一点的东西：路人、垃圾桶、电线杆）。

做法是 Photoshop 早年的「内容识别填充」用的 PatchMatch（Barnes 等 2009，Wexler 等 2007）：
从粗到细，反复做两件事——给洞里每个小块找照片里最像的一块（找的时候借邻居的结果、再随机试几处），
然后每个像素取所有盖住它的小块的加权平均。只用照片里本来就有的内容，不凭空生成。

适合草地、天空、水面、沙地、树林这类纹理；规整的东西（楼的窗户、栏杆、台阶）接不上线。
随机数固定，同一张图、同一块洞，每次结果一样（预览和导出一致）。
"""
from __future__ import annotations

import cv2
import numpy as np

R = 3                      # 小块半径：7×7
RANDOM_MARGIN = 1.25
WORK = 900                 # 找匹配时窗口最长边最多这么大；更大的只在最后按匹配结果放大取像素
WORK_HOLE = 60_000         # 洞很大时（全景补边）再缩小一些：找匹配时洞里最多这么多像素


def _offsets(r=None):
    r = R if r is None else r
    d = np.arange(-r, r + 1)
    return np.stack(np.meshgrid(d, d, indexing="ij"), -1).reshape(-1, 2)


def _valid(hole, avoid=None, r=None):
    r = R if r is None else r
    """能当来源的小块中心：整块都在图里、不碰洞（也不碰别的要避开的地方）。"""
    h, w = hole.shape
    bad = hole if avoid is None else (hole | avoid)
    k = np.ones((2 * r + 1, 2 * r + 1), np.uint8)
    ok = cv2.dilate(bad.astype(np.uint8), k) == 0
    ok[:r] = ok[h - r:] = False
    ok[:, :r] = ok[:, w - r:] = False
    return ok


class _Level:
    def __init__(self, img, hole, avoid, rng):
        self.img, self.hole = img, hole
        self.h, self.w = hole.shape
        self.ok = _valid(hole, avoid)
        if not self.ok.any():
            raise ValueError("no source")
        # 要找匹配的像素：小块碰到洞的
        self.tgt = cv2.dilate(hole.astype(np.uint8), np.ones((2 * R + 1,) * 2, np.uint8)) > 0
        self.ty, self.tx = np.nonzero(self.tgt)
        self.pad = np.pad(img, ((R, R), (R, R), (0, 0)), mode="reflect")
        self.known = np.pad((~hole).astype(np.float32), R, mode="constant")
        self.masked = False         # True：只比洞外真的像素（最粗一层刚开始，洞里还只是糊的底）
        self.rng = rng
        self.src = np.argwhere(self.ok)

    def repad(self):
        self.pad = np.pad(self.img, ((R, R), (R, R), (0, 0)), mode="reflect")

    def dist(self, sy, sx):
        """目标像素（self.ty/tx）的小块和来源 (sy, sx) 的小块差多少。来源不合格的是 inf。"""
        good = self.ok[np.clip(sy, 0, self.h - 1), np.clip(sx, 0, self.w - 1)] & (sy >= 0) & (sy < self.h) & (sx >= 0) & (sx < self.w)
        d = np.zeros(len(sy), np.float32)
        ws = np.zeros(len(sy), np.float32)
        sy2, sx2 = np.clip(sy, R, self.h - R - 1), np.clip(sx, R, self.w - R - 1)
        for dy, dx in _offsets():
            a = self.pad[self.ty + dy + R, self.tx + dx + R]
            b = self.img[sy2 + dy, sx2 + dx]
            e = ((a - b) ** 2).sum(-1)
            if self.masked:
                k = self.known[self.ty + dy + R, self.tx + dx + R]
                e *= k
                ws += k
            d += e
        if self.masked:
            d = d / np.maximum(ws, 1e-6) * (2 * R + 1) ** 2
            d[ws == 0] = np.inf
        d[~good] = np.inf
        return d

    def random_init(self):
        pick = self.src[self.rng.integers(0, len(self.src), len(self.ty))]
        self.ny, self.nx = pick[:, 0].copy(), pick[:, 1].copy()
        self.nd = self.dist(self.ny, self.nx)

    def _try(self, cy, cx, margin=1.0):
        d = self.dist(cy, cx)
        better = d * margin < self.nd
        self.ny[better], self.nx[better], self.nd[better] = cy[better], cx[better], d[better]

    def search(self, iters):
        idx = -np.ones((self.h, self.w), np.int64)
        idx[self.ty, self.tx] = np.arange(len(self.ty))
        for it in range(iters):
            # 传播：邻居找到的来源，挪一格给我试试（四个方向同时，像 jump flooding）
            for step in ((0, 1), (1, 0), (0, -1), (-1, 0)) if it % 2 == 0 else ((0, -1), (-1, 0), (0, 1), (1, 0)):
                qy, qx = self.ty - step[0], self.tx - step[1]
                inb = (qy >= 0) & (qy < self.h) & (qx >= 0) & (qx < self.w)
                j = np.where(inb, idx[np.clip(qy, 0, self.h - 1), np.clip(qx, 0, self.w - 1)], -1)
                has = j >= 0
                cy = np.where(has, self.ny[np.maximum(j, 0)] + step[0], qy + step[0])
                cx = np.where(has, self.nx[np.maximum(j, 0)] + step[1], qx + step[1])
                self._try(cy, cx)
            # 随机搜：从全图范围开始，每次减半
            rad = max(self.h, self.w)
            while rad >= 1:
                cy = self.ny + self.rng.integers(-rad, rad + 1, len(self.ny))
                cx = self.nx + self.rng.integers(-rad, rad + 1, len(self.nx))
                # 随机试到的要明显更好才换：纹理里到处都「差不多像」，乱换会让相邻像素来自不相干的地方，变成碎噪点
                self._try(cy, cx, RANDOM_MARGIN)
                rad //= 2

    def vote(self, sharp=False):
        """洞里每个像素 = 盖住它的那些小块里对应像素的加权平均，像的小块权重大。

        sharp：只取最像的那一块（最后一步用，平均会把纹理抹软）。"""
        idx = -np.ones((self.h, self.w), np.int64)
        idx[self.ty, self.tx] = np.arange(len(self.ty))
        hy, hx = np.nonzero(self.hole)
        # 权重按「和这个像素最像的那块比差多少」算：直接用绝对的差，洞中间的差都大，权重会下溢成 0，
        # 那些像素就一直停在最开始糊的底上
        dmin = np.full(len(hy), np.inf, np.float32)
        for dy, dx in _offsets():
            j = idx[np.clip(hy + dy, 0, self.h - 1), np.clip(hx + dx, 0, self.w - 1)]
            dmin = np.where(j >= 0, np.minimum(dmin, self.nd[np.maximum(j, 0)]), dmin)
        dmin[~np.isfinite(dmin)] = 0
        fin = self.nd[np.isfinite(self.nd) & self.hole[self.ty, self.tx]]
        s2 = max(float(np.median(fin)) if len(fin) else 1.0, 1e-6)
        acc = np.zeros((len(hy), self.img.shape[2]), np.float32)
        wsum = np.zeros(len(hy), np.float32)
        best = np.full(len(hy), np.inf, np.float32)
        for dy, dx in _offsets():
            j = idx[np.clip(hy + dy, 0, self.h - 1), np.clip(hx + dx, 0, self.w - 1)]
            ok = j >= 0
            j = np.maximum(j, 0)
            sy = np.clip(self.ny[j] - dy, 0, self.h - 1)
            sx = np.clip(self.nx[j] - dx, 0, self.w - 1)
            if sharp:
                if dy == 0 and dx == 0:      # 自己那一块的中心：相邻像素来自相邻的地方，纹理连贯
                    acc[ok] = self.img[sy[ok], sx[ok]]
                    wsum[ok] = 1
                continue
            wt = np.exp(-np.minimum(self.nd[j] - dmin, 50 * s2) / (2 * s2)).astype(np.float32) * ok * np.isfinite(self.nd[j])
            acc += self.img[sy, sx] * wt[:, None]
            wsum += wt
        new = acc / np.maximum(wsum, 1e-8)[:, None]
        miss = wsum < 1e-8
        new[miss] = self.img[hy[miss], hx[miss]]
        self.img[hy, hx] = new
        self.repad()


def _pyramid(img, hole, avoid):
    levels = [(img, hole, avoid)]
    while True:
        im, ho, av = levels[-1]
        ys, xs = np.nonzero(ho)
        span = max(np.ptp(ys) + 1, np.ptp(xs) + 1) if len(ys) else 0
        if span <= 2 * R or min(im.shape[:2]) < 4 * (2 * R + 1):
            break
        size = (max(1, im.shape[1] // 2), max(1, im.shape[0] // 2))
        im2 = cv2.resize(im, size, interpolation=cv2.INTER_AREA)
        ho2 = cv2.resize(ho.astype(np.float32), size, interpolation=cv2.INTER_AREA) > 0.01
        av2 = None if av is None else cv2.resize(av.astype(np.float32), size, interpolation=cv2.INTER_AREA) > 0.01
        if _valid(ho2, av2).sum() < 300:          # 再小就没有多少能当来源的地方了
            break
        levels.append((im2, ho2, av2))
    return levels[::-1]


def inpaint(img: np.ndarray, hole: np.ndarray, avoid: np.ndarray | None = None, seed: int = 0) -> np.ndarray:
    """img：浮点图（H×W×C，0..1）；hole：要填的地方。返回新图（洞外不变）。

    avoid：不能拿来当来源的地方（例如别的要去掉的东西）。"""
    hole = hole.astype(bool)
    if not hole.any():
        return img.copy()
    img = np.ascontiguousarray(img, np.float32)
    rng = np.random.default_rng(seed)
    H, W = hole.shape
    s = min(1.0, WORK / max(H, W), (WORK_HOLE / max(int(hole.sum()), 1)) ** 0.5)
    if s < 1:          # 大图先在小图上找匹配，最后按偏移从原图搬像素（见下）
        size = (max(1, round(W * s)), max(1, round(H * s)))
        work = cv2.resize(img, size, interpolation=cv2.INTER_AREA)
        whole = cv2.resize(hole.astype(np.float32), size, interpolation=cv2.INTER_AREA) > 0.01
        wav = None if avoid is None else cv2.resize(avoid.astype(np.float32), size, interpolation=cv2.INTER_AREA) > 0.01
    else:
        work, whole, wav = img, hole, avoid
    levels = _pyramid(work, whole, wav)
    prev = None
    for n, (im, ho, av) in enumerate(levels):
        cur = im.copy()
        if prev is None:
            # 最粗一层：先用 OpenCV 的扩散修补垫个底
            u8 = np.rint(np.clip(cur, 0, 1) * 255).astype(np.uint8)
            cur = cv2.inpaint(u8, ho.astype(np.uint8), 3, cv2.INPAINT_TELEA).astype(np.float32) / 255
            cur[~ho] = im[~ho]
        else:
            up = cv2.resize(prev.img, (im.shape[1], im.shape[0]), interpolation=cv2.INTER_LINEAR)
            cur[ho] = up[ho]
        L = _Level(cur, ho, av, rng)
        if prev is None:
            L.masked = True
            L.random_init()
            L.search(6)
            L.vote()
            L.masked = False
            L.nd = L.dist(L.ny, L.nx)
        else:
            # 上一层的匹配放大两倍当起点
            pidx = -np.ones((prev.h, prev.w), np.int64)
            pidx[prev.ty, prev.tx] = np.arange(len(prev.ty))
            py = np.clip(L.ty * prev.h // L.h, 0, prev.h - 1)
            px = np.clip(L.tx * prev.w // L.w, 0, prev.w - 1)
            j = pidx[py, px]
            rnd = L.src[rng.integers(0, len(L.src), len(L.ty))]
            L.ny = np.where(j >= 0, np.rint(prev.ny[np.maximum(j, 0)] * L.h / prev.h + (L.ty - py * L.h / prev.h)).astype(int), rnd[:, 0])
            L.nx = np.where(j >= 0, np.rint(prev.nx[np.maximum(j, 0)] * L.w / prev.w + (L.tx - px * L.w / prev.w)).astype(int), rnd[:, 1])
            L.nd = L.dist(L.ny, L.nx)
        coarse, last = n == 0, n == len(levels) - 1
        rounds = 5 if coarse else 3
        for r_ in range(rounds):
            L.search(4 if coarse else 2)
            L.vote(sharp=last and r_ == rounds - 1)
        prev = L
    # 原尺寸：每个像素「来源比自己偏了多少」放大到原图，照这个偏移直接取原图像素。
    # 连成一片的匹配偏移一样，整片原样搬过来，细节是原图的（草、树叶、水纹的细节不会变糊）；
    # 放大后偏移有一两个像素的误差，自然纹理看不出来，规整的直线会有点错位。
    # 洞外一圈也照样取一遍，「原图 − 搬来的」平滑地铺进洞里：亮度、颜色和四周接上（天空的渐变、树影的明暗）
    k = 1 / s
    band = max(2 * R, round(6 * k))
    near = cv2.dilate(hole.astype(np.uint8), np.ones((2 * band + 1,) * 2, np.uint8)) > 0
    ty, tx = np.nonzero(near)
    pidx = -np.ones((prev.h, prev.w), np.int64)
    pidx[prev.ty, prev.tx] = np.arange(len(prev.ty))
    cy = np.clip(((ty + 0.5) * s).astype(int), 0, prev.h - 1)
    cx = np.clip(((tx + 0.5) * s).astype(int), 0, prev.w - 1)
    j = pidx[cy, cx]
    ok = j >= 0
    j = np.maximum(j, 0)
    sy = np.clip(np.rint(ty + (prev.ny[j] - cy) * k).astype(int), 0, H - 1)
    sx = np.clip(np.rint(tx + (prev.nx[j] - cx) * k).astype(int), 0, W - 1)
    ok &= ~hole[sy, sx]
    got = np.zeros_like(img)
    got[ty[ok], tx[ok]] = img[sy[ok], sx[ok]]
    have = np.zeros(hole.shape, np.float32)
    have[ty[ok], tx[ok]] = 1
    ring = have * (~hole)
    corr = _spread((img - got) * ring[..., None], ring, band)
    base = cv2.resize(prev.img, (W, H), interpolation=cv2.INTER_LINEAR) if s < 1 else prev.img
    new = np.where((have > 0)[..., None], got + corr, base)
    out = img.copy()
    out[hole] = np.clip(new[hole], 0, 1)
    return out


def _spread(diff, known, r):
    """把一圈已知的差平滑地铺满整个窗口：离边近的用近处的差，中间用更远处的平均。"""
    out = np.zeros_like(diff)
    left = np.ones(known.shape, np.float32)
    v = diff
    for sigma in (r * 0.5, r, r * 2.5, r * 6, r * 16):
        wb = _blur(known, sigma)
        v = _blur(diff, sigma) / np.maximum(wb, 1e-5)[..., None]
        t = np.clip(wb * 4, 0, 1) * left
        out += v * t[..., None]
        left = left - t
    return out + v * left[..., None]


def _blur(a, sigma):
    """高斯模糊；半径大的在缩小的图上做再放大回来（结果几乎一样，大图上快几十倍）。"""
    if sigma <= 8:
        return cv2.GaussianBlur(a, (0, 0), sigma)
    f = sigma / 4
    h, w = a.shape[:2]
    small = cv2.resize(a, (max(1, round(w / f)), max(1, round(h / f))), interpolation=cv2.INTER_AREA)
    small = cv2.GaussianBlur(small, (0, 0), 4)
    return cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR)


def _scatter(v, hy, hx, H, W, C):
    a = np.zeros((H, W, C), np.float32)
    a[hy, hx] = v
    return a
