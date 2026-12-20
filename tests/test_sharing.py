import io
import zipfile

import numpy as np

from photoassist.prefs import Head, Profile, list_profiles
from photoassist.sharing import (export_profile, import_profile, load_styles, save_style, style_code,
                                 style_from_code)
from photoassist.styles import BUILTIN, Style


def test_style_code_roundtrip_and_short():
    s = BUILTIN[1]
    code = style_code(s)
    assert code.startswith("PA1-") and len(code) < 400
    t = style_from_code(code[:20] + "\n " + code[20:])          # 换行、空格不影响
    assert t.ops == s.ops and t.source == "shared"
    for bad in ("hello", "PA1-xxxx"):
        try:
            style_from_code(bad)
            assert False
        except ValueError:
            pass


def test_save_style_never_overwrites(tmp):
    p = Profile(tmp, "小明")
    a = save_style(p, Style("青橙", ops={"contrast": 0.2}))
    b = save_style(p, Style("青橙", ops={"contrast": 0.5}))
    assert a == "青橙" and b == "青橙（1）"
    assert {s.name for s in load_styles(p)} == {"青橙", "青橙（1）"}
    assert save_style(p, Style(BUILTIN[0].name, ops={})) != BUILTIN[0].name    # 不和内置风格重名
    assert save_style(p, Style("本色", ops={})) != "本色"
    lut = Style("lut", source="lut", lut=np.zeros((2, 2, 2, 3), np.float32))
    save_style(p, lut)
    assert next(s for s in load_styles(p) if s.name == "lut").lut.shape == (2, 2, 2, 3)


def test_slots_and_profile_share(tmp):
    root = tmp / "profiles"
    me = Profile(root, "小明")
    me.log("add", shot=1)
    (me.slot_dir() / "benshe_scene.npz").write_bytes(b"model")
    old = me.settings["active_style"]
    new = me.new_slot()
    assert new != old and me.settings["active_style"] == new and set(me.slots()) == {old, new}
    assert me.new_slot("春天 调色") in me.slots()                    # 带空格的名字也能对上
    assert len(me.slots()) == 3
    me.use_slot(new)
    assert not (me.slot_dir() / "benshe_scene.npz").exists()       # 新档位是空的
    me.use_slot(old)
    data = export_profile(me)
    names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    assert "events.jsonl" not in names                             # 操作记录不随档案分享
    ref = import_profile(data, root)
    assert ref.name == "小明（参考）" and ref.settings["read_only"]
    assert (ref.slot_dir(old) / "benshe_scene.npz").read_bytes() == b"model"
    ref.log("add", shot=2)
    assert ref.read_events() == []                                 # 参考档案只看不学
    ref2 = import_profile(data, root)
    assert ref2.name != ref.name                                   # 再导入一次也不覆盖
    assert len(me.read_events()) >= 1
    assert sorted(list_profiles(root)) == sorted([me.name, ref.name, ref2.name])


def test_import_rejects_path_escape(tmp):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("manifest.json", '{"name": "x"}')
        z.writestr("../../evil.txt", "x")
    try:
        import_profile(buf.getvalue(), tmp / "profiles")
        assert False
    except ValueError:
        pass
    assert not (tmp / "evil.txt").exists()
    assert list_profiles(tmp / "profiles") == []          # 没有留下半成品档案
