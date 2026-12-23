"""包围曝光合成 HDR：同一个画面拍暗、正常、亮几张，合成一张高光和暗部都有细节的照片。

做法参考 Lightroom「照片合并 → HDR」：
1. 对齐：手持拍的几张会有轻微移动和转动，用特征点对齐（亮度不同也能对上）。
2. 合并：每个地方用「没过曝、又不太暗」的那几张，亮的那张噪点少，权重更高。
   相邻几张的亮度比例直接从画面里量，不全信相机记录的快门数。
3. 去重影：和正常曝光那张差得多的地方（飘动的树叶、走过的人），只用正常那张。
4. 存成 16 位 TIFF：中间调保持正常那张的亮度，超出白色的高光用「底层 + 细节」的办法压回来，
   细节不丢；之后交给「本色」像 RAW 一样显影。

多做的一步：选片时自动认出像是一组包围曝光的照片（连拍、参数只有曝光不同、每张差 0.6 档以上）。
做不到的：大面积移动的东西（人群、车流、水面大浪）仍可能有残影；三脚架以外差得太多的几张对不上。
"""
from __future__ import annotations

import math

import cv2
import numpy as np

from .i18n import source, t
from .jobs import Cancelled, Job
from .panorama import _time, _wide

GAP = 3.0             # 相邻两张最多隔几秒
MAX_FRAMES = 9
STEP = 0.6            # 相邻两张至少差几档
CLIP = 0.92           # 某一通道到了这张最亮值的这么多，就当作快过曝了


def _ev(r) -> float | None:
    """这张收进来多少光（档）。快门 × 感光度 ÷ 光圈²，越大越亮。"""
    e, f, i = r.get("exposure"), r.get("fnum") or 0, r.get("iso") or 100
    if not e or e <= 0:
        return None
    return math.log2(e * i / (f * f if f > 0 else 1))


def candidates(rows) -> list[list[int]]:
    """按时间排好的照片里，找可能是一组包围曝光的连续几张。

    rows：dict(id, time, focal, fnum, exposure, iso, model)。焦距、相机相同，间隔短，
    相邻两张亮度至少差 STEP 档，整组跨度至少两倍 STEP。"""
    out, cur = [], []

    def close():
        evs = [_ev(r) for r in cur]
        if len(cur) >= 2 and max(evs) - min(evs) >= 2 * STEP - 1e-6:
            out.append([x["id"] for x in cur])

    for r in rows:
        e = _ev(r)
        if cur and e is not None:
            p = cur[-1]
            a, b = _time(p.get("time")), _time(r.get("time"))
            if (a and b and 0 <= (b - a).total_seconds() <= GAP and len(cur) < MAX_FRAMES
                    and all(p.get(k) == r.get(k) for k in ("focal", "model"))
                    and abs(e - _ev(p)) >= STEP):
                cur.append(r)
                continue
        if cur:
            close()
        cur = [r] if e is not None else []
    if cur:
        close()
    return out


def _gray8(x, gain, size=1600):
    """对齐用的小灰度图：先除以亮度比例，几张看起来一样亮。"""
    s = min(1.0, size / max(x.shape[:2]))
    y = cv2.resize(x, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else x
    y = np.clip(y.mean(-1) / gain * 0.18, 0, 1) ** (1 / 2.2)      # 中位数放到中灰
    return np.rint(y * 255).astype(np.uint8), s


def shift(ref8, img8) -> np.ndarray | None:
    """img 对到 ref 的 2×3 仿射矩阵（平移 + 转动 + 轻微缩放，用小图坐标）。对不上返回 None。"""
    sift = cv2.SIFT_create(3000)
    ka, da = sift.detectAndCompute(ref8, None)
    kb, db = sift.detectAndCompute(img8, None)
    if da is None or db is None or len(ka) < 20 or len(kb) < 20:
        return None
    pairs = cv2.BFMatcher().knnMatch(db, da, k=2)
    good = [m for m, *rest in pairs if rest and m.distance < 0.75 * rest[0].distance]
    if len(good) < 15:
        return None
    src = np.float32([kb[m.queryIdx].pt for m in good])
    dst = np.float32([ka[m.trainIdx].pt for m in good])
    M, inl = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=2.0)
    if M is None or inl is None or inl.sum() < 12:
        return None
    scale = math.hypot(M[0, 0], M[1, 0])
    if abs(scale - 1) > 0.03 or abs(M[0, 2]) > 0.08 * ref8.shape[1] or abs(M[1, 2]) > 0.08 * ref8.shape[0]:
        return None
    return M


def _ratio(a, b, ca, cb) -> float | None:
    """b 比 a 亮多少倍：两张都在中间调的地方，亮度比值的中位数。"""
    ya, yb = a.mean(-1), b.mean(-1)
    ma, mb = a.max(-1), b.max(-1)
    ok = (ma > 0.02 * ca) & (ma < 0.8 * ca) & (mb > 0.02 * cb) & (mb < 0.8 * cb) & (ya > 1e-5)
    if ok.sum() < 500:
        return None
    return float(np.median(yb[ok] / ya[ok]))


def merge(frames: list[np.ndarray], gains: list[float] | None = None) -> tuple[np.ndarray, int]:
    """已经对齐、同尺寸的线性图合成一张。返回 (线性 HDR，正常曝光那张的序号)。

    gains：每张相对的亮度（按相机记录估的初值），会再用画面本身校准。"""
    n = len(frames)
    order = sorted(range(n), key=lambda i: float(np.median(frames[i].mean(-1))))
    frames = [frames[i] for i in order]
    clip = [max(float(np.percentile(x.max(-1), 99.99)), 1e-4) for x in frames]
    # 亮度比例：相邻两张从画面量，量不出来就用相机记录
    g, sure = [1.0], [True]                 # sure：和前一张差几倍是量出来或记录里有的，不是猜的
    for i in range(1, n):
        r = _ratio(frames[i - 1], frames[i], clip[i - 1], clip[i])
        if r is None and gains:
            r = gains[order[i]] / gains[order[i - 1]]
        sure.append(r is not None)
        g.append(g[-1] * max(r or 2.0, 1.01))
    ref = n // 2
    g = [v / g[ref] for v in g]
    small = max(1, round(max(frames[0].shape[:2]) / 900))
    acc = np.zeros(frames[0].shape, np.float32)
    wsum = np.zeros(frames[0].shape[:2], np.float32)
    ref_lin = frames[ref] / np.float32(g[ref])
    ref_y = cv2.GaussianBlur(ref_lin.mean(-1), (0, 0), 2)
    ref_ok = (frames[ref].max(-1) < CLIP * clip[ref]) & (frames[ref].max(-1) > 0.01 * clip[ref])
    # 正常那张过曝、别的张却明明是暗的：反光、浪花、车灯动过了。只用正常那张，免得合成一个空心的圈。
    # 要周围几个像素都暗才算，天边、屋檐差一两个像素没对齐的不算
    lit = CLIP * clip[ref]
    ref_hot, moved = frames[ref].max(-1) > lit, np.zeros(frames[0].shape[:2], np.uint8)
    still = np.zeros(ref_hot.shape, bool)      # 别的张也说这里很亮：是一直亮着的灯，不归旁边动了的东西管
    for i, x in enumerate(frames):
        if i != ref and all(sure[min(i, ref) + 1:max(i, ref) + 1]):
            y = x.max(-1)
            still |= (y <= CLIP * clip[i]) & (y / np.float32(g[i]) > lit / g[ref])
            y = np.where(y > CLIP * clip[i], np.float32(1e6), y / np.float32(g[i]))
            moved |= (ref_hot & (cv2.dilate(y, np.ones((6 * small + 1,) * 2, np.uint8)) < 0.4 * lit / g[ref])).astype(np.uint8)
    moved = cv2.dilate(moved, np.ones((8 * small + 1,) * 2, np.uint8)).astype(bool)
    still &= moved
    moved &= ~still
    for i, x in enumerate(frames):
        m = x.max(-1) / clip[i]
        # 快过曝的地方权重降到 0（往外扩一点，免得过曝边缘带颜色），太暗的地方也少用
        hot = cv2.dilate((m > CLIP).astype(np.uint8), np.ones((2 * small + 1,) * 2, np.uint8)).astype(bool)
        w = np.clip((CLIP - m) / 0.15, 0, 1) * np.clip(m / 0.01, 0.05, 1)
        w[hot] = 0
        w *= np.float32(g[i])                   # 亮的那张光多、噪点少
        if i == 0:
            w += 1e-4                            # 全都过曝的地方只能用最暗那张
        lin = x / np.float32(g[i])
        if i != ref:
            # 去重影：正常那张曝光合适、这张又和它差很多的地方（动了的东西），不用这张
            d = np.abs(np.log2((cv2.GaussianBlur(lin.mean(-1), (0, 0), 2) + 1e-4) / (ref_y + 1e-4)))
            ghost = cv2.dilate(((d > 0.5) & ref_ok).astype(np.uint8), np.ones((4 * small + 1,) * 2, np.uint8)).astype(bool)
            w[ghost] = 0
        w[moved] = np.float32(g[i]) if i == ref else 0
        w = cv2.GaussianBlur(w, (0, 0), small)
        if i == ref:
            w[still & hot] = 0                  # 旁边动了的东西用的过曝画面，不要糊到这盏灯上
        acc += lin * w[..., None]
        wsum += w
    out = acc / np.maximum(wsum, 1e-6)[..., None]
    return out, ref


def fit(x: np.ndarray, white: float = 0.95) -> np.ndarray:
    """中间调不动，超出白色的高光用「底层 + 细节」压回 0..white。底层是保边平滑后的亮度。"""
    from .benshe import luminance
    Y = np.maximum(luminance(x), 1e-6)
    L = np.log2(Y)
    h, w = L.shape
    s = 512 / max(h, w)
    base = cv2.bilateralFilter(cv2.resize(L, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA), 9, 1.0, 8)
    base = cv2.resize(base, (w, h), interpolation=cv2.INTER_LINEAR)
    knee, top = math.log2(0.6), float(np.percentile(base, 99.9))
    goal = math.log2(white) - 0.25          # 细节还会往上凸一点，底层留点余量
    if top > goal:
        k = (goal - knee) / (top - knee)
        nb = np.where(base > knee, knee + (base - knee) * k, base)
        L = L + (nb - base)
    out = x * (2 ** L / Y)[..., None]
    # 个别还超出的（太阳、灯）柔和地收到白
    m = out.max(-1, keepdims=True)
    over = m > white
    return np.where(over, out / np.maximum(m, 1e-6) * (white + (1 - white) * (1 - np.exp(-(m - white) / (1 - white)))), out)


def suggest(app, pid: str) -> list[list[int]]:
    """项目里像是一组包围曝光的照片：参数只差曝光，而且画面对得上。"""
    from .imageio import load_preview
    rec = app.projects.get(pid)
    ids = rec["shots"]
    if not ids:
        return []
    with app.cat.lock:
        rows = [dict(r) for r in app.cat.db.execute(
            f"SELECT id, shot_time AS time, focal, exposure, fnum, iso, model, width, height, jpg, raw FROM shots "
            f"WHERE id IN ({','.join(map(str, ids))}) ORDER BY shot_time, subsec, stem")]
    from .benshe import is_merged
    rows = [r for r in rows if not is_merged(r["jpg"] or r["raw"] or "")]     # 合成出来的那张不再算进去
    out = []
    for run in candidates(rows):
        frames = [r for r in rows if r["id"] in run]
        if len({_wide(r) for r in frames}) > 1:
            continue
        try:
            a = [np.asarray(load_preview(r["jpg"] or r["raw"], 900), np.float32) / 255 for r in (frames[0], frames[-1])]
        except Exception:
            continue
        ga, gb = (max(float(np.median(x)), 1e-3) for x in a)
        if shift(_gray8(a[0], ga)[0], _gray8(a[1], gb)[0]) is not None:
            out.append(run)
    return out


def suggest_pano(app, pid: str) -> list[list[int]]:
    """转着相机、每个位置拍一组包围曝光：一段连着拍的照片（间隔不到 20 秒）能整齐分成两组以上，每组对得上。"""
    from .benshe import is_merged
    from .imageio import load_preview
    ids = app.projects.get(pid)["shots"]
    if not ids:
        return []
    with app.cat.lock:
        rows = [dict(r) for r in app.cat.db.execute(
            f"SELECT id, shot_time AS time, focal, exposure, fnum, iso, model, width, height, jpg, raw FROM shots "
            f"WHERE id IN ({','.join(map(str, ids))}) ORDER BY shot_time, subsec, stem")]
    rows = [r for r in rows if not is_merged(r["jpg"] or r["raw"] or "")]
    spans, cur = [], []
    for r in rows:
        if cur:
            a, b = _time(cur[-1].get("time")), _time(r.get("time"))
            if not (a and b and 0 <= (b - a).total_seconds() <= 20 and all(cur[-1].get(k) == r.get(k) for k in ("focal", "model"))):
                spans.append(cur)
                cur = []
        cur.append(r)
    spans.append(cur)
    out = []
    for sp in spans:
        if len(sp) < 4 or len({_wide(r) for r in sp}) > 1:
            continue
        groups = brackets(sp)
        if not groups:
            continue
        g = groups[0]
        try:
            a = [np.asarray(load_preview(r["jpg"] or r["raw"], 900), np.float32) / 255 for r in (g[0], g[-1])]
        except Exception:
            continue
        ga, gb = (max(float(np.median(x)), 1e-3) for x in a)
        if shift(_gray8(a[0], ga)[0], _gray8(a[1], gb)[0]) is not None:
            out.append([r["id"] for r in sp])
    return out


def align(lin: list[np.ndarray], drop_bad: bool = False) -> tuple[list[np.ndarray], list[int]]:
    """几张线性图对到亮度居中的那张上（平移、转动、轻微缩放）。返回 (对齐后的图, 用上的序号)。

    drop_bad：对不上的丢掉继续；否则直接报错。"""
    if len({x.shape for x in lin}) > 1:
        raise ValueError(t("这几张照片尺寸不一样，没法合成。"))
    means = [max(float(np.median(x.mean(-1))), 1e-4) for x in lin]
    ri = int(np.argsort(means)[len(means) // 2])
    ref8, s = _gray8(lin[ri], means[ri])
    h, w = lin[0].shape[:2]
    keep, out = [], []
    for i, x in enumerate(lin):
        if i != ri:
            M = shift(ref8, _gray8(x, means[i])[0])
            if M is None:
                if drop_bad:
                    continue
                raise ValueError(t("有几张画面对不上（可能动了相机或拍的不是同一个地方），没法合成。"))
            M = M.copy()
            M[:, 2] /= s
            if abs(M[0, 2]) + abs(M[1, 2]) > 0.3 or abs(M[1, 0]) > 1e-4 or abs(M[0, 0] - 1) > 1e-4:   # 平移、转动或缩放（对焦呼吸）
                x = cv2.warpAffine(x, M, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        keep.append(i)
        out.append(x)
    if len(keep) < 2:
        raise ValueError(t("有几张画面对不上（可能动了相机或拍的不是同一个地方），没法合成。"))
    return out, keep


def brackets(rows) -> list[list[dict]]:
    """HDR 全景：把按时间排好的照片分成一组组包围曝光（每个机位一组）。分不整齐返回 []。"""
    ids = {r["id"]: r for r in rows}
    groups = [[ids[i] for i in g] for g in candidates(rows)]
    if len(groups) < 2 or sum(map(len, groups)) != len(rows) or len({len(g) for g in groups}) > 1:
        # 相邻两组首尾曝光可能正好差一档以上被连成一组：按「几种曝光」切成等长几段再试
        evs = sorted({round(_ev(r), 1) for r in rows if _ev(r) is not None})
        k = len(evs)
        if k < 2 or len(rows) % k or len(rows) // k < 2:
            return []
        groups = [rows[i:i + k] for i in range(0, len(rows), k)]
        if any(len({round(_ev(r), 1) for r in g}) != k for g in groups):
            return []
    return groups


class HdrJob(Job):
    """读出几张 → 对齐 → 合并 → 压高光 → 存成 16 位 TIFF → 放进项目并选上。原片不动。

    景深合成（stack.StackJob）只换掉 combine 这一步。"""
    prefix, tag, max_frames = "hdr", "hdr", MAX_FRAMES
    drop_bad = False        # True：对不上的那几张丢掉继续合（连拍平均用）；False：整个不合

    def too_many(self):
        return t("HDR 要选 2 到 {n} 张照片", n=MAX_FRAMES)

    def combine(self, lin, gains):
        from .benshe import linear_to_srgb
        hdr, _ = merge(lin, gains)
        return linear_to_srgb(fit(hdr))

    def __init__(self, app, pid: str, ids):
        import time
        from .projects import require_shots
        from .server import job_app
        self.app = job_app(app)
        ids = list(dict.fromkeys(int(i) for i in ids))
        if not 2 <= len(ids) <= self.max_frames:
            raise ValueError(self.too_many())
        require_shots(self.app.projects.get(pid), ids)
        with self.app.cat.lock:
            rows = {r["id"]: dict(r) for r in self.app.cat.db.execute(
                f"SELECT * FROM shots WHERE id IN ({','.join(map(str, ids))})")}
        self.rows = sorted(rows.values(), key=lambda r: (r["shot_time"] or "", r["subsec"] or "", r["stem"]))
        if len({_wide(r) for r in self.rows}) > 1:
            raise ValueError(t("横拍和竖拍的照片混在一起，没法合成。"))
        self.pid = pid
        self.state = dict(stage=source("排队中"), done=0, total=len(ids) + 3, project=pid, error=None,
                          started=time.time())
        super().__init__()

    def _run(self):
        try:
            with self.heavy():
                self._work()
        except Cancelled:
            self.state.update(stage=source("已取消"))

    def _work(self):
        from .benshe import decode_linear
        from .panorama import store_merged
        try:
            n = len(self.rows)
            size = 6000 if n <= 3 else 4800 if n <= 6 else 3600 if n <= 12 else 3000      # 张数多时每张小一点，免得内存不够
            self.tick(stage=source("读取照片"))
            lin = []
            for r in self.rows:
                x, _ = decode_linear(r["raw"] or r["jpg"], size)
                lin.append(x)
                self.tick(done=self.state["done"] + 1)
            evs = [_ev(r) for r in self.rows]
            gains = [2 ** e for e in evs] if all(e is not None for e in evs) else None
            self.tick(stage=source("对齐"))
            lin, keep = align(lin, self.drop_bad)
            gains = [gains[i] for i in keep] if gains else None
            self.tick(stage=source("合并"), done=self.state["done"] + 1)
            out = self.combine(lin, gains)
            del lin
            self.tick(stage=source("放进项目"), done=self.state["done"] + 1)
            sid, path = store_merged(self.app, self.pid, out, self.prefix, self.rows[0], n, self.tag)
            self.state.update(stage=source("完成"), shot=sid, n=n, used=len(keep), width=out.shape[1], height=out.shape[0],
                              file=path.name, done=self.state["total"])
        except Cancelled:
            raise
        except Exception as e:
            from . import feedback
            if not isinstance(e, ValueError):
                feedback.note(e, self.tag)
            self.state.update(stage=source("出错"), error=str(e))
