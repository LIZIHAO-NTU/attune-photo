<!-- zh
- 天空蒙版准了很多：日落、夜景、被桥和树枝隔开的天空都能找到，也不会把水面当成天空。要先下载「天空和人物识别」模型；下载过「人物识别」的不用再下。
- 高感光度照片压暗天空，不再出现方块和麻点。
- 去雾更自然，山和树的边上不再有一圈白边。
- HDR 合成里，窗户、灯和反光的层次保留得更好；超宽全景可以按原尺寸拉直。
- 少占内存：识别模型少约 2 GB，AI 降噪少约 1 GB。
- 旋转照片不再偶尔一直横着；导出的时候旋转，裁剪也不会错。
- 软件正忙（旋转、同步、切换版本）时继续调，调整不会再丢。
- 从别的比例的照片粘贴来的裁剪，预览和导出一致。
- 广色域的 16 位 TIFF 颜色准确。
- 注意：用过天空蒙版、去雾的照片，还有以前打开特别暗的月夜照片，画面会有些变化。
-->

**Beta for Windows 10 / 11.** Attune Photo helps you cull, edit and export your photos, and learns your own taste as you go. Everything runs on your computer; your originals are never changed.

This update is about landscapes: a much better sky mask, cleaner dehaze, and many fixes to rotation, HDR, panoramas and export.

### New

- A much better sky mask. It finds sunsets, night skies and sky behind bridges and branches, and no longer mistakes water for sky. It needs the "Sky and people detection" model; if you already downloaded People detection, you have it.

### Improved

- Darkening the sky in high-ISO photos no longer leaves blocks and specks.
- Dehaze no longer leaves a pale outline around hills and trees.
- HDR merges keep more detail in windows, lamps and reflections. Very wide panoramas can be straightened at full size.
- Less memory: about 2 GB less for detection and 1 GB less for AI denoise.

### Fixed

- Turning a photo back and forth could leave it sideways, and turning it during an export could crop the wrong part.
- Edits made while the app was busy turning, syncing or switching versions could be lost.
- A crop pasted from a photo with another shape could differ between the preview and the export.
- Wide-gamut 16-bit TIFF files now open with the right colors.

### Good to know

- Photos that already use a sky mask or dehaze, and very dark moonlit photos, will look somewhat different.

### Install

1. Download the `.exe` file below and run it.
2. Windows may show a blue "Windows protected your PC" screen, because the app is not code-signed yet. Click **More info → Run anyway**.
3. Upgrading? Quit Attune Photo first, then install over the old version. Your projects and learned preferences are kept.

Three optional AI models (about 645 MB in total) power automatic culling, people detection and AI denoise. The app asks before downloading them.

On a Mac with Apple silicon? Look for the macOS test build on the [releases page](https://github.com/LIZIHAO-NTU/attune-photo/releases).

### Feedback

Use the feedback button in the app, or [open an issue](https://github.com/LIZIHAO-NTU/attune-photo/issues). Tester guide (Chinese): [TESTING.md](https://github.com/LIZIHAO-NTU/attune-photo/blob/main/TESTING.md)
