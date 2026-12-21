from attune import mask_pref as MP
from test_api import _import, _server


def _sky(ops, invert=False):
    return dict(id="m", invert=invert, ops=ops, parts=[dict(id="p", kind="sky", mode="add", on=True)])


def test_summary_keeps_only_recognised_masks_with_sliders():
    masks = [_sky({"exposure": -0.4}), _sky({}), dict(ops={"exposure": 1}, parts=[dict(kind="brush")]),
             _sky({"exposure": 0.3}, invert=True)]
    assert MP.summary(masks) == [dict(k="sky", inv=0, ops={"exposure": -0.4}), dict(k="sky", inv=1, ops={"exposure": 0.3})]


def test_suggest_needs_three_photos_and_ignores_one_offs():
    ev = [dict(kind="style_choice", shot=i, masks=[dict(k="sky", inv=0, ops=dict(exposure=-0.3 - 0.05 * i, **({"dehaze": 0.5} if i == 1 else {})))])
          for i in range(1, 4)]
    s = MP.suggest(MP.choices(ev))
    assert s["sky"]["n"] == 3 and s["sky"]["ops"] == {"exposure": -0.4}          # 只调过一次的去雾不算
    assert MP.suggest(MP.choices(ev[:2])) == {}
    ev.append(dict(kind="style_choice", shot=3, tweak={}))                         # 后来把蒙版删了
    assert MP.suggest(MP.choices(ev)) == {}


def test_saving_edits_teaches_the_sky_hint():
    with _server() as (request, root):
        pid = _import(request, root)
        ids = [i["id"] for i in request("/api/project?id=" + pid)["items"]]
        for k in range(3):
            sid = ids[k % len(ids)] if k < len(ids) else ids[0]
            request("/api/look/choose", dict(project=pid, shot=sid, style="本色", strength=1, tweak={},
                                             masks=[_sky({"exposure": -0.5})]))
        # 只有两张照片：同一张存两次只算一张
        assert request("/api/mask_hint") == {}
        app_events = root / "profiles"
        assert any("sky" in p.read_text(encoding="utf-8") for p in app_events.rglob("events.jsonl"))
