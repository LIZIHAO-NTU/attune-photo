<!-- zh
- 导出的 RAW 照片更清楚：按最大尺寸导出时，细节和相机直出差不多。天空等平坦处不动，高感光度照片会轻一些。
- 镜头校正、拉直和透视校正损失的细节更少。
- RAW 导出全程用高精度计算，大幅调整后天空不容易断层。
- 以前调过的照片重新导出，也会更清楚，颜色不变。
-->

**Beta for Windows 10 / 11.** Attune Photo helps you cull, edit and export your photos, and learns your own taste as you go. Everything runs on your computer; your originals are never changed.

A small update to 0.2.3 that makes exported photos sharper.

### Improved

- RAW photos exported at full size now show about as much fine detail as the camera's own JPEG. Skies and other flat areas are left alone, and high ISO photos are sharpened less.
- Lens correction, straightening and perspective correction lose less detail.
- RAW exports are calculated in high precision until the file is written, so strong edits are less likely to cause banding in skies.
- Photos you already edited also come out sharper when you export them again. Their colors do not change.

### Install

1. Download the `.exe` file below and run it.
2. Windows may show a blue "Windows protected your PC" screen, because the app is not code-signed yet. Click **More info → Run anyway**.
3. Upgrading? Quit Attune Photo first, then install over the old version. Your projects and learned preferences are kept.

Automatic culling needs an image analysis model (about 427 MB). The app asks before downloading it.

On a Mac with Apple silicon? Look for the macOS test build on the [releases page](https://github.com/LIZIHAO-NTU/attune-photo/releases).

### Feedback

Use the feedback button in the app, or [open an issue](https://github.com/LIZIHAO-NTU/attune-photo/issues). Tester guide (Chinese): [TESTING.md](https://github.com/LIZIHAO-NTU/attune-photo/blob/main/TESTING.md)
