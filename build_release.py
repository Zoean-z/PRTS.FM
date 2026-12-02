"""
One-click lean PyInstaller release packager for PRTS.FM (Arknights Stronghold Protocol Dynamic BGM).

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
    "cv2",
    "rapidocr",
    "onnxruntime",
    "shapely",
    "pyclipper",
    "omegaconf",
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
    return venv_py


def _prune_dist_bloat(dist_dir: str) -> float:
    """Remove unused DLLs, Pythonwin IDE, and extra Qt translations. Returns MB saved."""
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

    # 1. Unused PySide6 translations (keep only zh_CN) & unused heavy Qt6 DLLs
    trans_dir = os.path.join(internal, "PySide6", "translations")
    if os.path.isdir(trans_dir):
        for fn in os.listdir(trans_dir):
            if "zh_CN" not in fn:
                _rm(os.path.join(trans_dir, fn))

    unused_qt_dlls = (
        "Qt6Quick*.dll",
        "Qt6Qml*.dll",
        "Qt6Pdf*.dll",
        "Qt6WebEngine*.dll",
        "Qt6Multimedia*.dll",
        "Qt6Sql*.dll",
        "Qt6Designer*.dll",
        "Qt6VirtualKeyboard*.dll",
        "opengl32sw.dll",
        "d3dcompiler_*.dll",
    )
    for pat in unused_qt_dlls:
        for p in glob.glob(os.path.join(internal, "PySide6", pat)):
            _rm(p)
    for p in glob.glob(os.path.join(internal, "PySide6", "plugins", "platforminputcontexts", "*virtualkeyboard*")):
        _rm(p)

    return saved / (1024 * 1024)


def _generate_exe_ico(ico_path: str) -> None:
    """Generate a crisp multi-resolution .ico file for StrongholdBGM.exe."""
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    for y in range(12, 244):
        t = (y - 12) / 232.0
        r = int(14 * (1 - t) + 37 * t)
        g = int(159 * (1 - t) + 99 * t)
        b = int(139 * (1 - t) + 235 * t)
        draw.line([(12, y), (244, y)], fill=(r, g, b, 255))

    # Apply rounded-rect mask
    mask = Image.new("L", (256, 256), 0)
    ImageDraw.Draw(mask).rounded_rectangle([12, 12, 244, 244], radius=58, fill=255)
    img.putalpha(mask)

    # Draw stylized equalizer bars in white
    draw = ImageDraw.Draw(img)
    bars = [(68, 122, 88, 188), (104, 78, 124, 188), (140, 102, 160, 188), (176, 138, 196, 188)]
    for bx1, by1, bx2, by2 in bars:
        draw.rounded_rectangle([bx1, by1, bx2, by2], radius=10, fill=(255, 255, 255, 255))

    img.save(ico_path, format="ICO", sizes=[(256, 256), (64, 64), (48, 48), (32, 32), (16, 16)])


def _verify_built_exe(dist_dir: str) -> None:
    """Run PRTS.FM.exe --self-test to prove zero missing modules/DLLs before zipping."""
    exe_path = os.path.join(dist_dir, "PRTS.FM.exe")
    sentinel = os.path.join(dist_dir, ".self_test_ok")
    crash_log = os.path.join(dist_dir, "crash_report.log")
    for p in (sentinel, crash_log):
        if os.path.exists(p):
            os.remove(p)

    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    proc = subprocess.Popen(
        [exe_path, "--self-test", sentinel],
        cwd=os.environ.get("TEMP", dist_dir),
        env=env,
    )
    try:
        proc.wait(timeout=20)
    except subprocess.TimeoutExpired:
        proc.kill()
        detail = open(crash_log, encoding="utf-8").read() if os.path.isfile(crash_log) else "(no crash_report.log)"
        raise RuntimeError(
            f"PRTS.FM.exe --self-test 超时未退出！crash_log:\n{detail}"
        )

    if proc.returncode != 0 or not os.path.isfile(sentinel):
        detail = open(crash_log, encoding="utf-8").read() if os.path.isfile(crash_log) else "(no crash_report.log)"
        raise RuntimeError(f"PRTS.FM.exe --self-test 失败 (rc={proc.returncode}):\n{detail}")

    for p in (sentinel, crash_log, os.path.join(dist_dir, "user_config.json")):
        if os.path.isfile(p):
            os.remove(p)
    print("[自检] PRTS.FM.exe --self-test 全流程启动校验通过（零缺包、零崩溃）！")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build lean PRTS.FM Windows portable release")
    parser.add_argument(
        "--clean-venv",
        action="store_true",
        help="Build inside a clean isolated `.venv_build` (recommended for smallest public release size)",
    )
    parser.add_argument(
        "--with-audio",
        action="store_true",
        help="Bundle local audio/ folder into dist/PRTS.FM/ for personal/friend testing",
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
    ico_path = os.path.join(base_dir, "build", "app_icon.ico")
    os.makedirs(os.path.dirname(ico_path), exist_ok=True)
    _generate_exe_ico(ico_path)

    cmd = [
        build_py,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--onedir",
        "--name",
        "PRTS.FM",
        "--icon",
        ico_path,
        "--hidden-import",
        "win32timezone",
        "--hidden-import",
        "pycaw.pycaw",
        "--hidden-import",
        "comtypes",
        "--hidden-import",
        "mss",
        "--hidden-import",
        "_cffi_backend",
        "--hidden-import",
        "win32ui",
        "--hidden-import",
        "PySide6.QtSvg",
        "--hidden-import",
        "PySide6.QtSvgWidgets",
        "--hidden-import",
        "PySide6.QtXml",
        "--collect-data",
        "qfluentwidgets",
    ]
    for mod in EXCLUDED_MODULES:
        cmd += ["--exclude-module", mod]
    cmd.append(os.path.join(base_dir, "app.py"))

    print(f"Running PyInstaller build using: {build_py}")
    subprocess.run(cmd, check=True, cwd=base_dir)

    dist_dir = os.path.join(base_dir, "dist", "PRTS.FM")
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
            "【PRTS.FM · 明日方舟「卫戍协议」动态 BGM 电台】\n"
            "GitHub：https://github.com/Zoean-z/PRTS.FM  |  作者 B 站：@Zoean_\n\n"
            "1. 直接双击 PRTS.FM.exe 即可启动（支持从桌面快捷方式启动，路径始终以 exe 所在目录为准）。\n"
            "2. 强烈建议在《明日方舟》游戏设置中将「音乐」调为 0，保留「音效」与「语音」。\n"
            "3. 启动软件后点击首页「开始监听」，直接开一局卫戍协议即可自动切换各阶段 BGM。\n"
            "4. 若开启了「兼容模式：自动压低游戏音量」且程序意外崩溃导致游戏静音：\n"
            "   - 重新打开本软件即可自动恢复，或点击「听感与过渡」页里的「恢复游戏音量」；\n"
            "   - 也可右键 Windows 右下角喇叭图标 → 打开音量混合器 → 将「明日方舟」音量拉回 100%。\n\n"
            "【懒人福利 · AI Agent 一键配置】\n"
            "直接把这个文件夹发给你的 AI Agent，让它读取 AGENT_SETUP.md 即可一键配置、换歌或排查！\n"
        )

    default_zip = "PRTS.FM_测试版_含音频.zip" if args.with_audio else "PRTS.FM_开源便携版.zip"
    _verify_built_exe(dist_dir)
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
