"""从「原片 → 成片」推断你当时怎么裁切的（含旋转校正），作为真实的构图偏好样本。

用 ORB 特征点 + 相似变换（缩放、旋转、平移）把成片对齐到原片，得到成片在原片里的裁切框。
"""
from __future__ import annotations

import json
import random

import cv2
import numpy as np

from .catalog import Catalog
from .compose import Crop, crop_features, horizon, saliency
from .imageio import load_preview

_orb = None


def estimate_crop(card, final, size=900):
    """返回 (Crop 相对原片, 旋转角度, 内点数)；失败返回 None。"""
    global _orb
    _orb = _orb or cv2.ORB_create(3000)
    a = cv2.cvtColor(np.asarray(card), cv2.COLOR_RGB2GRAY)
    b = cv2.cvtColor(np.asarray(final), cv2.COLOR_RGB2GRAY)
    ka, da = _orb.detectAndCompute(a, None)
    kb, db = _orb.detectAndCompute(b, None)
    if da is None or db is None or len(ka) < 30 or len(kb) < 30:
        return None
    m = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True).match(db, da)
    if len(m) < 30:
        return None
    src = np.float32([kb[x.queryIdx].pt for x in m])
    dst = np.float32([ka[x.trainIdx].pt for x in m])
    M, inl = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=3)
    if M is None or inl.sum() < 25:
        return None
    hb, wb = b.shape
    corners = np.float32([[0, 0], [wb, 0], [wb, hb], [0, hb]])
    pts = corners @ M[:, :2].T + M[:, 2]
    ang = float(np.degrees(np.arctan2(M[1, 0], M[0, 0])))
    if abs(ang) > 10:            # 校正水平一般只有几度；角度很大多半是重复图案配错了
        return None
    ha, wa = a.shape
    x0, y0 = pts.min(0)
    x1, y1 = pts.max(0)
    # 旋转后的外接框（小角度时近似）
    c = Crop(float(x0 / wa), float(y0 / ha), float((x1 - x0) / wa), float((y1 - y0) / ha))
    if c.w <= 0.1 or c.h <= 0.1 or c.x < -0.05 or c.y < -0.05 or c.x + c.w > 1.05 or c.y + c.h > 1.05:
        return None
    ar_box = (c.w * wa) / (c.h * ha)
    if abs(np.log(ar_box / (wb / hb))) > 0.08 + abs(np.radians(ang)):   # 裁切框比例要和成片一致
        return None
    return c, ang, int(inl.sum())


def run(cat: Catalog, cfg, n=400, seed=0, log=print):
    rows = cat.db.execute(
        "SELECT f.jpg AS final, f.id AS fid, coalesce(c.raw, c.jpg) AS card, c.id AS cid FROM pairs p "
        "JOIN shots f ON f.id=p.final_id JOIN shots c ON c.id=p.card_id").fetchall()
    random.Random(seed).shuffle(rows)
    out = []
    for r in rows[:n]:
        try:
            ci = load_preview(r["card"], 900)
            fi = load_preview(r["final"], 900)
            est = estimate_crop(ci, fi)
            if est is None:
                out.append(dict(card=r["cid"], ok=False))
                continue
            c, ang, inl = est
            sal = saliency(ci)
            hz = horizon(ci)
            full = crop_features(sal, Crop(0, 0, 1, 1), hz)
            mine = crop_features(sal, Crop(max(c.x, 0), max(c.y, 0), min(c.w, 1), min(c.h, 1)), hz)
            out.append(dict(card=r["cid"], final=r["fid"], ok=True, crop=c.__dict__, angle=ang, inliers=inl,
                            area=c.w * c.h, full=full, mine=mine))
        except Exception as e:
            out.append(dict(card=r["cid"], ok=False, err=str(e)))
        if len(out) % 50 == 0:
            log(f"  {len(out)}/{n}")
    ok = [o for o in out if o["ok"]]
    cropped = [o for o in ok if o["area"] < 0.95 or abs(o["angle"]) > 0.3]
    summ = dict(n=len(out), aligned=len(ok), cropped=len(cropped),
                straightened=sum(abs(o["angle"]) > 0.3 for o in ok),
                median_area_when_cropped=float(np.median([o["area"] for o in cropped])) if cropped else None)
    if cropped:
        for k in ("tight", "center", "thirds", "low_hz"):
            d = [o["mine"][k] - o["full"][k] for o in cropped]
            summ[f"Δ{k}"] = float(np.median(d))
            summ[f"Δ{k}_pos_share"] = float(np.mean(np.array(d) > 0))
    log(json.dumps(summ, ensure_ascii=False, indent=1))
    with open(cfg.reports / "crop_habits.json", "w", encoding="utf-8") as f:
        json.dump(dict(summary=summ, samples=out), f, ensure_ascii=False)
    return summ
