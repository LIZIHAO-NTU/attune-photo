"""调整页上「镜头校正做没做」：只有 JPG = 相机已校正；读不到参数的 RAW = 没做；原片不在 = missing。"""
from contextlib import closing
from unittest.mock import patch

from PIL import Image

from attune.config import Config
from attune.scan import scan
from attune.server import App


def test_lens_state_for_jpg_unknown_raw_and_missing(tmp):
    src = tmp / "照片"
    src.mkdir()
    Image.new("RGB", (64, 48), "gray").save(src / "只有JPG.jpg")
    Image.new("RGB", (64, 48), "gray").save(src / "别的牌子.jpg")
    (src / "别的牌子.CR3").write_bytes(b"not a nikon raw")
    preview = (src / "只有JPG.jpg").read_bytes()
    app = App(Config(tmp), "测试")
    with closing(app.cat) as cat, patch("attune.imageio._raw_thumb", return_value=(preview, 0)):
        scan(cat, src, "import", log=lambda *_: None)
        ids = {r["stem"]: r["id"] for r in cat.shots()}
        assert app.lens_state(ids["只有JPG"]) == "camera"
        assert app.lens_state(ids["别的牌子"]) == "nodb"            # 读不到参数、还没下载镜头库：给下载按钮，不报错
        gone = ids["只有JPG"]
        app.__dict__.pop("_lens_states")
        (src / "只有JPG.jpg").unlink()
        assert app.lens_state(gone) == "missing"