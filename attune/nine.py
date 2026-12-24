"""九图 / 组图：从一组照片里挑出既多样、又像同一组的几张，可选统一色调，再给几条配文建议。

- 挑图：在你已选（或推荐）的照片里，按「你的偏好分数」从高到低挑，同时惩罚和已挑照片太像的（MMR），
  同一个连拍组最多一张。
- 统一色调（可选）：把每张的亮度和冷暖往这一组的中间值拉近一部分，不是一刀切成一样。
- 配文（模板 + 拍摄信息，完全离线，不用 API key）：只用拍摄时间和画面的整体色调，**不读位置**。
  文案比较朴素，是保底方案；以后在支持的设备上会优先用系统自带的端侧 AI。
"""
from __future__ import annotations

import cv2
import numpy as np
from PIL import Image

from .i18n import language, month_name, source, t
from .compose import saliency
from .imageio import parse_shot_time
from .jobs import Cancelled, Job


def _similarity_stats(En: np.ndarray) -> tuple[float, float]:
    """分块累计上三角的和与平方和，每对不同照片只计一次。"""
    size = len(En)
    step = 512
    total = squares = 0.0
    for i in range(0, size, step):
        for j in range(i, size, step):
            block = En[i:i + step] @ En[j:j + step].T
            if i == j:
                block = np.triu(block, 1)
            total += float(block.sum(dtype=np.float64))
            squares += float(np.einsum("ij,ij->", block, block, dtype=np.float64))
    count = size * (size - 1) // 2
    mean = total / count
    return mean, max(0.0, squares / count - mean ** 2) ** 0.5 + 1e-6


def select(ids: list[int], E: np.ndarray, scores: np.ndarray, groups: list[int], n: int = 9,
           diversity: float = 0.5, dup: float = 0.92) -> list[int]:
    """MMR：分数高、又和已挑的不太像。返回挑中的 id（按挑选顺序）。"""
    if n <= 0:
        return []
    if len(ids) <= n:
        return list(ids)
    En = E / (np.linalg.norm(E, axis=1, keepdims=True) + 1e-9)
    mu, sd = _similarity_stats(En)       # 相似度按这一批照片自己的分布标准化
    s = (scores - scores.mean()) / (scores.std() + 1e-9)
    chosen, used_groups, strict = [], set(), True
    max_sim = np.full(len(ids), -np.inf)
    while len(chosen) < n:
        best, bv = None, -1e9
        for i in range(len(ids)):
            if i in chosen or (strict and groups[i] in used_groups):
                continue
            sim = max_sim[i] if chosen else mu
            if strict and sim > max(dup, mu + 2.5 * sd):  # 几乎一样的画面（不同组也算）
                continue
            v = s[i] - diversity * 2 * max(0.0, (sim - mu) / sd)
            if v > bv:
                best, bv = i, v
        if best is None:              # 不够挑：放开「每组一张」和「不要重复画面」
            if not strict:
                break
            strict = False
            continue
        chosen.append(best)
        used_groups.add(groups[best])
        np.maximum(max_sim, En @ En[best], out=max_sim)
    return [ids[i] for i in chosen]


def tone(x: np.ndarray) -> np.ndarray:
    """一张图的整体色调：Lab 的 L、a、b 均值（x 是 0–1 的 RGB）。"""
    lab = cv2.cvtColor(x.astype(np.float32), cv2.COLOR_RGB2Lab)
    return lab.reshape(-1, 3).mean(0)


def unify_deltas(tones: list[np.ndarray], amount: float = 0.6, limit=(10.0, 6.0, 6.0)) -> list[np.ndarray]:
    """每张要往这一组中位数拉近多少（L、a、b）。用小图算，导出大图时直接套用。"""
    T = np.array(tones)
    med = np.median(T, 0)
    return [np.clip((med - t) * amount, -np.array(limit), np.array(limit)) for t in T]


def apply_delta(x: np.ndarray, d: np.ndarray) -> np.ndarray:
    lab = cv2.cvtColor(x.astype(np.float32), cv2.COLOR_RGB2Lab)
    lab[..., 0] = np.clip(lab[..., 0] + d[0] * np.clip(1 - np.abs(lab[..., 0] - 50) / 60, 0, 1), 0, 100)  # 中间调动得多，黑白位基本不动
    lab[..., 1] += d[1]
    lab[..., 2] += d[2]
    return np.clip(cv2.cvtColor(lab, cv2.COLOR_Lab2RGB), 0, 1)


def unify(images: list[np.ndarray], amount: float = 0.6) -> list[np.ndarray]:
    """把每张的亮度、冷暖往这一组的中位数拉近 amount（0–1），每项变化有上限，避免把夜景拉成白天。"""
    return [apply_delta(x, d) for x, d in zip(images, unify_deltas([tone(x) for x in images], amount))]


def square(x: np.ndarray) -> np.ndarray:
    """以画面主体为中心裁成正方形（九宫格缩略图用）。"""
    h, w = x.shape[:2]
    k = min(h, w)
    im = Image.fromarray(np.rint(x * 255).astype(np.uint8))
    sal = saliency(im, 128)
    ys, xs = np.mgrid[0:sal.shape[0], 0:sal.shape[1]]
    cy, cx = (sal * ys).sum() / sal.shape[0] * h, (sal * xs).sum() / sal.shape[1] * w
    y0 = int(np.clip(cy - k / 2, 0, h - k))
    x0 = int(np.clip(cx - k / 2, 0, w - k))
    return x[y0:y0 + k, x0:x0 + k]


def arrange(ids: list[int], scores: dict, tones: dict) -> list[int]:
    """排版：分数最高的放正中间，其余按冷暖从左上到右下渐变，看起来更顺。"""
    if len(ids) != 9:
        return sorted(ids, key=lambda i: tones[i][2])
    top = max(ids, key=lambda i: scores[i])
    rest = sorted((i for i in ids if i != top), key=lambda i: tones[i][2])
    return rest[:4] + [top] + rest[4:]


def grid(images: list[np.ndarray], cell: int = 360, gap: int = 6) -> Image.Image:
    cols = 3 if len(images) >= 5 else max(1, len(images))
    rows = -(-len(images) // cols)
    G = Image.new("RGB", (cols * cell + (cols - 1) * gap, rows * cell + (rows - 1) * gap), (255, 255, 255))
    for k, x in enumerate(images):
        sq = Image.fromarray(np.rint(square(x) * 255).astype(np.uint8)).resize((cell, cell), Image.LANCZOS)
        G.paste(sq, ((k % cols) * (cell + gap), (k // cols) * (cell + gap)))
    return G


# ---------------------------------------------------------------- 后台任务

class NineJob(Job):
    """在一个项目里挑九图、渲染预览（后台线程）。结果：ids（排好版的顺序）、deltas、配文、预览图。"""

    def __init__(self, app, pid: str, n: int = 9, unify_tone: bool = True, style: str = "本色",
                 strength: float = 1.0):
        from . import color_learn
        from .server import job_app
        self.app, self.pid, self.n = job_app(app), pid, max(1, min(int(n), 9))
        self.profile_name = self.app.profile.name
        self.base = color_learn.stamp(self.app.profile, self.app.active_slot())       # 预览用的是哪一份「本色」偏好
        self.unify_tone, self.style, self.strength = unify_tone, style, float(strength)
        self.state = dict(stage=source("挑选"), done=0, total=self.n, error=None)
        self.preview: bytes | None = None
        super().__init__()

    def _run(self):
        import io
        try:
            app = self.app
            rec = app.projects.get(self.pid)
            picks = {p["id"]: p for p in rec.get("picks", [])}
            sel = rec.get("selected", [])
            pool = sel if len(sel) >= self.n else list(dict.fromkeys(
                sel + [i for i, p in picks.items() if p["status"] in ("pick", "near")]))
            if not pool:
                raise ValueError(t("这个项目里还没有选中的照片"))
            pool = [i for i in pool if not app.missing(i)]      # 原片不在的渲染不了，也导不出来；选片页已经提示过
            if not pool:
                raise ValueError(t("原片找不到了（移动硬盘没插上，或者文件被移走了）"))
            with app.cat.lock:
                meta = {r["id"]: r for r in app.cat.shots(f"id IN ({','.join(map(str, pool))})")}
                if len(pool) > self.n:
                    if not rec.get("auto_cull", True):
                        raise ValueError(t("这个项目没有画面分析数据，请手动选出最多 {n} 张照片再生成组图", n=self.n))
                    E, _ = app.cat.features(pool)
            ids = pool
            if len(pool) > self.n:
                scores = np.array([picks.get(i, {}).get("score", 0.0) for i in pool], float)
                groups = [picks.get(i, {}).get("group", -1 - k) for k, i in enumerate(pool)]
                ids = select(pool, E, scores, groups, self.n)
            self.tick(stage=source("渲染"), total=len(ids))
            imgs = {}
            for k, sid in enumerate(ids):
                imgs[sid] = app.denoised(sid, 900, app.split(sid, None)[0])
                self.tick(done=k + 1)
            tones = {i: tone(imgs[i]) for i in ids}
            deltas = dict(zip(ids, unify_deltas([tones[i] for i in ids]))) if self.unify_tone else \
                {i: np.zeros(3) for i in ids}
            order = arrange(ids, {i: picks.get(i, {}).get("score", 0.0) for i in ids}, tones)
            styled = self.style and self.style != "本色"
            shown = []
            for i in order:
                x = apply_delta(imgs[i], deltas[i]) if self.unify_tone else imgs[i]
                shown.append(app.with_style(i, x, app.find_style(self.style, i), self.strength, imgs[i], None) if styled else x)
            buf = io.BytesIO()
            grid(shown).save(buf, "JPEG", quality=88)
            self.preview = buf.getvalue()
            self.state.update(stage=source("完成"), ids=order, deltas={str(i): [float(v) for v in deltas[i]] for i in order},
                              captions=captions([meta[i]["shot_time"] or "" for i in order],
                                                [tone(x) for x in shown], len(order)))
        except Cancelled:
            self.state.update(stage=source("已取消"))
        except Exception as e:
            from . import feedback
            feedback.note(e, "nine")
            self.state.update(stage=source("出错"), error=str(e))


# ---------------------------------------------------------------- 配文（模板）

_MONTH = "一二三四五六七八九十"


def _month(m: int) -> str:
    if language.get() == "en":
        return month_name(m)
    return ("十" + _MONTH[m - 11] if m > 10 else _MONTH[m - 1] if m < 10 else "十") + "月"


def _period(hours: list[int]) -> str:
    h = int(np.median(hours))
    return (t("清晨") if 5 <= h < 8 else t("上午") if h < 11 else t("正午") if h < 14 else t("午后") if h < 17
            else t("傍晚") if h < 19 else t("夜晚")) if 5 <= h < 24 else t("深夜")


def captions(times: list[str], tones: list[np.ndarray], n_photos: int) -> list[str]:
    """几条朴素的配文建议。只用拍摄时间和整体色调。"""
    ts = [parsed for t in times if (parsed := parse_shot_time(t)) is not None]
    T = np.array(tones)
    L, b = float(np.median(T[:, 0])), float(np.median(T[:, 2]))
    mood = "暗调" if L < 35 else "明亮" if L > 65 else ""
    temp = "暖" if b > 12 else "冷" if b < -2 else ""
    out = []
    if ts:
        per = _period([t.hour for t in ts])
        mon = _month(int(np.median([t.month for t in ts])))
        days = len({t.date() for t in ts})
        out.append(t("{mon}的{per}。", mon=mon, per=per))
        out.append(t("把{per}的光留下来。", per=per) if 5 <= int(np.median([t.hour for t in ts])) < 19 else t("城市在夜里慢慢亮起来。"))
        if days > 1:
            out.append(t("{days} 天，{n_photos} 张，都是想记住的。", days=days, n_photos=n_photos))
        else:
            out.append(t("{n} 月 {m} 日，随手记下的 {n_photos} 个画面。", n=month_name(ts[0].month), m=ts[0].day, n_photos=n_photos))
    if temp == "暖":
        out.append(t("暖色调的一天。"))
    elif temp == "冷":
        out.append(t("偏冷的空气，安静的颜色。"))
    if mood == "暗调":
        out.append(t("留一点暗，留一点故事。"))
    elif mood == "明亮":
        out.append(t("今天的光刚刚好。"))
    return out[:5] or [t("记录一下。")]
