"""100% 查看用真实像素；大图缓存不会一直涨。"""
import numpy as np
from PIL import Image

from attune import server
from attune.benshe import by_rows
from test_api import _import, _server


def test_full_size_view_has_native_pixels():
    with _server() as (request, root):
        pid = _import(request, root)
        sid = request("/api/project?id=" + pid)["items"][0]["id"]
        import io
        full = [Image.open(io.BytesIO(request(f"/{k}/{sid}?w=full", mime="image/jpeg"))).size for k in ("look", "orig")]
        small = Image.open(io.BytesIO(request(f"/look/{sid}?w=300", mime="image/jpeg"))).size
        assert max(small) == 300 and full[0] == full[1] and max(full[0]) > 300


def test_trim_by_count_and_memory():
    size = lambda v: v
    c = dict(enumerate([10] * 20))
    server._trim(c, 12, size)
    assert list(c) == list(range(8, 20))
    c = {1: 5e8, 2: 5e8, 3: 1e7}
    server._trim(c, 12, size)
    assert list(c) == [2, 3]
    c = {1: 9e8}
    server._trim(c, 12, size)
    assert list(c) == [1]


def test_by_rows_covers_every_row_and_reports_errors():
    for h in (1, 255, 256, 257, 1500):
        a = np.zeros(h, int)

        def f(r):
            a[r] += 1
        by_rows(f, h)
        assert (a == 1).all()
    try:
        by_rows(lambda r: 1 / 0, 3000)
    except ZeroDivisionError:
        return
    raise AssertionError
