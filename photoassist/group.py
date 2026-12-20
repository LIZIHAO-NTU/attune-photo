"""把连拍和同一场景的照片分组。分组只看时间和画面相似度，不看「好坏」。"""
from __future__ import annotations

from datetime import datetime

import numpy as np


def _ts(t: str) -> float:
    try:
        return datetime.strptime(t[:19], "%Y-%m-%d %H:%M:%S").timestamp()
    except (TypeError, ValueError):
        return float("nan")


def scene_groups(times: list[str], E: np.ndarray, gap: float = 45.0, sim: float = 0.80) -> np.ndarray:
    """按时间顺序扫描：和上一张间隔不超过 gap 秒、并且和当前组的平均画面足够相似，就并进同一组。

    输入需已按拍摄时间排序；返回每张照片的组号。
    """
    n = len(times)
    gid = np.zeros(n, dtype=np.int64)
    if n == 0:
        return gid
    t = np.array([_ts(x) for x in times])
    g = 0
    centroid = E[0].copy()
    count = 1
    for i in range(1, n):
        dt = t[i] - t[i - 1]
        c = centroid / max(np.linalg.norm(centroid), 1e-6)
        same = (not np.isnan(dt)) and dt <= gap and float(E[i] @ c) >= sim
        if same:
            centroid += E[i]
            count += 1
        else:
            g += 1
            centroid = E[i].copy()
            count = 1
        gid[i] = g
    return gid
