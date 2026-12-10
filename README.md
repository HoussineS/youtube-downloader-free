# Youtube downloader

A Windows desktop YouTube video and playlist downloader built with CustomTkinter and yt-dlp.

## Screenshots

### Downloading a video

![Youtube downloader downloading a video](assets/app%20_images/downloading.png)

### Loading video and playlist qualities

![Youtube downloader quality selection](assets/app%20_images/load_and_all_quality.png)

## Features

- Windows desktop app with a bundled, dependency-free installer.

- Downloads individual videos or complete playlists in playlist order.
- Shows available qualities and estimated total sizes before downloading.
- Uses parallel fragment requests, larger buffers, retries, and resumable partial downloads for better throughput and reliability.
- Never overwrites an existing file: duplicates receive ` (1)`, ` (2)`, and so on.
- Supports Pause, Stop, and Resume; partial `.part` files continue from their saved position instead of restarting at 0%.
- Confirmed Cancel removes the current partial/temporary files; only Pause preserves files for Continue.
- Cleans up intermediate stream files after success, leaving the final `.mp4` (or `.m4a` for Audio Only).
- Windows hides active partial/intermediate files while downloading or paused.
- If a video fails, the app continues the queue and records technical details in `%LOCALAPPDATA%\Youtube downloader\app.log`.
- Bundles FFmpeg through `imageio-ffmpeg` for high-resolution video/audio merging.
- Uses a custom app logo on the `.exe`, installer, and Windows shortcuts.
- Handles unavailable/private playlist entries without stopping the rest of the queue.

## Download

[Download the latest Windows installer](https://github.com/HoussineS/youtube-downloader-free/raw/refs/heads/main/release/Youtube%20downloader%20Setup.exe?download=1)

The download is one `.exe` file. It includes the application and its dependencies and creates the app shortcuts automatically. The link always targets the newest installer committed to the `main` branch.

[View all GitHub Releases](https://github.com/HoussineS/youtube-downloader-free/releases)

## Run from source

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

Or double-click `launch.bat`.

## Build the Windows app

Run PowerShell to create the standalone app and shortcuts:

```powershell
.\build_windows.ps1 -InstallDependencies -CreateDesktopShortcut
```

The portable one-file executable and a matching shortcut are created in `release\`. PyInstaller's generated build folders are hidden automatically; users can download and run the one visible executable without Python, FFmpeg, or the project files.

For a normal Windows installer with Start Menu and Desktop shortcuts, install [Inno Setup](https://jrsoftware.org/isinfo.php), then run:

```powershell
.\build_windows.ps1 -BuildInstaller
```

This creates `release\Youtube downloader Setup.exe`. The release folder contains only the final installer; users only need that installer, which installs the bundled app and creates shortcuts automatically.

## Publish to GitHub

The final installer is stored at `release\Youtube downloader Setup.exe` with Git LFS, while build folders and temporary files remain ignored. When publishing a newer build, replace that installer, commit the LFS pointer, and push it to `main`; the download link above will then serve the newest version.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Only download videos you have permission to save and follow YouTube's terms and applicable law.
