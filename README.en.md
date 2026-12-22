[中文](README.md)

<img src="assets/icon/icon.svg" width="112" alt="Attune Photo icon">

# Attune Photo (同调) · An AI editing assistant that learns your taste

> The Attune Photo name still needs a trademark search before the public release. **0.1 beta** (Windows). Testers welcome: see the [testing guide](TESTING.md) (in Chinese).

Attune Photo is an open-source tool for culling and color grading that runs entirely on your computer. It learns what you like to keep and how you like to edit, without judging photos against a universal beauty score.

## What works today (developer preview)

| Feature | Status | Details |
|---|---|---|
| Photo catalog | ✅ | Scans only the folders you specify. JPG, RAW, and XMP files with the same base name are grouped as one shot. Originals are read-only. |
| Image features and technical checks | ✅ | ONNX inference automatically picks DirectML, CUDA, CoreML, or CPU. Checks sharpness, camera shake, overexposure, and noise. |
| Past culling choices | ✅ | Matches originals to finished photos across two folders to learn which shots you kept. |
| Migration wizard | 🧪 Available to try | In Learn from Past Photos (从老照片学习), choose an originals folder and a finished photos folder. Attune Photo matches the photos, learns your culling preferences, and can optionally learn your Faithful (本色) grading preferences. It activates the learned preferences only if validation passes. |
| Scene grouping | ✅ | Groups bursts and shots of the same scene by capture time and visual similarity. |
| Personal preference model | ✅ | A tiny linear model trains in seconds and uses softmax within each group to learn which shot you'd pick. |
| Profiles for multiple users | ✅ | Each person has a profile and sees their own projects. Preference models are versioned and can be rolled back. Learning can be turned off. |
| Sharing | 🧪 Available to try | Share a single style as a code (`PA1-…`) or an entire profile as a `.paprofile` file. Imported profiles are read-only references and contain no photos or activity history. |
| Evaluation | ✅ | Holds out one memory card at a time and ranks a new shoot using preferences learned from the other cards. |
| Faithful grading | 🧪 Prototype | A shared linear pipeline for RAW and JPEG uses the camera's metering as a starting point, recovers highlights, and keeps night scenes dark. It applies only the adjustments to JPEGs. Attune Photo learns your tweaks by scene, and Start Over (重新开始) creates a fresh set of grading preferences. |
| Styles (风格) | 🧪 Available to try | Fourteen built-in styles, such as Light & Airy, Vivid Landscape, Retro Hong Kong and Black & White, with a strength slider. Import a `.cube` LUT or a Lightroom `.xmp` preset, or create a style from a reference photo. Attune Photo remembers which styles you use for different scenes. |
| Nine-Photo Grid / Photo Sets (九图 / 组图) | 🧪 Available to try | Pick 3–9 photos from your selects that work together and avoid near-duplicates. Match their tones or apply a style to the whole set. Add captions from offline templates without reading location data, and export with numbers 01–09. |
| Shoot Review (拍摄复盘) | 🧪 Available to try | After culling, see how your keeper rate compares with past shoots, along with technical issues, handheld shutter speed tips, focal lengths, apertures, shooting times, and burst habits. Open the summary whenever you want to see it. |
| Plain-Language Tweaks (一句话微调) | 🧪 Available to try | Try “a little warmer” (再暖一点), “make the sky bluer” (天空更蓝), or “less gray” (别那么灰). Local rules interpret the request, and the app tells you when it doesn't understand. Tweaks carry through to export. |
| Import / Export (导入 / 导出) | 🧪 Available to try | Import a folder for background analysis and automatic project creation by date. Export your picks with edits and crops, plus XMP star ratings. Exported photos contain no location data. |
| Local culling interface | 🧪 Available to try | Run `attune serve` to open a searchable film timeline grouped by shooting month, with camera settings. The interface includes projects, reasons for recommendations, near misses, technical issues, zoomed-in subject comparisons, color grading, keyboard shortcuts, and a first-run welcome dialog. Switch between Film (胶片), Dark (暗色), and Light (亮色) themes. |
| Adjust page (调整页) | 🧪 Available to try | Scroll to zoom in the large preview on the left, drag to pan, or inspect detail at 100%. The right panel has a histogram, styles (each button shows this photo in that style), plain-language tweaks, and controls for Tone (明暗), with Exposure (曝光), Contrast (对比度), Highlights (高光), Shadows (阴影), Whites (白色), and Blacks (黑色). White Balance & Color (白平衡与色彩) includes Temperature (色温), Tint (色调), Vibrance (自然饱和度), Saturation (饱和度), and a White Balance Eyedropper (白平衡吸管). Other tools include Curves (曲线) for luminance and RGB, HSL (分色调整 HSL) for eight color ranges (hue, saturation, and luminance), Three-Way Color Grading (三区着色), Texture (纹理), Clarity (清晰度), Dehaze (去除薄雾), Sharpening & Noise Reduction (锐化与降噪; it measures the noise in each photo and remembers how much you usually apply at each ISO), Vignette (暗角), Grain (颗粒), and Fade (褪色). Hold to see the original, compare side by side, or press J to show clipped highlights and shadows. Undo, redo, copy and paste settings (pick which parts), remembers how you usually adjust sky (and inverted sky) masks and offers it in one click, content fill for removing bigger things (not generative AI), focus stacking (merge near- and far-focused shots), removing passers-by or a long-exposure look from a burst, HDR panoramas (a bracket set at each position), HDR merge from brackets (finds brackets for you, aligns handheld shots, removes ghosts), purple / green defringe (only touches fringes next to bright edges, purple flowers stay purple), 90° rotation (Ctrl+[ / Ctrl+], masks turn with the photo), panorama merge (finds frames shot by turning the camera, stitches in 16-bit, levels the horizon, crops the empty edges, or crops less and content-fills the empty corners), a colour mixer you can drag directly on the photo, black-and-white and selection-only mask views (on black or white), sharpen masking (while you drag it, the photo shows which areas will be sharpened), importing into an existing project (a second card from the same trip), 1–5 star ratings (existing Lightroom ratings are read on import and written back to .xmp on export), a bottom filmstrip, and autosave are included. |
| Masks (蒙版) | 🧪 Available to try | Edit part of a photo: sky (basic detection), smart select (scribble on an object to select all of it), brush, linear and radial gradients, luminance range, and color range. Build each mask from several parts with add, subtract, and intersect. Stack, reorder, and invert masks. Selections stay on the scene after cropping, and preview and export use the same selection. Sync masks to other photos and they're detected again in each one. The brush supports pen pressure. Editing stays fast even with many masks stacked: finished layers are kept and only the one you change is redone. Automatic selection of subject, people, water, plants, buildings and more needs a model and isn't available yet. |
| Lens correction (镜头校正) | 🧪 Available to try | Distortion, vignetting and color fringing are corrected automatically in RAW, with the same framing as the camera JPEG. The values come straight from Nikon Z NEF files, so no lens database is needed. Other brands are left as they are for now. |
| Perspective (透视校正) | 🧪 Available to try | Vertical and Horizontal sliders in Crop & Straighten. Straighten verticals fixes buildings that lean back and picks the largest frame without empty corners. It says so when there aren't enough reliable vertical lines. Not written to .xmp. |
| Remove spots (去污点) | 🧪 Available to try | Click to cover dust and small distractions, or drag along a thin wire. Patches only come from clean areas of the same photo, nothing is generated, and you can move the source yourself. Show dust exaggerates small brightness changes, and Find dust makes a first pass for you to check. Sync to a whole set and each photo finds its own source. Large people and objects won't come out cleanly. |
| Save as my style (存成我的风格) | 🧪 Available to try | Save the current style and sliders as a style of your own, reuse it in one click, or send it to someone as a share code. |
| Suggested styles (推荐风格) | 🧪 Available to try | Get a few style suggestions, with reasons, for a group of photos, and undo the whole group at once. Suggestions start from the scene and use your habits only when a check shows they're more accurate. |
| Feedback (反馈) | 🧪 Available to try | You send it yourself, and the app never sends anything on its own. Diagnostic details are fully visible and editable, with no photos, file names, or paths. |
| Crop & Straighten (裁剪与拉直) | 🧪 Available to try | Use common aspect ratios and straighten up to ±15° without leaving empty corners. Crop to Your Taste (按你的习惯裁剪) uses your composition quiz results to suggest a crop. Auto Straighten (自动拉直) looks for a shared vanishing point in vertical edges such as buildings and columns, accounting for perspective when you shoot upward. It rotates only when confident. Otherwise, it says “Auto straighten is unavailable for this photo. Please straighten it manually.” (这张不可用，请手动拉直) |
| Export page (导出页) | 🧪 Available to try | Export to JPEG, 16-bit TIFF, 8-bit TIFF, PNG, WebP, or AVIF, all with an embedded sRGB profile. You can also copy RAW files and in-camera JPGs with their existing `.xmp` sidecars. The copies are verified. Choose a size preset, quality, output sharpening for screen or print, and one of four naming rules. Optional author and copyright fields are written to EXIF and XMP and support Chinese text. Save your settings and the app will ask “Export with your last settings?” (按上次的方案导出？) next time. Exports default to your system’s Downloads (下载) folder, and you can choose another folder. When XMP writing is on and originals are copied, crops and straightening are written into the `.xmp` so Lightroom shows them on import (the rotation direction still needs to be confirmed in Lightroom). |
| Grading Versions (调色版本) | 🧪 Available to try | Keep multiple grades in the same project, such as Faithful and Cinematic (电影感), without overwriting one another. Choose which version to export. |
| Sync to Selects (同步到已选) | 🧪 Available to try | Apply one photo’s style, strength, and tweaks to your other picks, with a one-sentence summary of the change. Adapt to Each Photo (按每张适配) is experimental and off by default. Testing with real edits found that copying the settings as-is better matched most people’s habits. |
| Learning as you work | 🧪 Available to try | Changes to your picks are recorded in your profile. Update your preferences with one click. A new version stays inactive if it performs worse than the old one. |
| Composition | 🧪 Prototype | Take a short composition quiz (1, 3, or 10 minutes). Attune Photo can also infer your cropping and straightening habits by comparing originals with finished photos. |
| Windows installer | 🧪 Available to try | Built with PyInstaller and Inno Setup, no Python needed. It isn't code-signed, so Windows may show a warning. The image analysis model used for culling (about 427 MB) isn't included; the app offers to download it on first launch. macOS isn't packaged yet. |
| Interface languages | ✅ | Chinese and English. Choose on first launch and switch any time. |

## Design principles

1. **Your taste guides the tool.** Attune Photo leaves judgments about beauty to you.
2. You stay in control of irreversible decisions. Attune Photo never deletes or changes originals.
3. Your photos and preferences stay on your computer. Attune Photo never scans your entire library in the background.
4. Lightweight automatic learning is on by default, and each part can be switched off.

## Developer quickstart

```bash
pip install -e .
# 1. Build the catalog by scanning originals (memory card backups) and finished photos separately
attune --data <data-dir> scan --root <card-backup-folder> --source card --tag <name>
attune --data <data-dir> scan --root <finished-photos-folder> --source final
# 2. Extract features with an ONNX model that outputs [score, feature vector] (see below)
attune --data <data-dir> --model <model.onnx> features
# 3. Match photos, evaluate, and generate a report on your preferences
attune --data <data-dir> pair
attune --data <data-dir> evaluate
attune --data <data-dir> report
# 4. Train on past choices, create a project, and open the culling interface
attune --data <data-dir> train
attune --data <data-dir> new-project --tag <name> --day 2026-12-13
attune --data <data-dir> serve        # Open http://127.0.0.1:8765 in your browser
# 5. Optional: learn your personal Faithful tweaks by scene
attune --data <data-dir> benshe-learn --scene --profile <name>
```

You can also choose + Import Photos (＋ 导入照片) in the interface and paste a folder path. Attune Photo analyzes only that folder and creates the projects automatically when it finishes.

Run the tests with `python tests/run.py`.

### Model weights

Image features come from Google's [SigLIP so400m](https://huggingface.co/google/siglip-so400m-patch14-384) (Apache-2.0), exported to ONNX with `tools/export_siglip.py`. The export **outputs image features only and gives no aesthetic score**. The file is large (about 820 MB in half precision), so it isn't stored in the repository. Before Attune Photo has learned your preferences, culling relies on sharpness within each group and shooting behavior.

## Privacy

The repository contains no user photos or data derived from them, including thumbnails, features, labels, and sample images in reports. That data will always stay out of the repository. The default `.gitignore` rules exclude these files.

## Trademarks

Adobe, Lightroom, Photoshop, and Camera Raw are trademarks of Adobe. Capture One is a trademark of Capture One A/S. Attune Photo is unaffiliated with these companies and mentions their products only to describe compatibility, such as support for reading Lightroom `.xmp` presets. Interface labels such as Exposure, Contrast, Whites, Blacks, Vibrance, HSL, and Curves are standard photography terms.

## License

Copyright (C) 2026 LIZIHAO-NTU

The code is released under [GPL-3.0](LICENSE). You may use, modify, and distribute it; if you distribute a modified version, you must publish its source under the same license.

**Additional permission (GPL-3.0 section 7):** as the copyright holder, we additionally permit distributing and running this program together with Microsoft DirectML (DirectML.dll, used for GPU acceleration); DirectML itself does not need to be provided in source form under the GPL.

The names “同调” and “Attune Photo” and the icon are not covered by the code license. Please give modified versions a different name and icon; you may say they are based on this project.

To contribute, see [CONTRIBUTING.md](CONTRIBUTING.md). Third-party components are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
