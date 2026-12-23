# 同调 Windows 安装包

目标系统为 Windows 10 / 11 x64。打包机需要 Python 和两种构建工具。安装同调的电脑不需要 Python、PyInstaller 或 Inno Setup。

## 在打包机上构建

在仓库根目录打开 PowerShell，使用已有的 64 位 Python 环境（建议 Python 3.11，带 Tcl/Tk 和项目依赖）。前两行可单独验证源码，不需要打包工具。第三行需要环境里已有 PyInstaller 6 和 pywebview。把示例中的 Python 路径换成实际路径。

~~~powershell
.\.venv\Scripts\python.exe packaging\windows\launcher.py --self-test
.\.venv\Scripts\python.exe tests\run.py
.\packaging\windows\build.ps1 -Python .\.venv\Scripts\python.exe
~~~

完整构建还需要 Inno Setup 6.3 或更高的 6.x 版本。脚本先找 PATH，再找常用安装目录。自定义位置可加 `-Iscc "C:\工具\Inno Setup 6\ISCC.exe"`。编译器带有 ChineseSimplified.isl 或 SimplifiedChinese.isl 时使用简体中文向导，否则使用内置英文向导。只生成程序目录时加 `-SkipInstaller`，无需 Inno Setup。

构建脚本离线运行，不安装软件、不下载模型。缺少构建工具时会用中文列出缺项并停止。它会重建 `dist\windows\AttunePhoto`，请勿把照片、模型或其他自有文件放进构建目录。

- `dist\windows\AttunePhoto\AttunePhoto.exe` 是程序入口。直接分发时要复制整个 AttunePhoto 文件夹，保留 `_internal`。
- `dist\windows\AttunePhoto-<版本>-win-x64-setup.exe` 是单个安装包。版本号来自 `attune.__version__`。

## 在 GitHub 上构建和发布

推送 `v0.2.1` 这样的标签（要和 `attune.__version__` 一致），`.github/workflows/windows.yml` 会用 `requirements.txt` 里的固定版本跑测试、打包、安装一遍并自检，都通过才发布成预发布版本，说明取自 `packaging/release-notes.md`。Mac 版推送 `v0.2.1-mac1` 这样的标签。

## 安装与使用

安装程序只为当前用户安装，无需管理员权限。程序在 `%LOCALAPPDATA%\Programs\AttunePhoto`，开始菜单有快捷方式，可另外创建桌面快捷方式。目录库、偏好、缩略图和窗口的浏览器资料在 `%LOCALAPPDATA%\AttunePhoto`。升级和卸载保留这个数据目录。

双击同调，或直接运行 `python packaging\windows\launcher.py`。同一数据目录只启动一个服务，再次双击会提示同调已在运行。退出后系统会释放锁，无需手动删除 launcher.lock。

服务只监听 127.0.0.1，优先用 8765 端口，被占用时由系统另选端口。界面在自己的桌面窗口里（pywebview，内核是系统自带的 Edge WebView2），关窗口时可以选最小化还是退出。窗口组件用不了时退回 Edge 的应用窗口，再不行用默认浏览器；这时关闭最后一个页面后会留 5 秒供刷新重连，等当前请求和后台任务结束后退出。启动后 60 秒仍未连上页面会提示错误。

### 可选模型

安装包不含 AI 模型：自动选片 `siglip.onnx`（SigLIP int8 版，约 427 MB）、人物识别 `scene-upernet-swin-tiny.zip`（约 114 MB）、AI 降噪 `rawdenoise-okeinla.dtmodel`（约 104 MB）。第一次打开时软件里会问一次，用户点「下载」后前两个从本仓库 GitHub 发布页 `models-1` 下载，降噪模型从 darktable-org/darktable-ai 下载，都核对 SHA-256。默认放在 `%LOCALAPPDATA%\AttunePhoto\models`，用户可以换位置，记在数据目录的 `models.json`；之前没有模型时导入的项目，下载后自动补上推荐。无模型也能启动、导入、手动选片和调色。模型文件由 `tools/export_siglip.py` 导出后做 int8 量化。也可用 `PHOTOASSIST_MODEL` 指定完整文件路径。环境变量优先于数据目录中 config.json 的 model 设置，指定文件不存在时尝试上述默认文件。

### 推理库

默认发行包带 onnxruntime-directml（MIT），内含微软 DirectML.dll（按其许可证可以随 Windows 应用分发）。用户不用设置：有支持 DirectX 12 的显卡就用显卡，显卡用不了（没有这样的显卡、驱动太旧）自动退回 CPU。构建环境里要装 onnxruntime-directml 而不是 onnxruntime；给 build.ps1 加 `-CpuOnly` 可以打只用 CPU 的版本（环境里换回 onnxruntime）。开关和环境不符，或混装多个推理库时，构建会停止。

## 检查发行包

构建会先检查 LibRaw 的两个 GPL 去马赛克开关，再扫描成品目录，拒绝 OpenCV 的视频 FFmpeg DLL 和模型文件。默认构建还会拒绝 DirectML。`_internal` 下有 LICENSE、THIRD_PARTY_NOTICES.md 和 licenses 目录。`licenses\rawpy` 下有 LibRaw 许可证和对应版本的源码链接。raw_r.dll 单独保留，脚本会逐字节与构建环境中的原件比对。

编译安装包前，脚本会运行 `AttunePhoto.exe --self-test`。它用临时空目录加载本地库，检查首页、网页资源和项目接口，不打开浏览器。没有打包工具时可以在仓库根目录运行 `python packaging\windows\launcher.py --self-test` 检查源码入口。

发版前还需在没有 Python 的干净 Windows 账户中验证安装、快捷方式、关窗退出和卸载。用程序生成的测试图试一次导入、选文件夹和导出，确认原图不变。再检查重启后项目仍在，卸载后数据目录仍在。
