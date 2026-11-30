"""
One-click PyInstaller release packager for Stronghold Protocol Dynamic BGM Manager.
Produces a portable Windows folder in dist/StrongholdBGM/ (double-click StrongholdBGM.exe,
zero Python / ffmpeg / yt-dlp installation required; ships without copyrighted audio files).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys


def main() -> int:
    base_dir = os.path.dirname(os.path.abspath(__file__))

    # Check PyInstaller availability
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("[提示] 尚未安装 PyInstaller，请先运行：pip install pyinstaller")
        return 1

    import rapidocr

    rapidocr_dir = os.path.dirname(rapidocr.__file__)
    models_dir = os.path.join(rapidocr_dir, "models")

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--onedir",
        "--name",
        "StrongholdBGM",
        "--add-data",
        f"{os.path.join(base_dir, 'templates')};templates",
        "--add-data",
        f"{os.path.join(base_dir, 'presets')};presets",
        "--add-data",
        f"{rapidocr_dir};rapidocr",
        # Exclude unused heavy Qt WebEngine / PDF modules (~130MB saved!)
        "--exclude-module",
        "PySide6.QtWebEngineCore",
        "--exclude-module",
        "PySide6.QtWebEngineWidgets",
        "--exclude-module",
        "PySide6.QtWebEngineQuick",
        "--exclude-module",
        "PySide6.QtPdf",
        "--exclude-module",
        "PySide6.Qt3DCore",
        "--exclude-module",
        "PySide6.QtQml",
        "--exclude-module",
        "PySide6.QtQuick",
        "--exclude-module",
        "yt_dlp",
        "--exclude-module",
        "imageio_ffmpeg",
        os.path.join(base_dir, "app.py"),
    ]

    print("Running PyInstaller build...")
    subprocess.run(cmd, check=True, cwd=base_dir)

    # Copy presets & templates alongside executable for easy user editing
    dist_dir = os.path.join(base_dir, "dist", "StrongholdBGM")
    for folder in ("presets", "templates"):
        src = os.path.join(base_dir, folder)
        dst = os.path.join(dist_dir, folder)
        if os.path.isdir(src) and not os.path.exists(dst):
            shutil.copytree(src, dst)

    print(f"\n[完成] 便携版客户端已生成：{dist_dir}")
    print("直接压缩 dist/StrongholdBGM 即可分发（不含版权音频，安全开源）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
