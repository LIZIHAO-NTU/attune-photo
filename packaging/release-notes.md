**Beta for Windows 10 / 11.** Attune Photo helps you cull, edit and export your photos, and learns your own taste as you go. Everything runs on your computer; your originals are never changed.

A bug-fix update to 0.2.0. If you installed 0.2.0, please update.

### Fixed

- Reopening a cropped photo and dragging an edge no longer switches a vertical crop back to horizontal.
- Picking a ratio before the photo has loaded no longer saves a thin strip.
- Straightening keeps the crop you already chose, and resetting a crop also resets its ratio.
- Fine-tuning the perspective of a cropped photo keeps your framing, and a perspective you reset stays reset.
- Turning a photo twice in a row keeps the crop in the right place.
- Keyboard shortcuts keep working after you switch filters or remove the last photo in the list.
- Plugging a drive back in and choosing **Find them** reloads the photo.
- Upgrading from 0.1 no longer adds an empty user when a user name contains spaces.
- Starting a new preference slot no longer fails when the app is in Chinese and Windows is in English.
- Closing the app just as an export finishes no longer shows an error.

### Install

1. Download `AttunePhoto-0.2.1-win-x64-setup.exe` below and run it.
2. Windows may show a blue "Windows protected your PC" screen, because the app is not code-signed yet. Click **More info → Run anyway**.
3. Upgrading? Quit Attune Photo first, then install over the old version. Your projects and learned preferences are kept.

Automatic culling needs an image analysis model (about 427 MB). The app asks before downloading it.

On a Mac with Apple silicon? Look for the macOS test build on the [releases page](https://github.com/LIZIHAO-NTU/attune-photo/releases).

### Feedback

Use the feedback button in the app, or [open an issue](https://github.com/LIZIHAO-NTU/attune-photo/issues). Tester guide (Chinese): [TESTING.md](https://github.com/LIZIHAO-NTU/attune-photo/blob/main/TESTING.md)
