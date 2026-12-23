"""全景合成：几张横着（或竖着）转动相机拍的照片拼成一张。

做法和 Lightroom「照片合并 → 全景」一样：找特征点对齐、球面投影、接缝处融合，最后裁掉四周空白。
多做的一步：选片时自动认出哪几张像是一组全景（连拍间隔短、参数一样、画面互相重叠），
不用自己一张张挑。

做不到的（如实告诉用户）：画面里有走动的人和车会出现重影或半截；手持拍近处的东西，
转动时视差大，接缝会错位。

拼接结果存成 16 位 TIFF，放在数据目录里，不碰原片；之后和普通照片一样调色、导出。
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from .i18n import source, t
from .jobs import Cancelled, Job

GAP = 6.0           # 相邻两张最多隔几秒
MAX_FRAMES = 12


def _time(s):
    try:
        return datetime.fromisoformat(s)
    except (TypeError, ValueError):
        return None


def candidates(rows) -> list[list[int]]:
    """按时间排好的照片里，找可能是同一组全景的连续几张。

    rows：dict(id, time, focal, exposure, fnum, iso)。只看拍摄参数和间隔，
    画面是否真的重叠留到合成时检查（那一步要读图，慢）。"""
    out, cur = [], []
    for r in rows:
        if cur:
            p = cur[-1]
            a, b = _time(p.get("time")), _time(r.get("time"))
            same = all(p.get(k) == r.get(k) for k in ("focal", "exposure", "fnum", "iso"))
            if a and b and 0 <= (b - a).total_seconds() <= GAP and same and len(cur) < MAX_FRAMES:
                cur.append(r)
                continue
            if len(cur) >= 2:
                out.append([x["id"] for x in cur])
        cur = [r]
    if len(cur) >= 2:
        out.append([x["id"] for x in cur])
    return out


def overlap(a: np.ndarray, b: np.ndarray) -> tuple[float, float, float] | None:
    """两张小图（长边 640 左右）之间相机怎么动的：(dx, dy, 缩放)，dx、dy 占画面的比例。对不上返回 None。"""
    sift = cv2.SIFT_create(1500)
    ka, da = sift.detectAndCompute(cv2.cvtColor(a, cv2.COLOR_RGB2GRAY), None)
    kb, db = sift.detectAndCompute(cv2.cvtColor(b, cv2.COLOR_RGB2GRAY), None)
    if da is None or db is None or len(ka) < 20 or len(kb) < 20:
        return None
    pairs = cv2.BFMatcher(cv2.NORM_L2).knnMatch(da, db, k=2)
    good = [m for m, *rest in pairs if rest and m.distance < 0.75 * rest[0].distance]
    if len(good) < 20:
        return None
    pa = np.float32([ka[m.queryIdx].pt for m in good])
    pb = np.float32([kb[m.trainIdx].pt for m in good])
    M, ok = cv2.estimateAffinePartial2D(pa, pb, method=cv2.RANSAC, ransacReprojThreshold=4.0)
    if M is None or ok.sum() < 15:
        return None
    h, w = a.shape[:2]
    return float(M[0, 2] / w), float(M[1, 2] / h), float(np.hypot(M[0, 0], M[1, 0]))


def is_sweep(frames: list[np.ndarray]) -> bool:
    """这几张像不像一组全景：相邻两张挪开 1~8.5 成画面、没有变焦、一直往同一个方向转。

    几乎没挪是连拍同一画面；缩放变了是变焦或走近了（重新构图），都不是全景。"""
    moves = []
    for a, b in zip(frames, frames[1:]):
        m = overlap(a, b)
        if m is None:
            return False
        dx, dy, k = m
        if abs(k - 1) > 0.06 or not 0.1 < max(abs(dx), abs(dy)) < 0.85:
            return False
        moves.append((dx, dy))
    axis = 0 if abs(moves[0][0]) >= abs(moves[0][1]) else 1
    return all(np.sign(m[axis]) == np.sign(moves[0][axis]) and abs(m[axis]) >= abs(m[1 - axis]) for m in moves)


def _inner_rect(mask: np.ndarray) -> tuple[int, int, int, int]:
    """有效区域里最大的正放矩形 (x, y, w, h)。按直方图求最大矩形，逐行累加。"""
    h, w = mask.shape
    heights = np.zeros(w, np.int32)
    best = (0, 0, 0, 0, 0)
    for y in range(h):
        heights = np.where(mask[y], heights + 1, 0)
        stack = []
        for x in range(w + 1):
            cur = heights[x] if x < w else 0
            start = x
            while stack and stack[-1][1] >= cur:
                start, hh = stack.pop()
                area = hh * (x - start)
                if area > best[0]:
                    best = (area, start, y - hh + 1, x - start, hh)
            stack.append((start, cur))
    return best[1:]


class StitchError(Exception):
    pass


_MESSAGES = {
    1: source("这几张照片之间找不到足够的共同画面，没法对齐。全景需要相邻两张重叠三成左右。"),
    2: source("对齐时出错，可能是画面里移动的东西太多，或者相机转动时位置变了（视差）。"),
    3: source("相机转动的角度算不出来，换一组重叠更多的照片试试。"),
}


MAX_PIXELS = 60e6   # 合成后最多约六千万像素，再大普通电脑内存吃不消


ONE = 16383          # 融合时 1.0 对应的整数


def stitch(images: list[np.ndarray], crop: bool = True, progress=lambda: None, fill: bool = False) -> tuple[np.ndarray, int]:
    """images：同样大小方向的 sRGB 浮点图（0..1）。返回 (拼好的 sRGB 浮点图, 用上了几张)。

    步骤和 OpenCV 的 stitching_detailed 一样，但最后的变形和融合用浮点 / 16 位做，
    不像 OpenCV 自带的一键拼接那样先压成 8 位，RAW 的细腻过渡保留下来。"""
    if len(images) < 2:
        raise StitchError(t("至少要两张照片才能合成全景"))
    H, W = images[0].shape[:2]
    to8 = [cv2.cvtColor(np.rint(np.clip(x, 0, 1) * 255).astype(np.uint8), cv2.COLOR_RGB2BGR) for x in images]
    try:
        return _stitch(images, to8, H, W, crop, progress, fill)
    except cv2.error as e:                   # OpenCV 内部出错：多半是对齐结果离谱，变形时越界
        raise StitchError(t(_MESSAGES[2])) from e


def _register(to8, H, W):
    """每张照片的相机朝向。和 OpenCV 一键拼接的步骤一样，但用 SIFT 找特征点：
    它默认的 ORB 只有 500 个点，雾天、远景、低反差的画面常常一对都匹配不上（实测 0 对，SIFT 有 650 对）。"""
    ws = min(1.0, float(np.sqrt(0.6e6 / (H * W))))
    sift = cv2.SIFT_create(4000)
    work = [cv2.resize(x, None, fx=ws, fy=ws, interpolation=cv2.INTER_AREA) if ws < 1 else x for x in to8]
    idx = list(range(len(work)))
    for _ in range(3):                       # 去掉连不上的照片后，剩下的重新算一遍
        feats = []
        for k, i in enumerate(idx):
            f = cv2.detail.computeImageFeatures2(sift, work[i])
            f.img_idx = k
            feats.append(f)
        matcher = cv2.detail_BestOf2NearestMatcher(False, 0.65)
        pairs = matcher.apply2(feats)
        matcher.collectGarbage()
        for p in pairs:
            # OpenCV 把置信度超过 3 的当成「同一张拍了两次」直接清零；SIFT 匹配很干净时常常超过 3，拉回来
            if p.src_img_idx != p.dst_img_idx and p.confidence == 0 and p.num_inliers >= 30:
                p.confidence = 2.9
        keep = [int(i) for i in np.ravel(cv2.detail.leaveBiggestComponent(feats, pairs, 1.0))]
        if len(keep) < 2:
            raise StitchError(t(_MESSAGES[1]))
        if len(keep) == len(idx):
            break
        idx = [idx[k] for k in keep]
    ok, cams = cv2.detail_HomographyBasedEstimator().apply(feats, pairs, None)
    if not ok:
        raise StitchError(t(_MESSAGES[3]))
    for c in cams:
        c.R = c.R.astype(np.float32)
    adj = cv2.detail_BundleAdjusterRay()
    adj.setConfThresh(1.0)
    ok, cams = adj.apply(feats, pairs, cams)
    if not ok:
        raise StitchError(t(_MESSAGES[3]))
    rs = cv2.detail.waveCorrect([np.copy(c.R) for c in cams], cv2.detail.WAVE_CORRECT_HORIZ)     # 把弯曲的地平线拉直
    for c, r in zip(cams, rs):
        c.R = r
    return idx, cams, ws


def _stitch(images, to8, H, W, crop, progress, fill=False):
    idx, cams, ws = _register(to8, H, W)
    progress()

    def scaled(k):                           # 相机参数是按对齐时的小图算的，换算到别的尺寸
        out = []
        for c in cams:
            K = c.K().astype(np.float32)
            K[0, 0] *= k; K[1, 1] *= k; K[0, 2] *= k; K[1, 2] *= k
            out.append((K, c.R.astype(np.float32)))
        return out, float(np.median([c.focal for c in cams])) * k

    # 1. 小图上算每张的亮度增益和接缝位置
    ss = min(1.0, np.sqrt(1e5 / (H * W)))
    small, f_small = scaled(ss / ws)
    warp_s = cv2.PyRotationWarper("spherical", f_small)
    corners, imgs, masks = [], [], []
    for n, i in enumerate(idx):
        im = cv2.resize(to8[i], None, fx=ss, fy=ss, interpolation=cv2.INTER_AREA)
        K, R = small[n]
        c, w = warp_s.warp(im, K, R, cv2.INTER_LINEAR, cv2.BORDER_REFLECT)
        _, m = warp_s.warp(np.full(im.shape[:2], 255, np.uint8), K, R, cv2.INTER_NEAREST, cv2.BORDER_CONSTANT)
        corners.append(c); imgs.append(w); masks.append(m)
    del to8
    comp = cv2.detail.ExposureCompensator_createDefault(cv2.detail.ExposureCompensator_GAIN)
    comp.feed(corners=corners, images=[cv2.UMat(x) for x in imgs], masks=[cv2.UMat(m) for m in masks])
    gains = [float(np.ravel(g)[0]) for g in comp.getMatGains()]
    seams = cv2.detail_GraphCutSeamFinder("COST_COLOR").find(
        [x.astype(np.float32) for x in imgs], corners, [cv2.UMat(m) for m in masks])
    seams = [s.get() if isinstance(s, cv2.UMat) else s for s in seams]
    progress()

    # 2. 原尺寸（不超过 MAX_PIXELS）上变形、融合
    cs = min(1.0, np.sqrt(MAX_PIXELS / (H * W * len(idx) * 0.75)))
    full, f_full = scaled(cs / ws)
    warp_f = cv2.PyRotationWarper("spherical", f_full)
    rois = [warp_f.warpRoi((round(W * cs), round(H * cs)), K, R) for K, R in full]
    area = sum(r[2] * r[3] for r in rois)
    blender = cv2.detail_MultiBandBlender()
    blender.setNumBands(max(1, int(np.ceil(np.log2(max(1.0, np.sqrt(area) * 0.05)))) - 1))
    blender.prepare(cv2.detail.resultRoi(corners=[tuple(r[:2]) for r in rois], sizes=[tuple(r[2:]) for r in rois]))
    for n, i in enumerate(idx):
        im = images[i] if cs == 1 else cv2.resize(images[i], None, fx=cs, fy=cs, interpolation=cv2.INTER_AREA)
        im = cv2.cvtColor(np.ascontiguousarray(im, np.float32), cv2.COLOR_RGB2BGR) * np.float32(gains[n])
        K, R = full[n]
        c, w = warp_f.warp(im, K, R, cv2.INTER_LINEAR, cv2.BORDER_REFLECT)
        _, m = warp_f.warp(np.full(im.shape[:2], 255, np.uint8), K, R, cv2.INTER_NEAREST, cv2.BORDER_CONSTANT)
        del im
        seam = cv2.resize(cv2.dilate(seams[n], None), (m.shape[1], m.shape[0]), interpolation=cv2.INTER_LINEAR)
        m = cv2.bitwise_and(seam, m)
        # 只用到一半的范围：多层融合在亮边附近会冲过头，满量程时会溢出变成黑 / 黄色的斑（过曝的天空最容易）
        blender.feed(np.rint(np.clip(w, 0, 1) * ONE).astype(np.int16), m, c)
        del w
        progress()
    pano, pmask = blender.blend(None, None)
    x = np.clip(np.asarray(pano, np.float32) / ONE, 0, 1)
    x = cv2.cvtColor(x, cv2.COLOR_BGR2RGB)
    have = np.asarray(pmask) > 0
    x[~have] = 0
    if crop and fill:
        x = fill_blank(x, have)
    elif crop:
        x = crop_blank(x, have)
    # 合理的全景至少比单张宽（或高）一些，面积也不会超过所有照片加起来太多；
    # 不是这样多半是对齐错了（例如其实是变焦、重新构图的几张），宁可说做不了，也不给一张扭曲的图
    h, w = x.shape[:2]
    one = (H * cs) * (W * cs)
    if max(w / (W * cs), h / (H * cs)) < 1.1 or h * w > one * len(idx) * 1.3 or h * w < one * 0.5:
        raise StitchError(t("拼出来的形状不对，这几张可能不是同一个位置转动相机拍的（例如变了焦、换了位置）。"))
    return x, len(idx)


def crop_blank(x: np.ndarray, have: np.ndarray | None = None) -> np.ndarray:
    """裁掉四周没有画面的黑边（和 Lightroom 的「自动裁剪」一样）。have：哪里真的拍到了，纯黑的剪影不算空白。"""
    valid = (x.max(-1) > 1e-4 if have is None else have).astype(np.float32)
    s = min(1.0, 600 / max(valid.shape))
    small = cv2.resize(valid, (max(1, round(valid.shape[1] * s)), max(1, round(valid.shape[0] * s))),
                       interpolation=cv2.INTER_AREA)          # 缩小前的每个像素都有画面才算有，一像素宽的黑边也不漏
    small = cv2.erode((small > 0.999).astype(np.uint8), np.ones((3, 3), np.uint8))       # 边上一圈常有半透明的接缝，留点余量
    rx, ry, rw, rh = _inner_rect(small > 0)
    if rw * rh < 0.2 * small.size:
        return x
    x0, y0 = int(np.ceil(rx / s)), int(np.ceil(ry / s))
    x1, y1 = int((rx + rw) / s), int((ry + rh) / s)
    return np.ascontiguousarray(x[y0:y1, x0:x1])


FILL_LEFT = 0.01          # 收边收到空白只剩这么多
FILL_MOST = 0.2       # 空白超过外框的这么多就不补了：补出来的大片「编的」内容不可信，改成裁掉


def _peel(have, y0, y1, x0, x1):
    """从外框往里收边，直到框里的空白不超过 FILL_LEFT。在小图上算，返回原图坐标。"""
    s = min(1.0, 800 / max(have.shape))
    small = cv2.resize(have.astype(np.uint8), (max(1, round(have.shape[1] * s)), max(1, round(have.shape[0] * s))),
                       interpolation=cv2.INTER_AREA) > 0
    t, b, l, r = int(y0 * s), max(int(y0 * s) + 1, round(y1 * s)), int(x0 * s), max(int(x0 * s) + 1, round(x1 * s))
    while b - t > 8 and r - l > 8:
        box = ~small[t:b, l:r]
        if box.mean() <= FILL_LEFT:
            break
        # 四条边各自的空白比例，收最多的那条
        edge = [box[0].mean(), box[-1].mean(), box[:, 0].mean(), box[:, -1].mean()]
        k = int(np.argmax(edge))
        if k == 0:
            t += 1
        elif k == 1:
            b -= 1
        elif k == 2:
            l += 1
        else:
            r -= 1
    k = 1 / s
    return (max(y0, int(np.ceil(t * k))), min(y1, int(b * k)), max(x0, int(np.ceil(l * k))), min(x1, int(r * k)))


def fill_blank(x: np.ndarray, have: np.ndarray) -> np.ndarray:
    """少裁一些，四周剩下的零碎空白用照片里别处的纹理补上（和 Lightroom 全景的「填充边缘」类似）。

    沿边又细又长的空白条补出来不可信（来源都在一侧，容易搬来不相干的东西），所以先从外框
    一点点往里收：每次收空白最多的那条边，直到空白只剩 FILL_LEFT，再补剩下的角。"""
    from .fill import inpaint
    ys, xs = np.nonzero(have)
    if not len(ys):
        return x
    y0, y1, x0, x1 = _peel(have, ys.min(), ys.max() + 1, xs.min(), xs.max() + 1)
    x, have = np.ascontiguousarray(x[y0:y1, x0:x1]), have[y0:y1, x0:x1]
    # 边上一圈常有半透明的接缝，一起重新补
    hole = cv2.dilate((~have).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    if not hole.any():
        return x
    if hole.mean() > FILL_MOST:
        return crop_blank(x * have[..., None], have)
    h, w = hole.shape
    # 分块补：整张一起补要缩得很小才算得动，沿边的细条会缩没；分块后每块几乎不用缩。
    # 挨得近的碎块先连成一片，每片连同四周一圈来源一起算
    near = max(32, round(0.02 * max(h, w)))
    grow = cv2.dilate(hole.astype(np.uint8), np.ones((near, near), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(grow, connectivity=8)
    for i in range(1, n):
        bx, by, bw, bh, _ = stats[i]
        m = max(round(0.5 * min(bw, bh)), 64)
        wx0, wy0, wx1, wy1 = max(0, bx - m), max(0, by - m), min(w, bx + bw + m), min(h, by + bh + m)
        win = hole[wy0:wy1, wx0:wx1]
        mine = win & (lab[wy0:wy1, wx0:wx1] == i)
        x[wy0:wy1, wx0:wx1] = inpaint(x[wy0:wy1, wx0:wx1], mine, avoid=win & ~mine, seed=i)
    return x


# ---------------------------------------------------------------- 后台任务

def _wide(r) -> bool:
    """横拍？算上用户补转的 90°。"""
    from . import orient
    wide = (r["width"] or 0) > (r["height"] or 0)
    return wide != bool(orient.get(r["raw"] or r["jpg"]) % 2)


def suggest(app, pid: str) -> list[list[int]]:
    """项目里像是一组全景的照片。条件很严（至少三张、同一方向、一直往同一边转），宁可漏掉不乱推荐。"""
    from .imageio import load_preview
    rec = app.projects.get(pid)
    ids = rec["shots"]
    if not ids:
        return []
    with app.cat.lock:
        rows = [dict(r) for r in app.cat.db.execute(
            f"SELECT id, shot_time AS time, focal, exposure, fnum, iso, width, height, jpg, raw FROM shots "
            f"WHERE id IN ({','.join(map(str, ids))}) ORDER BY shot_time, subsec, stem")]
    from .benshe import is_merged
    rows = [r for r in rows if not is_merged(r["jpg"] or r["raw"] or "")]     # 合成出来的那张不再算进去
    out = []
    for run in candidates(rows):
        frames = [r for r in rows if r["id"] in run]
        if len(frames) < 3 or len({_wide(r) for r in frames}) > 1:
            continue
        try:
            small = [np.asarray(load_preview(r["jpg"] or r["raw"], 640)) for r in frames[:4]]
        except Exception:
            continue
        if is_sweep(small):
            out.append(run)
    return out


def store_merged(app, pid: str, img: np.ndarray, prefix: str, first: dict, n: int, tag: str):
    """合成结果（sRGB 0..1 浮点）存成 16 位 TIFF 放进数据目录，拍摄信息抄第一张，加进项目并选上。返回 (id, 路径)。"""
    from contextlib import closing
    from .catalog import Catalog
    from .scan import scan
    folder = app.cfg.data / "merged"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{prefix}_{first['stem']}_{n}.tif"
    k = 2
    while path.exists():
        path = folder / f"{prefix}_{first['stem']}_{n}_{k}.tif"
        k += 1
    out = cv2.cvtColor(np.rint(np.clip(img, 0, 1) * 65535).astype(np.uint16), cv2.COLOR_RGB2BGR)
    # 不用 cv2.imwrite：Windows 上它写不了带中文的路径（中文用户名、第一张照片是中文文件名）
    ok, buf = cv2.imencode(".tif", out, [cv2.IMWRITE_TIFF_COMPRESSION, 5])
    if not ok:
        raise OSError(t("合成的照片写不进数据目录"))
    tmp = path.with_name(path.name + ".part")
    try:
        buf.tofile(tmp)
        tmp.replace(path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise OSError(t("合成的照片写不进数据目录"))
    cfg = app.cfg
    auto = bool(cfg.model and Path(cfg.model).is_file())
    with closing(Catalog(cfg.catalog)) as cat, cat.db:
        scan(cat, folder, "import", tag_of=lambda p: tag, log=lambda *a: None)
        sid = cat.db.execute("SELECT id FROM shots WHERE jpg=? OR raw=?", (str(path), str(path))).fetchone()[0]
        cat.db.execute("UPDATE shots SET shot_time=?, subsec=?, model=?, lens=?, focal=?, fnum=?, exposure=?, iso=? "
                       "WHERE id=?", (first["shot_time"], first["subsec"], first["model"], first["lens"],
                                     first["focal"], first["fnum"], first["exposure"], first["iso"], sid))
        cat.commit()
        if auto:
            from .embed import extract
            from .importer import _embedder
            extract(cat, _embedder(cfg), "s.id=?", (sid,), log=lambda *a: None)
    from .importer import _NO_MODEL
    app.add_to_project(pid, "s.id=?", (sid,), manual_notice="" if auto else _NO_MODEL)

    def select(rec):
        rec["selected"] = sorted({*rec.get("selected", []), sid})

    app.projects.update(pid, select)
    return sid, path


class PanoJob(Job):
    """读出几张照片 → 拼接 → 存成 16 位 TIFF → 放进项目并选上。原片不动。"""
    prefix, tag, max_frames = "pano", "panorama", MAX_FRAMES

    def limit(self):
        return t("全景要选 2 到 {n} 张照片", n=MAX_FRAMES)

    def check(self):
        pass

    def __init__(self, app, pid: str, ids, fill: bool = False):
        import time
        self.fill = bool(fill)
        from .i18n import source
        from .projects import require_shots
        from .server import job_app
        self.app = job_app(app)
        ids = list(dict.fromkeys(int(i) for i in ids))
        if not 2 <= len(ids) <= self.max_frames:
            raise ValueError(self.limit())
        require_shots(self.app.projects.get(pid), ids)
        with self.app.cat.lock:
            rows = {r["id"]: dict(r) for r in self.app.cat.db.execute(
                f"SELECT * FROM shots WHERE id IN ({','.join(map(str, ids))})")}
        self.rows = sorted(rows.values(), key=lambda r: (r["shot_time"] or "", r["subsec"] or "", r["stem"]))
        if len({_wide(r) for r in self.rows}) > 1:
            raise ValueError(t("横拍和竖拍的照片混在一起，没法拼。全景要用同一个方向拍的几张。"))
        self.check()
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

    def load(self) -> list:
        """每个机位一张线性图。"""
        from .benshe import decode_linear
        size = 6000 if len(self.rows) <= 5 else 4200        # 张数多时每张小一点，免得内存不够
        out = []
        for r in self.rows:
            out.append(decode_linear(r["raw"] or r["jpg"], size)[0])
            self.tick(done=self.state["done"] + 1)
        return out

    def _work(self):
        from .benshe import linear_to_srgb
        from .i18n import source
        try:
            n = len(self.rows)
            self.tick(stage=source("读取照片"))
            lin = self.load()
            units = len(lin)                      # HDR 全景：每个位置算一张
            # 几张一起缩到不过曝，高光细节留着，之后「本色」会自动把亮度调回来
            top = max(float(np.percentile(x.max(-1), 99.9)) for x in lin)
            k = np.float32(min(1.0, 1 / max(top, 1e-6)))
            imgs = [linear_to_srgb(np.clip(x * k, 0, 1)) for x in lin]
            del lin
            self.tick(stage=source("对齐和拼接"))
            pano, used = stitch(imgs, progress=lambda: self.tick(done=min(self.state["total"] - 1, self.state["done"] + 1)),
                                fill=self.fill)
            del imgs
            self.tick(stage=source("放进项目"))
            sid, path = store_merged(self.app, self.pid, pano, self.prefix, self.rows[0], n, self.tag)
            h, w = pano.shape[:2]
            self.state.update(stage=source("完成"), shot=sid, used=used, n=units, width=w, height=h, file=path.name,
                              done=self.state["total"])
        except Cancelled:
            raise
        except Exception as e:
            from . import feedback
            if not isinstance(e, StitchError):
                feedback.note(e, "panorama")
            self.state.update(stage=source("出错"), error=str(e))


class HdrPanoJob(PanoJob):
    """每个机位一组包围曝光：先各自合成 HDR，再拼全景（Lightroom 的「HDR 全景」）。"""
    prefix, tag, max_frames = "hdrpano", "hdr_panorama", 45

    def limit(self):
        return t("HDR 全景要选 4 到 {n} 张照片（每个位置一组包围曝光）", n=self.max_frames)

    def check(self):
        from .hdr import brackets
        rows = [dict(r, time=r["shot_time"]) for r in self.rows]
        self.groups = brackets(rows)
        if not self.groups:
            raise ValueError(t("分不出每个位置的包围曝光。每个位置要拍同样几档（比如 -2、0、+2），按顺序拍完一个位置再转下一个。"))

    def load(self) -> list:
        from .benshe import decode_linear
        from .hdr import _ev, align, fit, merge
        size = 4800 if len(self.groups) <= 4 else 3600
        out = []
        for g in self.groups:
            lin = [decode_linear(r["raw"] or r["jpg"], size)[0] for r in g]
            self.tick(done=self.state["done"] + len(g))
            evs = [_ev(r) for r in g]
            gains = [2 ** e for e in evs] if all(e is not None for e in evs) else None
            lin, keep = align(lin)
            hdr, _ = merge(lin, [gains[i] for i in keep] if gains else None)
            del lin
            out.append(fit(hdr))
        return out
