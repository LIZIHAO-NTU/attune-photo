import io

from PIL import Image

from attune import orient
from test_api import _import, _server


def test_points_turn_with_the_photo():
    e = dict(style="本色", crop=dict(x=0.1, y=0.2, w=0.5, h=0.3, angle=0),
             heal=[dict(id="h", p=[0.2, 0.1], r=0.02, dx=0.05, dy=0)],
             masks=[dict(id="m", parts=[dict(kind="linear", x0=0.0, y0=0.0, x1=1.0, y1=0.0),
                                        dict(kind="radial", cx=0.25, cy=0.5, rx=0.2, ry=0.1, angle=10),
                                        dict(kind="brush", strokes=[dict(p=[0.1, 0.9, 0.2, 0.9], r=0.03)])])])
    r = orient.turn_edit(e, 1)                                   # 顺时针 90°：左上角到右上角
    lin, rad, br = r["masks"][0]["parts"]
    assert (lin["x0"], lin["y0"], lin["x1"], lin["y1"]) == (1, 0.0, 1, 1.0)
    assert (rad["cx"], rad["cy"], rad["angle"]) == (0.5, 0.25, 100)
    assert br["strokes"][0]["p"] == [0.1, 0.1, 0.1, 0.2]
    assert r["heal"] == [dict(id="h", p=[0.9, 0.2], r=0.02)]     # 来源偏移清掉，重新找
    c = r["crop"]
    assert (round(c["x"], 5), c["y"], c["w"], c["h"]) == (0.5, 0.1, 0.3, 0.5)
    back = orient.turn_edit(orient.turn_edit(orient.turn_edit(r, 1), 1), 1)
    assert back["crop"] == e["crop"] and back["masks"][0]["parts"][0]["x1"] == 1.0
    # 拉直、透视过的也一样：先裁再转，和先转再裁，画面相同
    import cv2
    import numpy as np
    from attune import geometry
    big = cv2.resize(np.random.default_rng(0).random((12, 18, 3)).astype(np.float32), (300, 200), interpolation=cv2.INTER_LINEAR)
    for c in (dict(x=.2, y=.25, w=.5, h=.4, angle=4), dict(x=.2, y=.25, w=.5, h=.4, angle=4, pv=12, ph=-5)):
        for q in (1, 2, 3):
            a = np.rot90(geometry.apply(big, c), -q)
            b = geometry.apply(np.ascontiguousarray(np.rot90(big, -q)), orient.turn_edit(dict(crop=c), q)["crop"])
            assert a.shape == b.shape and np.abs(a - b).max() < 0.02


def test_rotate_turns_thumbnails_and_is_remembered():
    with _server() as (request, root):
        pid = _import(request, root)
        sid = request("/api/project?id=" + pid)["items"][0]["id"]
        size = lambda: Image.open(io.BytesIO(request(f"/thumb/{sid}?s=200", mime="image/jpeg"))).size
        w, h = size()
        assert w > h
        assert request("/api/rotate", dict(id=sid, q=1))["orient"] == 1
        assert size() == (h, w)
        assert (root / "orient.json").exists()
        orient.load(root)                                        # 重开软件后还记得
        assert size() == (h, w)
        request("/api/rotate", dict(id=sid, q=-1))
        assert size() == (w, h) and orient.get(root / "x") == 0
