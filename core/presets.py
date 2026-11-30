"""
Preset data model, JSON import/export, smart filename matching, and user configuration.

Design philosophy:
- A single `.json` preset file captures ALL user-tunable BGM parameters:
  phase track lists, non-destructive trim points (start_sec/end_sec), per-track gain,
  playback mode per phase, crossfade durations, Low-Pass Filter settings, and boss round rules.
- Audio files are read directly from the user's chosen local music folder (never copied/modified)
  and matched automatically by filename (case-insensitive, extension-flexible).
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional, Tuple

SUPPORTED_AUDIO_EXTS = (".mp3", ".wav", ".flac", ".ogg", ".m4a")

PHASE_ORDER: List[Tuple[str, str, str]] = [
    ("bp", "选择阶段 (BP)", "开局 4 人准备与 1/3 ~ 3/3 选策编队"),
    ("prep", "常规准备阶段", "常规回合「休息一下」休整期（悬赏/奖励弹窗自动低通下潜）"),
    ("battle", "常规战斗阶段", "常规回合敌袭作战期"),
    ("boss_prep", "Boss 准备阶段", "最终领袖回合准备期（常规第14回合 / 极速第9回合）"),
    ("boss_battle", "Boss 战斗阶段", "最终领袖回合四人决战"),
    ("hidden_prep", "隐藏 Boss 准备", "隐秘核心「回合 ??」休整期"),
    ("hidden_battle", "隐藏 Boss 战斗", "隐秘核心「回合 ??」终极战斗"),
    ("victory", "结算画面", "「模拟完成」个人与 4 人结算页面"),
]

PHASE_LABELS: Dict[str, str] = {pid: label for pid, label, _ in PHASE_ORDER}
PHASE_DESCS: Dict[str, str] = {pid: desc for pid, _, desc in PHASE_ORDER}

PLAY_MODE_OPTIONS: List[Tuple[str, str]] = [
    ("resume_sequential", "列表循环（断点续播）"),
    ("random_restart", "每次随机重播"),
    ("fixed_restart", "单曲从头循环"),
]


@dataclass
class TrackEntry:
    file: str
    name: str = ""
    start_sec: float = 0.0
    end_sec: Optional[float] = None
    gain_db: float = 0.0

    @property
    def display_name(self) -> str:
        if self.name.strip():
            return self.name.strip()
        return os.path.splitext(os.path.basename(self.file))[0]

    def to_dict(self) -> dict:
        d = {
            "file": self.file,
            "name": self.name,
            "start_sec": round(float(self.start_sec), 2),
            "end_sec": round(float(self.end_sec), 2) if self.end_sec is not None else None,
            "gain_db": round(float(self.gain_db), 2),
        }
        return d

    @classmethod
    def from_dict(cls, data: dict) -> "TrackEntry":
        return cls(
            file=str(data.get("file", "")),
            name=str(data.get("name", "")),
            start_sec=max(0.0, float(data.get("start_sec", 0.0) or 0.0)),
            end_sec=(
                float(data["end_sec"])
                if data.get("end_sec") is not None and str(data["end_sec"]).strip() != ""
                else None
            ),
            gain_db=float(data.get("gain_db", 0.0) or 0.0),
        )


@dataclass
class PhaseConfig:
    play_mode: str = "fixed_restart"
    avoid_same_as: Optional[str] = None
    tracks: List[TrackEntry] = field(default_factory=list)

    def to_dict(self) -> dict:
        d: dict = {
            "play_mode": self.play_mode,
            "tracks": [t.to_dict() for t in self.tracks],
        }
        if self.avoid_same_as:
            d["avoid_same_as"] = self.avoid_same_as
        return d

    @classmethod
    def from_dict(cls, data: dict, default_mode: str = "fixed_restart") -> "PhaseConfig":
        raw_tracks = data.get("tracks", []) or []
        return cls(
            play_mode=str(data.get("play_mode", default_mode)),
            avoid_same_as=data.get("avoid_same_as"),
            tracks=[TrackEntry.from_dict(t) for t in raw_tracks if isinstance(t, dict)],
        )


@dataclass
class AudioFxConfig:
    master_volume: float = 0.75
    fade_in_sec: float = 1.0
    fade_out_sec: float = 1.0
    switch_gap_sec: float = 0.5
    rewind_sec: float = 0.8
    lpf_enabled: bool = True
    lpf_cutoff_hz: float = 1150.0
    lpf_gain_db: float = -1.2
    lpf_in_sec: float = 0.85
    lpf_out_sec: float = 1.45
    auto_loudness: bool = True
    target_lufs: float = -14.0
    duck_game_audio: bool = False
    duck_game_vol: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "AudioFxConfig":
        valid = {k: v for k, v in (data or {}).items() if k in cls.__dataclass_fields__}
        return cls(**valid)


@dataclass
class RulesConfig:
    boss_round_default: int = 14
    boss_round_fast: int = 9
    unknown_timeout_sec: float = 30.0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "RulesConfig":
        valid = {k: v for k, v in (data or {}).items() if k in cls.__dataclass_fields__}
        return cls(**valid)


DEFAULT_PHASE_MODES: Dict[str, str] = {
    "bp": "fixed_restart",
    "prep": "resume_sequential",
    "battle": "resume_sequential",
    "boss_prep": "random_restart",
    "boss_battle": "random_restart",
    "hidden_prep": "fixed_restart",
    "hidden_battle": "fixed_restart",
    "victory": "fixed_restart",
}


@dataclass
class Preset:
    preset_name: str = "自定义音乐集"
    author: str = ""
    version: str = "1.0"
    description: str = ""
    audio_fx: AudioFxConfig = field(default_factory=AudioFxConfig)
    rules: RulesConfig = field(default_factory=RulesConfig)
    phases: Dict[str, PhaseConfig] = field(default_factory=dict)

    def ensure_all_phases(self) -> None:
        for pid, _, _ in PHASE_ORDER:
            if pid not in self.phases:
                avoid = "boss_prep" if pid == "boss_battle" else None
                self.phases[pid] = PhaseConfig(
                    play_mode=DEFAULT_PHASE_MODES.get(pid, "fixed_restart"),
                    avoid_same_as=avoid,
                    tracks=[],
                )

    def to_dict(self) -> dict:
        self.ensure_all_phases()
        return {
            "preset_name": self.preset_name,
            "author": self.author,
            "version": self.version,
            "description": self.description,
            "audio_fx": self.audio_fx.to_dict(),
            "rules": self.rules.to_dict(),
            "phases": {pid: self.phases[pid].to_dict() for pid, _, _ in PHASE_ORDER},
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Preset":
        raw_phases = data.get("phases", {}) or {}
        phases: Dict[str, PhaseConfig] = {}
        for pid, _, _ in PHASE_ORDER:
            if pid in raw_phases and isinstance(raw_phases[pid], dict):
                phases[pid] = PhaseConfig.from_dict(
                    raw_phases[pid], default_mode=DEFAULT_PHASE_MODES.get(pid, "fixed_restart")
                )
        p = cls(
            preset_name=str(data.get("preset_name", "未命名预设")),
            author=str(data.get("author", "")),
            version=str(data.get("version", "1.0")),
            description=str(data.get("description", "")),
            audio_fx=AudioFxConfig.from_dict(data.get("audio_fx", {})),
            rules=RulesConfig.from_dict(data.get("rules", {})),
            phases=phases,
        )
        p.ensure_all_phases()
        return p

    def save_json(self, path: str) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=2)

    @classmethod
    def load_json(cls, path: str) -> "Preset":
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return cls.from_dict(data)


# ---------------------------------------------------------------------------
# Smart Filename Matching (Direct Read - Never Copies Audio Files)
# ---------------------------------------------------------------------------
_NORM_RE = re.compile(r"[\s_\-\.\[\]\(\)（）【】]+")


def _norm_key(s: str) -> str:
    return _NORM_RE.sub("", s.lower())


def index_music_directory(music_dir: str) -> Tuple[Dict[str, str], Dict[str, str], Dict[str, str]]:
    """
    Recursively scan `music_dir` and build 3 lookup tables:
    1. exact_filename_lower -> full_path
    2. exact_stem_lower     -> full_path
    3. normalized_stem      -> full_path
    """
    by_name: Dict[str, str] = {}
    by_stem: Dict[str, str] = {}
    by_norm: Dict[str, str] = {}

    if not music_dir or not os.path.isdir(music_dir):
        return by_name, by_stem, by_norm

    # Prefer native miniaudio formats (.mp3/.wav/.flac/.ogg) over .m4a if duplicates exist
    ext_priority = {".flac": 5, ".wav": 4, ".mp3": 3, ".ogg": 2, ".m4a": 1}
    best_prio_stem: Dict[str, int] = {}
    best_prio_norm: Dict[str, int] = {}

    for root, _dirs, files in os.walk(music_dir):
        for fn in files:
            ext = os.path.splitext(fn)[1].lower()
            if ext not in SUPPORTED_AUDIO_EXTS:
                continue
            full = os.path.join(root, fn)
            fn_l = fn.lower()
            stem_l = os.path.splitext(fn)[0].lower()
            norm_k = _norm_key(stem_l)
            prio = ext_priority.get(ext, 0)

            if fn_l not in by_name:
                by_name[fn_l] = full
            if stem_l not in by_stem or prio > best_prio_stem.get(stem_l, -1):
                by_stem[stem_l] = full
                best_prio_stem[stem_l] = prio
            if norm_k and (norm_k not in by_norm or prio > best_prio_norm.get(norm_k, -1)):
                by_norm[norm_k] = full
                best_prio_norm[norm_k] = prio

    return by_name, by_stem, by_norm


def resolve_app_path(path_str: str, base_dir: str) -> str:
    """
    Resolve a user/preset path strictly relative to `base_dir` (the .exe / app root directory),
    NEVER relative to the process's current working directory (so shortcuts always work).
    """
    if not path_str or not path_str.strip():
        return ""
    p = os.path.expanduser(path_str.strip())
    if os.path.isabs(p):
        return os.path.normpath(p)
    return os.path.normpath(os.path.join(base_dir, p))


def match_track_file(
    file_spec: str,
    music_dir: str,
    index: Optional[Tuple[Dict[str, str], Dict[str, str], Dict[str, str]]] = None,
    base_dir: Optional[str] = None,
) -> Optional[str]:
    """Resolve a TrackEntry.file against direct path, `music_dir`, or `base_dir` (never CWD)."""
    if not file_spec:
        return None
    # 1. Absolute path
    if os.path.isabs(file_spec) and os.path.isfile(file_spec):
        return os.path.normpath(file_spec)
    # 2. Relative to music_dir or base_dir
    if music_dir:
        joined = os.path.normpath(os.path.join(music_dir, file_spec))
        if os.path.isfile(joined):
            return joined
    if base_dir:
        joined = resolve_app_path(file_spec, base_dir)
        if joined and os.path.isfile(joined):
            return joined

    by_name, by_stem, by_norm = index if index is not None else index_music_directory(music_dir)
    base = os.path.basename(file_spec)
    base_l = base.lower()
    if base_l in by_name:
        return by_name[base_l]

    stem_l = os.path.splitext(base)[0].lower()
    if stem_l in by_stem:
        return by_stem[stem_l]

    norm_k = _norm_key(stem_l)
    if norm_k in by_norm:
        return by_norm[norm_k]

    return None


@dataclass
class PresetMatchReport:
    # (phase_id, track_index) -> resolved absolute path (or None if missing)
    resolved: Dict[Tuple[str, int], Optional[str]]
    missing_files: List[str]
    total_tracks: int
    matched_tracks: int


def resolve_preset_tracks(preset: Preset, music_dir: str, base_dir: Optional[str] = None) -> PresetMatchReport:
    preset.ensure_all_phases()
    eff_music_dir = resolve_app_path(music_dir, base_dir) if (music_dir and base_dir) else music_dir
    idx = index_music_directory(eff_music_dir)
    resolved: Dict[Tuple[str, int], Optional[str]] = {}
    missing_seen: List[str] = []
    total = 0
    matched = 0

    for pid, _, _ in PHASE_ORDER:
        pcfg = preset.phases[pid]
        for i, trk in enumerate(pcfg.tracks):
            total += 1
            path = match_track_file(trk.file, eff_music_dir, idx, base_dir=base_dir)
            resolved[(pid, i)] = path
            if path:
                matched += 1
            else:
                label = os.path.basename(trk.file) or trk.display_name
                if label and label not in missing_seen:
                    missing_seen.append(label)

    return PresetMatchReport(
        resolved=resolved,
        missing_files=missing_seen,
        total_tracks=total,
        matched_tracks=matched,
    )


# ---------------------------------------------------------------------------
# User App Config (persisted in user_config.json)
# ---------------------------------------------------------------------------
@dataclass
class UserConfig:
    music_dir: str = ""
    active_preset_path: str = ""
    theme: str = "auto"  # "auto" | "light" | "dark"
    capture_mode: str = "auto"  # "auto" | "print_window" | "mss"
    fps: float = 3.0
    minimize_to_tray: bool = True
    target_process: str = ""
    onboarding_done: bool = False

    def save(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(asdict(self), f, ensure_ascii=False, indent=2)

    @classmethod
    def load(cls, path: str, base_dir: str) -> "UserConfig":
        cfg = cls()
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
                cfg = cls(**valid)
            except Exception:
                pass

        # Resolve any relative paths strictly against `base_dir` (.exe directory), never CWD!
        default_audio_dir = os.path.join(base_dir, "audio")
        os.makedirs(default_audio_dir, exist_ok=True)
        resolved_music = resolve_app_path(cfg.music_dir, base_dir) if cfg.music_dir else ""
        if resolved_music and os.path.isdir(resolved_music):
            cfg.music_dir = resolved_music
        else:
            cfg.music_dir = default_audio_dir

        resolved_preset = resolve_app_path(cfg.active_preset_path, base_dir) if cfg.active_preset_path else ""
        if resolved_preset and os.path.isfile(resolved_preset):
            cfg.active_preset_path = resolved_preset
        else:
            default_preset = os.path.join(base_dir, "presets", "lol_worlds_default.json")
            if os.path.isfile(default_preset):
                cfg.active_preset_path = default_preset

        return cfg
