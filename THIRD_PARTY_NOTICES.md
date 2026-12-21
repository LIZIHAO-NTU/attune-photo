# 第三方组件声明 / Third-party notices

同调 Attune Photo 自己的代码使用 Apache-2.0。下面这些第三方组件各自保留原来的许可证。
Attune Photo's own code is licensed under Apache-2.0. The components below keep their own licenses.

| 组件 / Component | 用途 / Purpose | 许可证 / License |
|---|---|---|
| NumPy | 数值计算 / numerics | BSD-3-Clause 等 / and others |
| Pillow | 读写图片 / image I/O | MIT-CMU |
| OpenCV (opencv-python) | 图像处理 / image processing | Apache-2.0 |
| ONNX Runtime | 运行模型 / model inference | MIT |
| rawpy | 读取 RAW 的接口 / RAW bindings | MIT |
| SigLIP so400m patch14-384（Google） | 图像特征模型，由我们转换成 ONNX、半精度 / image features, converted by us to half-precision ONNX | Apache-2.0 |
| LibRaw（随 rawpy 附带 / bundled with rawpy） | 解码 RAW / RAW decoding | LGPL-2.1 或 CDDL-1.0 / LGPL-2.1 or CDDL-1.0 |

完整的许可证正文在各组件的安装目录里；安装包必须把它们一起附上。
Full license texts ship with each package and must be included in any installer.

## 打包规则 / Packaging rules

- 不修改 LibRaw，让它保持独立的 DLL，不合并进主程序；附上许可证正文和对应版本的源码地址：<https://github.com/LibRaw/LibRaw>。
  Keep LibRaw unmodified and as a separate DLL. Include its license text and a link to the matching source version.
- 不附带 OpenCV 的 `opencv_videoio_ffmpeg*.dll`：我们不处理视频，不需要 FFmpeg。
  Leave out OpenCV's `opencv_videoio_ffmpeg*.dll`; the app does not handle video.
- 不使用带 GPL 去马赛克算法的 LibRaw 版本（`rawpy.flags` 里的 `DEMOSAIC_PACK_GPL2/GPL3` 必须是 False）。
  Do not ship LibRaw builds with the GPL demosaic packs.
- 不附带 Aesthetic Predictor V2.5 的权重（AGPL-3.0，训练数据未说明）。
  Do not ship Aesthetic Predictor V2.5 weights (AGPL-3.0, undisclosed training data).
