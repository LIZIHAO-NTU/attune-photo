[English](README.en.md)

<img src="assets/icon/icon.svg" width="112" alt="同调 Attune Photo 图标">

# 同调 Attune Photo · 越用越懂你的 AI 摄影后期助手

> 中文名「同调」，英文名 Attune Photo（正式公开前还要做商标检索）。当前状态：**0.1 测试版**（Windows），欢迎试用并反馈，见[测试说明](TESTING.md)。

一款开源、完全在本地运行的选片和调色工具。它**不评判照片美不美**，也不给照片打统一的「美学分」，只学习**你自己**喜欢什么样的照片和调色。

## 现在能做什么（开发者预览）

| 模块 | 状态 | 说明 |
|---|---|---|
| 照片目录 | ✅ | 只扫描你指定的文件夹；同名 JPG / RAW / XMP 合并为一次拍摄；原图只读 |
| 图像特征与技术指标 | ✅ | ONNX 推理，自动选择 DirectML / CUDA / CoreML / CPU；清晰度、抖动、过曝、噪点 |
| 历史选片标签 | ✅ | 把「原片文件夹」和「成片文件夹」自动配对，得到「你留下了哪张」 |
| 迁移向导 | 🧪 可试用 | 界面里「从老照片学习」：指定原片和成片两个文件夹，自动配对、训练选片偏好、（可选）学「本色」偏好；检验不过就不启用 |
| 场景分组 | ✅ | 按时间和画面相似度把连拍、同一场景分组 |
| 个人偏好头 | ✅ | 很小的线性模型，几秒训练完；组内 softmax 学「一组里你选哪张」 |
| 多人偏好档案 | ✅ | 每人一份档案、各看各的项目；偏好头有版本、可回滚；学习可关闭 |
| 分享 | 🧪 可试用 | 单个风格 = 一串分享码（PA1-…）；整份档案 = 一个 `.paprofile` 文件，导入后是只读的参考档案，不含照片和操作记录 |
| 评测 | ✅ | 按存储卡留一法：用其他卡学到的偏好，给新的一次拍摄排序 |
| 「本色」调色 | 🧪 原型 | RAW / JPEG 统一的线性管线：以相机测光为锚，救高光，夜景保暗，JPEG 只叠加调整量；按画面学习你的微调，可「重新开始」新建偏好档位 |
| 风格 | 🧪 可试用 | 14 个固定风格（日系清新、浓郁风光、港风、暗调、黑白等）+ 强度滑块；导入 `.cube` LUT、Lightroom `.xmp` 预设，或用一张参考照片生成风格；记住你在什么画面下用哪个风格 |
| 九图 / 组图 | 🧪 可试用 | 从已选里挑 3–9 张既多样又统一的（避开近似画面），可统一色调、整组套风格；离线模板配文（不读位置）；导出 01–09 |
| 拍摄复盘 | 🧪 可试用 | 一次选片后的客观小结：留片率（和你以往比）、技术问题、手持安全快门提示、焦段光圈、时间、连拍习惯；不弹窗，想看再点 |
| 一句话微调 | 🧪 可试用 | 「再暖一点」「天空更蓝」「别那么灰」：本地规则解析，听不懂的如实告诉你；微调随导出生效 |
| 导入 / 导出 | 🧪 可试用 | 导入一个文件夹 → 后台分析并按日期自动建项目；导出已选照片（含调整和裁剪）+ XMP 星级，导出的照片不带位置信息 |
| 本地选片界面 | 🧪 可试用 | `attune serve`：胶片时间线主页（按拍摄月份、带拍摄参数、可搜索）；项目、推荐理由、差一点入选、技术问题、主体放大对比、调色、快捷键、首次说明弹窗；配色可切换（胶片 / 暗色 / 亮色） |
| 调整页 | 🧪 可试用 | 左边大照片（滚轮缩放、拖动、100% 看细节），右边一竖栏：直方图、风格（按钮上直接显示这张照片套上每个风格的样子）、一句话微调；明暗（曝光、对比度、高光、阴影、白色、黑色）、白平衡与色彩（色温、色调、自然饱和度、饱和度、白平衡吸管）、曲线（亮度和红绿蓝）、分色调整 HSL（8 种颜色 × 色相 / 饱和度 / 明度）、三区着色、纹理 / 清晰度 / 去除薄雾、锐化与降噪（自动测出这张照片的噪点强度，并记住你在不同感光度下习惯拉多少）、暗角 / 颗粒 / 褪色；按住看原片、左右对比、过曝 / 死黑提示（J）；撤销重做；复制 / 粘贴调整（可以只挑几项）；记住你调天空（和天空反选）的习惯，新建时一键套用；内容填充（去掉草地上的路人、海边的垃圾桶，不是 AI 生成）；景深合成（近、远对焦的几张合成一张都清楚）；连拍去掉走动的人、连拍叠成慢门效果；HDR 全景（每个位置一组包围曝光）；包围曝光合成 HDR（自动认出包围曝光、手持对齐、去重影）；去紫边 / 去绿边（只动亮暗交界旁的镶边，紫色的花不会变灰）；转 90°（Ctrl+[ / Ctrl+]，蒙版跟着转）；合成全景（自动认出连续转动拍的几张，16 位拼接、拉直地平线、裁掉空白，也可以少裁一些、空角用内容填充补上）；分色可以直接在照片上按住某个颜色上下拖；蒙版可以黑白显示或只看选中（黑底或白底）；锐化蒙版（拖动时直接显示哪里会被锐化）；导入时可以放进已有项目（同一次出门的第二张卡）；数字键 1–5 打星（导入时读出 Lightroom 已有的星级，导出写回 .xmp）；底部胶片条；自动保存 |
| 蒙版 | 🧪 可试用 | 只调画面的一部分：天空（基础识别）、智能选取（涂几笔自动找到整个物体）、画笔、线性和径向渐变、亮度范围、颜色范围；每个蒙版可由多部分加入 / 减去 / 相交拼成，多个蒙版可叠加、排序、反选；裁剪后选区仍贴着原来的景物，预览和导出用同一个选区；可以同步到其他照片，并在每张上重新识别；画笔支持数位板压感；叠很多蒙版时拖滑块也不卡（结果分段留着，只重算改动的那个）。主体、人物、水面、植物、建筑等自动识别还需要模型，暂不可用 |
| 镜头校正 | 🧪 可试用 | RAW 自动校正畸变、暗角和色差，画面范围和相机直出一致。系数直接从尼康 Z 系列的 NEF 里读，不需要镜头数据库；其他品牌暂时保持原样 |
| 透视校正 | 🧪 可试用 | 在「裁剪与拉直」里，竖直 / 水平两个滑块；「扶正竖线」自动把往后倒的楼扶正，并自动选没有黑角的最大画面。竖线不够可靠时直说不可用。不写进 .xmp |
| 去污点 | 🧪 可试用 | 点一下盖掉灰尘和小杂物，拖一笔盖掉细电线；只从照片里搬干净的地方来补，不生成内容，来源可以手动拖走；「看清污点」放大细小的明暗变化，「自动找灰尘」先找一遍再由你检查；可以同步到整组照片，每张重新找来源。大面积的人和物体盖不干净 |
| 存成我的风格 | 🧪 可试用 | 把当前的风格和滑块存成自己的一个风格，之后一点就用，也能用分享码发给别人 |
| 推荐风格 | 🧪 可试用 | 给选中的一组照片推荐几个风格并说明理由，套用后可以一次撤销；先按画面推荐，检验证明学到的习惯更准时才用你的习惯 |
| 反馈 | 🧪 可试用 | 写好后由你自己发出去，程序不会自动发送。诊断信息全部可见、可改，不含照片、文件名和路径 |
| 裁剪与拉直 | 🧪 可试用 | 常用比例、角度 ±15°、四角不留空白；「按你的习惯裁剪」按你的构图小测结果给裁法；自动拉直：找楼边、柱子这类竖直线共同的消失点（仰拍造成的梯形不会被当成歪），只在有把握时转，没把握就提示「这张不可用，请手动拉直」 |
| 导出页 | 🧪 可试用 | 格式：JPEG / TIFF 16 位 / TIFF 8 位 / PNG / WebP / AVIF，全部嵌入 sRGB 色彩配置；可同时复制原片（RAW、相机 JPG，连同已有的 .xmp，复制后核对）；尺寸预设、画质、输出锐化（屏幕 / 打印）、4 种文件名规则；作者和版权（可选，写进 EXIF 和 XMP，支持中文）；导出方案可以存下来，下次会问「按上次的方案导出？」；默认导出到系统的「下载」文件夹，也可以选别的文件夹。开启 .xmp 写入后，复制原片时，裁剪和拉直会写进 .xmp，Lightroom 导入时能直接看到（角度方向待在 Lightroom 里实测确认）。 |
| 调色版本 | 🧪 可试用 | 同一个项目可以有多套调色（例如「本色」和「电影感」），互不覆盖；导出时选哪一套 |
| 同步到已选 | 🧪 可试用 | 把一张的风格、强度和微调同步到其他已选照片，并用一句话说明这次调整做了什么；「按每张适配」是实验开关（在真实修图上检验过，照搬更接近多数人的习惯，所以默认关） |
| 使用中学习 | 🧪 可试用 | 界面里的增删记录进档案，一键更新偏好；新版本不如旧版本时不启用 |
| 构图 | 🧪 原型 | 构图小测（1 / 3 / 10 分钟），从「原片 → 成片」自动反推你的裁切和水平校正习惯 |
| Windows 安装包 | 🧪 可试用 | 用 PyInstaller 和 Inno Setup 打包，不需要装 Python。还没有代码签名，Windows 可能弹出警告；选片用的画面分析模型（约 427 MB）不在安装包里，第一次打开时点一下下载。macOS 还没有打包。 |
| 界面语言 | ✅ | 中文和英文，首次打开时选择，之后随时可以切换。 |

## 设计原则

1. **不评判美丑，只懂你。**
2. 从不替你做不可逆的决定：不删、不改原图。
3. 照片和偏好只留在本地，永远不在后台扫描你的整个图库。
4. 低成本的自动学习默认开启，但每一项都能关闭。

## 开发者快速上手

```bash
pip install -e .
# 1. 建目录：原片（存储卡备份）和成片分别扫描
attune --data <数据目录> scan --root <存储卡备份文件夹> --source card --tag <名字>
attune --data <数据目录> scan --root <成片文件夹> --source final
# 2. 提取特征（需要一个输出 [分数, 特征向量] 的 ONNX 模型，见下）
attune --data <数据目录> --model <model.onnx> features
# 3. 配对、评测、生成品味报告
attune --data <数据目录> pair
attune --data <数据目录> evaluate
attune --data <数据目录> report
# 4. 用历史数据训练偏好、建项目、打开选片界面
attune --data <数据目录> train
attune --data <数据目录> new-project --tag <名字> --day 2026-12-13
attune --data <数据目录> serve        # 浏览器打开 http://127.0.0.1:8765
# 5.（可选）按画面学习「本色」的个人微调
attune --data <数据目录> benshe-learn --scene --profile <名字>
```

在界面里也可以直接「＋ 导入照片」：粘贴一个文件夹路径，只分析这个文件夹，完成后自动建好项目。

测试：`python tests/run.py`

### 关于模型权重

图像特征来自谷歌官方的 [SigLIP so400m](https://huggingface.co/google/siglip-so400m-patch14-384)（Apache-2.0），由 `tools/export_siglip.py` 导出成 ONNX，**只输出图像特征，不给照片打美学分**。模型文件较大（半精度约 820 MB），不放在仓库里。还没学到你的偏好时，选片只看组内清晰度和拍摄行为，不判断美丑。

## 隐私

仓库里没有、也永远不会有任何用户照片或由照片派生的数据（缩略图、特征、标签、报告样图）。`.gitignore` 默认挡住这些文件。

## 商标说明

Adobe、Lightroom、Photoshop、Camera Raw 是 Adobe 的商标；Capture One 是 Capture One A/S 的商标。本项目与这些公司没有任何关联。文中提到它们只是为了说明兼容性（例如可以读取 Lightroom 的 .xmp 预设）。界面里的「曝光」「对比度」「白色」「黑色」「自然饱和度」「HSL」「曲线」等是行业通用的叫法。

## 许可证

Copyright (C) 2026 LIZIHAO-NTU

代码以 [GPL-3.0](LICENSE) 发布：你可以自由使用、修改和分发；如果分发修改过的版本，也要以同样的许可证公开源码。

**附加许可（GPL-3.0 第 7 条）**：作为版权人，我们另外允许把本程序和微软 DirectML（DirectML.dll，用于显卡加速）一起分发和运行，DirectML 本身不需要按 GPL 提供源码。

「同调」「Attune Photo」的名字和图标不包含在代码许可里：改版请换一个名字和图标，但可以说明它基于本项目。

想参与开发请先看 [CONTRIBUTING.md](CONTRIBUTING.md)。第三方组件见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

---

## English

**Attune Photo** (同调) is an open-source, fully local photo culling and color-grading assistant that **learns your own taste**. It never scores photos for "beauty" on a universal scale — it only learns what *you* keep, cut, crop and grade.

- **Culling**: groups bursts and similar scenes, flags objective technical problems (missed focus, shake, blown highlights), and ranks each group with a tiny per-user preference model. Every recommendation comes with a plain-language reason, and a "almost made it" lane shows the shots the model is least sure about.
- **Learning in use**: every keep / remove you make is logged locally and can retrain your profile in seconds. A new model is only activated if it does no worse on your most recent choices.
- **Composition**: a short crop quiz (1 / 3 / 10 min) and — for existing users — automatic recovery of how you cropped and straightened past photos, by aligning originals to your finished exports.
- **"Faithful" (本色) grading**: a scene-linear RAW/JPEG pipeline that restores what you saw (exposure, white balance, highlight recovery, night scenes kept dark), with small per-scene adjustments learned from your past edits. Fixed creative presets sit on top as a separate layer with a strength slider; `.cube` LUTs, Lightroom presets and reference photos can be imported as new presets.
- **Import / export**: import one folder at a time (a dated project is created automatically); export your picks as JPEGs with XMP ratings, with location data stripped.
- **Nine-grid sets**: pick a diverse yet coherent 3–9 photo set from your selects, optionally unify exposure and white balance, apply one preset to all, get offline template captions, and export as 01–09.
- **Plain-language tweaks**: "a bit warmer", "bluer sky", "less flat" are parsed locally into adjustments; anything not understood is reported, never guessed.
- **Profiles & sharing**: one profile per person on a shared computer; share a single style as a short code, or a whole profile as a file that imports read-only.
- **Privacy**: never scans your whole library in the background; analyses only what you import; nothing leaves your machine; GPS is never read.

- **Masks**: sky (basic detection), smart select from a few strokes, brush, gradients, luminance and color ranges, combined by add / subtract / intersect.

Status: early developer preview.
