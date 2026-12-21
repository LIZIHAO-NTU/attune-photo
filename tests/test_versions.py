from photoassist import versions as V


def test_versions_do_not_overwrite_each_other():
    rec = {"id": "p"}
    V.set_edit(rec, 1, dict(style="本色", strength=1.0, tweak={"temp": 0.1}))
    assert rec["active_version"] == "v1" and V.edit_of(rec, 1)["tweak"] == {"temp": 0.1}
    v2 = V.create(rec, "电影感", style="青橙电影", strength=0.8)
    assert rec["active_version"] == v2["id"]
    assert V.edit_of(rec, 1) == dict(style="青橙电影", strength=0.8, tweak={})   # 新版本从头开始
    V.set_edit(rec, 1, dict(style="青橙电影", strength=0.5, tweak={}))
    assert V.edit_of(rec, 1, "v1")["tweak"] == {"temp": 0.1}                     # 本色那组没被覆盖
    v3 = V.create(rec, "电影感", copy_from="v1")                                  # 重名自动加（1）
    assert v3["name"] == "电影感（1）" and V.edit_of(rec, 1)["tweak"] == {"temp": 0.1}
    V.set_edit(rec, 1, dict(style="本色", strength=1.0, tweak={"temp": 0.5}))
    assert V.edit_of(rec, 1, "v1")["tweak"] == {"temp": 0.1}                     # 复制是深拷贝


def test_switch_delete_rename():
    rec = {}
    V.ensure(rec)
    try:
        V.delete(rec, "v1")
        assert False
    except ValueError:
        pass
    v2 = V.create(rec, "胶片")
    V.switch(rec, "v1")
    V.rename(rec, v2["id"], "胶片暖调")
    V.delete(rec, "v1")
    assert rec["active_version"] == v2["id"] and V.get(rec)["name"] == "胶片暖调"
    rec["active_version"] = "nope"
    assert V.ensure(rec)["active_version"] == v2["id"]
