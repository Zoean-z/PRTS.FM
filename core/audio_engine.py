"""
Core real-time DSP Audio Engine for Stronghold Protocol Dynamic BGM Manager.

Capabilities:
- Non-destructive in-memory segment slicing (start_sec / end_sec) with micro edge fades
  -> Zero file modification, zero ffmpeg required for .mp3 / .wav / .flac / .ogg
  -> Optional ffmpeg fallback if user supplies .m4a files
- Pure-NumPy automatic loudness equalization (active-gated RMS approximation of LUFS)
- Dual-deck Cosine S-curve crossfade (smooth gentle fade-in / fade-out)
- Per-phase playlist resume + 0.8s rewind + smooth auto-advance when track finishes
- 128-step, 256-sample (~5.8ms) sub-block linear-phase Low-Pass Filter with hot-swappable
  cutoff frequency so UI sliders update audio in real time
- Waveform peak extractor & segment preview API for the built-in Visual Trimmer Dialog
"""
from __future__ import annotations

import math
import os
import random
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import miniaudio
import numpy as np

from core.presets import AudioFxConfig, TrackEntry

SAMPLE_RATE = 44100
CHANNELS = 2
FIR_TAPS = 255
FIR_MID = (FIR_TAPS - 1) // 2
LPF_SUBBLOCK = 256


def _cosine_ease(t: float) -> float:
    return 0.5 - 0.5 * math.cos(math.pi * t)


def _build_lpf_lut(
    num_steps: int = 128,
    min_hz: float = 1150.0,
    max_hz: float = 18000.0,
    sample_rate: int = SAMPLE_RATE,
) -> np.ndarray:
    min_hz = max(250.0, min(8000.0, float(min_hz)))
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


def decode_audio_file(path: str) -> np.ndarray:
    """Decode .mp3/.wav/.flac/.ogg via miniaudio from bytes (safe for all Unicode/Japanese/Chinese paths)."""
    ext = os.path.splitext(path)[1].lower()
    if ext != ".m4a":
        with open(path, "rb") as f:
            raw = f.read()
        decoded = miniaudio.decode(
            raw,
            output_format=miniaudio.SampleFormat.FLOAT32,
            nchannels=CHANNELS,
            sample_rate=SAMPLE_RATE,
        )
        return np.frombuffer(decoded.samples, dtype=np.float32).reshape(-1, CHANNELS).copy()

    # Optional fallback for .m4a if imageio_ffmpeg or system ffmpeg exists
    ffmpeg = "ffmpeg"
    try:
        import imageio_ffmpeg

        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        pass

    cmd = [
        ffmpeg,
        "-v", "error",
        "-i", path,
        "-ac", str(CHANNELS),
        "-ar", str(SAMPLE_RATE),
        "-f", "f32le",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, check=True)
    return np.frombuffer(proc.stdout, dtype=np.float32).reshape(-1, CHANNELS).copy()


def estimate_auto_gain_linear(pcm: np.ndarray, target_lufs: float = -14.0) -> float:
    """
    Fast pure-NumPy active-gated loudness normalization (clamped to [-10dB, +10dB]).
    Measures 0.4s block RMS energies, gates out quiet passages below -45 dBFS,
    and scales toward target_lufs.
    """
    if len(pcm) < SAMPLE_RATE // 4:
        return 1.0
    # Subsample stride 4 for ultra-fast (<10ms) estimation
    mono = 0.5 * (pcm[::4, 0] + pcm[::4, 1])
    block = max(256, int(0.4 * (SAMPLE_RATE // 4)))
    n_blocks = len(mono) // block
    if n_blocks == 0:
        rms = float(np.sqrt(np.mean(mono * mono)) + 1e-9)
    else:
        blocks = mono[: n_blocks * block].reshape(n_blocks, block)
        energies = np.mean(blocks * blocks, axis=1)
        gate_thresh = 10.0 ** (-45.0 / 10.0)
        active = energies[energies > gate_thresh]
        if len(active) == 0:
            return 1.0
        # Relative gate: -10 dB below ungated mean (matches ITU-R BS.1770 gating spirit)
        rel_thresh = float(np.mean(active)) * 0.1
        gated = active[active > rel_thresh]
        mean_e = float(np.mean(gated if len(gated) > 0 else active))
        rms = math.sqrt(mean_e + 1e-12)

    # Approximate integrated loudness (dBFS RMS -> LUFS offset ~ -0.7 dB for stereo music)
    est_lufs = 20.0 * math.log10(rms + 1e-9) - 0.7
    diff_db = max(-10.0, min(10.0, target_lufs - est_lufs))
    return float(10.0 ** (diff_db / 20.0))


@dataclass(frozen=True)
class ResolvedTrack:
    phase_id: str
    entry: TrackEntry
    path: str

    @property
    def key(self) -> str:
        return f"{self.path}|{self.entry.start_sec:.2f}|{self.entry.end_sec}"


@dataclass
class _Deck:
    track: ResolvedTrack
    pcm: np.ndarray  # full decoded PCM (shared from cache!)
    start_frame: int
    end_frame: int
    cursor: int  # relative to start_frame: 0 .. (end_frame - start_frame)
    track_gain: float  # combined auto-loudness + manual gain_db
    level: float = 0.0
    target_level: float = 1.0
    fade_sec: float = 1.0
    delay_frames: int = 0  # wait before fading in (fade-out -> silent breath -> fade-in)
    auto_advance: bool = False
    ending_triggered: bool = False
    is_preview: bool = False

    @property
    def length(self) -> int:
        return max(1, self.end_frame - self.start_frame)


@dataclass
class PlaybackStatus:
    playing: bool = False
    phase_id: Optional[str] = None
    track_name: str = ""
    file_path: str = ""
    position_sec: float = 0.0
    duration_sec: float = 0.0
    muffled: bool = False
    muffle_amount: float = 0.0
    is_preview: bool = False


class BgmEngine:
    def __init__(self, fx: Optional[AudioFxConfig] = None) -> None:
        self._fx = fx or AudioFxConfig()
        self._lock = threading.Lock()

        # Shared decoded PCM cache by absolute file path + cached auto-gain per (path, start, end)
        self._pcm_cache: Dict[str, np.ndarray] = {}
        self._auto_gain_cache: Dict[Tuple[str, int, int, float], float] = {}

        # Active tracks per phase (populated by state machine / UI from active preset)
        self._phase_tracks: Dict[str, List[ResolvedTrack]] = {}
        self._phase_modes: Dict[str, str] = {}

        # Per-phase resume state & shuffled queues
        self._phase_resume: Dict[str, Tuple[str, int]] = {}  # phase_id -> (track.key, rel_cursor)
        self._phase_queues: Dict[str, List[str]] = {}  # phase_id -> [track.key, ...]
        self._last_picked_key: Dict[str, str] = {}
        self._decks: List[_Deck] = []

        # DSP Low-Pass Filter state
        self._lpf_cutoff_hz = float(self._fx.lpf_cutoff_hz)
        self._lpf_lut = _build_lpf_lut(num_steps=128, min_hz=self._lpf_cutoff_hz)
        self._muffle_gain_linear = float(10.0 ** (self._fx.lpf_gain_db / 20.0))
        self._muffle = 0.0
        self._target_muffle = 0.0
        self._lpf_hist = np.zeros((FIR_TAPS - 1, CHANNELS), dtype=np.float32)
        self._muted = False

        self._device: Optional[miniaudio.PlaybackDevice] = None
        self._running = False
        self._current_track: Optional[ResolvedTrack] = None
        self._current_phase: Optional[str] = None

    # ------------------------------------------------------------------
    # Live FX & Preset configuration
    # ------------------------------------------------------------------
    def apply_audio_fx(self, fx: AudioFxConfig) -> None:
        """Hot-update volume, fades, and LPF cutoff/gain in real time while playing."""
        rebuild_lut = abs(float(fx.lpf_cutoff_hz) - self._lpf_cutoff_hz) > 1.0
        new_lut = _build_lpf_lut(num_steps=128, min_hz=float(fx.lpf_cutoff_hz)) if rebuild_lut else None

        with self._lock:
            self._fx = fx
            if new_lut is not None:
                self._lpf_cutoff_hz = float(fx.lpf_cutoff_hz)
                self._lpf_lut = new_lut
            self._muffle_gain_linear = float(10.0 ** (float(fx.lpf_gain_db) / 20.0))
            if not fx.lpf_enabled:
                self._target_muffle = 0.0

    def set_muted(self, muted: bool) -> None:
        with self._lock:
            self._muted = bool(muted)

    @property
    def is_muted(self) -> bool:
        return self._muted

    def set_phase_library(
        self,
        phase_tracks: Dict[str, List[ResolvedTrack]],
        phase_modes: Dict[str, str],
    ) -> None:
        with self._lock:
            self._phase_tracks = {k: list(v) for k, v in phase_tracks.items()}
            self._phase_modes = dict(phase_modes)
            # Clear stale queues/resume entries whose track keys no longer exist
            for pid, tracks in self._phase_tracks.items():
                valid_keys = {t.key for t in tracks}
                if pid in self._phase_queues:
                    self._phase_queues[pid] = [k for k in self._phase_queues[pid] if k in valid_keys]
                if pid in self._phase_resume and self._phase_resume[pid][0] not in valid_keys:
                    del self._phase_resume[pid]

    def preload_tracks(self, tracks: List[ResolvedTrack]) -> None:
        paths = list(dict.fromkeys(t.path for t in tracks))

        def _worker() -> None:
            for p in paths:
                try:
                    self._load_pcm(p)
                except Exception:
                    pass

        threading.Thread(target=_worker, daemon=True).start()

    def _load_pcm(self, path: str) -> np.ndarray:
        with self._lock:
            cached = self._pcm_cache.get(path)
            if cached is not None:
                return cached
        pcm = decode_audio_file(path)
        with self._lock:
            # Keep memory bounded (max ~24 decoded songs cached)
            if len(self._pcm_cache) > 24:
                oldest = next(iter(self._pcm_cache))
                if all(d.track.path != oldest for d in self._decks):
                    del self._pcm_cache[oldest]
            self._pcm_cache[path] = pcm
        return pcm

    def _slice_bounds(self, pcm: np.ndarray, start_sec: float, end_sec: Optional[float]) -> Tuple[int, int]:
        total = len(pcm)
        if total <= 0:
            return 0, 0
        sf = max(0, min(total - 1, int(round(max(0.0, start_sec) * SAMPLE_RATE))))
        if end_sec is not None and end_sec > start_sec + 0.2:
            ef = max(sf + 1, min(total, int(round(end_sec * SAMPLE_RATE))))
        else:
            ef = total
        return sf, ef

    def _compute_track_gain(self, path: str, pcm: np.ndarray, sf: int, ef: int, manual_db: float) -> float:
        manual_lin = float(10.0 ** (manual_db / 20.0))
        if not self._fx.auto_loudness:
            return manual_lin
        cache_key = (path, sf, ef, round(float(self._fx.target_lufs), 1))
        with self._lock:
            auto_lin = self._auto_gain_cache.get(cache_key)
        if auto_lin is None:
            auto_lin = estimate_auto_gain_linear(pcm[sf:ef], target_lufs=float(self._fx.target_lufs))
            with self._lock:
                self._auto_gain_cache[cache_key] = auto_lin
        return auto_lin * manual_lin

    def get_waveform_peaks(self, path: str, num_bins: int = 200) -> Tuple[float, List[float]]:
        """Return (duration_sec, normalized_peak_list_0_to_1) for the Visual Trimmer Dialog."""
        pcm = self._load_pcm(path)
        dur = len(pcm) / float(SAMPLE_RATE)
        if len(pcm) == 0:
            return 0.0, [0.0] * num_bins
        mono = np.abs(0.5 * (pcm[:, 0] + pcm[:, 1]))
        bins = np.array_split(mono, num_bins)
        peaks = [float(np.max(b)) if len(b) > 0 else 0.0 for b in bins]
        mx = max(peaks) if peaks else 1.0
        if mx > 1e-6:
            peaks = [p / mx for p in peaks]
        return dur, peaks

    # ------------------------------------------------------------------
    # Device lifecycle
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
        self.stop(fade_sec=0.30)
        time.sleep(0.34)
        if self._device is not None:
            try:
                self._device.close()
            except Exception:
                pass
            self._device = None
        self._running = False

    # ------------------------------------------------------------------
    # Queue & Playback operations
    # ------------------------------------------------------------------
    def _pick_track_for_phase(
        self,
        phase_id: str,
        mode: str,
        exclude_key: Optional[str] = None,
        exclude_path: Optional[str] = None,
    ) -> Optional[ResolvedTrack]:
        tracks = self._phase_tracks.get(phase_id, [])
        if not tracks:
            return None
        if len(tracks) == 1:
            self._last_picked_key[phase_id] = tracks[0].key
            return tracks[0]

        if mode == "fixed_restart":
            chosen = tracks[0]
            self._last_picked_key[phase_id] = chosen.key
            return chosen

        # Shuffled non-repeating queue (used by both resume_sequential and random_restart)
        by_key = {t.key: t for t in tracks}
        avoid_key = exclude_key or self._last_picked_key.get(phase_id)

        q = [k for k in self._phase_queues.get(phase_id, []) if k in by_key]
        if not q:
            q = [t.key for t in tracks]
            random.shuffle(q)
            if avoid_key and len(q) > 1 and q[0] == avoid_key:
                q.append(q.pop(0))

        # Respect exclude_path (e.g. Boss Battle must not pick same song as Boss Prep)
        chosen_key = q.pop(0)
        if exclude_path and by_key[chosen_key].path == exclude_path:
            alt_idx = next((i for i, k in enumerate(q) if by_key[k].path != exclude_path), None)
            if alt_idx is not None:
                q.append(chosen_key)
                chosen_key = q.pop(alt_idx)
            else:
                # Re-scan all tracks for any different path
                alts = [t.key for t in tracks if t.path != exclude_path]
                if alts:
                    chosen_key = random.choice(alts)

        self._phase_queues[phase_id] = q
        self._last_picked_key[phase_id] = chosen_key
        return by_key[chosen_key]

    def reset_match_progress(self) -> None:
        """Reset intra-match resume for multi-track phases when a new match starts."""
        with self._lock:
            keep: Dict[str, Tuple[str, int]] = {}
            for pid, (tkey, cur) in self._phase_resume.items():
                tracks = self._phase_tracks.get(pid, [])
                if len(tracks) == 1:
                    pcm = self._pcm_cache.get(tracks[0].path)
                    if pcm is not None and len(pcm) > SAMPLE_RATE * 480:
                        keep[pid] = (tkey, cur)
            self._phase_resume = keep

    def _save_active_cursors_locked(self) -> None:
        for d in self._decks:
            if d.target_level > 0.0 and not d.is_preview:
                self._phase_resume[d.track.phase_id] = (d.track.key, d.cursor)

    def play_phase(
        self,
        phase_id: str,
        exclude_path: Optional[str] = None,
        muffled: bool = False,
        force_next: bool = False,
    ) -> Optional[ResolvedTrack]:
        tracks = self._phase_tracks.get(phase_id, [])
        if not tracks:
            return None

        mode = self._phase_modes.get(phase_id, "fixed_restart")
        resume = (mode == "resume_sequential") and not force_next and not exclude_path

        chosen: Optional[ResolvedTrack] = None
        start_rel = 0

        if resume:
            with self._lock:
                saved = self._phase_resume.get(phase_id)
            if saved:
                by_key = {t.key: t for t in tracks}
                if saved[0] in by_key:
                    chosen = by_key[saved[0]]
                    rewind_frames = int(round(max(0.0, float(self._fx.rewind_sec)) * SAMPLE_RATE))
                    start_rel = max(0, saved[1] - rewind_frames)

        if chosen is None:
            avoid_k = self._current_track.key if (force_next and self._current_track) else None
            chosen = self._pick_track_for_phase(
                phase_id, mode=mode, exclude_key=avoid_k, exclude_path=exclude_path
            )
            if chosen is None:
                return None
            start_rel = 0

        pcm = self._load_pcm(chosen.path)
        sf, ef = self._slice_bounds(pcm, chosen.entry.start_sec, chosen.entry.end_sec)
        seg_len = max(1, ef - sf)

        if resume and len(tracks) > 1 and start_rel >= max(0, seg_len - SAMPLE_RATE * 2):
            chosen = self._pick_track_for_phase(phase_id, mode=mode, exclude_key=chosen.key) or chosen
            pcm = self._load_pcm(chosen.path)
            sf, ef = self._slice_bounds(pcm, chosen.entry.start_sec, chosen.entry.end_sec)
            seg_len = max(1, ef - sf)
            start_rel = 0
        else:
            start_rel = start_rel % seg_len

        gain_lin = self._compute_track_gain(chosen.path, pcm, sf, ef, chosen.entry.gain_db)
        can_auto_advance = (mode == "resume_sequential") and (len(tracks) > 1)
        fade_in = max(0.10, float(self._fx.fade_in_sec))
        fade_out = max(0.15, float(self._fx.fade_out_sec))
        gap_sec = max(0.0, float(self._fx.switch_gap_sec))

        with self._lock:
            self._save_active_cursors_locked()
            # Drop any previously queued decks that haven't even started playing yet
            self._decks = [d for d in self._decks if d.level > 1e-3]
            had_audible_deck = len(self._decks) > 0
            for d in self._decks:
                d.target_level = 0.0
                d.fade_sec = fade_out

            # When switch_gap_sec > 0 and an old track is audible, fade old track out first,
            # pause cleanly for `gap_sec`, then smoothly fade in the new track (no melody clash!)
            delay_sec = (fade_out * 0.90 + gap_sec) if (had_audible_deck and gap_sec > 1e-3) else 0.0
            delay_frames = int(round(delay_sec * SAMPLE_RATE))

            self._decks.append(
                _Deck(
                    track=chosen,
                    pcm=pcm,
                    start_frame=sf,
                    end_frame=ef,
                    cursor=start_rel,
                    track_gain=gain_lin,
                    level=0.0,
                    target_level=1.0,
                    fade_sec=fade_in,
                    delay_frames=delay_frames,
                    auto_advance=can_auto_advance,
                )
            )
            self._current_track = chosen
            self._current_phase = phase_id
            self._phase_resume[phase_id] = (chosen.key, start_rel)
            self._target_muffle = 1.0 if (muffled and self._fx.lpf_enabled) else 0.0

        return chosen

    def skip_next(self) -> Optional[ResolvedTrack]:
        if not self._current_phase:
            return None
        return self.play_phase(self._current_phase, muffled=self._target_muffle > 0.5, force_next=True)

    def preview_segment(
        self,
        path: str,
        name: str,
        start_sec: float,
        end_sec: Optional[float],
        gain_db: float = 0.0,
        offset_from_start: float = 0.0,
        muffled: bool = False,
    ) -> None:
        """Play a live audition preview (e.g. from the Visual Trimmer or Audio FX page)."""
        pcm = self._load_pcm(path)
        sf, ef = self._slice_bounds(pcm, start_sec, end_sec)
        seg_len = max(1, ef - sf)
        rel = max(0, min(seg_len - 1, int(round(offset_from_start * SAMPLE_RATE))))
        gain_lin = self._compute_track_gain(path, pcm, sf, ef, gain_db)

        trk = ResolvedTrack(
            phase_id="_preview",
            entry=TrackEntry(file=path, name=name, start_sec=start_sec, end_sec=end_sec, gain_db=gain_db),
            path=path,
        )
        with self._lock:
            self._save_active_cursors_locked()
            for d in self._decks:
                d.target_level = 0.0
                d.fade_sec = 0.25
            self._decks.append(
                _Deck(
                    track=trk,
                    pcm=pcm,
                    start_frame=sf,
                    end_frame=ef,
                    cursor=rel,
                    track_gain=gain_lin,
                    level=0.0,
                    target_level=1.0,
                    fade_sec=0.20,
                    auto_advance=False,
                    is_preview=True,
                )
            )
            self._current_track = trk
            self._current_phase = "_preview"
            self._target_muffle = 1.0 if (muffled and self._fx.lpf_enabled) else 0.0

    def set_muffled(self, enabled: bool) -> None:
        with self._lock:
            self._target_muffle = 1.0 if (enabled and self._fx.lpf_enabled) else 0.0

    def stop(self, fade_sec: float = 1.6) -> None:
        with self._lock:
            self._save_active_cursors_locked()
            for d in self._decks:
                d.target_level = 0.0
                d.fade_sec = max(0.10, fade_sec)
            self._current_track = None
            self._current_phase = None
            self._target_muffle = 0.0

    def get_playback_status(self) -> PlaybackStatus:
        with self._lock:
            active = next((d for d in reversed(self._decks) if d.target_level > 0.0), None)
            if active is None:
                return PlaybackStatus(playing=False, muffled=self._target_muffle > 0.5, muffle_amount=self._muffle)
            return PlaybackStatus(
                playing=True,
                phase_id=active.track.phase_id,
                track_name=active.track.entry.display_name,
                file_path=active.track.path,
                position_sec=active.cursor / float(SAMPLE_RATE),
                duration_sec=active.length / float(SAMPLE_RATE),
                muffled=self._target_muffle > 0.5,
                muffle_amount=self._muffle,
                is_preview=active.is_preview,
            )

    def _trigger_auto_advance(self, phase_id: str, finished_key: str) -> None:
        next_trk = self._pick_track_for_phase(phase_id, mode="resume_sequential", exclude_key=finished_key)
        if next_trk is None:
            return
        try:
            pcm = self._load_pcm(next_trk.path)
            sf, ef = self._slice_bounds(pcm, next_trk.entry.start_sec, next_trk.entry.end_sec)
            gain_lin = self._compute_track_gain(next_trk.path, pcm, sf, ef, next_trk.entry.gain_db)
        except Exception:
            return

        with self._lock:
            if self._current_phase != phase_id:
                self._phase_resume[phase_id] = (next_trk.key, 0)
                return
            gap_sec = max(0.0, float(self._fx.switch_gap_sec))
            fade_out = max(0.4, float(self._fx.fade_out_sec))
            fade_in = max(0.3, float(self._fx.fade_in_sec))
            for d in self._decks:
                if d.track.phase_id == phase_id:
                    d.target_level = 0.0
                    d.fade_sec = fade_out
            delay_sec = (fade_out * 0.90 + gap_sec) if gap_sec > 1e-3 else 0.0
            self._decks.append(
                _Deck(
                    track=next_trk,
                    pcm=pcm,
                    start_frame=sf,
                    end_frame=ef,
                    cursor=0,
                    track_gain=gain_lin,
                    level=0.0,
                    target_level=1.0,
                    fade_sec=fade_in,
                    delay_frames=int(round(delay_sec * SAMPLE_RATE)),
                    auto_advance=len(self._phase_tracks.get(phase_id, [])) > 1,
                )
            )
            self._current_track = next_trk
            self._phase_resume[phase_id] = (next_trk.key, 0)

    # ------------------------------------------------------------------
    # Real-time DSP callback
    # ------------------------------------------------------------------
    def _audio_callback(self):
        required_frames = yield b""
        edge_fade_frames = int(0.05 * SAMPLE_RATE)  # 50ms micro anti-click fade on slice edges

        while True:
            n = required_frames
            mix = np.zeros((n, CHANNELS), dtype=np.float32)
            to_advance: List[Tuple[str, str]] = []

            with self._lock:
                alive: List[_Deck] = []
                for d in self._decks:
                    # Wait cleanly during fade-out + silent breath gap before starting the new track
                    if d.delay_frames > 0:
                        if d.target_level <= 0.0:
                            continue  # Cancelled while waiting
                        d.delay_frames = max(0, d.delay_frames - n)
                        alive.append(d)
                        continue

                    buf = np.empty((n, CHANNELS), dtype=np.float32)
                    pos = 0
                    seg_len = d.length
                    while pos < n:
                        rem = min(n - pos, seg_len - d.cursor)
                        abs_s = d.start_frame + d.cursor
                        chunk = d.pcm[abs_s : abs_s + rem]
                        buf[pos : pos + rem] = chunk

                        # Gentle 50ms edge taper if crossing start/end of a trimmed slice
                        if d.cursor < edge_fade_frames and seg_len > edge_fade_frames * 4:
                            k = min(rem, edge_fade_frames - d.cursor)
                            ramp = np.linspace(d.cursor / edge_fade_frames, (d.cursor + k) / edge_fade_frames, k, dtype=np.float32)[:, None]
                            buf[pos : pos + k] *= ramp
                        if d.cursor + rem > seg_len - edge_fade_frames and seg_len > edge_fade_frames * 4:
                            tail_start = max(0, seg_len - edge_fade_frames - d.cursor)
                            k = rem - tail_start
                            if k > 0:
                                s_dist = seg_len - (d.cursor + tail_start)
                                e_dist = seg_len - (d.cursor + rem)
                                ramp = np.linspace(s_dist / edge_fade_frames, e_dist / edge_fade_frames, k, dtype=np.float32)[:, None]
                                buf[pos + tail_start : pos + rem] *= ramp

                        d.cursor = (d.cursor + rem) % seg_len
                        pos += rem

                    if (
                        d.auto_advance
                        and not d.ending_triggered
                        and d.target_level > 0.0
                        and seg_len > SAMPLE_RATE * 4
                        and (seg_len - d.cursor) <= int(SAMPLE_RATE * 2.0)
                    ):
                        d.ending_triggered = True
                        to_advance.append((d.track.phase_id, d.track.key))

                    l0 = d.level
                    l1 = d.target_level
                    if abs(l1 - l0) > 1e-4:
                        max_delta = n / (SAMPLE_RATE * max(0.05, d.fade_sec))
                        step = min(abs(l1 - l0), max_delta)
                        l_next = l0 + step if l1 > l0 else l0 - step
                        lin = np.linspace(l0, l_next, n, dtype=np.float32)
                        gain_curve = (0.5 - 0.5 * np.cos(np.pi * lin)).astype(np.float32)[:, None]
                        mix += buf * (gain_curve * d.track_gain)
                        d.level = l_next
                    else:
                        if l1 > 1e-4:
                            g = _cosine_ease(l1) * d.track_gain
                            mix += buf * g
                        d.level = l1

                    if d.target_level > 0.0 or d.level > 1e-4:
                        alive.append(d)
                self._decks = alive

                m_start = self._muffle
                m_target = self._target_muffle
                lpf_lut = self._lpf_lut
                muffle_gain_lin = self._muffle_gain_linear
                lpf_in_sec = max(0.05, float(self._fx.lpf_in_sec))
                lpf_out_sec = max(0.05, float(self._fx.lpf_out_sec))
                master = 0.0 if self._muted else max(0.0, min(1.0, float(self._fx.master_volume)))

            for pid, fin_key in to_advance:
                threading.Thread(
                    target=self._trigger_auto_advance,
                    args=(pid, fin_key),
                    daemon=True,
                ).start()

            lut_max = len(lpf_lut) - 1
            ext = np.concatenate((self._lpf_hist, mix), axis=0)
            self._lpf_hist = ext[-(FIR_TAPS - 1) :].copy()

            if abs(m_target - m_start) <= 1e-4 and m_start <= 1e-4:
                out = ext[FIR_MID : FIR_MID + n] * master
            elif abs(m_target - m_start) <= 1e-4:
                eased = _cosine_ease(m_start)
                f_idx = eased * lut_max
                i0 = min(lut_max, int(f_idx))
                i1 = min(lut_max, i0 + 1)
                frac = f_idx - i0
                kernel = (1.0 - frac) * lpf_lut[i0] + frac * lpf_lut[i1]
                out = np.empty((n, CHANNELS), dtype=np.float32)
                out[:, 0] = np.convolve(ext[:, 0], kernel, mode="valid")
                out[:, 1] = np.convolve(ext[:, 1], kernel, mode="valid")
                muffle_att = 1.0 + (muffle_gain_lin - 1.0) * eased
                out *= (master * muffle_att)
            else:
                out = np.empty((n, CHANNELS), dtype=np.float32)
                dur = lpf_in_sec if m_target > m_start else lpf_out_sec
                cur_m = m_start
                pos = 0
                while pos < n:
                    sub = min(LPF_SUBBLOCK, n - pos)
                    step = min(abs(m_target - cur_m), sub / (SAMPLE_RATE * dur))
                    next_m = cur_m + step if m_target > cur_m else cur_m - step
                    mid_m = 0.5 * (cur_m + next_m)
                    eased = _cosine_ease(mid_m)

                    seg = ext[pos : pos + sub + FIR_TAPS - 1]
                    if eased <= 1e-4:
                        out[pos : pos + sub] = seg[FIR_MID : FIR_MID + sub] * master
                    else:
                        f_idx = eased * lut_max
                        i0 = min(lut_max, int(f_idx))
                        i1 = min(lut_max, i0 + 1)
                        frac = f_idx - i0
                        kernel = (1.0 - frac) * lpf_lut[i0] + frac * lpf_lut[i1]
                        out[pos : pos + sub, 0] = np.convolve(seg[:, 0], kernel, mode="valid")
                        out[pos : pos + sub, 1] = np.convolve(seg[:, 1], kernel, mode="valid")
                        muffle_att = 1.0 + (muffle_gain_lin - 1.0) * eased
                        out[pos : pos + sub] *= (master * muffle_att)

                    cur_m = next_m
                    pos += sub

                with self._lock:
                    self._muffle = cur_m

            # Soft-clip limiter prevents harsh digital clipping if gain_db is pushed high
            np.tanh(out, out=out) if np.max(np.abs(out)) > 0.98 else np.clip(out, -1.0, 1.0, out=out)
            required_frames = yield out.tobytes()
