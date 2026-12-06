# YouTube Exam Playlist Downloader — Design Spec

**Date:** 2026-12-06  
**Project Directory:** `C:\Users\Lenovo\Documents\yt_playlist_downloader`

## 1. Goal

Build a fast, reliable Windows desktop application for downloading YouTube playlist videos (e.g., exam study lectures) in playlist order, displaying all available video qualities with estimated total download sizes in a dropdown so the user can choose the exact quality they want (including maximum available resolution).

## 2. Technology Stack

- **Language:** Python 3.13 (already installed on the system)
- **Desktop GUI:** `customtkinter` (modern dark/light Windows UI, lightweight, native file dialogs)
- **Downloader Engine:** `yt-dlp` Python API
- **Video/Audio Merging:** `imageio-ffmpeg` (bundles a working `ffmpeg.exe` binary automatically so 1080p/1440p/4K adaptive video + audio streams merge cleanly into `.mp4` without requiring a manual system `PATH` install)
- **Launcher:** `launch.bat` inside the project folder + a Windows Desktop shortcut (`Youtube downloader.lnk`)
- **Packaging:** PyInstaller one-file executable (`Youtube downloader.exe`) with bundled FFmpeg.
- **Testing:** `pytest` (or `unittest`)

## 3. Architecture & Module Boundaries

The application is split into focused modules with clear interfaces:

### 3.1 `format_utils.py` (Pure Data & Formatting Logic)
- **Responsibilities:**
  - Normalize and group `yt-dlp` format entries for a video into standard quality tiers (e.g., `2160p (4K)`, `1440p (2K)`, `1080p60`, `1080p`, `720p60`, `720p`, `480p`, `360p`, `240p`, `144p`, plus `Audio Only (M4A)`).
  - For each quality tier on a video, compute the best matching video+audio byte size (using `filesize` if present, falling back to `filesize_approx`, and estimating from `tbr * duration / 8` only when both are missing).
  - Aggregate quality tiers across all available videos in a playlist to produce a sorted list of `QualityOption` items (highest quality first), each containing:
    - `label` (e.g., `2160p (4K) — ~4.82 GB (Max Quality)` or `1080p — 1.24 GB`)
    - `height` (e.g., `2160`, or `0` for Audio Only)
    - `max_fps` (e.g., `60` vs `30` when 60fps tier exists)
    - `total_bytes` (int)
    - `is_approximate` (bool, true if any video lacked exact `filesize`)
    - `is_max` (bool, true for the highest available tier)
  - Format byte counts (`B`, `KB`, `MB`, `GB`) and durations (`MM:SS` / `HH:MM:SS`).
  - Sanitize playlist and video titles for Windows filesystems (`<>:"/\|?*`) and compute zero-padded filename prefixes (`01`, `02`, ..., `001` when playlist has >= 100 videos).

### 3.2 `youtube_service.py` (`yt-dlp` & `ffmpeg` Integration)
- **Responsibilities:**
  - Resolve `ffmpeg` executable path via `imageio_ffmpeg.get_ffmpeg_exe()`.
  - `load_playlist(url, on_progress, cancel_event) -> PlaylistInfo`:
    1. Run `yt-dlp` with `extract_flat="in_playlist"` to quickly retrieve the playlist title, video count, and ordered video IDs/URLs.
    2. Use a bounded `ThreadPoolExecutor` (max 5 workers) to extract full format metadata (`download=False`) for each video in the playlist, reporting progress (`Inspected X / Y videos...`) to the UI.
    3. Mark private/deleted/unavailable videos cleanly as `unavailable=True` instead of failing the whole playlist.
    4. Call `format_utils` to compute the aggregated `QualityOption` list with total size previews.
  - `build_ydl_options(output_dir, quality_option, padding_width, ffmpeg_path, archive_path, progress_hook) -> dict`:
    - When `height > 0`: uses `format = f"bestvideo[height<={height}][fps<={max_fps}]+bestaudio/best[height<={height}]"` (with `merge_output_format = "mp4"`, preferring H.264/AAC or best streams merged to `.mp4` so highest resolutions like 1080p60/1440p/4K work seamlessly).
    - When `height == 0` (Audio Only): uses `bestaudio/best` with `FFmpegExtractAudio` (`m4a`).
    - Output template: `<output_dir>/<index:0{padding}d> - %(title)s.%(ext)s`.
    - Throughput tuning: parallel fragment downloads, larger HTTP chunks and buffers, retry budgets, and file-access retries.
    - Collision-safe output: an existing file receives a numbered suffix such as `(1)` or `(2)` instead of being overwritten.
    - Resume support: yt-dlp keeps `.part` files and continues them with `continuedl=True` after Pause, Stop, or an interrupted connection.
  - `download_playlist(playlist, quality_option, output_dir, on_video_start, on_video_progress, on_video_done, cancel_event)`:
    - Iterates through playlist videos in order, skipping unavailable items and preserving existing files with numbered suffixes.
    - Checks `cancel_event` inside `yt-dlp`'s `progress_hook` (raising a custom `DownloadCancelled` exception) so clicking **Stop** interrupts promptly without corrupting finished files.

### 3.3 `app_ui.py` & `main.py` (Desktop GUI)
- **Window Layout (top to bottom):**
  1. **Header & URL Bar:** Playlist URL entry field + **Load Playlist** button (and **Paste** convenience button).
  2. **Playlist Summary & Quality Row:**
     - Playlist title + video count + inspection progress bar while loading formats.
     - **Quality Dropdown** (`CTkOptionMenu` / `CTkComboBox`) populated with all available quality options and their size previews, defaulting to the highest available quality.
  3. **Output Folder Row:** Path display (defaults to `C:\Users\Lenovo\Downloads\<Playlist Title>` once loaded, or `C:\Users\Lenovo\Downloads` initially) + **Browse...** button + **Open Folder** button.
  4. **Video Queue List (`CTkScrollableFrame`):** Read-only ordered list showing `#` (`01`, `02`...), title, duration, and live status badge (`Ready`, `Downloading 45%`, `Done`, `Skipped`, `Unavailable`, `Error`).
  5. **Download Controls & Progress Footer:**
     - **Download Playlist** button with **Pause**, **Resume**, and **Stop** controls during active download.
     - Overall progress bar (`3 / 15 videos`) + current video progress bar (`45% • 8.4 MB/s • ETA 00:12`).
     - Status message bar for clear feedback and error reporting.
- **Threading:** All network inspection and downloads run in daemon worker threads; UI updates are dispatched safely to the main Tkinter thread via `self.after(0, ...)`.

## 4. Error Handling

- **Empty/invalid URL or unreachable playlist:** Shows a clear inline error message and keeps controls enabled so the user can fix the URL and retry.
- **Private/deleted videos inside a playlist:** Marked `Unavailable` in the list and skipped automatically so remaining exam lectures still download.
- **Interrupted connection / user stops mid-playlist:** Completed videos remain saved; clicking **Download Playlist** again downloads selected videos again without overwriting existing files.
- **Pause / resume:** Pause preserves the active partial file and Resume continues it from its saved byte position; completed earlier playlist items are not downloaded again during the resume action.
- **Cancel cleanup:** Confirmed cancellation removes the active `.part` and intermediate files. Successful video downloads keep the final `.mp4` only.
- **Temporary-file visibility:** Windows hides active partial/intermediate files; final media is made visible after cleanup.
- **`ffmpeg` missing or merge issue:** Handled via `imageio-ffmpeg` dependency; verified at startup/download time with a clear message if missing.

## 5. Testing & Verification

- **Automated Unit Tests (`tests/`):**
  - `test_format_utils.py`: Format grouping (`2160p`, `1080p60`, `1080p`, `720p`, `Audio Only`), size aggregation (exact, approximate, bitrate fallback, missing sizes), byte/duration formatting, zero-padded filename formatting, and Windows filename sanitization.
  - `test_youtube_service.py`: `yt-dlp` option generation for video resolutions and audio-only, parallel playlist inspection with mocked `YoutubeDL` (including unavailable video handling), and cancellation hook behavior.
- **Manual Launch Verification:**
  - Verify `app_ui.py` / `main.py` launches cleanly without errors on Python 3.13.
  - Verify `launch.bat` and the Windows Desktop shortcut launch the app cleanly.
  - Build with `build_windows.ps1` to produce `dist\Youtube downloader.exe` and its shortcut.
