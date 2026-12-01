"""
Window discovery, multi-tier capture (Windowed + Borderless Fullscreen + Exclusive Fullscreen fallback),
and optional WASAPI per-process audio ducking for Arknights.
"""
from __future__ import annotations

import ctypes
import json
import os
import threading
import time
from dataclasses import dataclass
from typing import List, Optional, Tuple

import numpy as np
import win32gui
import win32process
import win32ui
from PIL import Image, ImageGrab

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
    "python.exe",
    "pythonw.exe",
}
DEFAULT_TITLE_KEYWORDS = ("明日方舟", "arknights")


@dataclass
class GameWindowInfo:
    hwnd: int
    pid: int
    process_name: str
    title: str
    client_rect: Tuple[int, int, int, int]  # (x1, y1, x2, y2) physical screen pixels
    is_fullscreen: bool = False

    @property
    def width(self) -> int:
        return max(0, self.client_rect[2] - self.client_rect[0])

    @property
    def height(self) -> int:
        return max(0, self.client_rect[3] - self.client_rect[1])

    @property
    def mode_label(self) -> str:
        return "全屏" if self.is_fullscreen else "窗口"


def enable_dpi_awareness() -> None:
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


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


def _is_window_fullscreen(hwnd: int, client_rect: Tuple[int, int, int, int]) -> bool:
    try:
        import win32api

        mon = win32api.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
        info = win32api.GetMonitorInfo(mon)
        mx1, my1, mx2, my2 = info["Monitor"]
        x1, y1, x2, y2 = client_rect
        return abs(x1 - mx1) <= 4 and abs(y1 - my1) <= 4 and abs(x2 - mx2) <= 4 and abs(y2 - my2) <= 4
    except Exception:
        return False


def find_game_windows(
    target_process: Optional[str] = None,
    title_keyword: Optional[str] = None,
) -> List[GameWindowInfo]:
    results: List[Tuple[int, GameWindowInfo]] = []
    proc_filter = target_process.strip().lower() if target_process and target_process.strip() else None
    title_filter = title_keyword.strip().lower() if title_keyword and title_keyword.strip() else None
    own_pid = os.getpid()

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
            if pid == own_pid:
                return
            pname = _get_process_name(pid)
            title = win32gui.GetWindowText(hwnd)
        except Exception:
            return

        pname_l = pname.lower()
        title_l = title.lower()

        priority = -1
        if proc_filter:
            if proc_filter in pname_l:
                priority = 4
        elif title_filter:
            if title_filter in title_l:
                priority = 3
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
            rect = (sx1, sy1, sx2, sy2)
            info = GameWindowInfo(
                hwnd=hwnd,
                pid=pid,
                process_name=pname,
                title=title,
                client_rect=rect,
                is_fullscreen=_is_window_fullscreen(hwnd, rect),
            )
            results.append((priority, info))

    win32gui.EnumWindows(_cb, None)
    results.sort(key=lambda item: (item[0], item[1].width * item[1].height), reverse=True)
    return [info for _, info in results]


class ScreenCapturer:
    """
    Multi-tier screen capturer supporting Windowed, Borderless Fullscreen, and Exclusive Fullscreen:
    - PrintWindow (PW_CLIENTONLY | PW_RENDERFULLCONTENT): works even when partially occluded in windowed mode
    - mss (fast multi-monitor screen region grab): reliable on fullscreen & high-DPI setups
    - PIL.ImageGrab: final fallback
    """

    def __init__(self, mode: str = "auto") -> None:
        self.mode = mode  # "auto" | "print_window" | "mss"
        self._mss = None

    def _capture_mss(self, rect: Tuple[int, int, int, int]) -> Optional[Image.Image]:
        try:
            import mss

            if self._mss is None:
                self._mss = mss.mss()
            x1, y1, x2, y2 = rect
            w, h = x2 - x1, y2 - y1
            if w <= 0 or h <= 0:
                return None
            shot = self._mss.grab({"left": x1, "top": y1, "width": w, "height": h})
            return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        except Exception:
            return None

    def _capture_print_window(self, hwnd: int, client_w: int, client_h: int) -> Optional[Image.Image]:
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

    def _is_window_foreground(self, win: GameWindowInfo) -> bool:
        """Check whether the target game window (or its process) is currently the foreground window."""
        try:
            fg = win32gui.GetForegroundWindow()
            if not fg:
                return False
            if fg == win.hwnd:
                return True
            _, fg_pid = win32process.GetWindowThreadProcessId(fg)
            return fg_pid == win.pid
        except Exception:
            return False

    def capture(self, win: GameWindowInfo) -> Optional[Image.Image]:
        if win.width <= 0 or win.height <= 0:
            return None

        is_fg = self._is_window_foreground(win)

        # Fullscreen games or explicit mss mode: ONLY grab desktop pixels when game is foreground
        # so covering windows are NEVER mistaken for game frames!
        if self.mode == "mss" or (self.mode == "auto" and win.is_fullscreen):
            if is_fg:
                img = self._capture_mss(win.client_rect)
                if img is not None and np.asarray(img).mean() > 2.0:
                    return img
            if self.mode == "mss":
                return None

        # PrintWindow captures the game's own client DC even when occluded in windowed mode
        if self.mode in ("auto", "print_window"):
            img = self._capture_print_window(win.hwnd, win.width, win.height)
            if img is not None and np.asarray(img).mean() > 2.0:
                return img

        # Fallback to screen-region capture ONLY if the game window is actually foreground!
        # If another window is covering Arknights and PrintWindow failed, skip this frame safely.
        if not is_fg:
            return None

        img = self._capture_mss(win.client_rect)
        if img is not None:
            return img
        try:
            return ImageGrab.grab(bbox=win.client_rect, all_screens=True)
        except Exception:
            return None

    def close(self) -> None:
        if self._mss is not None:
            try:
                self._mss.close()
            except Exception:
                pass
            self._mss = None


# ---------------------------------------------------------------------------
# Optional WASAPI Game Audio Controller (compat mode when user keeps in-game music ON)
# Includes crash-recovery sentinel file so force-kill/crash auto-restores volume on next launch!
# ---------------------------------------------------------------------------
def force_restore_process_volume(process_name: str = "arknights.exe", target_vol: float = 1.0) -> bool:
    """Immediately set Windows WASAPI session volume for `process_name` back to `target_vol`."""
    try:
        from pycaw.pycaw import AudioUtilities

        sessions = AudioUtilities.GetAllSessions()
    except Exception:
        return False

    pname_target = process_name.lower()
    restored = False
    vol_clamped = max(0.05, min(1.0, float(target_vol)))
    for s in sessions:
        if not s.Process:
            continue
        try:
            if s.Process.name().lower() == pname_target:
                s.SimpleAudioVolume.SetMasterVolume(vol_clamped, None)
                restored = True
        except Exception:
            continue
    return restored


def recover_orphaned_game_volume(sentinel_path: str) -> Optional[Tuple[str, float]]:
    """
    If a previous run crashed or was killed while game audio was ducked, `.audio_duck_state.json`
    will still exist. Restore the game's original Windows volume and remove the sentinel file.
    """
    if not sentinel_path or not os.path.isfile(sentinel_path):
        return None
    try:
        with open(sentinel_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        pname = str(data.get("process", "arknights.exe"))
        orig_vol = float(data.get("original_volume", 1.0))
        if orig_vol <= 0.05:
            orig_vol = 1.0
        ok = force_restore_process_volume(pname, orig_vol)
        try:
            os.remove(sentinel_path)
        except Exception:
            pass
        return (pname, orig_vol) if ok else None
    except Exception:
        try:
            os.remove(sentinel_path)
        except Exception:
            pass
        return None


class GameAudioController:
    def __init__(
        self,
        target_pid: Optional[int] = None,
        process_name: str = "Arknights.exe",
        sentinel_path: Optional[str] = None,
    ) -> None:
        self.target_pid = target_pid
        self.process_name = process_name.lower()
        self.sentinel_path = sentinel_path
        self._saved_volume: Optional[float] = None
        self._ducked = False
        self._lock = threading.Lock()

    def _write_sentinel(self, original_vol: float) -> None:
        if not self.sentinel_path:
            return
        try:
            with open(self.sentinel_path, "w", encoding="utf-8") as f:
                json.dump({"process": self.process_name, "original_volume": round(original_vol, 4)}, f)
        except Exception:
            pass

    def _clear_sentinel(self) -> None:
        if not self.sentinel_path:
            return
        try:
            if os.path.isfile(self.sentinel_path):
                os.remove(self.sentinel_path)
        except Exception:
            pass

    def _find_sessions(self):
        try:
            from pycaw.pycaw import AudioUtilities

            sessions = AudioUtilities.GetAllSessions()
        except Exception:
            return []
        matched = []
        for s in sessions:
            if not s.Process:
                continue
            try:
                pname = s.Process.name().lower()
                pid = s.Process.pid
            except Exception:
                continue
            if (self.target_pid and pid == self.target_pid) or pname == self.process_name:
                matched.append(s)
        return matched

    def duck(self, target_vol: float = 0.0, fade_sec: float = 0.4) -> None:
        with self._lock:
            if self._ducked:
                return
            sessions = self._find_sessions()
            if not sessions:
                return
            cur = float(sessions[0].SimpleAudioVolume.GetMasterVolume())
            self._saved_volume = cur if cur > target_vol + 0.02 else 1.0
            self._ducked = True
            self._write_sentinel(self._saved_volume)

        steps = max(1, int(fade_sec / 0.03))
        for i in range(1, steps + 1):
            v = cur + (target_vol - cur) * (i / steps)
            for s in sessions:
                try:
                    s.SimpleAudioVolume.SetMasterVolume(max(0.0, min(1.0, v)), None)
                except Exception:
                    pass
            time.sleep(fade_sec / steps)

    def restore(self, fade_sec: float = 0.5) -> None:
        with self._lock:
            if not self._ducked:
                self._clear_sentinel()
                return
            target = self._saved_volume if (self._saved_volume is not None and self._saved_volume > 0.02) else 1.0
            self._ducked = False
            sessions = self._find_sessions()
            if not sessions:
                self._clear_sentinel()
                return
            cur = float(sessions[0].SimpleAudioVolume.GetMasterVolume())

        if fade_sec <= 0:
            for s in sessions:
                try:
                    s.SimpleAudioVolume.SetMasterVolume(max(0.0, min(1.0, target)), None)
                except Exception:
                    pass
            self._clear_sentinel()
            return

        steps = max(1, int(fade_sec / 0.03))
        for i in range(1, steps + 1):
            v = cur + (target - cur) * (i / steps)
            for s in sessions:
                try:
                    s.SimpleAudioVolume.SetMasterVolume(max(0.0, min(1.0, v)), None)
                except Exception:
                    pass
            time.sleep(fade_sec / steps)
        self._clear_sentinel()
