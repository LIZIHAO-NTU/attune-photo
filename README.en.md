[中文](README.md)

<img src="assets/icon/icon.svg" width="112" alt="Attune Photo icon">

# Attune Photo (同调)

**A photo assistant that learns your taste the more you use it.** Open source, free, and fully local on your own computer.

It helps you pick the best few out of the hundreds of shots from one outing, grades them to look the way the scene looked to you, and gradually learns **your own** taste from what you keep, remove and tweak. It never gives photos a universal "beauty score" and never decides for you what looks good.

> **Current version: beta**
> [Download the latest version](https://github.com/LIZIHAO-NTU/attune-photo/releases): choose the `.exe` for Windows 10 / 11, or the `.dmg` for a Mac (M1 or later, macOS 14 or later). The Mac build has not been tried on a real Mac yet. Windows and Mac are released separately, so scroll down if the top entry is not for your system
> How to test and send feedback: [tester guide](TESTING.md) (Chinese)
> This is an early version built by one person, so rough edges are certain. Please tell me about them.

<img src="assets/screenshots/edit.en.jpg" alt="The Edit page: a fire dragon dance in the Teal &amp; Orange style, with Protect people and AI denoise on">

## Three steps: Cull → Edit → Export

**Cull**
- Pick a folder; bursts and similar scenes are grouped, with one pick per group and the reason for it.
- Missed focus, camera shake and blown highlights are flagged, never deleted.
- Every keep and remove is recorded, so the picks gradually move closer to your eye.

**Edit**
- The default "Faithful" look restores what you saw. It is not a filter, and what it changed is shown on the sliders, so you can carry on from there.
- 25 styles, curves, HSL, masks, crop, AI denoise and lens correction; `.cube` LUTs and Lightroom presets can be imported.
- RAW files leave the most room for editing. JPG and HEIC photos open unchanged and can be edited too, but AI denoise, lens correction and learning your editing taste are RAW only for now.
- The focus so far is landscapes and everyday photos. In photos with people, styles protect the people and a mask can select them in one click. **Portrait retouching is not available yet** (such as blemish removal, skin smoothing and closed-eye checks); it is planned for the future.

<img src="assets/screenshots/compare.en.jpg" alt="Side-by-side compare: straight from the camera on the left, the Vivid Landscape style on the right">

**Export**
- JPEG, 16-bit TIFF, PNG, WebP and AVIF, **never with location data**.
- Originals and Lightroom-readable `.xmp` files can be copied alongside.

<details>
<summary><b>All features</b></summary>

**Cull**
- Pick a folder of photos, or drag photos into the window, to create a project; if you drop both RAW and JPG files, the app asks which to import; bursts and similar scenes are grouped.
- One pick per group with a plain-language reason; "almost made it" shots are listed separately so you can bring them back.
- Missed focus, camera shake, blown highlights and tilted horizons are flagged, never deleted.
- Every keep and remove is recorded; after an export your culling preferences update in the background, and the old ones stay if the new ones are no more accurate.
- Lightroom-style keys: P pick, X / U unpick, 1–5 stars; existing Lightroom ratings are read on import.

**Edit**
- Default "Faithful" look: colour and brightness match the camera's own JPEG, then highlights, shadows and exposure are adjusted as much as each photo needs, and night scenes stay dark. It is not a filter. What it changed is shown on the sliders, so you can carry on from there.
- Once you have exported enough photos, the app asks whether Faithful should learn your editing taste (from RAW files only for now). The result is used only if it gets closer to your own edits, and photos you have already edited do not change.
- 15 fixed styles with a strength slider, plus 10 more in the Scenes and Holidays groups (alpenglow, sunsets, starry skies, cherry blossom, Christmas and so on); import `.cube` LUTs, Lightroom presets, or make a style from a reference photo; save your own styles and share them as a short code.
- The usual tools: light, white balance, curves, HSL, colour grading, texture / clarity / dehaze, sharpening, vignette, grain, crop and straighten (with auto-straighten and perspective), defringe.
- Masks: sky detection, people detection, smart select from a few strokes, brush with pen pressure, gradients, luminance and colour ranges; add, subtract, stack and sync to other photos.
- Protect people: when you apply a style, people in the photo are found and affected less, so skin keeps a natural color. On by default; you can turn it off. This and people masks need the sky and people detection model (about 114 MB); with it, the sky is found more accurately too, including sunsets, night skies and sky behind bridges and branches.
- Noise reduction measures each photo's own noise and remembers how much you use at each ISO; RAW files can also use AI denoise (model about 104 MB; Fujifilm X-Trans is not supported yet).
- Lens correction: Nikon Z, Fujifilm X and Sony data is read from the RAW file; other brands use the open Lensfun database (about 0.5 MB, downloaded on click).
- Plain-language tweaks: "a bit warmer", "bluer sky", "less flat"; anything not understood is reported, never guessed.
- Hold to see the original, side-by-side compare, undo / redo, history, copy / paste settings, sync to a group.

**Export**
- JPEG / 16-bit TIFF / PNG / WebP / AVIF with embedded sRGB; optional author and copyright; save export plans for next time.
- Exports **never carry location data**; originals and Lightroom-readable `.xmp` files can be copied alongside.

Also: nine-photo sets, shoot review, a composition quiz, separate profiles for each person on one computer, Chinese and English interface, film / dark / light themes. Spot removal, panorama, HDR, focus stacking and content fill are experimental and hidden by default; tick "Show experimental features" to try them.

</details>

## Testers we are looking for

- People who shoot RAW on **Canon, Sony, Fujifilm, Panasonic** or other brands: the developer only has a Nikon, and other brands have only been tested with public sample files, so feedback from real shoots helps a lot.
- People with a **modest computer**: a thin laptop, no dedicated graphics card, 8 GB of memory.
- People with an **M-series Mac**: whether the app opens and can read your photos is what we most want to know.

## Principles

1. **No beauty scores, only your taste.** It learns what you keep and how you grade, nothing more.
2. **Originals are never touched.** Nothing is deleted, changed or moved, and nothing is exported into the originals folder.
3. **Your photos stay on your computer.** No login, no uploads; no background scanning of your library, only the folders you import; GPS is never read.
4. **The app never goes online by itself.** Large components (three AI models, about 645 MB in total, and the lens database) are not in the installer; they download only when you click. Checking for updates happens only when you click, too. The models are checked against a checksum; the lens database is checked to be readable.
5. **A feature that doesn't work well is better left out.**

## Install

1. Download the latest `AttunePhoto-…-win-x64-setup.exe` (about 65 MB) from the [releases page](https://github.com/LIZIHAO-NTU/attune-photo/releases) and run it.
2. It isn't code-signed yet, so Windows may say it protected your PC: click "More info → Run anyway".
3. On first launch, choose the interface language, then choose which AI models to download and where to keep them: automatic culling (about 427 MB), sky and people detection (about 114 MB) and AI denoise (about 104 MB). You can also download them later in Settings → Models.

The models are hosted on GitHub too. If they won't download, ask the person who invited you for the offline Windows test package, which includes the culling and AI denoise models (not sky and people detection yet).

With a DirectX 12 graphics card the app uses the GPU automatically; otherwise it falls back to the CPU. Nothing to set up. To upgrade from an older version, just install over it; your projects and learned preferences are kept. For Mac installation, see the [tester guide](TESTING.md) (Chinese).

## Feedback

The "Feedback" button in the app lets you describe a problem and attach diagnostics (all visible and editable, with no photos, file names or paths). You send it yourself by email or through [GitHub Issues](https://github.com/LIZIHAO-NTU/attune-photo/issues); the app never sends anything on its own.

## Developers

```bash
pip install -e .
attune --data <data folder> serve      # open http://127.0.0.1:8765
python tests/run.py                    # tests
```

- Image features come from Google's [SigLIP so400m](https://huggingface.co/google/siglip-so400m-patch14-384) (Apache-2.0), exported to ONNX by `tools/export_siglip.py` and quantized to int8. It **outputs features only, no aesthetic score**. Point to the model with `--model <file>` when developing.
- Learning from old photos is also available on the command line: `scan` (originals and finished folders) → `features` → `pair` → `train` → `evaluate` / `report`; see `attune --help`.
- Windows packaging: [packaging/windows/README.md](packaging/windows/README.md).
- To contribute, please read [CONTRIBUTING.md](CONTRIBUTING.md) first.

Apart from the screenshots in this README (photos the author took and chose to make public), the repository does not and never will contain user photos or anything derived from them (thumbnails, features, labels, report images).

## Trademarks

Adobe, Lightroom, Photoshop and Camera Raw are trademarks of Adobe; Capture One is a trademark of Capture One A/S. This project is not affiliated with them; they are mentioned only to describe compatibility. Terms such as Exposure, Contrast, HSL and Curves are standard industry names.

## License

Copyright (C) 2026 LIZIHAO-NTU

The code is released under [GPL-3.0](LICENSE). You may use, modify, and distribute it; if you distribute a modified version, you must publish its source under the same license.

**Additional permission (GPL-3.0 section 7):** as the copyright holder, I additionally permit distributing and running this program together with Microsoft DirectML (DirectML.dll, used for GPU acceleration); DirectML itself does not need to be provided in source form under the GPL.

The names "同调" and "Attune Photo" and the icon are not covered by the code license: a modified version should use a different name and icon, but may say it is based on this project. Third-party components: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
