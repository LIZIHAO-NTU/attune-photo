"""品味报告：用你自己的历史数据，说清楚「你通常会留下什么样的照片」。

报告和配图只写到本地数据目录，不进代码仓库。
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime

import numpy as np
from PIL import Image, ImageDraw

from .catalog import Catalog
from .evaluate import load_dataset
from .imageio import load_preview


def _rate_table(vals, y, edges, labels):
    rows = []
    for lo, hi, lab in zip(edges[:-1], edges[1:], labels):
        m = (vals >= lo) & (vals < hi)
        if m.sum() >= 30:
            rows.append((lab, int(m.sum()), float(y[m].mean())))
    return rows


def _fmt(rows, base):
    out = ["| 区间 | 照片数 | 留片率 | 相对平均 |", "|---|---|---|---|"]
    for lab, n, r in rows:
        out.append(f"| {lab} | {n} | {r:.1%} | {r / base:.2f}× |")
    return "\n".join(out)


def _sheet(paths, out, title, cols=6, w=300):
    ims = []
    for p in paths:
        try:
            ims.append(load_preview(p, w))
        except Exception:
            pass
    if not ims:
        return None
    h = w * 2 // 3
    rows = (len(ims) + cols - 1) // cols
    canvas = Image.new("RGB", (cols * w, rows * h + 36), "#151515")
    d = ImageDraw.Draw(canvas)
    d.text((10, 8), title, fill="white", font_size=20)
    for i, im in enumerate(ims):
        im.thumbnail((w - 6, h - 6))
        x, y = i % cols * w, 36 + i // cols * h
        canvas.paste(im, (x + (w - im.width) // 2, y + (h - im.height) // 2))
    canvas.save(out, quality=88)
    return out.name


def taste_report(cat: Catalog, cfg, log=print):
    rows, parts, y, gid = load_dataset(cat)
    out_dir = cfg.reports
    base = float(y.mean())
    tech = cat.features([r["id"] for r in rows])[2]
    tech = [json.loads(t) for t in tech]
    md = ["# 品味报告（基于你自己的历史选片）", "",
          f"> 生成时间：{datetime.now():%Y-%m-%d %H:%M}。这份报告只描述「你过去留下了什么」，不评判照片好坏。", "",
          "## 1. 数据概况", "",
          f"- 整理过的拍摄日：{len(set(r['day'] for r in rows))} 天（那天至少有一张原片进了成片库）",
          f"- 这些天里的原片：{len(rows)} 张，最后留下 {int(y.sum())} 张，**留片率 {base:.1%}**",
          f"- 自动分出的场景组：{len(np.unique(gid))} 组", ""]

    # 每组留几张
    per = defaultdict(lambda: [0, 0])
    for g, k in zip(gid, y):
        per[g][0] += 1
        per[g][1] += k
    multi = [v for v in per.values() if v[0] >= 3]
    kept_groups = [v for v in multi if v[1] > 0]
    md += ["## 2. 你怎么从一组相似照片里选", "",
           f"- 3 张以上的场景组共 {len(multi)} 组，其中 {len(kept_groups)} 组（{len(kept_groups) / max(len(multi), 1):.0%}）至少留了一张。",
           f"- 有留片的组里，平均每组留 {np.mean([v[1] for v in kept_groups]):.2f} 张，"
           f"只留 1 张的组占 {np.mean([v[1] == 1 for v in kept_groups]):.0%}。", ""]

    # 拍摄参数
    focal = np.array([r["focal"] or np.nan for r in rows], float)
    md += ["## 3. 拍摄参数和留片率", "", "### 焦距（等效前的实际焦距）", "",
           _fmt(_rate_table(focal, y, [0, 20, 30, 40, 60, 100, 200, 1000],
                            ["<20mm", "20–30", "30–40", "40–60", "60–100", "100–200", "200mm+"]), base), ""]
    iso = np.array([r["iso"] or np.nan for r in rows], float)
    md += ["### ISO", "", _fmt(_rate_table(iso, y, [0, 200, 800, 3200, 12800, 1e9],
                                           ["≤200", "200–800", "800–3200", "3200–12800", "12800+"]), base), ""]
    hour = np.array([int(r["time"][11:13]) for r in rows], float)
    md += ["### 拍摄时段", "", _fmt(_rate_table(hour, y, [0, 6, 9, 12, 16, 18, 20, 24],
                                             ["0–6 点", "6–9 点", "9–12 点", "12–16 点", "16–18 点", "18–20 点", "20–24 点"]), base), ""]

    # 技术指标
    def col(k):
        return np.array([t.get(k, np.nan) for t in tech], float)
    md += ["## 4. 技术指标：留下的和淘汰的有什么不同", "",
           "| 指标 | 留下的（中位数） | 淘汰的（中位数） | 说明 |", "|---|---|---|---|"]
    notes = dict(sharp_peak="最清晰区域的锐度", motion="抖动 / 运动模糊倾向（越大越可能糊）", clip_hi="过曝像素比例",
                 clip_lo="死黑像素比例", luma="平均亮度", contrast="明暗跨度", noise="噪点", sat="平均饱和度")
    for k, note in notes.items():
        v = col(k)
        md.append(f"| {k} | {np.nanmedian(v[y == 1]):.4g} | {np.nanmedian(v[y == 0]):.4g} | {note} |")
    md.append("")
    sp = col("sharp_peak")
    # 组内相对：留下的是不是组里最清晰的
    rank_sharp = []
    for g in np.unique(gid):
        m = np.flatnonzero(gid == g)
        if len(m) >= 2 and 0 < y[m].sum() < len(m):
            order = m[np.argsort(-sp[m])]
            rank_sharp.append(float(y[order[0]]))
    md += [f"- 在有取舍的组里，**组内最清晰的那张被你留下的比例是 {np.mean(rank_sharp):.0%}**"
           f"（共 {len(rank_sharp)} 组）。清晰度很重要，但不是全部：剩下的取舍主要看构图和瞬间。", ""]

    # 评测结果
    ev = out_dir / "evaluate.json"
    if ev.exists():
        e = json.loads(ev.read_text("utf-8"))
        md += ["## 5. 选片模型在你的历史数据上的表现", "",
               "按存储卡留一法评测：用其他卡学到的偏好，去给这张卡排序。", "",
               "| 方法 | 每天看前多少能覆盖 95% 留片 | 覆盖 80% | 组内第一命中率 | 组内随机基线 | AUC |", "|---|---|---|---|---|---|"]
        for name, s in e["summary"].items():
            md.append(f"| {name} | {s['每天看前X%覆盖95%']:.0%} | {s['每天看前X%覆盖80%']:.0%} | "
                      f"{s['组内第一命中']:.0%} | {s['组内随机基线']:.0%} | {s['AUC']:.3f} |")
        md.append("")
    lc = out_dir / "learning_curve.json"
    if lc.exists():
        c = json.loads(lc.read_text("utf-8"))
        md += ["## 6. 模拟新用户：回答几道「这组里你选哪张」就能学到多少", "",
               f"测试卡：{c['test_card']}", "", "| 回答题数 | 组内第一命中率 |", "|---|---|"]
        for k, v in c["curve"].items():
            md.append(f"| {k} | {v:.0%} |")
        md.append("")

    # 样张：被你留下、但通用先验分很低的照片（说明你的口味和「大众审美」不同的地方）
    prior = parts["P"][:, 0]
    idx_kept = np.flatnonzero(y == 1)
    low = idx_kept[np.argsort(prior[idx_kept])[:12]]
    idx_rej = np.flatnonzero(y == 0)
    high = idx_rej[np.argsort(-prior[idx_rej])[:12]]
    a = _sheet([rows[i]["path"] for i in low], out_dir / "taste_kept_low_prior.jpg", "你留下了，但通用模型打分很低")
    b = _sheet([rows[i]["path"] for i in high], out_dir / "taste_rejected_high_prior.jpg", "你没留，但通用模型打分很高")
    md += ["## 7. 你的口味和「通用审美模型」不一样的地方", "",
           "这两组样张说明了为什么不能用一个统一的美学分替你选片。", ""]
    if a:
        md.append(f"![]({a})")
    if b:
        md.append(f"![]({b})")
    p = out_dir / "品味报告.md"
    p.write_text("\n".join(md), "utf-8")
    log(f"saved {p}")
    return p
