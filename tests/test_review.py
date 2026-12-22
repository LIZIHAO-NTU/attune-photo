from attune.review import shoot_review


def _data():
    shots, picks, tech = [], [], {}
    for i in range(40):
        slow = i < 20
        shots.append(dict(id=i, shot_time=f"2026-12-21 {17 + i // 20}:{i % 20 * 2:02d}:00", focal=35.0,
                          fnum=1.8 if i % 2 else 2.8, exposure=1 / 15 if slow else 1 / 250))
        tech[i] = dict(motion=0.9 if (slow and i % 2 == 0) else 0.1)
        status = "reject" if i in (0, 2) else "pick" if i % 4 == 3 else "rest"
        picks.append(dict(id=i, group=i // 4, status=status,
                          reasons=["可能有抖动或运动模糊"] if status == "reject" else []))
    return shots, picks, tech


def test_review_sections():
    shots, picks, tech = _data()
    sel = [p["id"] for p in picks if p["status"] == "pick"]
    r = shoot_review(shots, picks, sel, tech, history_rate=0.11)
    text = "\n".join(l for s in r["sections"] for l in s["lines"])
    assert r["n"] == 40 and r["kept"] == 10
    assert "10 个场景" in text and "25%" in text and "更多" in text
    assert "抖动 2 张" in text
    assert "1/等效焦距" in text                   # 慢快门抖动明显更多 → 给出提示
    assert "35mm" in text and "等效 5" not in text
    assert "最后一张的有 10 个" in text
    for bad in ("美", "丑", "好看", "分数"):
        assert bad not in text                    # 不评判美丑


def test_review_empty_and_minimal():
    r = shoot_review([dict(id=1, shot_time=None, focal=None, fnum=None, exposure=None)],
                     [dict(id=1, group=0, status="pick", reasons=[])], [1], {})
    assert r["sections"][0]["lines"] and r["kept"] == 1


def test_review_counts_calendar_days():
    for end, expected in [
        ("2026-12-03 00:10:00", "跨 3 天"),
        ("2026-12-02 00:10:00", "跨 2 天"),
        ("2026-12-01 23:55:00", "共 0 小时 5 分钟"),
    ]:
        shots = [dict(id=1, shot_time="2026-12-01 23:50:00"), dict(id=2, shot_time=end)]
        report = shoot_review(shots, [], [], {})
        section = next(s for s in report["sections"] if s["title"] == "时间")
        assert expected in section["lines"][0]
