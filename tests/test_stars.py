from test_api import _import, _server, _wait

from attune.xmp import read_rating


def test_stars_select_show_and_clear():
    with _server() as (request, root):
        pid = _import(request, root)
        a, b = (i["id"] for i in request("/api/project?id=" + pid)["items"])
        for i in (a, b):
            request("/api/toggle", dict(project=pid, id=i, on=False))
        r = request("/api/stars", dict(project=pid, id=a, n=4))
        assert r == dict(selected=[a], stars=4)
        r = request("/api/stars", dict(project=pid, id=b, n=9))           # 超出范围按 5 算
        assert r["stars"] == 5 and set(r["selected"]) == {a, b}
        request("/api/stars", dict(project=pid, id=a, n=0))               # 清除星级不会顺便取消选中
        items = {i["id"]: i for i in request("/api/project?id=" + pid)["items"]}
        assert items[a]["stars"] == 0 and items[b]["stars"] == 5
        assert set(request("/api/project?id=" + pid)["selected"]) == {a, b}


def test_export_writes_the_stars():
    with _server() as (request, root):
        pid = _import(request, root)
        a, b = (i["id"] for i in request("/api/project?id=" + pid)["items"])
        request("/api/stars", dict(project=pid, id=a, n=2))
        request("/api/stars", dict(project=pid, id=b, n=5))
        dest = root / "导出"
        _wait(request, request("/api/export", dict(project=pid, folder=str(dest), fmt="jpeg", xmp=True, ids=[a, b]))["job"])
        names = {i["id"]: i["name"] for i in request("/api/project?id=" + pid)["items"]}
        got = {p.stem: read_rating(p) for p in dest.rglob("*.xmp")}
        assert got == {names[a]: 2, names[b]: 5}, got
        request("/api/stars", dict(project=pid, id=b, n=0))             # 清掉以后按推荐与否写 3 或 4 星
        dest2 = root / "导出2"
        _wait(request, request("/api/export", dict(project=pid, folder=str(dest2), fmt="jpeg", xmp=True, ids=[b]))["job"])
        assert [read_rating(p) for p in dest2.rglob("*.xmp")] in ([3], [4])
