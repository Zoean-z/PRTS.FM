"""
Arknights Stronghold Protocol (卫戍协议) S-Series Theme BGM Pack Runner

Features:
- Hybrid recognition: Fast OpenCV template matching (BP screens) + Local RapidOCR (top status strip)
- Fixed-sequence state machine supporting:
  1. BP_SELECT      -> S16 BP "Way Too Long"
  2. NORMAL_PREP    -> Random from 4 BP tracks (no immediate repeat)
  3. DECISION       -> Same Prep BGM with real-time Low-Pass Filter (低通滤波/沉闷隔墙效果),
                       smoothly sweeping back to crystal-clear audio on return to Prep
  4. NORMAL_BATTLE  -> Battle pool (Hex compilation / user-cut tracks, resumes position for long files)
  5. BOSS_PREP      -> Round 14 (or Round 9 in 极速模拟): Random from 3 Worlds Anthems
  6. BOSS_BATTLE    -> Random DIFFERENT song from the 3 Worlds Anthems
  7. HIDDEN_PREP    -> Round ??: Silver Scrapes
  8. HIDDEN_BATTLE  -> Round ?? Combat: 2023 Worlds Theme Symphony
- Designed for "In-game music = 0, SFX/Voice ON" so game sound effects remain untouched.
"""
from __future__ import annotations

import argparse
import ctypes
import os
import sys
import time
from typing import List, Optional, Tuple

import numpy as np
import win32gui
import win32process
import win32ui
from PIL import Image, ImageGrab

from audio_engine import BgmEngine
from recognizer import HybridRecognizer
from state_machine import StrongholdStateMachine


# ---------------------------------------------------------------------------
# DPI awareness
# ---------------------------------------------------------------------------
def _enable_dpi_awareness() -> None:
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Window discovery & capture
# ---------------------------------------------------------------------------
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

DEFAULT_PROCESS_NAMES = (
    "arknights.exe",
    "mumuplayer.exe",
    "nemudisplay.exe",
    "dnplayer.exe",
    "hd-player.exe",
)
EXCLUDED_TITLE_FALLBACK_PROCESSES = {
    "antigravity.exe",
    "code.exe",
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "explorer.exe",
    "cmd.exe",
    "powershell.exe",
    "pwsh.exe",
    "windowsterminal.exe",
}
DEFAULT_TITLE_KEYWORDS = ("明日方舟", "arknights")


def _get_process_name(pid: int) -> str:
    handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        size = ctypes.c_ulong(len(buf))
        if ctypes.windll.kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value)
        return ""
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)


def find_game_windows(
    target_process: Optional[str] = None,
    title_keyword: Optional[str] = None,
) -> List[Tuple[int, int, str, str, Tuple[int, int, int, int]]]:
    """Return list of (hwnd, pid, proc_name, title, client_rect_screen) sorted by priority."""
    results: List[Tuple[int, int, int, str, str, Tuple[int, int, int, int]]] = []
    proc_filter = target_process.lower() if target_process else None
    title_filter = title_keyword.lower() if title_keyword else None

    def _cb(hwnd: int, _extra) -> None:
        if not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
            return
        try:
            left, top, right, bottom = win32gui.GetClientRect(hwnd)
            w, h = right - left, bottom - top
            if w < 300 or h < 200:
                return
            sx1, sy1 = win32gui.ClientToScreen(hwnd, (left, top))
            sx2, sy2 = win32gui.ClientToScreen(hwnd, (right, bottom))
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            pname = _get_process_name(pid)
            title = win32gui.GetWindowText(hwnd)
        except Exception:
            return

        pname_l = pname.lower()
        title_l = title.lower()

        priority = -1
        if proc_filter:
            if proc_filter in pname_l:
                priority = 3
        elif title_filter:
            if title_filter in title_l:
                priority = 2
        else:
            if pname_l == "arknights.exe":
                priority = 4
            elif pname_l in DEFAULT_PROCESS_NAMES:
                priority = 3
            elif (
                pname_l not in EXCLUDED_TITLE_FALLBACK_PROCESSES
                and any(k in title_l for k in DEFAULT_TITLE_KEYWORDS)
            ):
                priority = 1

        if priority > 0:
            results.append((priority, hwnd, pid, pname, title, (sx1, sy1, sx2, sy2)))

    win32gui.EnumWindows(_cb, None)
    results.sort(
        key=lambda r: (r[0], (r[5][2] - r[5][0]) * (r[5][3] - r[5][1])),
        reverse=True,
    )
    return [(hwnd, pid, pname, title, rect) for _, hwnd, pid, pname, title, rect in results]


def capture_window(hwnd: int, client_rect: Tuple[int, int, int, int]) -> Optional[Image.Image]:
    sx1, sy1, sx2, sy2 = client_rect
    w, h = sx2 - sx1, sy2 - sy1
    if w <= 0 or h <= 0:
        return None

    img = _capture_print_window(hwnd, w, h)
    if img is not None:
        arr = np.asarray(img)
        if arr.mean() > 2.0:
            return img

    try:
        return ImageGrab.grab(bbox=(sx1, sy1, sx2, sy2), all_screens=True)
    except Exception:
        return None


def _capture_print_window(hwnd: int, client_w: int, client_h: int) -> Optional[Image.Image]:
    hwnd_dc = mfc_dc = save_dc = bitmap = None
    try:
        hwnd_dc = win32gui.GetDC(hwnd)
        mfc_dc = win32ui.CreateDCFromHandle(hwnd_dc)
        save_dc = mfc_dc.CreateCompatibleDC()
        bitmap = win32ui.CreateBitmap()
        bitmap.CreateCompatibleBitmap(mfc_dc, client_w, client_h)
        save_dc.SelectObject(bitmap)

        ok = ctypes.windll.user32.PrintWindow(hwnd, save_dc.GetSafeHdc(), 3)
        if not ok:
            return None

        bmpinfo = bitmap.GetInfo()
        bmpstr = bitmap.GetBitmapBits(True)
        return Image.frombuffer(
            "RGB",
            (bmpinfo["bmWidth"], bmpinfo["bmHeight"]),
            bmpstr,
            "raw",
            "BGRX",
            0,
            1,
        )
    except Exception:
        return None
    finally:
        try:
            if bitmap is not None:
                win32gui.DeleteObject(bitmap.GetHandle())
            if save_dc is not None:
                save_dc.DeleteDC()
            if mfc_dc is not None:
                mfc_dc.DeleteDC()
            if hwnd_dc is not None:
                win32gui.ReleaseDC(hwnd, hwnd_dc)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Phase display labels
# ---------------------------------------------------------------------------
STATE_LABELS = {
    "IDLE": "待机",
    "BP_SELECT": "选择阶段(BP)",
    "NORMAL_PREP": "准备阶段",
    "NORMAL_BATTLE": "战斗阶段",
    "BOSS_PREP": "Boss准备阶段",
    "BOSS_BATTLE": "Boss战斗阶段",
    "HIDDEN_PREP": "隐藏Boss准备",
    "HIDDEN_BATTLE": "隐藏Boss战斗",
    "VICTORY": "结算画面(模拟完成)",
}


def print_pool_summary(engine: BgmEngine) -> None:
    pools = [
        ("bp", "选择阶段(BP)"),
        ("prep", "常规准备(随机)"),
        ("battle", "常规战斗"),
        ("boss", "Boss准备/战斗(随机不重复)"),
        ("hidden_prep", "隐藏Boss准备(??)"),
        ("hidden_battle", "隐藏Boss战斗(??)"),
        ("victory", "结算画面(模拟完成)"),
    ]
    print("  [音乐池检查]")
    for p, label in pools:
        files = [os.path.basename(x) for x in engine.list_pool_tracks(p)]
        print(f"    - {label:22s}: {len(files)} 首 {files}")


def main() -> int:
    _enable_dpi_awareness()
    base_dir = os.path.dirname(os.path.abspath(__file__))

    parser = argparse.ArgumentParser(
        description="明日方舟「卫戍协议」英雄联盟S赛主题音乐包"
    )
    parser.add_argument("--bgm-vol", type=float, default=0.75, help="BGM 播放音量 (0.0~1.0, 默认 0.75)")
    parser.add_argument("--muffle-hz", type=float, default=1150.0, help="悬赏/奖励界面低通滤波截止频率 Hz (默认 1150)")
    parser.add_argument("--boss-round", type=int, default=14, help="常规模式 Boss 回合数 (默认 14，极速模拟自动为 9)")
    parser.add_argument("--fps", type=float, default=3.0, help="画面检测频率 (默认 3.0 FPS)")
    parser.add_argument("--process", type=str, default=None, help="手动指定进程名 (默认优先 Arknights.exe)")
    parser.add_argument("--title", type=str, default=None, help="手动指定窗口标题关键词")
    parser.add_argument("--dry-run", action="store_true", help="仅打印识别结果，不播放音乐")
    parser.add_argument("--save-debug", action="store_true", help="保存首帧截图到 debug_capture.png")
    parser.add_argument("--demo-muffle", action="store_true", help="试听 12 秒低通滤波(正常->闷声->缓缓恢复)效果")
    parser.add_argument("--list-windows", action="store_true", help="列出检测到的游戏窗口后退出")
    args = parser.parse_args()

    if args.list_windows:
        wins = find_game_windows(args.process, args.title)
        if not wins:
            print("未检测到明日方舟或常见模拟器窗口（请确认游戏窗口未最小化）。")
        for hwnd, pid, pname, title, rect in wins:
            print(f"hwnd={hwnd} pid={pid} proc={pname} title='{title}' rect={rect}")
        return 0

    audio_root = os.path.join(base_dir, "audio")
    engine = BgmEngine(
        audio_root=audio_root,
        master_volume=args.bgm_vol,
        muffle_cutoff_hz=args.muffle_hz,
    )

    if args.demo_muffle:
        print("[试听] 正在试听低通滤波效果：正常(3.5s) -> 闷声低通(4.5s) -> 缓缓恢复正常(4.0s)...")
        engine.start_device()
        t = engine.play_pool("prep", fade_in_sec=0.4, muffled=False)
        print(f"  播放曲目: {os.path.basename(t) if t else 'None'}")
        time.sleep(3.5)
        print("  -> 进入悬赏/奖励界面：开启低通滤波 (闷声)...")
        engine.set_muffled(True)
        time.sleep(4.5)
        print("  -> 回到准备界面：缓缓恢复正常音质...")
        engine.set_muffled(False)
        time.sleep(4.0)
        engine.close()
        print("[试听] 完成。")
        return 0

    print("=================================================================")
    print(" 明日方舟「卫戍协议」英雄联盟 S 赛主题音乐包")
    print(" 建议在游戏设置中将「音乐」调为 0，保留「音效」和「语音」")
    print(" 按 Ctrl+C 安全退出")
    print("=================================================================")
    print_pool_summary(engine)
    print("  [初始化] 正在加载本地 OCR 与模板识别模型...")

    recognizer = HybridRecognizer(template_dir=os.path.join(base_dir, "templates"))
    sm = StrongholdStateMachine(
        engine=engine,
        boss_round_default=args.boss_round,
        enter_confirm_frames=2,
        outside_confirm_frames=3,
        unknown_timeout_sec=30.0,
    )

    if not args.dry_run:
        engine.start_device()
        engine.preload_pools(["bp", "prep", "boss", "hidden_prep", "hidden_battle", "victory"])

    interval = 1.0 / max(0.5, args.fps)
    bound_pid: Optional[int] = None
    saved_debug = False
    last_window_warn = 0.0

    print("  [就绪] 开始监听明日方舟窗口...\n")

    try:
        while True:
            t0 = time.perf_counter()
            wins = find_game_windows(args.process, args.title)
            if not wins:
                now = time.time()
                if now - last_window_warn > 5.0:
                    print("\n[等待] 未检测到明日方舟窗口（请确保游戏已启动且未最小化）...")
                    last_window_warn = now
                time.sleep(1.0)
                continue

            hwnd, pid, pname, title, rect = wins[0]
            if bound_pid != pid:
                bound_pid = pid
                print(f"\n[绑定] 窗口='{title}' | 进程={pname} (PID {pid}) | 区域={rect[2]-rect[0]}x{rect[3]-rect[1]}")

            frame = capture_window(hwnd, rect)
            if frame is None:
                time.sleep(interval)
                continue

            if args.save_debug and not saved_debug:
                dbg_path = os.path.join(base_dir, "debug_capture.png")
                frame.save(dbg_path)
                print(f"\n[调试] 已保存截屏到: {dbg_path} ({frame.size[0]}x{frame.size[1]})")
                saved_debug = True

            sig = recognizer.analyze(frame)

            if args.dry_run:
                raw_s = " ".join(sig.raw_texts[:6])
                print(
                    f"\r[DryRun] kind={sig.kind:8s} detail={sig.detail:18s} "
                    f"R={sig.round_num if not sig.is_hidden_round else '??'!s:3s} "
                    f"({sig.elapsed_ms:4.0f}ms) | {raw_s[:36]:36s}",
                    end="",
                    flush=True,
                )
            else:
                evt = sm.update(sig)
                if evt is not None:
                    label = STATE_LABELS.get(evt.new_state, evt.new_state)
                    muf_s = " [低通闷声]" if evt.muffled else ""
                    trk_s = f" -> 🎵 {evt.track_name}" if evt.track_name else " -> 🔇 淡出停止"
                    print(f"\n[切换] {label}{muf_s} ({evt.reason}){trk_s}")

                cur_label = STATE_LABELS.get(sm.state, sm.state)
                muf_tag = "+低通" if sm.muffled else ""
                r_tag = "??" if sm.in_hidden_tier else (str(sm.last_round_num) if sm.last_round_num else "-")
                print(
                    f"\r[状态] {cur_label}{muf_tag} | 回合:{r_tag} | 画面:{sig.kind}:{sig.detail} ({sig.elapsed_ms:3.0f}ms)      ",
                    end="",
                    flush=True,
                )

            elapsed = time.perf_counter() - t0
            if elapsed < interval:
                time.sleep(interval - elapsed)

    except KeyboardInterrupt:
        print("\n[退出] 正在淡出停止音乐...")
    finally:
        if not args.dry_run:
            engine.close()
        print("[完成] 已安全退出。")

    return 0


if __name__ == "__main__":
    sys.exit(main())
