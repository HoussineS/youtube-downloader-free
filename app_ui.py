"""CustomTkinter desktop GUI for Youtube downloader."""

from __future__ import annotations

from dataclasses import dataclass
import os
import threading
import tkinter as tk
from tkinter import filedialog, messagebox

import customtkinter as ctk

from app_logging import LOGGER, LOG_PATH
from format_utils import (
    QualityOption,
    format_bytes,
    format_duration,
    format_numbered_prefix,
    sanitize_filename,
)
from youtube_service import (
    DownloadCancelled,
    DownloadPaused,
    FfmpegMissingError,
    PlaylistInfo,
    VideoItem,
    download_playlist,
    has_video_and_playlist_params,
    load_playlist,
)

_STATUS_COLORS = {
    "Ready": ("#475569", "#94A3B8"),
    "Downloading": ("#1D4ED8", "#60A5FA"),
    "Done": ("#15803D", "#4ADE80"),
    "Skipped": ("#0F766E", "#2DD4BF"),
    "Unavailable": ("#B45309", "#FBBF24"),
    "Error": ("#B91C1C", "#F87171"),
    "Stopped": ("#9A3412", "#FB923C"),
    "Paused": ("#A16207", "#FACC15"),
}


@dataclass
class _VideoRowWidgets:
    status_label: ctk.CTkLabel


class PlaylistDownloaderApp(ctk.CTk):
    """Main desktop window for loading and downloading YouTube playlists."""

    def __init__(self) -> None:
        super().__init__()
        self.title("Youtube downloader")
        self.geometry("920x680")
        self.minsize(780, 560)

        self._default_downloads_root = os.path.join(
            os.path.expanduser("~"), "Downloads"
        )
        self._custom_folder_selected = False
        self._playlist: PlaylistInfo | None = None
        self._quality_by_label: dict[str, QualityOption] = {}
        self._row_widgets: dict[int, _VideoRowWidgets] = {}
        self._cancel_event = threading.Event()
        self._pause_event = threading.Event()
        self._resume_existing = False
        self._is_busy = False
        self._completed_count = 0
        self._failed_count = 0

        self._build_layout()
        self.protocol("WM_DELETE_WINDOW", self._on_close_requested)

    def _build_layout(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        # 1. Header & URL Bar
        url_frame = ctk.CTkFrame(self)
        url_frame.grid(row=0, column=0, padx=16, pady=(16, 8), sticky="ew")
        url_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            url_frame,
            text="YouTube URL:",
            font=ctk.CTkFont(size=13, weight="bold"),
        ).grid(row=0, column=0, padx=(12, 8), pady=12)

        self.url_entry = ctk.CTkEntry(
            url_frame,
            placeholder_text="https://www.youtube.com/watch?v=... or playlist?list=...",
            height=36,
        )
        self.url_entry.grid(row=0, column=1, padx=4, pady=12, sticky="ew")
        self.url_entry.bind("<Return>", lambda _e: self._on_load_clicked())

        self.paste_btn = ctk.CTkButton(
            url_frame,
            text="Paste",
            width=76,
            height=36,
            fg_color="transparent",
            border_width=1,
            text_color=("gray10", "gray90"),
            command=self._on_paste_clicked,
        )
        self.paste_btn.grid(row=0, column=2, padx=4, pady=12)

        self.load_btn = ctk.CTkButton(
            url_frame,
            text="Load URL",
            width=120,
            height=36,
            command=self._on_load_clicked,
        )
        self.load_btn.grid(row=0, column=3, padx=(4, 12), pady=12)

        # 2. Playlist Summary & Quality Dropdown Row
        meta_frame = ctk.CTkFrame(self)
        meta_frame.grid(row=1, column=0, padx=16, pady=6, sticky="ew")
        meta_frame.grid_columnconfigure(0, weight=1)

        self.summary_label = ctk.CTkLabel(
            meta_frame,
            text="Paste any YouTube video or playlist URL and click Load URL to inspect qualities & sizes.",
            anchor="w",
            font=ctk.CTkFont(size=13, weight="bold"),
        )
        self.summary_label.grid(row=0, column=0, padx=12, pady=(10, 4), sticky="ew")

        quality_row = ctk.CTkFrame(meta_frame, fg_color="transparent")
        quality_row.grid(row=0, column=1, padx=12, pady=(8, 4), sticky="e")

        ctk.CTkLabel(
            quality_row, text="Quality:", font=ctk.CTkFont(size=13, weight="bold")
        ).pack(side="left", padx=(0, 8))

        self.quality_var = ctk.StringVar(value="Load a video or playlist first")
        self.quality_dropdown = ctk.CTkOptionMenu(
            quality_row,
            variable=self.quality_var,
            values=["Load a video or playlist first"],
            width=310,
            height=32,
            state="disabled",
        )
        self.quality_dropdown.pack(side="left")

        self.inspect_progress = ctk.CTkProgressBar(meta_frame, height=8)
        self.inspect_progress.set(0)
        self.inspect_progress.grid(
            row=1, column=0, columnspan=2, padx=12, pady=(2, 10), sticky="ew"
        )
        self.inspect_progress.grid_remove()

        # 3. Output Folder Row
        folder_frame = ctk.CTkFrame(self)
        folder_frame.grid(row=2, column=0, padx=16, pady=6, sticky="ew")
        folder_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            folder_frame,
            text="Save To:",
            font=ctk.CTkFont(size=13, weight="bold"),
        ).grid(row=0, column=0, padx=(12, 8), pady=10)

        self.folder_var = ctk.StringVar(value=self._default_downloads_root)
        self.folder_entry = ctk.CTkEntry(
            folder_frame, textvariable=self.folder_var, height=34
        )
        self.folder_entry.grid(row=0, column=1, padx=4, pady=10, sticky="ew")

        self.browse_btn = ctk.CTkButton(
            folder_frame,
            text="Browse...",
            width=96,
            height=34,
            command=self._on_browse_clicked,
        )
        self.browse_btn.grid(row=0, column=2, padx=4, pady=10)

        self.open_folder_btn = ctk.CTkButton(
            folder_frame,
            text="Open Folder",
            width=110,
            height=34,
            fg_color="transparent",
            border_width=1,
            text_color=("gray10", "gray90"),
            command=self._on_open_folder_clicked,
        )
        self.open_folder_btn.grid(row=0, column=3, padx=(4, 12), pady=10)

        # 4. Scrollable Video Queue List
        self.queue_frame = ctk.CTkScrollableFrame(self, label_text="Videos")
        self.queue_frame.grid(row=3, column=0, padx=16, pady=6, sticky="nsew")
        self.queue_frame.grid_columnconfigure(1, weight=1)

        self.empty_queue_label = ctk.CTkLabel(
            self.queue_frame,
            text="No video or playlist loaded yet.",
            text_color=("gray45", "gray60"),
        )
        self.empty_queue_label.grid(row=0, column=0, padx=12, pady=24)

        # 5. Download Controls & Progress Footer
        footer_frame = ctk.CTkFrame(self)
        footer_frame.grid(row=4, column=0, padx=16, pady=(6, 16), sticky="ew")
        footer_frame.grid_columnconfigure(0, weight=1)

        progress_col = ctk.CTkFrame(footer_frame, fg_color="transparent")
        progress_col.grid(row=0, column=0, padx=12, pady=10, sticky="ew")
        progress_col.grid_columnconfigure(0, weight=1)

        self.overall_label = ctk.CTkLabel(
            progress_col, text="Overall: 0 / 0 videos", anchor="w"
        )
        self.overall_label.grid(row=0, column=0, sticky="ew")

        self.overall_bar = ctk.CTkProgressBar(progress_col, height=10)
        self.overall_bar.set(0)
        self.overall_bar.grid(row=1, column=0, pady=(2, 8), sticky="ew")

        self.current_label = ctk.CTkLabel(
            progress_col, text="Current video: Idle", anchor="w"
        )
        self.current_label.grid(row=2, column=0, sticky="ew")

        self.current_bar = ctk.CTkProgressBar(progress_col, height=10)
        self.current_bar.set(0)
        self.current_bar.grid(row=3, column=0, pady=(2, 4), sticky="ew")

        btn_col = ctk.CTkFrame(footer_frame, fg_color="transparent")
        btn_col.grid(row=0, column=1, padx=(4, 12), pady=10, sticky="ns")

        self.download_btn = ctk.CTkButton(
            btn_col,
            text="Download Playlist",
            width=150,
            height=40,
            font=ctk.CTkFont(size=13, weight="bold"),
            state="disabled",
            command=self._on_download_clicked,
        )
        self.download_btn.pack(pady=(4, 6))

        self.pause_btn = ctk.CTkButton(
            btn_col,
            text="Pause",
            width=150,
            height=34,
            fg_color="#B45309",
            hover_color="#92400E",
            state="disabled",
            command=self._on_pause_clicked,
        )
        self.pause_btn.pack(pady=(0, 6))

        self.stop_btn = ctk.CTkButton(
            btn_col,
            text="Cancel Download",
            width=150,
            height=34,
            fg_color="#B91C1C",
            hover_color="#991B1B",
            state="disabled",
            command=self._on_stop_clicked,
        )
        self.stop_btn.pack()

        self.status_bar = ctk.CTkLabel(
            footer_frame,
            text="Ready.",
            anchor="w",
            text_color=("gray35", "gray70"),
        )
        self.status_bar.grid(
            row=1, column=0, columnspan=2, padx=12, pady=(0, 8), sticky="ew"
        )

    # ---- Button Handlers ----

    def _on_paste_clicked(self) -> None:
        try:
            text = self.clipboard_get().strip()
        except tk.TclError:
            self._set_status("Clipboard is empty.")
            return
        if text:
            self.url_entry.delete(0, "end")
            self.url_entry.insert(0, text)
            self._set_status("Pasted URL from clipboard.")

    def _on_browse_clicked(self) -> None:
        initial = self.folder_var.get().strip() or self._default_downloads_root
        if not os.path.isdir(initial):
            initial = self._default_downloads_root
        chosen = filedialog.askdirectory(initialdir=initial, title="Select Download Folder")
        if chosen:
            self._custom_folder_selected = True
            self.folder_var.set(os.path.normpath(chosen))

    def _on_open_folder_clicked(self) -> None:
        folder = self.folder_var.get().strip()
        if not folder:
            return
        os.makedirs(folder, exist_ok=True)
        try:
            os.startfile(folder)
        except Exception as exc:
            messagebox.showerror("Open Folder Error", f"Could not open folder:\n{exc}")

    def _on_load_clicked(self) -> None:
        if self._is_busy:
            return
        url = self.url_entry.get().strip()
        if not url:
            self._set_status("Please enter a YouTube video or playlist URL.")
            messagebox.showwarning(
                "Missing URL", "Please enter a YouTube video or playlist URL."
            )
            return

        single_video_only = False
        if has_video_and_playlist_params(url):
            choice = messagebox.askyesnocancel(
                "Playlist Link Detected",
                "This link points to a video inside a playlist.\n\n"
                "• Yes = Load Entire Playlist\n"
                "• No = Load This Video Only\n"
                "• Cancel = Abort",
            )
            if choice is None:
                return
            single_video_only = not choice

        self._cancel_event.clear()
        self._pause_event.clear()
        self._resume_existing = False
        self._set_busy(True, loading=True)
        self.inspect_progress.grid()
        self.inspect_progress.set(0)
        self.summary_label.configure(text="Fetching metadata...")
        self._set_status("Loading video/playlist metadata...")

        worker = threading.Thread(
            target=self._load_playlist_worker,
            args=(url, single_video_only),
            daemon=True,
        )
        worker.start()

    def _on_download_clicked(self) -> None:
        if self._is_busy or not self._playlist:
            return
        selected_label = self.quality_var.get()
        quality_option = self._quality_by_label.get(selected_label)
        if not quality_option:
            messagebox.showwarning(
                "No Quality Selected", "Please select a video quality from the dropdown."
            )
            return

        output_dir = self.folder_var.get().strip()
        if not output_dir:
            messagebox.showwarning(
                "Missing Folder", "Please select a destination folder."
            )
            return

        self._cancel_event.clear()
        self._pause_event.clear()
        self._completed_count = 0
        self._failed_count = 0
        self._set_busy(True, loading=False)
        total = len(self._playlist.videos)
        self.overall_label.configure(text=f"Overall: 0 / {total} videos")
        self.overall_bar.set(0)
        self.current_label.configure(text="Current video: Starting...")
        self.current_bar.set(0)
        self._set_status(f"Downloading in {quality_option.label}...")

        worker = threading.Thread(
            target=self._download_playlist_worker,
            args=(self._playlist, quality_option, output_dir),
            daemon=True,
        )
        worker.start()

    def _on_stop_clicked(self) -> None:
        if not self._is_busy:
            return
        confirmed = messagebox.askyesno(
            "Cancel download?",
            "Are you sure you want to cancel this operation?\n\n"
            "The current partial and temporary files will be deleted.\n"
            "Use Pause if you want to continue later.",
            icon="warning",
        )
        if not confirmed:
            return
        self._cancel_event.set()
        self._pause_event.clear()
        self.pause_btn.configure(state="disabled")
        self.stop_btn.configure(state="disabled")
        self._set_status("Cancelling... saving the partial download.")

    def _on_close_requested(self) -> None:
        if not self._is_busy:
            self.destroy()
            return
        confirmed = messagebox.askyesno(
            "Cancel and close?",
            "A download is still active. Cancel it and close Youtube downloader?\n\n"
            "The current partial and temporary files will be deleted.",
            icon="warning",
        )
        if not confirmed:
            return
        self._cancel_event.set()
        self._pause_event.clear()
        self.pause_btn.configure(state="disabled")
        self.stop_btn.configure(state="disabled")
        self._set_status("Cancelling before closing...")
        self._wait_for_cancel_before_close()

    def _wait_for_cancel_before_close(self) -> None:
        if self._is_busy:
            self.after(100, self._wait_for_cancel_before_close)
        else:
            self.destroy()

    def _on_pause_clicked(self) -> None:
        if not self._is_busy:
            return
        self._pause_event.set()
        self.pause_btn.configure(state="disabled")
        self._set_status("Pausing... saving the partial download so it can continue.")

    # ---- Background Workers ----

    def _load_playlist_worker(self, url: str, single_video_only: bool = False) -> None:
        def on_progress(done: int, total: int) -> None:
            self.after(0, lambda: self._update_inspect_progress(done, total))

        try:
            playlist = load_playlist(
                url,
                on_progress=on_progress,
                cancel_event=self._cancel_event,
                single_video_only=single_video_only,
            )
        except DownloadCancelled:
            self.after(0, self._on_load_cancelled)
            return
        except Exception as exc:
            self.after(0, lambda msg=str(exc): self._on_load_error(msg))
            return

        self.after(0, lambda: self._on_load_success(playlist))

    def _download_playlist_worker(
        self, playlist: PlaylistInfo, quality: QualityOption, output_dir: str
    ) -> None:
        def on_start(video: VideoItem) -> None:
            self.after(0, lambda v=video: self._on_video_start(v))

        def on_progress(
            video: VideoItem, pct: float, speed: float | None, eta: float | None
        ) -> None:
            self.after(
                0,
                lambda v=video, p=pct, s=speed, e=eta: self._on_video_progress(
                    v, p, s, e
                ),
            )

        def on_done(video: VideoItem, status: str, message: str) -> None:
            self.after(
                0,
                lambda v=video, st=status, msg=message: self._on_video_done(
                    v, st, msg
                ),
            )

        try:
            download_playlist(
                playlist=playlist,
                quality_option=quality,
                output_dir=output_dir,
                on_video_start=on_start,
                on_video_progress=on_progress,
                on_video_done=on_done,
                cancel_event=self._cancel_event,
                pause_event=self._pause_event,
                resume_existing=self._resume_existing,
            )
        except DownloadPaused:
            self.after(0, self._on_download_paused)
            return
        except DownloadCancelled:
            self.after(0, self._on_download_cancelled)
            return
        except FfmpegMissingError as exc:
            self.after(0, lambda msg=str(exc): self._on_download_fatal_error(msg))
            return
        except Exception as exc:
            self.after(0, lambda msg=str(exc): self._on_download_fatal_error(msg))
            return

        self.after(0, self._on_download_finished)

    # ---- Main-Thread UI Callbacks ----

    def _update_inspect_progress(self, done: int, total: int) -> None:
        ratio = done / total if total > 0 else 0
        self.inspect_progress.set(ratio)
        self.summary_label.configure(
            text=f"Inspecting video formats & sizes: {done} / {total}..."
        )

    def _on_load_cancelled(self) -> None:
        self.inspect_progress.grid_remove()
        self._set_busy(False)
        self.summary_label.configure(text="Playlist loading cancelled.")
        self._set_status("Cancelled.")

    def _on_load_error(self, message: str) -> None:
        self.inspect_progress.grid_remove()
        self._set_busy(False)
        self.summary_label.configure(text="Failed to load playlist.")
        self._set_status(f"Error: {message}")
        messagebox.showerror("Load Playlist Error", message)

    def _on_load_success(self, playlist: PlaylistInfo) -> None:
        self._playlist = playlist
        self.inspect_progress.grid_remove()
        self._set_busy(False)

        available_count = sum(1 for v in playlist.videos if not v.unavailable)
        total_count = len(playlist.videos)

        if playlist.is_playlist:
            self.queue_frame.configure(label_text="Playlist Videos (Ordered)")
            self.download_btn.configure(text="Download Playlist")
            self.summary_label.configure(
                text=f"{playlist.title} ({total_count} videos • {available_count} available)"
            )
            if not self._custom_folder_selected:
                subfolder = sanitize_filename(
                    playlist.title, fallback="YouTube Playlist"
                )
                self.folder_var.set(
                    os.path.join(self._default_downloads_root, subfolder)
                )
        else:
            self.queue_frame.configure(label_text="Single Video")
            self.download_btn.configure(text="Download Video")
            self.summary_label.configure(text=f"Video: {playlist.title}")
            if not self._custom_folder_selected:
                self.folder_var.set(self._default_downloads_root)

        self._populate_quality_dropdown(playlist.quality_options)
        self._populate_video_queue(playlist.videos)

        self.overall_label.configure(text=f"Overall: 0 / {total_count} videos")
        self.overall_bar.set(0)
        self.current_label.configure(text="Current video: Ready")
        self.current_bar.set(0)

        if playlist.quality_options and available_count > 0:
            self.download_btn.configure(state="normal")
            action_name = "Download Playlist" if playlist.is_playlist else "Download Video"
            self._set_status(
                f"Loaded {total_count} video(s). Select a quality and click {action_name}."
            )
        else:
            self.download_btn.configure(state="disabled")
            self._set_status("No downloadable video qualities found.")

    def _populate_quality_dropdown(self, options: list[QualityOption]) -> None:
        self._quality_by_label.clear()
        if not options:
            self.quality_dropdown.configure(
                values=["No qualities available"], state="disabled"
            )
            self.quality_var.set("No qualities available")
            return

        labels = [opt.label for opt in options]
        for opt in options:
            self._quality_by_label[opt.label] = opt

        self.quality_dropdown.configure(values=labels, state="normal")
        self.quality_var.set(labels[0])  # Default to highest available quality

    def _populate_video_queue(self, videos: list[VideoItem]) -> None:
        for child in self.queue_frame.winfo_children():
            child.destroy()
        self._row_widgets.clear()

        total = len(videos)
        for row_idx, video in enumerate(videos):
            prefix = format_numbered_prefix(video.index, total)
            dur = format_duration(video.duration)

            ctk.CTkLabel(
                self.queue_frame,
                text=prefix,
                width=38,
                anchor="w",
                font=ctk.CTkFont(family="Consolas", size=12, weight="bold"),
            ).grid(row=row_idx, column=0, padx=(8, 6), pady=4, sticky="w")

            ctk.CTkLabel(
                self.queue_frame,
                text=video.title,
                anchor="w",
            ).grid(row=row_idx, column=1, padx=4, pady=4, sticky="ew")

            ctk.CTkLabel(
                self.queue_frame,
                text=dur,
                width=66,
                anchor="e",
                text_color=("gray40", "gray65"),
            ).grid(row=row_idx, column=2, padx=6, pady=4, sticky="e")

            initial_status = "Unavailable" if video.unavailable else "Ready"
            status_lbl = ctk.CTkLabel(
                self.queue_frame,
                text=initial_status,
                width=125,
                anchor="e",
                text_color=_STATUS_COLORS[initial_status],
                font=ctk.CTkFont(size=12, weight="bold"),
            )
            status_lbl.grid(row=row_idx, column=3, padx=(6, 10), pady=4, sticky="e")
            self._row_widgets[video.index] = _VideoRowWidgets(status_label=status_lbl)

    def _set_row_status(self, video_index: int, text: str, color_key: str) -> None:
        row = self._row_widgets.get(video_index)
        if row:
            row.status_label.configure(
                text=text, text_color=_STATUS_COLORS.get(color_key, ("gray20", "gray80"))
            )

    def _on_video_start(self, video: VideoItem) -> None:
        self._set_row_status(video.index, "Downloading 0%", "Downloading")
        self.current_label.configure(text=f"Downloading: {video.title}")
        self.current_bar.set(0)

    def _on_video_progress(
        self, video: VideoItem, pct: float, speed: float | None, eta: float | None
    ) -> None:
        percent_int = int(round(pct * 100))
        self.current_bar.set(pct)
        self._set_row_status(video.index, f"Downloading {percent_int}%", "Downloading")

        speed_txt = f"{format_bytes(speed)}/s" if speed else "--"
        eta_txt = format_duration(eta) if eta is not None else "--:--"
        self.current_label.configure(
            text=f"{video.title} — {percent_int}% • {speed_txt} • ETA {eta_txt}"
        )

    def _on_video_done(self, video: VideoItem, status: str, message: str) -> None:
        if status == "done":
            self._set_row_status(video.index, "Done", "Done")
            self.current_bar.set(1.0)
        elif status == "skipped":
            self._set_row_status(video.index, "Skipped", "Skipped")
        elif status == "unavailable":
            self._set_row_status(video.index, "Unavailable", "Unavailable")
        elif status == "cancelled":
            self._set_row_status(video.index, "Stopped", "Stopped")
            return
        elif status == "paused":
            self._set_row_status(video.index, "Paused", "Paused")
            return
        else:
            self._set_row_status(video.index, "Error", "Error")
            self._failed_count += 1
            self._set_status(f"Video #{video.index} failed: {message}")

        self._completed_count += 1
        total = len(self._playlist.videos) if self._playlist else 1
        self.overall_bar.set(min(1.0, self._completed_count / max(1, total)))
        self.overall_label.configure(
            text=f"Overall: {self._completed_count} / {total} videos"
        )

    def _on_download_cancelled(self) -> None:
        self._resume_existing = False
        self._set_busy(False)
        self.download_btn.configure(
            text="Download Playlist" if self._playlist and self._playlist.is_playlist else "Download Video"
        )
        self.current_label.configure(text="Current video: Cancelled")
        self._set_status(
            "Cancelled — partial and temporary files were deleted."
        )

    def _on_download_paused(self) -> None:
        self._resume_existing = True
        self._set_busy(False)
        self.download_btn.configure(text="Continue Download")
        self.current_label.configure(text="Current video: Paused — partial download saved")
        self._set_status("Paused. Click Continue Download to continue from where you stopped.")

    def _on_download_fatal_error(self, message: str) -> None:
        LOGGER.error("Fatal download error: %s", message)
        self._set_busy(False)
        self._set_status(f"Error: {message}")
        messagebox.showerror("Download Error", message)

    def _on_download_finished(self) -> None:
        self._resume_existing = False
        self._set_busy(False)
        self.download_btn.configure(
            text="Download Playlist" if self._playlist and self._playlist.is_playlist else "Download Video"
        )
        self.current_label.configure(text="Current video: All done!")
        self.current_bar.set(1.0)
        is_pl = bool(self._playlist and self._playlist.is_playlist)
        kind_label = "playlist" if is_pl else "video"
        if self._failed_count:
            self._set_status(
                f"{kind_label.capitalize()} finished with {self._failed_count} error(s)."
            )
            messagebox.showwarning(
                "Download Finished With Errors",
                f"Finished downloading {kind_label}, but {self._failed_count} video(s) failed.\n\n"
                f"The details are saved in:\n{LOG_PATH}",
            )
        else:
            self._set_status(f"{kind_label.capitalize()} download complete.")
            messagebox.showinfo(
                "Download Complete",
                f"Finished downloading {kind_label}.\nSaved to:\n{self.folder_var.get().strip()}",
            )

    def _set_busy(self, busy: bool, loading: bool = False) -> None:
        self._is_busy = busy
        entry_state = "disabled" if busy else "normal"
        self.url_entry.configure(state=entry_state)
        self.paste_btn.configure(state=entry_state)
        self.load_btn.configure(state=entry_state)
        self.browse_btn.configure(state=entry_state)
        self.folder_entry.configure(state=entry_state)
        self.stop_btn.configure(state="normal" if busy else "disabled")
        self.pause_btn.configure(
            state="normal" if busy and not loading else "disabled"
        )

        if busy:
            self.download_btn.configure(state="disabled")
            self.quality_dropdown.configure(state="disabled")
        else:
            has_playlist = bool(self._playlist and self._playlist.quality_options)
            self.download_btn.configure(
                state="normal" if has_playlist else "disabled"
            )
            self.quality_dropdown.configure(
                state="normal" if has_playlist else "disabled"
            )

    def _set_status(self, message: str) -> None:
        self.status_bar.configure(text=message)
