"""Pure utilities for YouTube format grouping, size estimation, and filename formatting."""

from __future__ import annotations

from dataclasses import dataclass
import re

_WINDOWS_ILLEGAL_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WHITESPACE_RUNS = re.compile(r"\s+")
_WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

_HIGH_FPS_HEIGHTS = {2160, 1440, 1080, 720}
_STANDARD_HEIGHTS = {2160, 1440, 1080, 720, 480, 360, 240, 144}
_WIDTH_TO_STANDARD_HEIGHT = (
    (3800, 2160),
    (2500, 1440),
    (1900, 1080),
    (1260, 720),
    (840, 480),
    (630, 360),
    (420, 240),
    (250, 144),
)


@dataclass(frozen=True)
class QualityOption:
    """Aggregated quality choice for a playlist with total estimated size."""

    label: str
    height: int
    max_fps: int
    total_bytes: int
    is_approximate: bool
    is_max: bool = False


def format_bytes(num_bytes: int | float | None) -> str:
    """Format a byte count into a human-readable string."""
    if num_bytes is None or num_bytes <= 0:
        return "0 B"
    value = float(num_bytes)
    if value < 1024:
        return f"{int(value)} B"
    if value < 1024 ** 2:
        return f"{value / 1024:.1f} KB"
    if value < 1024 ** 3:
        return f"{value / (1024 ** 2):.1f} MB"
    return f"{value / (1024 ** 3):.2f} GB"


def format_duration(seconds: int | float | None) -> str:
    """Format duration seconds as MM:SS or HH:MM:SS."""
    if seconds is None or seconds < 0:
        return "--:--"
    total = int(round(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def playlist_padding_width(total_videos: int) -> int:
    """Return zero-padding width for playlist indices (at least 2, 3 for 100+)."""
    return max(2, len(str(max(1, total_videos))))


def format_numbered_prefix(index: int, total_videos: int) -> str:
    """Format 1-based playlist index with consistent zero-padding."""
    width = playlist_padding_width(total_videos)
    return f"{index:0{width}d}"


def sanitize_filename(name: str, fallback: str = "untitled") -> str:
    """Sanitize a string into a safe Windows filename/folder name."""
    cleaned = _WINDOWS_ILLEGAL_CHARS.sub("_", name or "")
    cleaned = _WHITESPACE_RUNS.sub(" ", cleaned).strip(" .")
    if not cleaned:
        return fallback
    if cleaned.upper() in _WINDOWS_RESERVED_NAMES:
        return f"_{cleaned}"
    return cleaned


def estimate_format_size(
    fmt: dict, duration_seconds: float | None = None
) -> tuple[int, bool]:
    """Return (bytes, is_approximate) using filesize -> filesize_approx -> tbr*duration/8."""
    filesize = fmt.get("filesize")
    if isinstance(filesize, (int, float)) and filesize > 0:
        return int(filesize), False

    approx = fmt.get("filesize_approx")
    if isinstance(approx, (int, float)) and approx > 0:
        return int(approx), True

    tbr = fmt.get("tbr")
    if (
        isinstance(tbr, (int, float))
        and tbr > 0
        and isinstance(duration_seconds, (int, float))
        and duration_seconds > 0
    ):
        estimated = int(tbr * 1000 / 8 * duration_seconds)
        if estimated > 0:
            return estimated, True

    return 0, True


def _pick_best_audio(formats: list[dict], duration: float | None) -> tuple[int, bool] | None:
    """Find the best audio-only stream and return its (bytes, is_approximate)."""
    audio_candidates: list[tuple[float, int, bool]] = []
    for fmt in formats:
        vcodec = fmt.get("vcodec")
        acodec = fmt.get("acodec")
        if vcodec == "none" and acodec and acodec != "none":
            size, approx = estimate_format_size(fmt, duration)
            bitrate = float(fmt.get("abr") or fmt.get("tbr") or 0)
            audio_candidates.append((bitrate, size, approx))

    if not audio_candidates:
        return None
    audio_candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    _, best_size, best_approx = audio_candidates[0]
    return best_size, best_approx


def _normalize_height(height: int, width: int | None) -> int:
    """Map landscape non-standard aspect-ratio heights (e.g. 1920x864) to standard tiers."""
    if height in _STANDARD_HEIGHTS:
        return height
    if isinstance(width, int) and width > height:
        for min_w, std_h in _WIDTH_TO_STANDARD_HEIGHT:
            if width >= min_w:
                return std_h
    return height


def _classify_video_tier(
    height: int, fps: float | int | None, width: int | None = None
) -> tuple[int, int]:
    """Map raw (height, fps, width) to a normalized (height, max_fps) quality tier."""
    norm_h = _normalize_height(height, width)
    fps_val = float(fps or 30)
    if norm_h in (1080, 720):
        return (norm_h, 60) if fps_val > 30 else (norm_h, 30)
    if norm_h in _HIGH_FPS_HEIGHTS and fps_val > 30:
        return (norm_h, 60)
    return (norm_h, 60)


def extract_video_tier_sizes(info_dict: dict) -> dict[tuple[int, int], tuple[int, bool]]:
    """Compute combined (video+audio) byte sizes for every quality tier in one video."""
    formats = info_dict.get("formats") or []
    duration = info_dict.get("duration")

    best_audio = _pick_best_audio(formats, duration)
    tiers: dict[tuple[int, int], tuple[int, bool]] = {}
    if best_audio is not None:
        tiers[(0, 0)] = best_audio

    tier_best_score: dict[tuple[int, int], tuple[float, int]] = {}
    for fmt in formats:
        vcodec = fmt.get("vcodec")
        height = fmt.get("height")
        if not vcodec or vcodec == "none" or not isinstance(height, int) or height <= 0:
            continue

        tier = _classify_video_tier(height, fmt.get("fps"), fmt.get("width"))
        vid_bytes, vid_approx = estimate_format_size(fmt, duration)
        acodec = fmt.get("acodec")
        has_audio = bool(acodec and acodec != "none")

        if has_audio:
            total_bytes, is_approx = vid_bytes, vid_approx
        elif vid_bytes > 0 and best_audio is not None:
            audio_bytes, audio_approx = best_audio
            total_bytes = vid_bytes + audio_bytes
            is_approx = vid_approx or audio_approx
        elif vid_bytes > 0:
            total_bytes, is_approx = vid_bytes, True
        else:
            total_bytes, is_approx = 0, True

        score = (float(fmt.get("tbr") or 0), total_bytes)
        if tier not in tier_best_score or score > tier_best_score[tier]:
            tier_best_score[tier] = score
            tiers[tier] = (total_bytes, is_approx)

    return tiers


def _tier_display_name(height: int, max_fps: int) -> str:
    """Return human-readable tier prefix."""
    if height == 0:
        return "Audio Only (M4A)"
    if height == 2160:
        return "2160p (4K)"
    if height == 1440:
        return "1440p (2K)"
    if height in (1080, 720) and max_fps > 30:
        return f"{height}p60"
    return f"{height}p"


def format_quality_label(
    height: int,
    max_fps: int,
    total_bytes: int,
    is_approximate: bool,
    is_max: bool,
) -> str:
    """Build the dropdown label for a quality option."""
    name = _tier_display_name(height, max_fps)
    if total_bytes > 0:
        prefix = "~" if is_approximate else ""
        size_part = f"{prefix}{format_bytes(total_bytes)}"
    else:
        size_part = "Size unknown"
    max_suffix = " (Max Quality)" if is_max else ""
    return f"{name} — {size_part}{max_suffix}"


def _best_matching_tier_size(
    video_tiers: dict[tuple[int, int], tuple[int, bool]], target: tuple[int, int]
) -> tuple[int, bool] | None:
    """Find exact tier size, highest <= target, or lowest available video tier."""
    if target in video_tiers:
        return video_tiers[target]

    target_h, target_fps = target
    if target_h == 0:
        return None

    candidates = [
        (tier, val)
        for tier, val in video_tiers.items()
        if tier[0] > 0 and (tier[0] < target_h or (tier[0] == target_h and tier[1] <= target_fps))
    ]
    if candidates:
        candidates.sort(key=lambda item: item[0], reverse=True)
        return candidates[0][1]

    above_candidates = [
        (tier, val) for tier, val in video_tiers.items() if tier[0] > 0
    ]
    if not above_candidates:
        return None
    above_candidates.sort(key=lambda item: item[0])
    bytes_val, _ = above_candidates[0][1]
    return bytes_val, True


def aggregate_playlist_qualities(video_infos: list[dict]) -> list[QualityOption]:
    """Aggregate per-video format sizes into sorted QualityOption entries."""
    per_video_tiers = [
        extract_video_tier_sizes(info)
        for info in video_infos
        if info and not info.get("unavailable")
    ]
    if not per_video_tiers:
        return []

    all_tiers: set[tuple[int, int]] = set()
    for tiers in per_video_tiers:
        all_tiers.update(tiers.keys())

    sorted_tiers = sorted(all_tiers, key=lambda t: (t[0], t[1]), reverse=True)
    has_video_tier = any(h > 0 for h, _ in sorted_tiers)

    options: list[QualityOption] = []
    for idx, (height, max_fps) in enumerate(sorted_tiers):
        total_bytes = 0
        is_approx = False
        matched_any = False

        for tiers in per_video_tiers:
            match = _best_matching_tier_size(tiers, (height, max_fps))
            if match is None:
                is_approx = True
                continue
            matched_any = True
            bytes_val, approx_val = match
            total_bytes += bytes_val
            if approx_val or bytes_val == 0:
                is_approx = True

        if not matched_any:
            continue

        is_max = (idx == 0) if has_video_tier else (idx == 0)
        label = format_quality_label(height, max_fps, total_bytes, is_approx, is_max)
        options.append(
            QualityOption(
                label=label,
                height=height,
                max_fps=max_fps,
                total_bytes=total_bytes,
                is_approximate=is_approx,
                is_max=is_max,
            )
        )

    return options
