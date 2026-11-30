"""
One-click PyInstaller release packager for Stronghold Protocol Dynamic BGM Manager.

Usage:
  python build_release.py              -> Public clean release (empty audio/ folder, zero copyrighted files)
  python build_release.py --with-audio -> Personal test bundle including local audio/ tracks + ZIP archive
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import zipfile


def main() -> int:
    parser = argparse.ArgumentParser(description="Build StrongholdBGM Windows portable release")
    parser.add_argument(
        "--with-audio",
        action="store_true",
        help="Bundle local audio/ folder into dist/StrongholdBGM/ for personal/friend testing",
    )
    parser.add_argument(
        "--zip-name",
        type=str,
        default=None,
        help="Optional output zip filename inside dist/",
    )
    args = parser.parse_args()

    base_dir = os.path.dirname(os.path.abspath(__file__))

    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("[提示] 尚未安装 PyInstaller，请先运行：pip install pyinstaller")
        return 1

    import rapidocr

    rapidocr_dir = os.path.dirname(rapidocr.__file__)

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
        # Hidden imports frequently missed by static analysis
        "--hidden-import",
        "win32timezone",
        "--hidden-import",
        "pycaw.pycaw",
        "--hidden-import",
        "comtypes",
        "--hidden-import",
        "mss",
        "--hidden-import",
        "cv2",
        "--hidden-import",
        "onnxruntime",
        "--hidden-import",
        "shapely",
        "--hidden-import",
        "pyclipper",
        "--hidden-import",
        "omegaconf",
        "--hidden-import",
        "rapidocr",
        "--hidden-import",
        "rapidocr.inference_engine.base",
        "--hidden-import",
        "rapidocr.inference_engine.onnxruntime",
        "--collect-submodules",
        "rapidocr.inference_engine.onnxruntime",
        "--collect-submodules",
        "rapidocr.cal_rec_boxes",
        "--hidden-import",
        "rapidocr.ch_ppocr_det",
        "--hidden-import",
        "rapidocr.ch_ppocr_rec",
        "--hidden-import",
        "rapidocr.ch_ppocr_cls",
        "--collect-data",
        "rapidocr",
        "--collect-submodules",
        "rapidocr.ch_ppocr_det",
        "--collect-submodules",
        "rapidocr.ch_ppocr_rec",
        "--collect-submodules",
        "rapidocr.utils",
        "--collect-data",
        "qfluentwidgets",
        "--collect-binaries",
        "onnxruntime",
        # Exclude unused heavy ML / Qt / dev packages from global Python env (saves >2GB!)
        "--exclude-module",
        "torch",
        "--exclude-module",
        "torchvision",
        "--exclude-module",
        "torchaudio",
        "--exclude-module",
        "tensorflow",
        "--exclude-module",
        "paddle",
        "--exclude-module",
        "paddlepaddle",
        "--exclude-module",
        "openvino",
        "--exclude-module",
        "matplotlib",
        "--exclude-module",
        "scipy",
        "--exclude-module",
        "pandas",
        "--exclude-module",
        "sklearn",
        "--exclude-module",
        "IPython",
        "--exclude-module",
        "tkinter",
        "--exclude-module",
        "pytest",
        "--exclude-module",
        "rapidocr.inference_engine.torch",
        "--exclude-module",
        "rapidocr.inference_engine.paddle",
        "--exclude-module",
        "rapidocr.inference_engine.openvino",
        "--exclude-module",
        "rapidocr.inference_engine.tensorrt",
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

    dist_dir = os.path.join(base_dir, "dist", "StrongholdBGM")

    # Copy templates/ alongside executable
    dst_tpl = os.path.join(dist_dir, "templates")
    if os.path.exists(dst_tpl):
        shutil.rmtree(dst_tpl)
    shutil.copytree(os.path.join(base_dir, "templates"), dst_tpl)

    # Copy presets/ (always include default preset; omit raw-m4a example in --with-audio friend bundle)
    dst_presets = os.path.join(dist_dir, "presets")
    if os.path.exists(dst_presets):
        shutil.rmtree(dst_presets)
    os.makedirs(dst_presets, exist_ok=True)
    for fn in os.listdir(os.path.join(base_dir, "presets")):
        if not fn.lower().endswith(".json"):
            continue
        if args.with_audio and fn == "lol_worlds_raw_trimmed.json":
            continue
        shutil.copy2(os.path.join(base_dir, "presets", fn), os.path.join(dst_presets, fn))

    # Prepare audio/ folder
    dst_audio = os.path.join(dist_dir, "audio")
    if os.path.exists(dst_audio):
        shutil.rmtree(dst_audio)

    # Prune unused PP-OCRv6 models (runtime uses PP-OCRv4 mobile)
    dist_models = os.path.join(dist_dir, "_internal", "rapidocr", "models")
    for unused in ("PP-OCRv6_det_small.onnx", "PP-OCRv6_rec_small.onnx"):
        up = os.path.join(dist_models, unused)
        if os.path.isfile(up):
            os.remove(up)

    if args.with_audio:
        src_audio = os.path.join(base_dir, "audio")
        if os.path.isdir(src_audio):
            shutil.copytree(
                src_audio,
                dst_audio,
                ignore=shutil.ignore_patterns("*音频已提取*.wav"),
            )
            print(f"[音频] 已打包本地音频目录 -> {dst_audio}")
        else:
            os.makedirs(dst_audio, exist_ok=True)
    else:
        os.makedirs(dst_audio, exist_ok=True)
        note_path = os.path.join(dst_audio, "请把下载好的音乐文件放进这个文件夹.txt")
        with open(note_path, "w", encoding="utf-8") as f:
            f.write(
                "直接把下载好的 .mp3 / .wav / .flac / .ogg 音乐文件放入本文件夹（也可按阶段建子文件夹）。\n"
                "软件会自动按预设里的文件名匹配，并在「预设与曲库」页提示缺失曲目。\n"
            )

    # Copy AGENT_SETUP.md for AI-assisted one-click setup
    agent_doc = os.path.join(base_dir, "AGENT_SETUP.md")
    if os.path.isfile(agent_doc):
        shutil.copy2(agent_doc, os.path.join(dist_dir, "AGENT_SETUP.md"))

    # Add quick friend README inside dist/StrongholdBGM/
    usage_path = os.path.join(dist_dir, "使用说明.txt")
    with open(usage_path, "w", encoding="utf-8") as f:
        f.write(
            "【明日方舟「卫戍协议」动态 BGM 管理器】\n\n"
            "1. 直接双击 StrongholdBGM.exe 即可启动（无需安装 Python 或其他运行库）。\n"
            "2. 强烈建议在《明日方舟》游戏设置中将「音乐」调为 0，保留「音效」与「语音」。\n"
            "3. 启动软件后点击首页「开始监听」，直接开一局卫戍协议即可自动切换各阶段 BGM。\n"
            "4. 音频文件放在本目录的 audio 文件夹中，支持在软件内「预设与曲库」自由增删、波形裁剪与导出预设。\n\n"
            "【懒人福利 · AI Agent 一键配置】\n"
            "如果你懒得手动折腾换歌、调参数或排查全屏设置，直接把这个文件夹发给你的 AI Agent\n"
            "（如 Antigravity / Claude Code / Cursor 等），让它读取目录里的 AGENT_SETUP.md 即可帮你一键搞定！\n"
        )

    # Create portable ZIP archive
    default_zip = "StrongholdBGM_测试版_含音频.zip" if args.with_audio else "StrongholdBGM_开源便携版.zip"
    zip_name = args.zip_name or default_zip
    zip_path = os.path.join(base_dir, "dist", zip_name)
    if os.path.exists(zip_path):
        os.remove(zip_path)

    print(f"[压缩] 正在打包 ZIP -> {zip_path} ...")
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for root, _dirs, files in os.walk(dist_dir):
            for fn in files:
                full = os.path.join(root, fn)
                rel = os.path.relpath(full, os.path.join(base_dir, "dist"))
                zf.write(full, rel)

    size_mb = os.path.getsize(zip_path) / (1024 * 1024)
    print(f"\n[完成] 便携版目录：{dist_dir}")
    print(f"[完成] 可直接发送的压缩包：{zip_path} ({size_mb:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
