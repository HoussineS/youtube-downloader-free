"""Entry point for the YouTube Exam Playlist Downloader desktop application."""

import customtkinter as ctk

from app_ui import PlaylistDownloaderApp


def main() -> None:
    ctk.set_appearance_mode("System")
    ctk.set_default_color_theme("blue")
    app = PlaylistDownloaderApp()
    app.mainloop()


if __name__ == "__main__":
    main()
