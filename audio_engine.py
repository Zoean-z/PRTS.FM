"""
Real-time multi-deck BGM engine with:
- Dual-deck smooth Cosine S-Curve crossfade (gentle fade-out / fade-in, zero clicks)
- Real-time liquid-smooth linear-phase Low-Pass Filter (低通滤波 / 温和隔墙效果):
  * 128-step logarithmically spaced FIR lookup table (18kHz -> 1150Hz by default)
  * 256-sample (~5.8ms) sub-block interpolation with cosine easing -> zero stair-stepping
- Lazy background track decoding & caching
- Smart resume for long compilation tracks (>8 min) so rounds hear different sections
"""
from __future__ import annotations

import glob
import math
import os
import random
import threading
import time
from dataclasses import dataclass
from typing import Dict, List, Optional

import miniaudio
import numpy as np

SAMPLE_RATE = 44100
CHANNELS = 2
FIR_TAPS = 255
FIR_MID = (FIR_TAPS - 1) // 2
LPF_SUBBLOCK = 256  # ~5.8 ms per update -> ~172 smooth filter steps/sec
AUDIO_EXTS = ("*.mp3", "*.wav", "*.flac", "*.ogg")


def _cosine_ease(t: np.ndarray | float) -> np.ndarray | float:
    """Smooth S-curve easing in [0, 1] -> [0, 1]."""
    return 0.5 - 0.5 * np.cos(np.pi * t)


def _build_lpf_lut(
    num_steps: int = 128,
    min_hz: float = 1150.0,
    max_hz: float = 18000.0,
    sample_rate: int = SAMPLE_RATE,
) -> np.ndarray:
    """
    Build a high-resolution lookup table of linear-phase windowed-sinc low-pass kernels.
    Index 0 = identity (full clarity, exact same group delay FIR_MID).
    Index num_steps-1 = gentle warm low-pass at min_hz.
    """
    lut = np.zeros((num_steps, FIR_TAPS), dtype=np.float32)
    lut[0, FIR_MID] = 1.0

    idx = np.arange(FIR_TAPS, dtype=np.float32) - FIR_MID
    win = np.hanning(FIR_TAPS).astype(np.float32)
    freqs = np.geomspace(max_hz, min_hz, num_steps - 1)

    for i, fc in enumerate(freqs, start=1):
        norm_fc = float(fc) / float(sample_rate)
        h = np.sinc(2.0 * norm_fc * idx).astype(np.float32) * win
        h /= np.sum(h)
        lut[i] = h

    return lut


@dataclass
class _Deck:
    path: str
    pool: str
    pcm: np.ndarray  # shape (N, 2) float32
    cursor: int = 0
    # Linear fade progress in [0.0, 1.0]; actual gain uses cosine S-curve!
    level: float = 0.0
    target_level: float = 1.0
    fade_sec: float = 1.4
    auto_advance: bool = False
    ending_triggered: bool = False


class BgmEngine:
    def __init__(
        self,
        audio_root: str,
        master_volume: float = 0.75,
        muffle_cutoff_hz: float = 1150.0,
        muffle_gain_db: float = -1.2,
    ) -> None:
        self.audio_root = audio_root
        self.master_volume = max(0.0, min(1.0, master_volume))
        self._muffle_gain_linear = float(10.0 ** (muffle_gain_db / 20.0))

        self._lock = threading.Lock()
        self._pcm_cache: Dict[str, np.ndarray] = {}
        # Per-pool resume state: pool -> (track_path, cursor_frame)
        self._pool_resume: Dict[str, tuple[str, int]] = {}
        # Per-pool shuffled queue for natural non-repeating sequential playback
        self._pool_queues: Dict[str, List[str]] = {}
        self._last_picked_by_pool: Dict[str, str] = {}
        self._decks: List[_Deck] = []

        # Low-pass muffle state: 0.0 = normal bright, 1.0 = gently muffled
        self._lpf_lut = _build_lpf_lut(num_steps=128, min_hz=muffle_cutoff_hz)
        self._muffle = 0.0
        self._target_muffle = 0.0
        self._muffle_in_sec = 0.85   # smooth entry into decision overlay
        self._muffle_out_sec = 1.45  # smooth gentle release back to prep
        self._lpf_hist = np.zeros((FIR_TAPS - 1, CHANNELS), dtype=np.float32)

        self._device: Optional[miniaudio.PlaybackDevice] = None
        self._running = False
        self._current_track: Optional[str] = None
        self._current_pool: Optional[str] = None

    # ------------------------------------------------------------------
    # Pool & Track management
    # ------------------------------------------------------------------
    def list_pool_tracks(self, pool: str) -> List[str]:
        pool_dir = os.path.join(self.audio_root, pool)
        if not os.path.isdir(pool_dir):
            return []
        files: List[str] = []
        for ext in AUDIO_EXTS:
            files.extend(glob.glob(os.path.join(pool_dir, ext)))
        return sorted(files)

    def _load_pcm(self, path: str) -> np.ndarray:
        with self._lock:
            cached = self._pcm_cache.get(path)
            if cached is not None:
                return cached

        decoded = miniaudio.decode_file(
            path,
            output_format=miniaudio.SampleFormat.FLOAT32,
            nchannels=CHANNELS,
            sample_rate=SAMPLE_RATE,
        )
        pcm = np.frombuffer(decoded.samples, dtype=np.float32).reshape(-1, CHANNELS).copy()
        with self._lock:
            self._pcm_cache[path] = pcm
        return pcm

    def preload_pools(self, pools: Optional[List[str]] = None) -> None:
        target_pools = pools or ["bp", "prep", "boss", "hidden_prep", "hidden_battle", "victory"]

        def _worker() -> None:
            for pool in target_pools:
                for fp in self.list_pool_tracks(pool):
                    try:
                        self._load_pcm(fp)
                    except Exception:
                        pass

        threading.Thread(target=_worker, daemon=True).start()

    def _next_from_queue(self, pool: str, exclude_path: Optional[str] = None) -> Optional[str]:
        tracks = self.list_pool_tracks(pool)
        if not tracks:
            return None
        if len(tracks) == 1:
            self._last_picked_by_pool[pool] = tracks[0]
            return tracks[0]

        avoid = exclude_path or self._last_picked_by_pool.get(pool)
        q = [t for t in self._pool_queues.get(pool, []) if t in tracks]
        if not q:
            q = list(tracks)
            random.shuffle(q)
            if avoid and len(q) > 1 and q[0] == avoid:
                q.append(q.pop(0))

        # If caller explicitly excludes a track (e.g. Boss Battle != Boss Prep)
        chosen = q.pop(0)
        if exclude_path and chosen == exclude_path and q:
            q.append(chosen)
            chosen = q.pop(0)

        self._pool_queues[pool] = q
        self._last_picked_by_pool[pool] = chosen
        return chosen

    def reset_match_progress(self) -> None:
        """
        Reset intra-match resume points for multi-track pools on new match start,
        while preserving position for single long compilation files (>8 min).
        """
        with self._lock:
            keep: Dict[str, tuple[str, int]] = {}
            for pool, (path, cur) in self._pool_resume.items():
                pcm = self._pcm_cache.get(path)
                tracks = self.list_pool_tracks(pool)
                if len(tracks) == 1 and pcm is not None and len(pcm) > SAMPLE_RATE * 480:
                    keep[pool] = (path, cur)
            self._pool_resume = keep

    def _trigger_auto_advance(self, pool: str, finished_path: str) -> None:
        """Called on a worker thread when a resume-mode song reaches its end."""
        next_path = self._next_from_queue(pool, exclude_path=finished_path)
        if not next_path:
            return
        try:
            pcm = self._load_pcm(next_path)
        except Exception:
            return

        with self._lock:
            # Only advance if the user is STILL in this same pool!
            if self._current_pool != pool:
                # Otherwise just update saved resume target to the next track at 0
                self._pool_resume[pool] = (next_path, 0)
                return

            for d in self._decks:
                if d.pool == pool:
                    d.target_level = 0.0
                    d.fade_sec = 1.2

            self._decks.append(
                _Deck(
                    path=next_path,
                    pool=pool,
                    pcm=pcm,
                    cursor=0,
                    level=0.0,
                    target_level=1.0,
                    fade_sec=1.0,
                    auto_advance=len(self.list_pool_tracks(pool)) > 1,
                )
            )
            self._current_track = next_path
            self._pool_resume[pool] = (next_path, 0)

    def _save_active_deck_cursors_locked(self) -> None:
        """Save current playback cursor of active decks before fading them out."""
        for d in self._decks:
            if d.target_level > 0.0:
                self._pool_resume[d.pool] = (d.path, d.cursor)

    # ------------------------------------------------------------------
    # Playback controls
    # ------------------------------------------------------------------
    def start_device(self) -> None:
        if self._running:
            return
        self._device = miniaudio.PlaybackDevice(
            output_format=miniaudio.SampleFormat.FLOAT32,
            nchannels=CHANNELS,
            sample_rate=SAMPLE_RATE,
        )
        gen = self._audio_callback()
        next(gen)
        self._device.start(gen)
        self._running = True

    def close(self) -> None:
        self.stop(fade_sec=0.35)
        time.sleep(0.38)
        if self._device is not None:
            try:
                self._device.close()
            except Exception:
                pass
            self._device = None
        self._running = False

    @property
    def current_track(self) -> Optional[str]:
        return self._current_track

    @property
    def current_pool(self) -> Optional[str]:
        return self._current_pool

    @property
    def is_muffled(self) -> bool:
        return self._target_muffle > 0.5

    def play_pool(
        self,
        pool: str,
        exclude_path: Optional[str] = None,
        fade_in_sec: float = 1.4,
        fade_out_old_sec: float = 1.6,
        muffled: bool = False,
        resume: bool = False,
        rewind_sec: float = 0.8,
    ) -> Optional[str]:
        """
        Crossfade smoothly (cosine S-curve) to a track from `pool`.
        When `resume=True`: resumes the pool's last played track from where it left off
        (rewound slightly by `rewind_sec` for natural re-entry) and auto-advances to the
        next track when the song finishes.
        """
        tracks = self.list_pool_tracks(pool)
        if not tracks:
            return None

        path: Optional[str] = None
        start_cursor = 0

        if resume and not exclude_path:
            with self._lock:
                saved = self._pool_resume.get(pool)
            if saved and saved[0] in tracks:
                path = saved[0]
                start_cursor = max(0, saved[1] - int(round(rewind_sec * SAMPLE_RATE)))

        if path is None:
            path = self._next_from_queue(pool, exclude_path=exclude_path)
            if not path:
                return None
            start_cursor = 0

        pcm = self._load_pcm(path)
        if len(pcm) > 0:
            # If saved cursor was right near the very end (<2s left), start the next song instead
            if resume and len(tracks) > 1 and start_cursor >= max(0, len(pcm) - SAMPLE_RATE * 2):
                path = self._next_from_queue(pool, exclude_path=path) or path
                pcm = self._load_pcm(path)
                start_cursor = 0
            else:
                start_cursor = start_cursor % len(pcm)

        can_auto_advance = resume and len(tracks) > 1

        with self._lock:
            self._save_active_deck_cursors_locked()
            for d in self._decks:
                d.target_level = 0.0
                d.fade_sec = max(0.15, fade_out_old_sec)

            self._decks.append(
                _Deck(
                    path=path,
                    pool=pool,
                    pcm=pcm,
                    cursor=start_cursor,
                    level=0.0,
                    target_level=1.0,
                    fade_sec=max(0.10, fade_in_sec),
                    auto_advance=can_auto_advance,
                )
            )
            self._current_track = path
            self._current_pool = pool
            self._pool_resume[pool] = (path, start_cursor)
            self._target_muffle = 1.0 if muffled else 0.0

        return path

    def set_muffled(self, enabled: bool) -> None:
        """Smoothly engage or release the Low-Pass Filter without restarting the current BGM."""
        with self._lock:
            self._target_muffle = 1.0 if enabled else 0.0

    def stop(self, fade_sec: float = 2.0) -> None:
        with self._lock:
            self._save_active_deck_cursors_locked()
            for d in self._decks:
                d.target_level = 0.0
                d.fade_sec = max(0.15, fade_sec)
            self._current_track = None
            self._current_pool = None
            self._target_muffle = 0.0

    # ------------------------------------------------------------------
    # Real-time DSP callback
    # ------------------------------------------------------------------
    def _audio_callback(self):
        required_frames = yield b""
        lut_max = len(self._lpf_lut) - 1

        while True:
            n = required_frames
            mix = np.zeros((n, CHANNELS), dtype=np.float32)

            to_advance: List[tuple[str, str]] = []
            with self._lock:
                # 1. Mix active decks with per-sample Cosine S-curve fades
                alive: List[_Deck] = []
                for d in self._decks:
                    buf = np.empty((n, CHANNELS), dtype=np.float32)
                    pos = 0
                    total = len(d.pcm)
                    while pos < n:
                        rem = min(n - pos, total - d.cursor)
                        buf[pos : pos + rem] = d.pcm[d.cursor : d.cursor + rem]
                        d.cursor = (d.cursor + rem) % total
                        pos += rem

                    # Trigger smooth auto-advance ~2.0s before a multi-track resume song ends
                    if (
                        d.auto_advance
                        and not d.ending_triggered
                        and d.target_level > 0.0
                        and total > SAMPLE_RATE * 4
                        and (total - d.cursor) <= int(SAMPLE_RATE * 2.0)
                    ):
                        d.ending_triggered = True
                        to_advance.append((d.pool, d.path))

                    l0 = d.level
                    l1 = d.target_level
                    if abs(l1 - l0) > 1e-4:
                        max_delta = n / (SAMPLE_RATE * max(0.05, d.fade_sec))
                        step = min(abs(l1 - l0), max_delta)
                        l_next = l0 + step if l1 > l0 else l0 - step
                        lin = np.linspace(l0, l_next, n, dtype=np.float32)
                        gain_curve = (0.5 - 0.5 * np.cos(np.pi * lin)).astype(np.float32)[:, None]
                        mix += buf * gain_curve
                        d.level = l_next
                    else:
                        if l1 > 1e-4:
                            g = float(0.5 - 0.5 * math.cos(math.pi * l1))
                            mix += buf * g
                        d.level = l1

                    if d.target_level > 0.0 or d.level > 1e-4:
                        alive.append(d)
                self._decks = alive

                m_start = self._muffle
                m_target = self._target_muffle
                master = self.master_volume

            for pool_name, finished_path in to_advance:
                threading.Thread(
                    target=self._trigger_auto_advance,
                    args=(pool_name, finished_path),
                    daemon=True,
                ).start()

            # 2. Apply liquid-smooth Low-Pass Filter with 256-sample (~5.8ms) sub-blocks during sweeps
            ext = np.concatenate((self._lpf_hist, mix), axis=0)
            self._lpf_hist = ext[-(FIR_TAPS - 1) :].copy()

            if abs(m_target - m_start) <= 1e-4 and m_start <= 1e-4:
                # Steady full-clarity passthrough (exact group-delay aligned)
                out = ext[FIR_MID : FIR_MID + n] * master
            elif abs(m_target - m_start) <= 1e-4:
                # Steady muffled state: single fast convolution for the whole block
                eased = float(_cosine_ease(m_start))
                f_idx = eased * lut_max
                i0 = min(lut_max, int(f_idx))
                i1 = min(lut_max, i0 + 1)
                frac = f_idx - i0
                kernel = (1.0 - frac) * self._lpf_lut[i0] + frac * self._lpf_lut[i1]
                out = np.empty((n, CHANNELS), dtype=np.float32)
                out[:, 0] = np.convolve(ext[:, 0], kernel, mode="valid")
                out[:, 1] = np.convolve(ext[:, 1], kernel, mode="valid")
                muffle_att = 1.0 + (self._muffle_gain_linear - 1.0) * eased
                out *= (master * muffle_att)
            else:
                # Active sweep: process in 256-sample (~5.8ms) sub-blocks for zero stair-stepping!
                out = np.empty((n, CHANNELS), dtype=np.float32)
                dur = self._muffle_in_sec if m_target > m_start else self._muffle_out_sec
                cur_m = m_start
                pos = 0
                while pos < n:
                    sub = min(LPF_SUBBLOCK, n - pos)
                    step = min(abs(m_target - cur_m), sub / (SAMPLE_RATE * max(0.05, dur)))
                    next_m = cur_m + step if m_target > cur_m else cur_m - step
                    mid_m = 0.5 * (cur_m + next_m)
                    eased = float(_cosine_ease(mid_m))

                    seg = ext[pos : pos + sub + FIR_TAPS - 1]
                    if eased <= 1e-4:
                        out[pos : pos + sub] = seg[FIR_MID : FIR_MID + sub] * master
                    else:
                        f_idx = eased * lut_max
                        i0 = min(lut_max, int(f_idx))
                        i1 = min(lut_max, i0 + 1)
                        frac = f_idx - i0
                        kernel = (1.0 - frac) * self._lpf_lut[i0] + frac * self._lpf_lut[i1]
                        out[pos : pos + sub, 0] = np.convolve(seg[:, 0], kernel, mode="valid")
                        out[pos : pos + sub, 1] = np.convolve(seg[:, 1], kernel, mode="valid")
                        muffle_att = 1.0 + (self._muffle_gain_linear - 1.0) * eased
                        out[pos : pos + sub] *= (master * muffle_att)

                    cur_m = next_m
                    pos += sub

                with self._lock:
                    self._muffle = cur_m

            np.clip(out, -1.0, 1.0, out=out)
            required_frames = yield out.tobytes()
