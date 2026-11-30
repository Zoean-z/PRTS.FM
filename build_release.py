"""
One-click lean PyInstaller release packager for Stronghold Protocol Dynamic BGM Manager.

Usage:
  python build_release.py                  -> Clean public release (no audio, auto-pruned slim bundle)
  python build_release.py --clean-venv     -> Build inside an isolated `.venv_build` (zero Jupyter/zmq/tornado/torch bloat!)
  python build_release.py --with-audio     -> Personal/friend test bundle including local audio/ tracks
"""
from __future__ import annotations

import argparse
import glob
import os
import shutil
import subprocess
import sys
import zipfile


EXCLUDED_MODULES = [
    # Heavy ML / data science / Jupyter / dev packages that may exist in a global Python env
    "torch",
    "torchvision",
    "torchaudio",
    "tensorflow",
    "paddle",
    "paddlepaddle",
    "openvino",
    "matplotlib",
    "scipy",
    "pandas",
    "sklearn",
    "zmq",
    "tornado",
    "traitlets",
    "jupyter",
    "jupyter_core",
    "jupyter_client",
    "ipykernel",
    "IPython",
    "notebook",
    "cryptography",
    "tkinter",
    "pytest",
    "unittest",
    "pydoc",
    "yt_dlp",
    "imageio_ffmpeg",
    "rapidocr.inference_engine.torch",
    "rapidocr.inference_engine.paddle",
    "rapidocr.inference_engine.openvino",
    "rapidocr.inference_engine.tensorrt",
    # Unused Qt6 modules (we only use QtCore, QtGui, QtWidgets, QtSvg!)
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DExtras",
    "PySide6.Qt3DAnimation",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuick3D",
    "PySide6.QtQuickControls2",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtSql",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtPositioning",
    "PySide6.QtLocation",
    "PySide6.QtSensors",
    "PySide6.QtBluetooth",
    "PySide6.QtWebSockets",
    "PySide6.QtWebChannel",
    "PySide6.QtNfc",
    "PySide6.QtSerialPort",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtGraphs",
    "PySide6.QtScxml",
    "PySide6.QtStateMachine",
    "PySide6.QtTextToSpeech",
    "PySide6.QtHttpServer",
    "PySide6.QtSpatialAudio",
    "PySide6.QtVirtualKeyboard",
    "PySide6.QtTest",
    "PySide6.QtDesigner",
    "PySide6.QtHelp",
    "PySide6.QtConcurrent",
    "PySide6.QtDBus",
    "PySide6.QtPrintSupport",
    "PySide6.QtRemoteObjects",
    "PySide6.QtSvgWidgets",
]


def _ensure_clean_venv(base_dir: str) -> str:
    """Create or reuse a clean `.venv_build` with ONLY requirements.txt + PyInstaller."""
    venv_dir = os.path.join(base_dir, ".venv_build")
    venv_py = os.path.join(venv_dir, "Scripts", "python.exe")
    if not os.path.isfile(venv_py):
        print(f"[虚拟环境] 正在创建纯净打包环境：{venv_dir} ...")
        subprocess.run([sys.executable, "-m", "venv", venv_dir], check=True)
        pip_cmd = [
            venv_py,
            "-m",
            "pip",
            "install",
            "-i",
            "https://pypi.tuna.tsinghua.edu.cn/simple",
            "-r",
            os.path.join(base_dir, "requirements.txt"),
            "pyinstaller",
        ]
        subprocess.run(pip_cmd, check=True)
        # Ensure PP-OCRv4 mobile models are downloaded inside the clean venv's rapidocr/models/
        subprocess.run(
            [
                venv_py,
                "-c",
                "from rapidocr import RapidOCR, OCRVersion, ModelType; "
                "RapidOCR(params={'Global.use_cls': False, 'Det.ocr_version': OCRVersion.PPOCRV4, "
                "'Det.model_type': ModelType.MOBILE, 'Rec.ocr_version': OCRVersion.PPOCRV4, "
                "'Rec.model_type': ModelType.MOBILE})",
            ],
            check=True,
        )
    return venv_py


def _prune_dist_bloat(dist_dir: str) -> float:
    """Remove unused DLLs, videoio ffmpeg, extra translations, and unused OCR models. Returns MB saved."""
    internal = os.path.join(dist_dir, "_internal")
    saved = 0

    def _rm(path: str) -> None:
        nonlocal saved
        if os.path.isfile(path):
            saved += os.path.getsize(path)
            os.remove(path)
        elif os.path.isdir(path):
            for r, _ds, fs in os.walk(path):
                for fn in fs:
                    saved += os.path.getsize(os.path.join(r, fn))
            shutil.rmtree(path, ignore_errors=True)

    # 1. Unused PP-OCRv6 models (runtime uses PP-OCRv4 mobile only)
    models_dir = os.path.join(internal, "rapidocr", "models")
    for unused in ("PP-OCRv6_det_small.onnx", "PP-OCRv6_rec_small.onnx", "ch_ppocr_mobile_v2.0_cls_mobile.onnx"):
        _rm(os.path.join(models_dir, unused))

    # 2. OpenCV videoio ffmpeg DLL (~25MB - we never read/write videos with OpenCV!)
    for p in glob.glob(os.path.join(internal, "cv2", "opencv_videoio_ffmpeg*.dll")):
        _rm(p)

    # 3. Unused Pythonwin IDE directory (~6.4MB)
    _rm(os.path.join(internal, "Pythonwin"))

    # 4. Unused PySide6 translations (keep only zh_CN) & unused Qt6 DLLs
    trans_dir = os.path.join(internal, "PySide6", "translations")
    if os.path.isdir(trans_dir):
        for fn in os.listdir(trans_dir):
            if "zh_CN" not in fn:
                _rm(os.path.join(trans_dir, fn))

    unused_qt_dlls = (
        "Qt6OpenGL*.dll",
        "Qt6Quick*.dll",
        "Qt6Qml*.dll",
        "Qt6Pdf*.dll",
        "Qt6WebEngine*.dll",
        "Qt6Multimedia*.dll",
        "Qt6Sql*.dll",
        "Qt6Network*.dll",
        "Qt6Designer*.dll",
        "opengl32sw.dll",
        "d3dcompiler_*.dll",
    )
    for pat in unused_qt_dlls:
        for p in glob.glob(os.path.join(internal, "PySide6", pat)):
            _rm(p)

    return saved / (1024 * 1024)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build lean StrongholdBGM Windows portable release")
    parser.add_argument(
        "--clean-venv",
        action="store_true",
        help="Build inside a clean isolated `.venv_build` (recommended for smallest public release size)",
    )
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
    build_py = _ensure_clean_venv(base_dir) if args.clean_venv else sys.executable

    cmd = [
        build_py,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--onedir",
        "--name",
        "StrongholdBGM",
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
        "--hidden-import",
        "rapidocr.ch_ppocr_det",
        "--hidden-import",
        "rapidocr.ch_ppocr_rec",
        "--hidden-import",
        "rapidocr.ch_ppocr_cls",
        "--collect-data",
        "rapidocr",
        "--collect-submodules",
        "rapidocr.inference_engine.onnxruntime",
        "--collect-submodules",
        "rapidocr.cal_rec_boxes",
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
    ]
    for mod in EXCLUDED_MODULES:
        cmd += ["--exclude-module", mod]
    cmd.append(os.path.join(base_dir, "app.py"))

    print(f"Running PyInstaller build using: {build_py}")
    subprocess.run(cmd, check=True, cwd=base_dir)

    dist_dir = os.path.join(base_dir, "dist", "StrongholdBGM")
    saved_mb = _prune_dist_bloat(dist_dir)
    print(f"[瘦身] 已清理无用 DLL/翻译/模型，节省 {saved_mb:.1f} MB")

    # Copy templates/ alongside executable
    dst_tpl = os.path.join(dist_dir, "templates")
    if os.path.exists(dst_tpl):
        shutil.rmtree(dst_tpl)
    shutil.copytree(os.path.join(base_dir, "templates"), dst_tpl)

    # Copy presets/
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
        with open(os.path.join(dst_audio, "请把下载好的音乐文件放进这个文件夹.txt"), "w", encoding="utf-8") as f:
            f.write(
                "直接把下载好的 .mp3 / .wav / .flac / .ogg 音乐文件放入本文件夹（也可按阶段建子文件夹）。\n"
                "软件会自动按预设里的文件名匹配，并在「预设与曲库」页提示缺失曲目。\n"
            )

    # Copy AGENT_SETUP.md & Usage note
    agent_doc = os.path.join(base_dir, "AGENT_SETUP.md")
    if os.path.isfile(agent_doc):
        shutil.copy2(agent_doc, os.path.join(dist_dir, "AGENT_SETUP.md"))

    with open(os.path.join(dist_dir, "使用说明.txt"), "w", encoding="utf-8") as f:
        f.write(
            "【明日方舟「卫戍协议」动态 BGM 管理器】\n\n"
            "1. 直接双击 StrongholdBGM.exe 即可启动（支持从桌面快捷方式启动，路径始终以 exe 所在目录为准）。\n"
            "2. 强烈建议在《明日方舟》游戏设置中将「音乐」调为 0，保留「音效」与「语音」。\n"
            "3. 启动软件后点击首页「开始监听」，直接开一局卫戍协议即可自动切换各阶段 BGM。\n"
            "4. 若开启了「兼容模式：自动压低游戏音量」且程序意外崩溃导致游戏静音：\n"
            "   - 重新打开本软件即可自动恢复，或点击「听感与过渡」页里的「一键恢复游戏音量」；\n"
            "   - 也可右键 Windows 右下角喇叭图标 → 打开音量混合器 → 将「明日方舟」音量拉回 100%。\n\n"
            "【懒人福利 · AI Agent 一键配置】\n"
            "直接把这个文件夹发给你的 AI Agent，让它读取 AGENT_SETUP.md 即可一键配置、换歌或排查！\n"
        )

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
    print(f"[完成] 压缩包：{zip_path} ({size_mb:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
