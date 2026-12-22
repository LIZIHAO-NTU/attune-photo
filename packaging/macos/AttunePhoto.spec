# -*- mode: python ; coding: utf-8 -*-
# macOS：生成 dist/macos/AttunePhoto.app（Apple 芯片）。由 build.sh 调用。
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

here = Path(SPECPATH)
ROOT = here.parents[1]
sys.path.insert(0, str(ROOT / "packaging" / "windows"))
from bundle import collect_data, excluded  # noqa: E402

import attune  # noqa: E402

work = ROOT / "build" / "macos"
work.mkdir(parents=True, exist_ok=True)
a = Analysis(
    [str(here / "attune_mac.py")],
    pathex=[str(ROOT), str(ROOT / "packaging" / "windows")],
    binaries=collect_dynamic_libs("rawpy") + collect_dynamic_libs("onnxruntime") + collect_dynamic_libs("pillow_heif"),
    datas=collect_data(work) + collect_data_files("certifi"),
    hiddenimports=["launcher", "cv2", "rawpy._rawpy", "onnxruntime.capi.onnxruntime_pybind11_state",
                   "pillow_heif", "certifi"],
    excludes=["torch", "transformers", "onnxruntime.datasets", "onnxruntime.training", "tkinter"],
)
a.binaries = [item for item in a.binaries if not excluded(item[0])]
a.datas = [item for item in a.datas if not excluded(item[0])]

pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="AttunePhoto",
    console=False, strip=False, upx=False,
    target_arch="arm64",
)
coll = COLLECT(exe, a.binaries, a.datas, name="AttunePhoto", strip=False, upx=False)
usage = "同调只读取你选择的照片文件夹，并把导出的照片写到你选择的位置。 / Attune Photo only reads the photo folders you choose and writes exports where you choose."
app = BUNDLE(
    coll,
    name="AttunePhoto.app",
    icon=str(ROOT / "assets/icon/attune.icns"),
    bundle_identifier="io.github.lizihao-ntu.attunephoto",
    version=attune.__version__,
    info_plist={
        "CFBundleDisplayName": "同调 Attune Photo",
        "CFBundleName": "Attune Photo",
        "CFBundleShortVersionString": attune.__version__,
        "LSMinimumSystemVersion": "12.0",
        "NSHighResolutionCapable": True,
        # 界面在浏览器窗口里，本程序只是后台服务：不在程序坞里占一个不会响应的图标
        "LSUIElement": True,
        "NSDesktopFolderUsageDescription": usage,
        "NSDocumentsFolderUsageDescription": usage,
        "NSDownloadsFolderUsageDescription": usage,
        "NSRemovableVolumesUsageDescription": usage,
        "NSNetworkVolumesUsageDescription": usage,
    },
)
