from pathlib import PureWindowsPath

import numpy as np
from PIL import Image

from attune.catalog import Catalog
from attune.scan import scan


def _src(cat, name):
    return cat.db.execute("SELECT source, tag FROM shots WHERE stem=?", (name,)).fetchone()


def test_folder_where_includes_subfolders_only(tmp):
    from attune.importer import folder_where
    cat = Catalog(tmp / "c.sqlite")
    # 这里只测试数据库里的 Windows 路径字符串，任何平台上都不访问这些路径。
    for i, f in enumerate([r"Z:\卡 2025\103NZ_30", r"Z:\卡 2025", r"Z:\卡 2025x\a", r"Z:\卡 2025\sub\deep", r"Z:\other"]):
        cat.db.execute("INSERT INTO shots (key, source, folder, stem) VALUES (?, 'card', ?, ?)", (str(i), f, f"s{i}"))
    w, a = folder_where(PureWindowsPath(r"Z:\卡 2025"))
    got = {r[0] for r in cat.db.execute(f"SELECT folder FROM shots s WHERE {w}", a)}
    assert got == {r"Z:\卡 2025\103NZ_30", r"Z:\卡 2025", r"Z:\卡 2025\sub\deep"}   # 不含「卡 2025x」
    w, a = folder_where(PureWindowsPath(r"Z:\卡 2025\103NZ_30"))
    assert {r[0] for r in cat.db.execute(f"SELECT folder FROM shots s WHERE {w}", a)} == {r"Z:\卡 2025\103NZ_30"}
    cat.close()


def test_rescan_keeps_history_source_but_import_can_upgrade(tmp):
    d = tmp / "card"
    d.mkdir()
    Image.fromarray(np.zeros((8, 8, 3), np.uint8)).save(d / "DSC_0001.JPG")
    cat = Catalog(tmp / "c.sqlite")
    quiet = lambda *a, **k: None
    scan(cat, d, "card", tag_of=lambda p: "卡1", log=quiet)
    scan(cat, d, "import", tag_of=lambda p: "导入", log=quiet)       # 导入同一个文件夹
    assert tuple(_src(cat, "DSC_0001")) == ("card", "卡1")            # 历史数据没丢

    e = tmp / "new"
    e.mkdir()
    Image.fromarray(np.zeros((8, 8, 3), np.uint8)).save(e / "DSC_0002.JPG")
    scan(cat, e, "import", tag_of=lambda p: "导入", log=quiet)
    scan(cat, e, "card", tag_of=lambda p: "迁移", log=quiet)         # 迁移向导把导入的升级成原片
    assert tuple(_src(cat, "DSC_0002")) == ("card", "迁移")
    assert cat.db.execute("SELECT count(*) FROM shots").fetchone()[0] == 2
    cat.close()
