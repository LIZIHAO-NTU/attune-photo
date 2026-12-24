# 第三方组件声明 / Third-party notices

同调 Attune Photo 自己的代码使用 GPL-3.0。下面这些第三方组件各自保留原来的许可证。
Attune Photo's own code is licensed under GPL-3.0. The components below keep their own licenses.

| 组件 / Component | 用途 / Purpose | 许可证 / License |
|---|---|---|
| NumPy | 数值计算 / numerics | BSD-3-Clause 等 / and others |
| Pillow | 读写图片 / image I/O | MIT-CMU |
| OpenCV (opencv-python) | 图像处理 / image processing | Apache-2.0 |
| ONNX Runtime（DirectML 版 / DirectML build） | 运行模型 / model inference | MIT |
| Microsoft DirectML（DirectML.dll，随 Windows 安装包 / shipped in the Windows installer） | 显卡加速，用不了时自动用 CPU / GPU acceleration, falls back to CPU | Microsoft DirectML 许可证，允许随 Windows 应用分发 / Microsoft DirectML license, redistributable with Windows apps |
| rawpy | 读取 RAW 的接口 / RAW bindings | MIT |
| SigLIP so400m patch14-384（Google；不随安装包，用户点击后从本仓库的 GitHub 发布页下载 / not bundled; downloaded from this repository's GitHub releases when the user asks） | 图像特征模型，由我们转换成 ONNX 并做 int8 量化 / image features, converted by us to ONNX and quantized to int8 | Apache-2.0 |
| UPerNet + Swin Transformer Tiny（openmmlab/upernet-swin-tiny；不随安装包，用户点击后从本仓库的 GitHub 发布页下载 / not bundled; downloaded from this repository's GitHub releases when the user asks） | 人物识别，由我们转换成半精度 ONNX / people detection, converted by us to half-precision ONNX | MIT（Swin Transformer: Copyright (c) Microsoft Corporation）。模型用 ADE20K 数据集训练，该数据集的图片仅限非商业研究和教育使用；本项目不包含、不分发这些图片 / MIT. Trained on ADE20K, whose images are for non-commercial research and education only; this project does not include or distribute them |
| LibRaw（随 rawpy 附带 / bundled with rawpy） | 解码 RAW / RAW decoding | LGPL-2.1 或 CDDL-1.0 / LGPL-2.1 or CDDL-1.0 |
| pillow-heif | 读取 HEIC / HEIF（苹果手机照片） / HEIC / HEIF decoding | BSD-3-Clause |
| pywebview | 桌面窗口 / desktop window | BSD-3-Clause |
| Microsoft WebView2 SDK（随 pywebview 附带；浏览器内核用系统自带的 / bundled with pywebview; the browser runtime itself comes with Windows） | 在窗口里显示界面 / shows the interface in the window | BSD-3-Clause 形式的微软许可证 / Microsoft license in BSD-3-Clause form |
| Python.NET、clr_loader、cffi、pycparser、Bottle、proxy_tools、typing_extensions（pywebview 的依赖 / pywebview dependencies） | 桌面窗口 / desktop window | MIT、MIT-0、BSD-3-Clause、PSF-2.0 |
| Lensfun 镜头数据库（不随安装包，用户点击后从 lensfun.github.io 下载 / not bundled; downloaded from lensfun.github.io when the user asks） | 别的品牌镜头的校正数据 / lens correction data for other brands | CC BY-SA 3.0 |
| darktable-ai Okeinla 1.0 降噪模型（不随安装包，用户点击后从 GitHub darktable-org/darktable-ai 下载 / not bundled; downloaded from GitHub darktable-org/darktable-ai when the user asks） | RAW 的 AI 降噪 / AI denoise for RAW files | 模型 GPL-3.0，训练数据 CC BY-SA 4.0 / model GPL-3.0, training data CC BY-SA 4.0 |
| libheif、libde265（随 pillow-heif 附带 / bundled with pillow-heif） | HEIC 解码 / HEIC decoding | LGPL-3.0 |
| x265（随 pillow-heif 附带，只用于写 HEIC，同调不写 / bundled, used only for writing HEIC, which Attune does not do） | HEVC 编码 / HEVC encoding | GPL-2.0 或更新 / GPL-2.0-or-later |

完整的许可证正文在各组件的安装目录里；安装包必须把它们一起附上。
Full license texts ship with each package and must be included in any installer.

## 打包规则 / Packaging rules

- 不修改 LibRaw，让它保持独立的 DLL，不合并进主程序；附上许可证正文和对应版本的源码地址：<https://github.com/LibRaw/LibRaw>。
  Keep LibRaw unmodified and as a separate DLL. Include its license text and a link to the matching source version.
- Windows 安装包里的 rawpy 由 `.github/workflows/rawpy.yml` 用官方源码编译，只是换了更新的 LibRaw；用到的提交写在那个文件里。
  The rawpy in the Windows installer is built from the official sources by `.github/workflows/rawpy.yml`, only with a newer LibRaw. The exact commits are listed there.
- 不附带 OpenCV 的 `opencv_videoio_ffmpeg*.dll`：我们不处理视频，不需要 FFmpeg。
  Leave out OpenCV's `opencv_videoio_ffmpeg*.dll`; the app does not handle video.
- 不使用带 GPL 去马赛克算法的 LibRaw 版本（`rawpy.flags` 里的 `DEMOSAIC_PACK_GPL2/GPL3` 必须是 False）。
  Do not ship LibRaw builds with the GPL demosaic packs.
- 不附带 Aesthetic Predictor V2.5 的权重（AGPL-3.0，训练数据未说明）。
  Do not ship Aesthetic Predictor V2.5 weights (AGPL-3.0, undisclosed training data).
