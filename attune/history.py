"""从历史数据里得到「你会留哪张」的标签。

原片（存储卡备份）里的某一张，如果出现在成片库里，就是「留下」。
只有「整理过」的日子才参与标签：那天至少有一张原片进了成片库。
没整理过的日子（比如刚拍完还没修）里的照片不当作「淘汰」。
"""
from __future__ import annotations

from collections import defaultdict

import numpy as np

from .catalog import Catalog


def _norm_model(m):
    return (m or "").upper().replace("NIKON", "").strip()


def pair(cat: Catalog, log=print) -> dict:
    cards = cat.shots("source='card' AND shot_time IS NOT NULL")
    finals = cat.shots("source='final' AND shot_time IS NOT NULL")
    by_sec = defaultdict(list)
    for r in cards:
        by_sec[r["shot_time"]].append(r)
    by_stem_day = defaultdict(list)
    for r in cards:
        by_stem_day[(r["stem"].upper(), r["shot_time"][:10])].append(r)

    have_feat = {r[0] for r in cat.db.execute("SELECT id FROM features WHERE length(emb) > 2")}
    out, stats = [], defaultdict(int)
    for f in finals:
        cands = [c for c in by_sec.get(f["shot_time"], []) if _norm_model(c["model"]) == _norm_model(f["model"])]
        method = "time"
        if f["subsec"] and len(cands) > 1:
            exact = [c for c in cands if c["subsec"] == f["subsec"]]
            if exact:
                cands, method = exact, "time+subsec"
        if not cands:
            cands, method = by_stem_day.get((f["stem"].upper()[:8], f["shot_time"][:10]), []), "stem+day"
        if not cands:
            stats["unmatched"] += 1
            continue
        best, cos = cands[0], None
        if f["id"] in have_feat:
            ids = [c["id"] for c in cands if c["id"] in have_feat]
            if ids:
                E, _, _ = cat.features([f["id"], *ids])
                sims = E[1:] @ E[0]
                k = int(np.argmax(sims))
                best, cos = next(c for c in cands if c["id"] == ids[k]), float(sims[k])
                if len(cands) > 1:
                    method += "+emb"
        stats[method] += 1
        out.append((f["id"], best["id"], method, cos))
    cat.db.execute("DELETE FROM pairs")
    cat.db.executemany("INSERT OR REPLACE INTO pairs VALUES (?,?,?,?)", out)
    cat.commit()
    stats["finals"] = len(finals)
    stats["paired_cards"] = len({o[1] for o in out})
    log("pair:", dict(stats))
    return dict(stats)


def labels(cat: Catalog) -> list[dict]:
    """返回已整理日子里每张原片的标签行。"""
    kept = {r[0] for r in cat.db.execute("SELECT card_id FROM pairs")}
    cards = cat.shots("source='card' AND shot_time IS NOT NULL")
    curated_days = {r["shot_time"][:10] for r in cards if r["id"] in kept}
    rows = []
    for r in cards:
        day = r["shot_time"][:10]
        if day not in curated_days:
            continue
        rows.append(dict(id=r["id"], day=day, time=r["shot_time"], subsec=r["subsec"] or "", tag=r["tag"],
                         kept=int(r["id"] in kept), edited=int(bool(r["xmp"] or r["acr"])),
                         focal=r["focal"], fnum=r["fnum"], exposure=r["exposure"], iso=r["iso"],
                         stem=r["stem"], path=r["jpg"] or r["raw"]))
    return rows
