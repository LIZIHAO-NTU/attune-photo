"""场景和节日风格：收在分组里；以前用分享码导入过同名风格的人，照片不能变样。"""
import tempfile
from pathlib import Path

from attune.config import Config
from attune.server import App
from attune.sharing import save_style
from attune.styles import BUILTIN, Style, before


def _app(d):
    return App(Config(Path(d), cpu=True), "分组")


def test_groups_come_last():
    groups = [s.group for s in BUILTIN]
    assert groups[:15] == [""] * 15 and set(groups[15:]) == {"场景", "节日"}
    assert all(before(s) is s for s in BUILTIN if s.group)


def test_imported_style_of_the_same_name_wins():
    with tempfile.TemporaryDirectory() as d:
        app = _app(d)
        try:
            names = [s.name for s, _ in app.style_list()]
            assert "森林" in names and app.find_style("森林").group == "场景"
            # 旧版里内置还没有「森林」，导入的就叫这个名字
            p = app.profile.dir / "styles" / "森林.json"
            p.write_text(Style("森林", source="shared", ops={"exposure": 0.7}).to_json(), "utf-8")
            rows = [(s, mine) for s, mine in app.style_list() if s.name == "森林"]
            assert len(rows) == 1 and rows[0][1] and rows[0][0].ops == {"exposure": 0.7}
            assert app.find_style("森林").ops == {"exposure": 0.7}
            # 删掉以后，用过它的照片还是原来的样子，按钮回到分组里，小图和效果一致
            p.write_text(Style("森林", source="shared", ops={"exposure": 0.7}, hidden=True).to_json(), "utf-8")
            rows = [(s, mine) for s, mine in app.style_list() if s.name == "森林"]
            assert len(rows) == 1 and not rows[0][1] and rows[0][0].group == "场景"
            assert rows[0][0].ops == app.find_style("森林").ops == {"exposure": 0.7}
            # 现在再导入同名的，会另起名字
            assert save_style(app.profile, Style("海盐", ops={})) != "海盐"
        finally:
            app.cat.close()
