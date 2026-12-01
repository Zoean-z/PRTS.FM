"""
High-level application controller uniting:
- UserConfig & Preset loading/saving/matching
- BgmEngine (non-destructive trim, auto-loudness, resume/auto-advance, silky LPF)
- ScreenCapturer (windowed + fullscreen) & HybridRecognizer (zero-OCR pure-NumPy template engine)
- StrongholdStateMachine & background monitoring worker thread
"""
from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

from PIL import Image

from core.audio_engine import BgmEngine, PlaybackStatus, ResolvedTrack
from core.capture import (
    GameAudioController,
    GameWindowInfo,
    ScreenCapturer,
    find_game_windows,
    force_restore_process_volume,
    recover_orphaned_game_volume,
)
from core.presets import (
    PHASE_ORDER,
    Preset,
    PresetMatchReport,
    UserConfig,
    resolve_app_path,
    resolve_preset_tracks,
)
from core.recognizer import HybridRecognizer, ScreenSignal
from core.state_machine import StrongholdStateMachine, StateTransitionEvent


@dataclass
class MonitorSnapshot:
    monitoring: bool
    initializing: bool
    window_info: Optional[GameWindowInfo]
    phase: str
    muffled: bool
    round_label: str
    mode_name: str
    last_signal: Optional[ScreenSignal]
    playback: PlaybackStatus


class AppController:
    def __init__(self, base_dir: str) -> None:
        self.base_dir = os.path.abspath(base_dir)
        self.config_path = os.path.join(self.base_dir, "user_config.json")
        self.duck_sentinel_path = os.path.join(self.base_dir, ".audio_duck_state.json")
        self.presets_dir = os.path.join(self.base_dir, "presets")
        self.templates_dir = os.path.join(self.base_dir, "templates")
        os.makedirs(self.presets_dir, exist_ok=True)

        # Auto-recover game volume if a previous run crashed/was force-killed while ducking
        recover_orphaned_game_volume(self.duck_sentinel_path)

        self.user_config = UserConfig.load(self.config_path, self.base_dir)
        self.preset: Preset = self._load_initial_preset()
        self._saved_preset_snapshot: str = self._serialize_preset()
        self.match_report: PresetMatchReport = resolve_preset_tracks(
            self.preset, self.user_config.music_dir, base_dir=self.base_dir
        )

        self.engine = BgmEngine(fx=self.preset.audio_fx)
        self.engine.start_device()
        self._sync_engine_library()

        self.sm = StrongholdStateMachine(self.engine, self.preset)
        self._sm_lock = threading.Lock()
        self._recognizer: Optional[HybridRecognizer] = None
        self._recognizer_lock = threading.Lock()
        self._capturer: Optional[ScreenCapturer] = None
        self._game_audio: Optional[GameAudioController] = None

        self._monitoring = False
        self._initializing = False
        self._stop_event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None

        self._last_window: Optional[GameWindowInfo] = None
        self._last_signal: Optional[ScreenSignal] = None
        self._last_frame: Optional[Image.Image] = None
        self._event_log: List[str] = []

        # Optional UI callbacks (called from worker thread; Qt UI wraps them in signals)
        self.on_transition: Optional[Callable[[StateTransitionEvent], None]] = None
        self.on_error: Optional[Callable[[str], None]] = None

    def _load_initial_preset(self) -> Preset:
        if self.user_config.active_preset_path and os.path.isfile(self.user_config.active_preset_path):
            try:
                return Preset.load_json(self.user_config.active_preset_path)
            except Exception:
                pass
        p = Preset(preset_name="英雄联盟 S 赛主题音乐集")
        p.ensure_all_phases()
        return p

    # ------------------------------------------------------------------
    # Presets & Library
    # ------------------------------------------------------------------
    def list_saved_presets(self) -> List[Tuple[str, str]]:
        """Return list of (preset_name, json_path) found in presets/ plus active preset if external."""
        items: List[Tuple[str, str]] = []
        seen = set()
        if os.path.isdir(self.presets_dir):
            for fn in sorted(os.listdir(self.presets_dir)):
                if fn.lower().endswith(".json"):
                    full = os.path.abspath(os.path.join(self.presets_dir, fn))
                    try:
                        p = Preset.load_json(full)
                        items.append((p.preset_name, full))
                        seen.add(os.path.normcase(full))
                    except Exception:
                        pass
        cur = self.user_config.active_preset_path
        if cur and os.path.isfile(cur) and os.path.normcase(os.path.abspath(cur)) not in seen:
            items.append((self.preset.preset_name, os.path.abspath(cur)))
        return items

    def _serialize_preset(self) -> str:
        return json.dumps(self.preset.to_dict(), ensure_ascii=False, sort_keys=True)

    @property
    def is_preset_dirty(self) -> bool:
        return self._serialize_preset() != self._saved_preset_snapshot

    def mark_preset_clean(self) -> None:
        self._saved_preset_snapshot = self._serialize_preset()

    def select_preset_file(self, path: str) -> PresetMatchReport:
        self.preset = Preset.load_json(path)
        self.mark_preset_clean()
        self.user_config.active_preset_path = os.path.abspath(path)
        self.save_user_config()
        return self.refresh_preset_binding()

    def create_new_preset(self, name: str) -> Tuple[str, PresetMatchReport]:
        safe = "".join(c if c.isalnum() or c in ("-", "_", " ") else "_" for c in name).strip() or "custom_preset"
        dst = os.path.join(self.presets_dir, f"{safe}.json")
        idx = 1
        while os.path.exists(dst):
            dst = os.path.join(self.presets_dir, f"{safe}_{idx}.json")
            idx += 1
        p = Preset(preset_name=name.strip() or "自定义音乐集")
        p.ensure_all_phases()
        p.save_json(dst)
        self.preset = p
        self.mark_preset_clean()
        self.user_config.active_preset_path = os.path.abspath(dst)
        self.save_user_config()
        return dst, self.refresh_preset_binding()

    def set_music_dir(self, folder: str) -> PresetMatchReport:
        self.user_config.music_dir = folder
        self.save_user_config()
        return self.refresh_preset_binding()

    def save_active_preset(self, path: Optional[str] = None) -> str:
        target = path or self.user_config.active_preset_path
        if not target:
            target = os.path.join(self.presets_dir, "custom_preset.json")
        self.preset.save_json(target)
        if path is None:
            self.user_config.active_preset_path = os.path.abspath(target)
            self.save_user_config()
            self.mark_preset_clean()
        return target

    def save_user_config(self) -> None:
        self.user_config.save(self.config_path)

    def refresh_preset_binding(self) -> PresetMatchReport:
        """Re-scan music_dir against current preset and push updated FX/tracks into BgmEngine."""
        resolved_dir = resolve_app_path(self.user_config.music_dir, self.base_dir)
        self.match_report = resolve_preset_tracks(self.preset, resolved_dir, base_dir=self.base_dir)
        self._sync_engine_library()
        self.engine.apply_audio_fx(self.preset.audio_fx)
        self.sm.update_preset(self.preset)
        return self.match_report

    def restore_game_volume_now(self) -> bool:
        """Manual rescue action to restore Arknights / target process Windows audio session to 100%."""
        if self._game_audio is not None:
            self._game_audio.restore(fade_sec=0.0)
        pname = self.user_config.target_process.strip() or "Arknights.exe"
        ok = force_restore_process_volume(pname, 1.0)
        if not ok and pname.lower() != "arknights.exe":
            ok = force_restore_process_volume("Arknights.exe", 1.0)
        return ok

    def apply_fx_live(self) -> None:
        self.engine.apply_audio_fx(self.preset.audio_fx)

    def _sync_engine_library(self) -> None:
        phase_tracks: Dict[str, List[ResolvedTrack]] = {}
        phase_modes: Dict[str, str] = {}
        all_preload: List[ResolvedTrack] = []

        for pid, _, _ in PHASE_ORDER:
            pcfg = self.preset.phases[pid]
            phase_modes[pid] = pcfg.play_mode
            resolved_list: List[ResolvedTrack] = []
            for i, trk in enumerate(pcfg.tracks):
                path = self.match_report.resolved.get((pid, i))
                if path:
                    rt = ResolvedTrack(phase_id=pid, entry=trk, path=path)
                    resolved_list.append(rt)
                    if pid != "battle":  # don't block preload on huge battle compilations
                        all_preload.append(rt)
            phase_tracks[pid] = resolved_list

        self.engine.set_phase_library(phase_tracks, phase_modes)
        self.engine.preload_tracks(all_preload[:12])

    # ------------------------------------------------------------------
    # Monitoring lifecycle
    # ------------------------------------------------------------------
    @property
    def is_monitoring(self) -> bool:
        return self._monitoring

    def start_monitoring(self) -> None:
        if self._monitoring:
            return
        self._monitoring = True
        self._stop_event.clear()
        self.sm.reset()
        self._worker_thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self._worker_thread.start()

    def stop_monitoring(self) -> None:
        if not self._monitoring:
            return
        self._monitoring = False
        self._stop_event.set()
        if self._worker_thread and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=3.0)
        self._worker_thread = None
        self.engine.stop(fade_sec=0.8)
        if self._game_audio:
            self._game_audio.restore(fade_sec=0.4)
        self.sm.reset()

    def _ensure_recognizer(self) -> HybridRecognizer:
        with self._recognizer_lock:
            if self._recognizer is None:
                self._initializing = True
                try:
                    self._recognizer = HybridRecognizer(self.templates_dir)
                finally:
                    self._initializing = False
            return self._recognizer

    def _handle_transition_event(self, evt: StateTransitionEvent) -> None:
        if self.preset.audio_fx.duck_game_audio and self._game_audio is not None:
            if evt.new_phase != "idle":
                self._game_audio.duck(target_vol=float(self.preset.audio_fx.duck_game_vol), fade_sec=0.35)
            else:
                self._game_audio.restore(fade_sec=0.5)

        ts = time.strftime("%H:%M:%S")
        muf = " [低通]" if evt.muffled else ""
        line = f"[{ts}] {evt.old_phase} → {evt.new_phase}{muf} | {evt.track_name or '停止'} ({evt.reason})"
        self._event_log.append(line)
        if len(self._event_log) > 100:
            self._event_log = self._event_log[-100:]
        if self.on_transition:
            self.on_transition(evt)

    def manual_set_phase(self, phase_id: str) -> Optional[StateTransitionEvent]:
        """Manually jump to any phase (or 'idle' to reset) from the Home timeline pills."""
        with self._sm_lock:
            evt = self.sm.force_phase(phase_id, reason="手动纠偏" if phase_id != "idle" else "手动重置待机")
        if self._recognizer is not None:
            self._recognizer.invalidate_cache()
        if evt is not None:
            self._handle_transition_event(evt)
        return evt

    def _monitor_loop(self) -> None:
        try:
            recognizer = self._ensure_recognizer()
            self._capturer = ScreenCapturer(mode=self.user_config.capture_mode)
            had_capture_gap = False

            while not self._stop_event.is_set():
                t0 = time.perf_counter()
                fps = max(1.0, float(self.user_config.fps))
                interval = 1.0 / fps

                wins = find_game_windows(target_process=self.user_config.target_process or None)
                if not wins:
                    self._last_window = None
                    had_capture_gap = True
                    with self._sm_lock:
                        evt = self.sm.handle_capture_gap("no_window")
                    if evt is not None:
                        self._handle_transition_event(evt)
                    if self._stop_event.wait(0.8):
                        break
                    continue

                win = wins[0]
                self._last_window = win

                # Manage optional WASAPI ducking controller
                if self.preset.audio_fx.duck_game_audio:
                    if self._game_audio is None or self._game_audio.target_pid != win.pid:
                        if self._game_audio is not None:
                            self._game_audio.restore(fade_sec=0.0)
                        self._game_audio = GameAudioController(
                            target_pid=win.pid,
                            process_name=win.process_name,
                            sentinel_path=self.duck_sentinel_path,
                        )

                self._capturer.mode = self.user_config.capture_mode
                frame = self._capturer.capture(win)
                if frame is None:
                    had_capture_gap = True
                    with self._sm_lock:
                        evt = self.sm.handle_capture_gap("occluded")
                    if evt is not None:
                        self._handle_transition_event(evt)
                    if self._stop_event.wait(interval):
                        break
                    continue

                # Returning from background / window restore: flush static cache for instant resync
                force_refresh = False
                if had_capture_gap:
                    recognizer.invalidate_cache()
                    force_refresh = True
                    had_capture_gap = False

                self._last_frame = frame
                sig = recognizer.analyze(frame, force_ocr=force_refresh)
                self._last_signal = sig

                with self._sm_lock:
                    evt = self.sm.update(sig)
                if evt is not None:
                    self._handle_transition_event(evt)

                elapsed = time.perf_counter() - t0
                if elapsed < interval:
                    self._stop_event.wait(interval - elapsed)

        except Exception as exc:
            if self.on_error:
                self.on_error(str(exc))
        finally:
            if self._capturer is not None:
                self._capturer.close()
                self._capturer = None
            if self._game_audio is not None:
                self._game_audio.restore(fade_sec=0.0)

    def save_debug_screenshot(self, out_path: str) -> bool:
        if self._last_frame is not None:
            self._last_frame.save(out_path)
            return True
        wins = find_game_windows(target_process=self.user_config.target_process or None)
        if not wins:
            return False
        cap = ScreenCapturer(mode=self.user_config.capture_mode)
        try:
            img = cap.capture(wins[0])
            if img is not None:
                img.save(out_path)
                return True
            return False
        finally:
            cap.close()

    def get_snapshot(self) -> MonitorSnapshot:
        return MonitorSnapshot(
            monitoring=self._monitoring,
            initializing=self._initializing,
            window_info=self._last_window,
            phase=self.sm.phase,
            muffled=self.sm.muffled,
            round_label=self.sm.display_round_label,
            mode_name=self.sm.mode_name or "",
            last_signal=self._last_signal,
            playback=self.engine.get_playback_status(),
        )

    def get_recent_logs(self) -> List[str]:
        return list(self._event_log[-30:])

    def shutdown(self) -> None:
        self.stop_monitoring()
        self.engine.close()
        if self._game_audio:
            self._game_audio.restore(fade_sec=0.0)
