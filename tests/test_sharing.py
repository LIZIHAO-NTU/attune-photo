import io
import zipfile

import numpy as np

from attune.prefs import Head, Profile, list_profiles
from attune.sharing import (export_profile, import_profile, load_styles, save_style, style_code,
                                 style_from_code)
from attune.styles import BUILTIN, Style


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


def test_import_name_clash(tmp):
    from attune.sharing import free_name, name_conflict
    p = Profile(tmp, "小明")
    save_style(p, Style("我的青橙", ops={"contrast": 0.2}))
    assert name_conflict(p, "我的青橙") == "mine" and name_conflict(p, "本色") == "builtin"
    assert name_conflict(p, BUILTIN[0].name) == "builtin" and name_conflict(p, "新名字") is None
    assert free_name(p, "我的青橙") == "我的青橙（1）"
    # 替换自己的同名风格：还是一个，内容换成新的
    assert save_style(p, Style("我的青橙", ops={"contrast": 0.6}), overwrite=True) == "我的青橙"
    assert [s.ops for s in load_styles(p) if s.name.startswith("我的青橙")] == [{"contrast": 0.6}]
    # 内置风格永远不能被替换
    assert save_style(p, Style(BUILTIN[0].name, ops={}), overwrite=True) != BUILTIN[0].name
    # LUT 风格被普通风格替换后，旧的 LUT 数据要一起去掉
    save_style(p, Style("lut2", source="lut", lut=np.zeros((2, 2, 2, 3), np.float32)))
    save_style(p, Style("lut2", ops={"contrast": 0.1}), overwrite=True)
    assert next(s for s in load_styles(p) if s.name == "lut2").lut is None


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


def test_new_slot_on_english_windows(tmp):
    """英文系统的 strftime 遇到中文会报错，新建档位不能把中文交给它。"""
    import time
    from unittest.mock import patch
    real = time.strftime

    def english(fmt, *args):
        fmt.encode("ascii")
        return real(fmt, *args)

    with patch.object(time, "strftime", english):
        assert Profile(tmp, "小明").new_slot() == "新的开始" + real("%Y-%m-%d")


def test_rename_and_delete_slot(tmp):
    me = Profile(tmp / "profiles", "小明")
    (me.slot_dir() / "benshe_scene.npz").write_bytes(b"model")
    new = me.new_slot()
    (me.dir / "color").mkdir(exist_ok=True)
    (me.dir / "color" / f"{new}.json").write_text("{}", "utf-8")
    me.rename_slot(new, " 春天 / 调色 ")                              # 只改显示的名字，文件夹不动
    assert me.settings["slot_labels"] == {new: "春天 / 调色"} and new in me.slots()
    for bad in (lambda: me.rename_slot("默认", "春天 / 调色"), lambda: me.rename_slot(new, " "),
                lambda: me.rename_slot("没有", "名字"), lambda: me.delete_slot("没有"), lambda: me.delete_slot("..")):
        try:
            bad()
            assert False
        except (ValueError, KeyError):
            pass
    ref = import_profile(export_profile(me), tmp / "profiles")
    assert ref.settings["slot_labels"] == {new: "春天 / 调色"}
    me.delete_slot(new)                                            # 删的是正在用的，换回默认
    assert me.slots() == ["默认"] and me.settings["active_style"] == "默认" and not me.settings["slot_labels"]
    assert not (me.dir / "color" / f"{new}.json").exists()
    assert (me.slot_dir() / "benshe_scene.npz").read_bytes() == b"model"
    try:
        me.delete_slot("默认")
        assert False, "至少要留一个"
    except ValueError:
        pass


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


def test_profile_share_leaves_private_things_out(tmp):
    """分享整份档案只打包白名单：没有导出方案、操作记录、私人路径、多余的照片。"""
    import json
    me = Profile(tmp / "profiles", "小明")
    me.log("add", shot=1)
    (me.dir / "export_plans.json").write_text('{"last": {"base": "D:\\\\客户\\\\张三", "artist": "小明"}}', "utf-8")
    (me.dir / "随手放的.jpg").write_bytes(b"\xff\xd8photo")
    (me.dir / "compose.json").write_text('{"ok": 1}', "utf-8")
    h = Head(use=("E",), w=np.zeros(2, np.float32), b=0.0,
             meta={"migrated_from": "E:\\旅行备份", "n": 3, "note": "/Users/xm/Pictures"})
    h.mean, h.std = {"E": np.zeros(2, np.float32)}, {"E": np.ones(2, np.float32)}
    me.save_head(h, 0.5)
    s = me.settings
    s["experience"] = "expert"
    me.save_settings(s)
    z = zipfile.ZipFile(io.BytesIO(export_profile(me)))
    names = z.namelist()
    assert "export_plans.json" not in names and "events.jsonl" not in names
    assert not any(n.endswith(".jpg") for n in names) and "compose.json" in names
    assert set(json.loads(z.read("settings.json"))) <= {"active_style", "two_layer_presets"}
    head = next(n for n in names if n.startswith("heads/head-"))
    blob = z.read(head)
    assert "旅行备份".encode("utf-8") not in blob and b"/Users/xm" not in blob
    ref = import_profile(export_profile(me), tmp / "profiles")
    assert ref.current_head() is not None and ref.current_head().meta.get("n") == 3   # 模型本身还在，能用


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
