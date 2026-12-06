import os
import threading
from unittest.mock import MagicMock, patch

import pytest

from format_utils import QualityOption
from yt_dlp.utils import DownloadCancelled as YtDlpDownloadCancelled
from youtube_service import (
    DownloadCancelled,
    DownloadPaused,
    FfmpegMissingError,
    PlaylistInfo,
    VideoItem,
    build_ydl_options,
    download_playlist,
    get_ffmpeg_path,
    has_video_and_playlist_params,
    load_playlist,
)


class TestFfmpegResolution:
    def test_get_ffmpeg_path_returns_existing_executable(self, tmp_path):
        fake_exe = tmp_path / "ffmpeg.exe"
        fake_exe.write_bytes(b"exe")
        with patch("youtube_service.imageio_ffmpeg.get_ffmpeg_exe", return_value=str(fake_exe)):
            assert get_ffmpeg_path() == str(fake_exe)

    def test_get_ffmpeg_path_raises_clear_error_when_missing(self):
        with patch("youtube_service.imageio_ffmpeg.get_ffmpeg_exe", side_effect=RuntimeError("no binary")):
            with pytest.raises(FfmpegMissingError, match="ffmpeg"):
                get_ffmpeg_path()


class TestDownloadControlExceptions:
    def test_app_cancellation_uses_yt_dlp_cancellation_type(self):
        assert issubclass(DownloadCancelled, YtDlpDownloadCancelled)
        assert issubclass(DownloadPaused, DownloadCancelled)


class TestBuildYdlOptions:
    def test_video_quality_options_with_mp4_merge(self, tmp_path):
        opt = QualityOption(
            label="1080p60 — 1.20 GB",
            height=1080,
            max_fps=60,
            total_bytes=1_200_000_000,
            is_approximate=False,
            is_max=True,
        )
        hook = MagicMock()
        ydl_opts = build_ydl_options(
            output_dir=str(tmp_path),
            quality_option=opt,
            index=3,
            padding_width=2,
            ffmpeg_path="C:/fake/ffmpeg.exe",
            archive_path=str(tmp_path / ".downloaded_archive.txt"),
            progress_hook=hook,
        )
        assert "bestvideo[height<=1080][fps<=60]+bestaudio" in ydl_opts["format"]
        assert ydl_opts["format"].endswith("/worstvideo+worstaudio/worst/best")
        assert ydl_opts["merge_output_format"] == "mp4"
        assert ydl_opts["ffmpeg_location"] == "C:/fake/ffmpeg.exe"
        assert ydl_opts["download_archive"] == str(tmp_path / ".downloaded_archive.txt")
        assert ydl_opts["outtmpl"].endswith("03 - %(title)s.%(ext)s")
        assert ydl_opts["windowsfilenames"] is True
        assert ydl_opts["progress_hooks"] == [hook]
        assert ydl_opts["continuedl"] is True
        assert ydl_opts["nopart"] is False

    def test_audio_only_options_with_m4a_extract(self, tmp_path):
        opt = QualityOption(
            label="Audio Only (M4A) — 50.0 MB",
            height=0,
            max_fps=0,
            total_bytes=50_000_000,
            is_approximate=False,
            is_max=False,
        )
        ydl_opts = build_ydl_options(
            output_dir=str(tmp_path),
            quality_option=opt,
            index=12,
            padding_width=3,
            ffmpeg_path="C:/fake/ffmpeg.exe",
            archive_path=str(tmp_path / ".downloaded_archive.txt"),
        )
        assert ydl_opts["format"] == "bestaudio/best"
        assert "merge_output_format" not in ydl_opts
        assert ydl_opts["outtmpl"].endswith("012 - %(title)s.%(ext)s")
        assert ydl_opts["postprocessors"] == [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "m4a",
                "preferredquality": "0",
            }
        ]


class TestLoadPlaylist:
    def test_load_playlist_inspects_videos_and_marks_unavailable(self):
        flat_info = {
            "title": "Algorithms Exam Prep",
            "entries": [
                {"id": "vid1", "title": "Lecture 1", "duration": 120, "url": "https://www.youtube.com/watch?v=vid1"},
                {"id": "vid2", "title": "[Private video]", "duration": None},
                {"id": "vid3", "title": "Lecture 3", "duration": 200, "url": "vid3"},
            ],
        }
        vid1_full = {
            "id": "vid1",
            "title": "Lecture 1",
            "duration": 120,
            "formats": [
                {"vcodec": "none", "acodec": "mp4a", "abr": 128, "filesize": 1_000_000},
                {"vcodec": "avc1", "acodec": "none", "height": 1080, "fps": 30, "filesize": 10_000_000},
                {"vcodec": "avc1", "acodec": "none", "height": 720, "fps": 30, "filesize": 5_000_000},
            ],
        }
        vid3_full = {
            "id": "vid3",
            "title": "Lecture 3",
            "duration": 200,
            "formats": [
                {"vcodec": "none", "acodec": "mp4a", "abr": 128, "filesize": 2_000_000},
                {"vcodec": "avc1", "acodec": "none", "height": 720, "fps": 30, "filesize": 8_000_000},
            ],
        }

        def make_ydl(opts):
            instance = MagicMock()
            instance.__enter__ = MagicMock(return_value=instance)
            instance.__exit__ = MagicMock(return_value=False)

            def extract_info(target_url, download=False):
                if opts.get("extract_flat"):
                    return flat_info
                if "vid1" in target_url:
                    return vid1_full
                if "vid2" in target_url:
                    raise Exception("Private video")
                if "vid3" in target_url:
                    return vid3_full
                raise ValueError(f"Unexpected URL {target_url}")

            instance.extract_info.side_effect = extract_info
            return instance

        progress_calls = []
        with patch("youtube_service.yt_dlp.YoutubeDL", side_effect=make_ydl):
            playlist = load_playlist(
                "https://www.youtube.com/playlist?list=PL123",
                on_progress=lambda done, total: progress_calls.append((done, total)),
            )

        assert isinstance(playlist, PlaylistInfo)
        assert playlist.title == "Algorithms Exam Prep"
        assert len(playlist.videos) == 3
        assert playlist.videos[0].unavailable is False
        assert playlist.videos[1].unavailable is True
        assert playlist.videos[2].unavailable is False
        assert len(progress_calls) == 3
        assert progress_calls[-1] == (3, 3)

        # Aggregated qualities should include 1080p, 720p, Audio Only
        heights = [q.height for q in playlist.quality_options]
        assert 1080 in heights
        assert 720 in heights
        assert 0 in heights

    def test_load_playlist_invalid_url_raises_value_error(self):
        with pytest.raises(ValueError):
            load_playlist("   ")


class TestDownloadPlaylist:
    def _make_playlist(self):
        return PlaylistInfo(
            title="Exam Playlist",
            url="https://www.youtube.com/playlist?list=PL123",
            videos=[
                VideoItem(1, "v1", "Lec 1", "https://www.youtube.com/watch?v=v1", 60, False),
                VideoItem(2, "v2", "Private", "https://www.youtube.com/watch?v=v2", None, True),
                VideoItem(3, "v3", "Lec 3", "https://www.youtube.com/watch?v=v3", 90, False),
            ],
            quality_options=[
                QualityOption("720p — 10.0 MB (Max Quality)", 720, 30, 10_485_760, False, True)
            ],
        )

    def test_download_playlist_preserves_duplicates_and_skips_unavailable(self, tmp_path):
        playlist = self._make_playlist()
        archive = tmp_path / ".downloaded_archive.txt"
        archive.write_text("youtube v1\n", encoding="utf-8")
        (tmp_path / "01 - Lec 1.mp4").write_bytes(b"existing download")

        downloaded_urls = []
        captured_opts = []

        def make_ydl(opts):
            captured_opts.append(opts)
            instance = MagicMock()
            instance.__enter__ = MagicMock(return_value=instance)
            instance.__exit__ = MagicMock(return_value=False)

            def fake_download(urls):
                downloaded_urls.extend(urls)
                for hook in opts.get("progress_hooks", []):
                    hook({"status": "downloading", "downloaded_bytes": 50, "total_bytes": 100, "speed": 1024, "eta": 2})
                    hook({"status": "finished", "downloaded_bytes": 100, "total_bytes": 100})

            instance.download.side_effect = fake_download
            return instance

        statuses = []
        progress_events = []
        with (
            patch("youtube_service.get_ffmpeg_path", return_value="C:/fake/ffmpeg.exe"),
            patch("youtube_service.yt_dlp.YoutubeDL", side_effect=make_ydl),
        ):
            download_playlist(
                playlist=playlist,
                quality_option=playlist.quality_options[0],
                output_dir=str(tmp_path),
                on_video_progress=lambda v, pct, spd, eta: progress_events.append((v.video_id, pct)),
                on_video_done=lambda v, status, msg: statuses.append((v.video_id, status)),
            )

        # Existing v1 is downloaded again under a numbered filename; v2 is unavailable.
        assert downloaded_urls == [
            "https://www.youtube.com/watch?v=v1",
            "https://www.youtube.com/watch?v=v3",
        ]
        assert statuses == [("v1", "done"), ("v2", "unavailable"), ("v3", "done")]
        assert "01 - Lec 1 (1).%(ext)s" in captured_opts[0]["outtmpl"]
        assert any(vid == "v3" and pct == pytest.approx(0.5) for vid, pct in progress_events)

    def test_download_playlist_cancellation_raises_in_progress_hook(self, tmp_path):
        playlist = self._make_playlist()
        cancel_event = threading.Event()
        (tmp_path / "01 - Lec 1.mp4.part").write_bytes(b"partial")

        def make_ydl(opts):
            instance = MagicMock()
            instance.__enter__ = MagicMock(return_value=instance)
            instance.__exit__ = MagicMock(return_value=False)

            def fake_download(urls):
                cancel_event.set()
                for hook in opts.get("progress_hooks", []):
                    hook({"status": "downloading", "downloaded_bytes": 10, "total_bytes": 100})

            instance.download.side_effect = fake_download
            return instance

        statuses = []
        with (
            patch("youtube_service.get_ffmpeg_path", return_value="C:/fake/ffmpeg.exe"),
            patch("youtube_service.yt_dlp.YoutubeDL", side_effect=make_ydl),
        ):
            with pytest.raises(DownloadCancelled):
                download_playlist(
                    playlist=playlist,
                    quality_option=playlist.quality_options[0],
                    output_dir=str(tmp_path),
                    on_video_done=lambda v, status, msg: statuses.append((v.video_id, status)),
                    cancel_event=cancel_event,
                )

        assert statuses == [("v1", "cancelled")]
        assert not (tmp_path / "01 - Lec 1.mp4.part").exists()

    def test_download_playlist_pause_raises_and_keeps_partial_download(self, tmp_path):
        playlist = self._make_playlist()
        pause_event = threading.Event()
        statuses = []

        def make_ydl(opts):
            instance = MagicMock()
            instance.__enter__ = MagicMock(return_value=instance)
            instance.__exit__ = MagicMock(return_value=False)

            def fake_download(urls):
                pause_event.set()
                for hook in opts.get("progress_hooks", []):
                    hook({"status": "downloading", "downloaded_bytes": 10, "total_bytes": 100})

            instance.download.side_effect = fake_download
            return instance

        with (
            patch("youtube_service.get_ffmpeg_path", return_value="C:/fake/ffmpeg.exe"),
            patch("youtube_service.yt_dlp.YoutubeDL", side_effect=make_ydl),
        ):
            with pytest.raises(DownloadPaused):
                download_playlist(
                    playlist=playlist,
                    quality_option=playlist.quality_options[0],
                    output_dir=str(tmp_path),
                    on_video_done=lambda v, status, msg: statuses.append((v.video_id, status)),
                    pause_event=pause_event,
                )

        assert statuses == [("v1", "paused")]

    def test_download_playlist_resume_uses_partial_stem(self, tmp_path):
        playlist = self._make_playlist()
        (tmp_path / "01 - Lec 1.mp4.part").write_bytes(b"partial")
        captured_opts = []

        def make_ydl(opts):
            captured_opts.append(opts)
            instance = MagicMock()
            instance.__enter__ = MagicMock(return_value=instance)
            instance.__exit__ = MagicMock(return_value=False)
            return instance

        with (
            patch("youtube_service.get_ffmpeg_path", return_value="C:/fake/ffmpeg.exe"),
            patch("youtube_service.yt_dlp.YoutubeDL", side_effect=make_ydl),
        ):
            download_playlist(
                playlist=playlist,
                quality_option=playlist.quality_options[0],
                output_dir=str(tmp_path),
            )

        assert captured_opts[0]["outtmpl"].endswith("01 - Lec 1.%(ext)s")
        assert "(1)" not in captured_opts[0]["outtmpl"]
        assert captured_opts[0]["continuedl"] is True

    def test_download_playlist_keeps_only_final_video_after_success(self, tmp_path):
        playlist = self._make_playlist()

        def make_ydl(opts):
            instance = MagicMock()
            instance.__enter__ = MagicMock(return_value=instance)
            instance.__exit__ = MagicMock(return_value=False)

            def fake_download(urls):
                stem = opts["outtmpl"].replace(".%(ext)s", "")
                (tmp_path / f"{stem.split(chr(92))[-1]}.mp4.part").write_bytes(b"partial")
                (tmp_path / f"{stem.split(chr(92))[-1]}.f137.mp4").write_bytes(b"video")
                (tmp_path / f"{stem.split(chr(92))[-1]}.f140.m4a").write_bytes(b"audio")
                (tmp_path / f"{stem.split(chr(92))[-1]}.mp4").write_bytes(b"final")

            instance.download.side_effect = fake_download
            return instance

        with (
            patch("youtube_service.get_ffmpeg_path", return_value="C:/fake/ffmpeg.exe"),
            patch("youtube_service.yt_dlp.YoutubeDL", side_effect=make_ydl),
        ):
            download_playlist(
                playlist=playlist,
                quality_option=playlist.quality_options[0],
                output_dir=str(tmp_path),
            )

        assert (tmp_path / "01 - Lec 1.mp4").exists()
        assert not (tmp_path / "01 - Lec 1.mp4.part").exists()
        assert not (tmp_path / "01 - Lec 1.f137.mp4").exists()
        assert not (tmp_path / "01 - Lec 1.f140.m4a").exists()


class TestSingleVideoSupport:
    def test_has_video_and_playlist_params_detection(self):
        assert has_video_and_playlist_params("https://www.youtube.com/watch?v=abc&list=PL123") is True
        assert has_video_and_playlist_params("https://youtu.be/abc?list=PL123") is True
        assert has_video_and_playlist_params("https://www.youtube.com/playlist?list=PL123") is False
        assert has_video_and_playlist_params("https://www.youtube.com/watch?v=abc") is False
        assert has_video_and_playlist_params("https://youtu.be/abc") is False

    def test_load_single_video_fast_path_sets_is_playlist_false(self):
        single_info = {
            "id": "v99",
            "title": "Single Lecture",
            "duration": 300,
            "webpage_url": "https://www.youtube.com/watch?v=v99",
            "formats": [
                {"vcodec": "none", "acodec": "mp4a", "abr": 128, "filesize": 2_000_000},
                {"vcodec": "avc1", "acodec": "none", "height": 2160, "fps": 30, "filesize": 40_000_000},
            ],
        }
        seen_opts = []

        def make_ydl(opts):
            seen_opts.append(opts)
            instance = MagicMock()
            instance.__enter__ = MagicMock(return_value=instance)
            instance.__exit__ = MagicMock(return_value=False)
            instance.extract_info.return_value = single_info
            return instance

        progress_calls = []
        with patch("youtube_service.yt_dlp.YoutubeDL", side_effect=make_ydl):
            info = load_playlist(
                "https://www.youtube.com/watch?v=v99&list=PL123",
                on_progress=lambda d, t: progress_calls.append((d, t)),
                single_video_only=True,
            )

        assert len(seen_opts) == 1
        assert seen_opts[0].get("noplaylist") is True
        assert info.is_playlist is False
        assert len(info.videos) == 1
        assert info.videos[0].title == "Single Lecture"
        assert info.quality_options[0].height == 2160
        assert progress_calls == [(1, 1)]

    def test_single_video_download_uses_title_and_fast_options(self, tmp_path):
        single = PlaylistInfo(
            title="Single Lecture",
            url="https://www.youtube.com/watch?v=v99",
            videos=[VideoItem(1, "v99", "Single Lecture", "https://www.youtube.com/watch?v=v99", 300, False)],
            quality_options=[
                QualityOption("2160p (4K) — 42.0 MB (Max Quality)", 2160, 60, 42_000_000, False, True)
            ],
            is_playlist=False,
        )
        captured_opts = []

        def make_ydl(opts):
            captured_opts.append(opts)
            instance = MagicMock()
            instance.__enter__ = MagicMock(return_value=instance)
            instance.__exit__ = MagicMock(return_value=False)
            return instance

        with (
            patch("youtube_service.get_ffmpeg_path", return_value="C:/fake/ffmpeg.exe"),
            patch("youtube_service.yt_dlp.YoutubeDL", side_effect=make_ydl),
        ):
            download_playlist(
                playlist=single,
                quality_option=single.quality_options[0],
                output_dir=str(tmp_path),
            )

        assert len(captured_opts) == 1
        assert captured_opts[0]["outtmpl"].endswith("Single Lecture.%(ext)s")
        assert "01 - " not in captured_opts[0]["outtmpl"]
        assert "download_archive" not in captured_opts[0]
        assert captured_opts[0]["overwrites"] is False
        assert captured_opts[0]["concurrent_fragment_downloads"] == 8
        assert captured_opts[0]["http_chunk_size"] == 10 * 1024 * 1024
