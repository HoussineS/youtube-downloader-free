import pytest

from format_utils import (
    QualityOption,
    aggregate_playlist_qualities,
    estimate_format_size,
    extract_video_tier_sizes,
    format_bytes,
    format_duration,
    format_numbered_prefix,
    playlist_padding_width,
    sanitize_filename,
)


class TestFormattingHelpers:
    def test_format_bytes_units(self):
        assert format_bytes(0) == "0 B"
        assert format_bytes(None) == "0 B"
        assert format_bytes(512) == "512 B"
        assert format_bytes(1536) == "1.5 KB"
        assert format_bytes(5 * 1024 * 1024) == "5.0 MB"
        assert format_bytes(2 * 1024 * 1024 * 1024 + 512 * 1024 * 1024) == "2.50 GB"

    def test_format_duration(self):
        assert format_duration(None) == "--:--"
        assert format_duration(-5) == "--:--"
        assert format_duration(0) == "00:00"
        assert format_duration(65) == "01:05"
        assert format_duration(3661) == "01:01:01"

    def test_playlist_padding_and_prefix(self):
        assert playlist_padding_width(1) == 2
        assert playlist_padding_width(99) == 2
        assert playlist_padding_width(100) == 3
        assert playlist_padding_width(250) == 3
        assert format_numbered_prefix(1, 15) == "01"
        assert format_numbered_prefix(9, 100) == "009"
        assert format_numbered_prefix(100, 120) == "100"

    def test_sanitize_filename_windows_chars(self):
        dirty = 'Lec 01: Intro <Part 1> | "Exam" / Prep? * \\ '
        cleaned = sanitize_filename(dirty)
        for ch in '<>:"/\\|?*':
            assert ch not in cleaned
        assert not cleaned.endswith(".")
        assert not cleaned.endswith(" ")
        assert sanitize_filename("   ...   ", fallback="playlist") == "playlist"


class TestSizeEstimation:
    def test_estimate_format_size_priority(self):
        # 1. Exact filesize wins over filesize_approx and tbr
        fmt_exact = {"filesize": 10_000_000, "filesize_approx": 9_000_000, "tbr": 500}
        assert estimate_format_size(fmt_exact, duration_seconds=60) == (10_000_000, False)

        # 2. filesize_approx wins over tbr
        fmt_approx = {"filesize": None, "filesize_approx": 8_000_000, "tbr": 500}
        assert estimate_format_size(fmt_approx, duration_seconds=60) == (8_000_000, True)

        # 3. Fallback to tbr (kbps) * 1000 / 8 * duration
        fmt_tbr = {"tbr": 800}
        assert estimate_format_size(fmt_tbr, duration_seconds=10) == (1_000_000, True)

        # 4. Missing everything returns (0, True)
        assert estimate_format_size({}, duration_seconds=10) == (0, True)


class TestQualityAggregation:
    def _sample_video(self):
        return {
            "id": "v1",
            "title": "Lecture 1",
            "duration": 100,
            "formats": [
                # Audio-only formats
                {"format_id": "140", "vcodec": "none", "acodec": "mp4a.40.2", "abr": 128, "filesize": 1_000_000},
                {"format_id": "251", "vcodec": "none", "acodec": "opus", "abr": 160, "filesize": 1_500_000},
                # Video-only formats across all standard tiers
                {"format_id": "401", "vcodec": "av01", "acodec": "none", "height": 2160, "fps": 30, "filesize": 50_000_000},
                {"format_id": "271", "vcodec": "vp9", "acodec": "none", "height": 1440, "fps": 30, "filesize": 30_000_000},
                {"format_id": "299", "vcodec": "avc1", "acodec": "none", "height": 1080, "fps": 60, "filesize": 20_000_000},
                {"format_id": "137", "vcodec": "avc1", "acodec": "none", "height": 1080, "fps": 30, "filesize": 12_000_000},
                {"format_id": "298", "vcodec": "avc1", "acodec": "none", "height": 720, "fps": 60, "filesize": 10_000_000},
                {"format_id": "136", "vcodec": "avc1", "acodec": "none", "height": 720, "fps": 30, "filesize": 7_000_000},
                {"format_id": "135", "vcodec": "avc1", "acodec": "none", "height": 480, "fps": 30, "filesize": 4_000_000},
                {"format_id": "134", "vcodec": "avc1", "acodec": "none", "height": 360, "fps": 30, "filesize": 2_500_000},
                {"format_id": "133", "vcodec": "avc1", "acodec": "none", "height": 240, "fps": 30, "filesize": 1_500_000},
                {"format_id": "160", "vcodec": "avc1", "acodec": "none", "height": 144, "fps": 30, "filesize": 800_000},
            ],
        }

    def test_extract_video_tier_sizes_all_tiers(self):
        tiers = extract_video_tier_sizes(self._sample_video())
        assert (2160, 60) in tiers
        assert (1440, 60) in tiers
        assert (1080, 60) in tiers
        assert (1080, 30) in tiers
        assert (720, 60) in tiers
        assert (720, 30) in tiers
        assert (480, 60) in tiers
        assert (360, 60) in tiers
        assert (240, 60) in tiers
        assert (144, 60) in tiers
        assert (0, 0) in tiers

        # Video-only + best audio (1_500_000)
        assert tiers[(2160, 60)] == (51_500_000, False)
        assert tiers[(1080, 60)] == (21_500_000, False)
        assert tiers[(1080, 30)] == (13_500_000, False)
        assert tiers[(0, 0)] == (1_500_000, False)

    def test_aggregate_playlist_qualities_sorts_and_marks_max(self):
        v1 = self._sample_video()
        v2 = {
            "id": "v2",
            "title": "Lecture 2",
            "duration": 100,
            "formats": [
                {"format_id": "140", "vcodec": "none", "acodec": "mp4a.40.2", "abr": 128, "filesize_approx": 1_000_000},
                # v2 tops out at 720p30
                {"format_id": "136", "vcodec": "avc1", "acodec": "none", "height": 720, "fps": 30, "filesize_approx": 5_000_000},
                {"format_id": "134", "vcodec": "avc1", "acodec": "none", "height": 360, "fps": 30, "filesize": 2_000_000},
            ],
        }

        options = aggregate_playlist_qualities([v1, v2])
        assert all(isinstance(opt, QualityOption) for opt in options)

        # Sorted highest to lowest, Audio Only last
        heights = [(o.height, o.max_fps) for o in options]
        assert heights[0] == (2160, 60)
        assert heights[-1] == (0, 0)
        assert heights.index((1080, 60)) < heights.index((1080, 30))
        assert heights.index((720, 60)) < heights.index((720, 30))

        # Only highest option has is_max=True
        assert options[0].is_max is True
        assert all(not o.is_max for o in options[1:])
        assert "2160p (4K)" in options[0].label
        assert "(Max Quality)" in options[0].label

        # v2 fell back to its best <= 2160 (which is 720p = 5M + 1M = 6M approx)
        assert options[0].total_bytes == 51_500_000 + 6_000_000
        assert options[0].is_approximate is True
        assert "~" in options[0].label

        # 360p has exact sizes on both v1 (2.5M+1.5M=4M) and v2 (2M+1M=3M, wait audio on v2 is approx!)
        opt_360 = next(o for o in options if o.height == 360)
        assert opt_360.total_bytes == 4_000_000 + 3_000_000

    def test_aggregate_playlist_exact_sizes_have_no_tilde(self):
        v = {
            "id": "v1",
            "duration": 10,
            "formats": [
                {"vcodec": "avc1", "acodec": "mp4a", "height": 720, "fps": 30, "filesize": 10_485_760},
            ],
        }
        options = aggregate_playlist_qualities([v])
        assert len(options) == 1
        assert options[0].is_approximate is False
        assert options[0].total_bytes == 10_485_760
        assert "~" not in options[0].label
        assert "10.0 MB" in options[0].label
        assert "(Max Quality)" in options[0].label

    def test_ultrawide_landscape_normalizes_to_standard_tier_and_low_fallback(self):
        # Video 1 is ultrawide 1920x864 (1080p) and 256x128 (144p)
        v1 = {
            "id": "v1",
            "duration": 60,
            "formats": [
                {"vcodec": "avc1", "acodec": "mp4a", "width": 1920, "height": 864, "fps": 30, "filesize": 10_000_000},
                {"vcodec": "avc1", "acodec": "mp4a", "width": 256, "height": 128, "fps": 30, "filesize": 1_000_000},
            ],
        }
        # Video 2 only has 360p (higher than 144p)
        v2 = {
            "id": "v2",
            "duration": 60,
            "formats": [
                {"vcodec": "avc1", "acodec": "mp4a", "width": 640, "height": 360, "fps": 30, "filesize": 4_000_000},
            ],
        }
        options = aggregate_playlist_qualities([v1, v2])
        heights = [o.height for o in options]
        assert 864 not in heights
        assert 128 not in heights
        assert heights == [1080, 360, 144]

        # For 144p, v2 falls back to its lowest available tier (360p = 4M)
        opt_144 = next(o for o in options if o.height == 144)
        assert opt_144.total_bytes == 5_000_000
        assert opt_144.is_approximate is True
