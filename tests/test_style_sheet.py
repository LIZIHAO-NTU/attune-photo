import io

import numpy as np
from PIL import Image

from attune.server import App
from attune.styles import BUILTIN, apply


def test_sheet_has_one_cell_per_button_in_order():
    yy, xx = np.mgrid[0:400, 0:900].astype(np.float32)
    base = np.stack([xx / 900, yy / 400, 1 - xx / 900], -1) * 0.8 + 0.1
    app = App.__new__(App)
    app.base_render = lambda sid, size: base
    app.style_list = lambda sid=None: [(s, False) for s in BUILTIN]
    app.people_in = lambda sid: None
    keep = base.copy()
    im = np.asarray(Image.open(io.BytesIO(app.style_sheet(1))).convert("RGB"), np.float32) / 255
    assert im.shape == (112 * (len(BUILTIN) + 1), 168, 3)
    first = im[:112]
    for i, s in enumerate(BUILTIN, 1):                       # 每一格就是本色那格套上对应的风格
        want = apply(first.copy(), s, 1.0).mean((0, 1))
        assert np.abs(im[112 * i:112 * (i + 1)].mean((0, 1)) - want).max() < 0.03, s.name
    assert np.array_equal(base, keep)


def test_sheet_of_tall_and_cropped_photo():
    app = App.__new__(App)
    app.base_render = lambda sid, size: np.full((900, 300, 3), 0.5, np.float32)
    app.style_list = lambda sid=None: []
    app.people_in = lambda sid: None
    for c in (None, dict(x=0.2, y=0.2, w=0.3, h=0.1, angle=0)):
        assert Image.open(io.BytesIO(app.style_sheet(1, c))).size == (168, 112)
