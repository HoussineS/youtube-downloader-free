# PyInstaller spec for the Windows desktop application.
from pathlib import Path

import imageio_ffmpeg
from PyInstaller.utils.hooks import collect_data_files


project_dir = Path(SPEC).parent
icon_path = project_dir / "assets" / "app_icon.ico"
ffmpeg_dir = Path(imageio_ffmpeg.__file__).parent / "binaries"
ffmpeg_binaries = [
    (str(path), "imageio_ffmpeg/binaries")
    for path in ffmpeg_dir.glob("ffmpeg*")
    if path.is_file()
]

a = Analysis(
    [str(project_dir / "main.py")],
    pathex=[str(project_dir)],
    binaries=ffmpeg_binaries,
    datas=collect_data_files("customtkinter") + collect_data_files("imageio_ffmpeg"),
    hiddenimports=["imageio_ffmpeg", "yt_dlp"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="Youtube downloader",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=str(icon_path),
    disable_windowed_traceback=False,
)
