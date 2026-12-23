"""蒙版：组合规则、裁剪后对位、预览与导出一致、保存、同步和撤销。"""
import io

import numpy as np
from PIL import Image

from attune import geometry as G
from attune import masks as M
from attune.segment import Finder
from attune.server import _clean_ops
from test_api import _import, _server, _wait

FIND = Finder()


def _photo(W=900, H=600):
    """上半蓝天、下半绿地，中间一个红方块。"""
    x = np.zeros((H, W, 3), np.float32)
    x[: H // 2] = (0.45, 0.62, 0.9)
    x[H // 2:] = (0.2, 0.42, 0.15)
    x[H * 3 // 8: H * 5 // 8, W * 2 // 5: W * 3 // 5] = (0.8, 0.15, 0.1)
    return x


def _mask(*parts, ops=None, **kw):
    return M.clean([dict(id="a", parts=[dict(id=f"p{i}", **p) for i, p in enumerate(parts)],
                         ops=ops or {"exposure": -1.0}, **kw)], _clean_ops)[0]


def _alpha(*parts, x=None, **kw):
    return M.Picture(_photo() if x is None else x, FIND).alpha(_mask(*parts, **kw))


DOT = dict(kind="brush", strokes=[dict(r=0.05, h=1, f=1, p=[0.5, 0.5])])
SOFT = dict(kind="brush", strokes=[dict(r=0.1, h=0, f=1, p=[0.3, 0.5, 0.6, 0.5])])


def test_same_area_added_or_subtracted_leaves_no_ring():
    a = _alpha(SOFT)
    assert a.max() > 0.99 and 0.05 < a.mean() < 0.3
    assert _alpha(SOFT, dict(SOFT, mode="sub")).max() < 1e-3                 # 减自己：干干净净
    assert np.abs(_alpha(SOFT, dict(SOFT, invert=True)) - 1).max() < 1e-3    # 加上自己的反选：整张，没有缝
    assert np.abs(_alpha(SOFT, dict(kind="all", mode="int")) - a).max() < 1e-3
    assert np.abs(_alpha(dict(SOFT, mode="sub")) - (1 - a)).max() < 1e-3     # 先减：从整张照片开始


def test_order_and_hidden_parts():
    big = dict(kind="radial", cx=0.5, cy=0.5, rx=0.3, ry=0.3, soft=0.05)
    hole = _alpha(big, dict(DOT, mode="sub"))
    assert hole[300, 450] < 0.01 < 0.99 < hole[300, 560]
    again = _alpha(big, dict(DOT, mode="sub"), DOT)                         # 减掉以后又加回来
    assert again[300, 450] > 0.99
    assert np.abs(_alpha(big, dict(DOT, mode="sub", on=False)) - _alpha(big)).max() < 1e-3
    assert _alpha(dict(big, on=False)).max() == 0                           # 全部关掉 = 什么都不选
    assert np.abs(_alpha(big, invert=True) + _alpha(big) - 1).max() < 1e-3


def test_unavailable_part_never_selects_everything():
    problems = []
    pic = M.Picture(_photo(), FIND)
    assert pic.alpha(_mask(dict(kind="person")), problems).max() == 0
    assert problems and problems[0]["error"]
    assert pic.alpha(_mask(dict(kind="person"), invert=True)).max() == 0
    assert pic.alpha(_mask(DOT, dict(kind="person", mode="int"))).max() == 0
    assert np.abs(pic.alpha(_mask(DOT, dict(kind="person", mode="sub"))) - pic.alpha(_mask(DOT))).max() == 0


def test_brush_erase_flow_and_offscreen():
    st = dict(r=0.08, h=0.5, f=0.4, p=[0.5, 0.5])
    one, two = (_alpha(dict(kind="brush", strokes=[st] * n))[300, 450] for n in (1, 2))
    assert abs(one - 0.4) < 0.01 and abs(two - 0.64) < 0.01                 # 低流量越涂越浓
    assert _alpha(dict(kind="brush", strokes=[dict(st, f=1), dict(st, f=1, e=1)])).max() < 0.01
    edge = _alpha(dict(kind="brush", strokes=[dict(r=0.05, h=1, f=1, p=[-0.2, 0.5, 0.05, 0.5])]))
    assert edge[300, 0] > 0.99 and edge[300, 300] == 0


def test_ranges_sky_and_smart_select():
    x = _photo()
    green = _alpha(dict(kind="color", colors=[[0.2, 0.42, 0.15]], range=0.2))
    assert green[550, 100] > 0.95 and green[50, 100] < 0.05 and green[300, 450] < 0.05
    bright = _alpha(dict(kind="luma", lo=0.5, hi=1, soft=0.1))
    assert bright[50, 100] > 0.95 and bright[550, 100] < 0.05
    rng = np.random.default_rng(0)
    y = np.clip(x + rng.normal(0, 0.01, x.shape).astype(np.float32), 0, 1)
    y[300:] = np.clip(y[300:] + rng.normal(0, 0.09, y[300:].shape).astype(np.float32), 0, 1)
    sky = _alpha(dict(kind="sky"), x=y)
    assert sky[50, 100] > 0.95 and sky[550, 100] < 0.05
    box = _alpha(dict(kind="object", strokes=[dict(r=0.01, h=1, f=1, p=[0.45, 0.45, 0.55, 0.55])]), x=y)
    want = np.zeros(box.shape, bool)
    want[225:375, 360:540] = True
    got = box > 0.5
    assert (got & want).sum() / (got | want).sum() > 0.9                    # 随便一笔就选中整个方块


def test_selection_stays_on_the_scene_after_crop_and_resize():
    crop = G.clean(dict(x=0.2, y=0.25, w=0.55, h=0.5, angle=7))
    m = _mask(SOFT, dict(kind="linear", x0=0.2, y0=0.5, x1=0.8, y1=0.5, mode="int"), ops={"exposure": -1.5})
    x = _photo()
    whole = M.apply(x, [m], x, None, FIND)
    d = np.abs(M.apply(G.apply(x, crop), [m], x, crop, FIND) - G.apply(whole, crop))
    assert np.percentile(d, 99.8) < 0.03 and d.mean() < 1e-3            # 硬边上的几个像素：先转再调和先调再转本来就不同
    big = np.asarray(Image.fromarray(np.rint(x * 255).astype(np.uint8)).resize((3600, 2400), Image.Resampling.BICUBIC), np.float32) / 255
    a, b = (M.Picture(v, FIND).alpha(m) for v in (x, big))
    small = np.asarray(Image.fromarray(b).resize((900, 600), Image.Resampling.BOX))
    assert np.abs(a - small).max() < 0.03                                   # 大图导出和预览是同一个选区


def test_only_the_selected_area_changes_and_masks_stack():
    x = _photo()
    dark = _mask(dict(kind="radial", cx=0.3, cy=0.5, rx=0.2, ry=0.2, soft=0.2))
    warm = _mask(dict(kind="radial", cx=0.5, cy=0.5, rx=0.2, ry=0.2, soft=0.2), ops={"temp": 1.0})
    y = M.apply(x, [dark, warm], x, None, FIND)
    assert np.array_equal(y[:, 750:], x[:, 750:]) and x[0, 0, 0] == np.float32(0.45)
    only = M.apply(x, [warm], x, None, FIND)
    assert y[300, 360].sum() < only[300, 360].sum()                         # 重叠处两个都生效
    assert np.array_equal(M.apply(x, [dict(dark, on=False)], x, None, FIND), x)
    half = M.apply(x, [dict(dark, amount=0.5)], x, None, FIND)
    full = M.apply(x, [dark], x, None, FIND)
    assert np.abs((x + full) / 2 - half).max() < 2e-3


def test_clean_rejects_garbage():
    assert M.clean("x", _clean_ops) == [] and M.clean([1, {"parts": [{"kind": "?"}]}], _clean_ops)[0]["parts"] == []
    m = M.clean([dict(parts=[dict(kind="radial", rx=float("nan"), cy=99), dict(kind="brush", strokes=[dict(p=[1]), "a", dict(p=[0, 9], r=-3)])],
                      amount=7, ops={"exposure": 99, "evil": 1})], _clean_ops)[0]
    assert m["amount"] == 1 and m["ops"] == {"exposure": 2} and m["parts"][0]["rx"] == 0.2 and m["parts"][0]["cy"] == 2
    assert len(m["parts"][1]["strokes"]) == 1 and m["parts"][1]["strokes"][0]["p"] == [0, 1.5]
    huge = M.clean([dict(parts=[dict(kind="brush", strokes=[dict(p=[0.5] * 90000)] * 3)])], _clean_ops)[0]
    assert sum(len(s["p"]) for s in huge["parts"][0]["strokes"]) <= 2 * M.MAX_POINTS


def test_save_preview_sync_and_export():
    with _server() as (request, root):
        pid = _import(request, root)
        path = "/api/project?id=" + pid
        a, b = (s["id"] for s in request(path)["items"])
        masks = [dict(id="m1", ops={"exposure": -2.0}, parts=[dict(id="p", kind="linear", x0=0.35, y0=0.5, x1=0.65, y1=0.5)])]
        crop = dict(x=0.1, y=0.1, w=0.8, h=0.7, angle=3)
        assert request("/api/look/choose", dict(project=pid, version="v1", shot=a, style="黑金", masks=masks, crop=crop)) == {"ok": True}
        saved = request(path)["edits"][str(a)]
        assert saved["masks"][0]["parts"][0]["x1"] == 0.65
        token = request("/api/mask/draft", dict(masks=saved["masks"]))["token"]
        assert request("/api/mask/check", dict(shot=a, token=token))["parts"][0]["area"] > 0.3
        done = request("/api/recommend/apply", dict(project=pid, version="v1", ids=[a, b], style="港风", strength=1))
        assert request(path)["edits"][str(a)]["masks"] == saved["masks"]     # 换风格不丢蒙版
        request("/api/recommend/restore", dict(project=pid, version="v1", before=done["before"], logged=done["logged"]))
        assert request(path)["edits"][str(a)] == saved
        _wait(request, request("/api/sync", dict(project=pid, version="v1", src=a, targets=[b], masks=True))["job"])
        assert request(path)["edits"][str(b)]["masks"] == saved["masks"]
        for s in request(path)["items"]:
            request("/api/toggle", dict(project=pid, id=s["id"], on=True))
        dest = root / "out"
        _wait(request, request("/api/export", dict(project=pid, folder=str(dest), fmt="jpeg", xmp=False))["job"])
        im = np.asarray(Image.open(sorted(dest.rglob("photo0*.jpg"))[0]).convert("RGB"), np.float32)
        w = im.shape[1]
        assert im[:, : w // 6].mean() < 0.55 * im[:, -w // 6:].mean()        # 导出的照片真的只暗了左边
