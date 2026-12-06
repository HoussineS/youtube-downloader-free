"""YouTube playlist inspection and download service powered by yt-dlp and imageio-ffmpeg."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import ctypes
from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import threading
from typing import Callable
from urllib.parse import parse_qs, urlparse

import imageio_ffmpeg
import yt_dlp
from yt_dlp.utils import DownloadCancelled as YtDlpDownloadCancelled

from app_logging import LOGGER
from format_utils import (
    QualityOption,
    aggregate_playlist_qualities,
    playlist_padding_width,
    sanitize_filename,
)


# A small pool of fragment requests keeps the connection busy without creating
# hundreds of requests or making YouTube throttle the download.
FAST_DOWNLOAD_OPTIONS = {
    "concurrent_fragment_downloads": 8,
    "http_chunk_size": 10 * 1024 * 1024,
    "buffersize": 16 * 1024 * 1024,
    "socket_timeout": 30,
    "retries": 10,
    "fragment_retries": 10,
    "file_access_retries": 5,
}


class DownloadCancelled(YtDlpDownloadCancelled):
    """Raised when the user cancels playlist loading or downloading."""


class DownloadPaused(DownloadCancelled):
    """Raised when a download is paused so yt-dlp can keep its partial file."""


class FfmpegMissingError(RuntimeError):
    """Raised when the bundled ffmpeg executable cannot be located."""


@dataclass
class VideoItem:
    """Single video entry inside a playlist."""

    index: int
    video_id: str
    title: str
    url: str
    duration: float | None
    unavailable: bool = False
    raw_info: dict | None = None


@dataclass
class PlaylistInfo:
    """Loaded playlist or single-video metadata and aggregated quality options."""

    title: str
    url: str
    videos: list[VideoItem]
    quality_options: list[QualityOption]
    is_playlist: bool = True


def has_video_and_playlist_params(url: str) -> bool:
    """Return True if a YouTube URL points to both a specific video and a playlist."""
    parsed = urlparse((url or "").strip())
    query = parse_qs(parsed.query)
    if not query.get("list"):
        return False
    host = parsed.netloc.lower()
    path = parsed.path.lower()
    if query.get("v"):
        return True
    if "youtu.be" in host and path.strip("/"):
        return True
    if "/shorts/" in path:
        return True
    return False


def _default_js_runtimes() -> dict:
    """Use Node.js for yt-dlp YouTube JS challenges when available on PATH."""
    return {"node": {}} if shutil.which("node") else {}


def get_ffmpeg_path() -> str:
    """Resolve and verify the ffmpeg executable path from imageio-ffmpeg."""
    try:
        path = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:
        raise FfmpegMissingError(
            "Could not locate ffmpeg via imageio-ffmpeg. "
            "Please reinstall 'imageio-ffmpeg' or install ffmpeg."
        ) from exc

    if not path or not os.path.isfile(path):
        raise FfmpegMissingError(
            f"ffmpeg executable was not found at '{path}'. "
            "Please reinstall 'imageio-ffmpeg'."
        )
    return path


def _resolve_entry_url(entry: dict) -> str:
    raw_url = (entry.get("url") or entry.get("webpage_url") or "").strip()
    if raw_url.startswith("http://") or raw_url.startswith("https://"):
        return raw_url
    vid_id = (entry.get("id") or raw_url).strip()
    return f"https://www.youtube.com/watch?v={vid_id}" if vid_id else ""


def _inspect_single_video(
    index: int, entry: dict | None, cancel_event: threading.Event | None
) -> VideoItem:
    if cancel_event and cancel_event.is_set():
        raise DownloadCancelled("Playlist loading cancelled.")

    if not entry:
        return VideoItem(
            index=index,
            video_id="",
            title="[Unavailable video]",
            url="",
            duration=None,
            unavailable=True,
        )

    vid_id = str(entry.get("id") or "")
    fallback_title = str(entry.get("title") or f"Video {index}")
    duration = entry.get("duration")
    entry_url = _resolve_entry_url(entry)

    if not entry_url or fallback_title in ("[Private video]", "[Deleted video]"):
        return VideoItem(
            index=index,
            video_id=vid_id,
            title=fallback_title,
            url=entry_url,
            duration=duration,
            unavailable=True,
        )

    opts = {
        "quiet": True,
        "no_warnings": True,
        "ignoreerrors": False,
        "js_runtimes": _default_js_runtimes(),
    }
    if opts["js_runtimes"]:
        opts["remote_components"] = {"ejs:github"}
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            full_info = ydl.extract_info(entry_url, download=False)
    except Exception:
        return VideoItem(
            index=index,
            video_id=vid_id,
            title=fallback_title,
            url=entry_url,
            duration=duration,
            unavailable=True,
        )

    if not full_info:
        return VideoItem(
            index=index,
            video_id=vid_id,
            title=fallback_title,
            url=entry_url,
            duration=duration,
            unavailable=True,
        )

    return VideoItem(
        index=index,
        video_id=str(full_info.get("id") or vid_id),
        title=str(full_info.get("title") or fallback_title),
        url=entry_url,
        duration=full_info.get("duration") or duration,
        unavailable=False,
        raw_info=full_info,
    )


def load_playlist(
    url: str,
    on_progress: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
    single_video_only: bool = False,
) -> PlaylistInfo:
    """Load a YouTube playlist or single video and inspect formats for size previews."""
    cleaned_url = (url or "").strip()
    if not cleaned_url:
        raise ValueError("Please enter a YouTube video or playlist URL.")

    flat_opts: dict = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": "in_playlist",
        "noplaylist": single_video_only,
        "ignoreerrors": True,
        "js_runtimes": _default_js_runtimes(),
    }
    if single_video_only and flat_opts["js_runtimes"]:
        flat_opts["remote_components"] = {"ejs:github"}

    with yt_dlp.YoutubeDL(flat_opts) as ydl:
        info = ydl.extract_info(cleaned_url, download=False)

    if not info:
        raise ValueError(
            "Could not load URL. Check the link and your internet connection."
        )

    is_playlist = not single_video_only and "entries" in info
    if is_playlist:
        entries = list(info.get("entries") or [])
        playlist_title = str(info.get("title") or "YouTube Playlist")
        if not entries:
            raise ValueError("This playlist contains no videos.")

        total = len(entries)
        results: dict[int, VideoItem] = {}
        completed = 0

        with ThreadPoolExecutor(max_workers=5) as executor:
            future_to_idx = {
                executor.submit(_inspect_single_video, idx, entry, cancel_event): idx
                for idx, entry in enumerate(entries, start=1)
            }
            for future in as_completed(future_to_idx):
                if cancel_event and cancel_event.is_set():
                    raise DownloadCancelled("Playlist loading cancelled.")
                idx = future_to_idx[future]
                results[idx] = future.result()
                completed += 1
                if on_progress:
                    on_progress(completed, total)

        ordered_videos = [results[idx] for idx in range(1, total + 1)]
    else:
        if cancel_event and cancel_event.is_set():
            raise DownloadCancelled("Loading cancelled.")
        playlist_title = str(info.get("title") or "YouTube Video")
        if info.get("formats"):
            single_item = VideoItem(
                index=1,
                video_id=str(info.get("id") or ""),
                title=playlist_title,
                url=str(info.get("webpage_url") or cleaned_url),
                duration=info.get("duration"),
                unavailable=False,
                raw_info=info,
            )
        else:
            single_item = _inspect_single_video(1, info, cancel_event)
        ordered_videos = [single_item]
        if on_progress:
            on_progress(1, 1)

    raw_infos = [v.raw_info for v in ordered_videos if not v.unavailable and v.raw_info]
    quality_options = aggregate_playlist_qualities(raw_infos)

    return PlaylistInfo(
        title=playlist_title,
        url=cleaned_url,
        videos=ordered_videos,
        quality_options=quality_options,
        is_playlist=is_playlist,
    )


def build_ydl_options(
    output_dir: str,
    quality_option: QualityOption,
    index: int,
    padding_width: int,
    ffmpeg_path: str,
    archive_path: str | None,
    progress_hook: Callable[[dict], None] | None = None,
    include_index: bool = True,
    filename_stem: str | None = None,
) -> dict:
    """Build yt-dlp options for downloading one video at the chosen quality."""
    if filename_stem is not None:
        outtmpl = os.path.join(output_dir, f"{filename_stem}.%(ext)s")
    elif include_index:
        prefix = f"{index:0{padding_width}d}"
        outtmpl = os.path.join(output_dir, f"{prefix} - %(title)s.%(ext)s")
    else:
        outtmpl = os.path.join(output_dir, "%(title)s.%(ext)s")

    opts: dict = {
        "outtmpl": outtmpl,
        "windowsfilenames": True,
        "ffmpeg_location": ffmpeg_path,
        "ignoreerrors": False,
        "quiet": True,
        "no_warnings": True,
        "js_runtimes": _default_js_runtimes(),
        "progress_hooks": [progress_hook] if progress_hook else [],
        "overwrites": filename_stem is None,
        "continuedl": True,
        "nopart": False,
    }
    opts.update(FAST_DOWNLOAD_OPTIONS)
    if archive_path is not None:
        opts["download_archive"] = str(archive_path)
    if opts["js_runtimes"]:
        opts["remote_components"] = {"ejs:github"}

    if quality_option.height == 0:
        opts["format"] = "bestaudio/best"
        opts["postprocessors"] = [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "m4a",
                "preferredquality": "0",
            }
        ]
    else:
        h = quality_option.height
        fps = quality_option.max_fps
        opts["format"] = (
            f"bestvideo[height<={h}][fps<={fps}]+bestaudio/"
            f"best[height<={h}][fps<={fps}]/"
            f"bestvideo[height<={h}]+bestaudio/"
            f"best[height<={h}]/"
            f"worstvideo+worstaudio/worst/best"
        )
        opts["merge_output_format"] = "mp4"

    return opts


def _is_existing_download(path: Path, stem: str) -> bool:
    """Return true for a final file or a partial yt-dlp file with this stem."""
    name = path.name
    return name == stem or name.startswith(f"{stem}.")


def _is_partial_download(path: Path, stem: str) -> bool:
    """Return true for a yt-dlp partial file that can be continued."""
    name = path.name
    return name.startswith(f"{stem}.") and (
        name.endswith(".part") or name.endswith(".ytdl")
    )


def _filename_base_stem(video: VideoItem, include_index: bool, padding_width: int) -> str:
    title = sanitize_filename(video.title, fallback=f"Video {video.index}")
    if include_index:
        prefix = f"{video.index:0{padding_width}d}"
        return f"{prefix} - {title}"
    return title


def _has_finished_download(output_dir: str, stem: str) -> bool:
    """Return true when the base stem already has a completed output file."""
    return any(
        _is_existing_download(path, stem) and not _is_partial_download(path, stem)
        for path in Path(output_dir).iterdir()
        if path.is_file()
    )


def _set_hidden(path: Path, hidden: bool) -> None:
    """Set or clear the Windows hidden attribute without changing the filename."""
    if os.name != "nt":
        return
    try:
        kernel32 = ctypes.windll.kernel32
        attributes = kernel32.GetFileAttributesW(str(path))
        if attributes == -1:
            return
        hidden_flag = 0x2
        updated = attributes | hidden_flag if hidden else attributes & ~hidden_flag
        kernel32.SetFileAttributesW(str(path), updated)
    except (AttributeError, OSError):
        pass


def _hide_download_artifacts(output_dir: str, stem: str) -> None:
    """Hide partial/intermediate files while keeping final media visible."""
    final_names = {f"{stem}.mp4", f"{stem}.m4a"}
    for path in Path(output_dir).iterdir():
        if path.is_file() and _is_existing_download(path, stem):
            if path.name not in final_names:
                _set_hidden(path, True)


def _cleanup_download_artifacts(
    output_dir: str, stem: str, keep_final: bool = True
) -> None:
    """Remove yt-dlp partial/intermediate files for one output stem."""
    final_names = {f"{stem}.mp4", f"{stem}.m4a"}
    for path in Path(output_dir).iterdir():
        if not path.is_file() or not _is_existing_download(path, stem):
            continue
        if keep_final and path.name in final_names:
            _set_hidden(path, False)
            continue
        try:
            path.unlink()
        except OSError:
            # A locked temporary file should not hide the actual download result.
            pass


def _unique_filename_stem(
    output_dir: str, video: VideoItem, include_index: bool, padding_width: int
) -> str:
    """Choose a stable stem and append ``(1)``, ``(2)``, ... when needed."""
    base = _filename_base_stem(video, include_index, padding_width)

    existing = [path for path in Path(output_dir).iterdir() if path.is_file()]
    suffix = 0
    while True:
        candidate = base if suffix == 0 else f"{base} ({suffix})"
        matching = [
            path for path in existing if _is_existing_download(path, candidate)
        ]
        has_final = any(
            not _is_partial_download(path, candidate) for path in matching
        )
        if not has_final:
            partial = next(
                (path for path in matching if _is_partial_download(path, candidate)),
                None,
            )
            if partial is not None:
                return candidate
        if not matching:
            return candidate
        suffix += 1


def download_playlist(
    playlist: PlaylistInfo,
    quality_option: QualityOption,
    output_dir: str,
    on_video_start: Callable[[VideoItem], None] | None = None,
    on_video_progress: Callable[[VideoItem, float, float | None, float | None], None]
    | None = None,
    on_video_done: Callable[[VideoItem, str, str], None] | None = None,
    cancel_event: threading.Event | None = None,
    pause_event: threading.Event | None = None,
    resume_existing: bool = False,
) -> None:
    """Download videos in order with resumable pause and duplicate-safe names."""
    ffmpeg_path = get_ffmpeg_path()
    os.makedirs(output_dir, exist_ok=True)
    padding_width = playlist_padding_width(len(playlist.videos))

    for video in playlist.videos:
        if cancel_event and cancel_event.is_set():
            raise DownloadCancelled("Download stopped by user.")
        if pause_event and pause_event.is_set():
            raise DownloadPaused("Download paused by user.")

        if video.unavailable:
            if on_video_done:
                on_video_done(video, "unavailable", "Video is private or unavailable")
            continue

        base_stem = _filename_base_stem(
            video, playlist.is_playlist, padding_width
        )
        if resume_existing and _has_finished_download(output_dir, base_stem):
            if on_video_done:
                on_video_done(
                    video,
                    "skipped",
                    "Already complete; resumed remaining downloads",
                )
            continue

        if on_video_start:
            on_video_start(video)

        filename_stem = _unique_filename_stem(
            output_dir, video, playlist.is_playlist, padding_width
        )
        artifacts_hidden = False

        def progress_hook(d: dict, current_video: VideoItem = video) -> None:
            nonlocal artifacts_hidden
            if cancel_event and cancel_event.is_set():
                raise DownloadCancelled("Download stopped by user.")
            if pause_event and pause_event.is_set():
                raise DownloadPaused("Download paused by user.")

            status = d.get("status")
            if status == "downloading":
                if not artifacts_hidden:
                    _hide_download_artifacts(output_dir, filename_stem)
                    artifacts_hidden = True
                downloaded = float(d.get("downloaded_bytes") or 0)
                total = float(
                    d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                )
                pct = min(1.0, downloaded / total) if total > 0 else 0.0
                if on_video_progress:
                    on_video_progress(
                        current_video, pct, d.get("speed"), d.get("eta")
                    )
            elif status == "finished":
                if on_video_progress:
                    on_video_progress(current_video, 1.0, None, 0)

        ydl_opts = build_ydl_options(
            output_dir=output_dir,
            quality_option=quality_option,
            index=video.index,
            padding_width=padding_width,
            ffmpeg_path=ffmpeg_path,
            archive_path=None,
            progress_hook=progress_hook,
            include_index=playlist.is_playlist,
            filename_stem=filename_stem,
        )

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([video.url])
            if cancel_event and cancel_event.is_set():
                raise DownloadCancelled("Download stopped by user.")
        except DownloadPaused:
            _hide_download_artifacts(output_dir, filename_stem)
            if on_video_done:
                on_video_done(video, "paused", "Paused; partial download saved")
            raise
        except DownloadCancelled:
            _cleanup_download_artifacts(output_dir, filename_stem, keep_final=True)
            if on_video_done:
                on_video_done(video, "cancelled", "Stopped by user")
            raise
        except Exception as exc:
            LOGGER.exception("Video download failed: %s (%s)", video.url, exc)
            message = str(exc) or exc.__class__.__name__
            if on_video_done:
                on_video_done(video, "error", message)
            continue

        _cleanup_download_artifacts(output_dir, filename_stem, keep_final=True)
        if on_video_done:
            on_video_done(video, "done", "Downloaded")
