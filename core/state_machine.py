"""
Preset-driven Explicit-Anchor State Machine for Arknights Stronghold Protocol (卫戍协议).

Uses canonical phase IDs matching `core.presets.PHASE_ORDER`:
  "idle" | "bp" | "prep" | "battle" | "boss_prep" | "boss_battle"
  | "hidden_prep" | "hidden_battle" | "victory"

Resilience & self-healing guarantees:
  1. DECISION popups (悬赏决策 / 道具补给 / 战术决策) are ONLY valid after match start
     (ignored in `idle` / `bp` / `victory`).
  2. Soft-guarded transitions (anti-glitch WITHOUT permanent deadlocks!):
     - `bp -> battle` requires sustained continuous BATTLE (>= 6.0s) so 1-2s opening teapot
       transitions are blocked, while mid-battle reconnects still self-heal cleanly.
     - `victory -> prep/battle` requires sustained continuous in-game frames (>= 5.0s) so
       1s settlement-to-lobby fades are blocked, while fast new matches still self-heal cleanly.
  3. Capture-gap auto-reset (`handle_capture_gap`):
     - Game closed / minimized (`no_window`) >= 10s -> fade out & reset to `idle`.
     - Game occluded in background (`occluded`) >= 150s -> fade out & reset to `idle`.
  4. Explicit `14` (Boss) and `??` (Hidden Boss) calibration + `force_phase()` manual override.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from core.audio_engine import BgmEngine, ResolvedTrack
from core.presets import Preset
from core.recognizer import ScreenSignal


@dataclass
class StateTransitionEvent:
    old_phase: str
    new_phase: str
    muffled: bool
    track_name: Optional[str]
    reason: str


class StrongholdStateMachine:
    def __init__(
        self,
        engine: BgmEngine,
        preset: Preset,
        enter_confirm_frames: int = 2,
        outside_confirm_frames: int = 3,
        bp_to_battle_guard_sec: float = 6.0,
        victory_to_ingame_guard_sec: float = 5.0,
        ingame_to_bp_guard_sec: float = 4.0,
        no_window_timeout_sec: float = 10.0,
        occluded_timeout_sec: float = 150.0,
    ) -> None:
        self.engine = engine
        self.preset = preset
        self.enter_confirm_frames = enter_confirm_frames
        self.outside_confirm_frames = outside_confirm_frames
        self.bp_to_battle_guard_sec = bp_to_battle_guard_sec
        self.victory_to_ingame_guard_sec = victory_to_ingame_guard_sec
        self.ingame_to_bp_guard_sec = ingame_to_bp_guard_sec
        self.no_window_timeout_sec = no_window_timeout_sec
        self.occluded_timeout_sec = occluded_timeout_sec

        self.phase: str = "idle"
        self.muffled: bool = False
        self.mode_name: Optional[str] = None
        self.last_round_num: Optional[int] = None
        self.in_boss_tier: bool = False
        self.in_hidden_tier: bool = False
        self._last_track_by_phase: Dict[str, str] = {}  # phase_id -> resolved path

        self._candidate_key: Optional[str] = None
        self._candidate_count: int = 0
        self._candidate_first_seen: float = 0.0
        self._outside_count: int = 0
        self._last_known_time: float = time.time()
        self._phase_entered_at: float = time.time()

        self._gap_kind: Optional[str] = None
        self._gap_started_at: Optional[float] = None

    def update_preset(self, preset: Preset) -> None:
        self.preset = preset

    def reset(self) -> None:
        self.phase = "idle"
        self.muffled = False
        self.mode_name = None
        self._reset_match_latches()
        self._last_track_by_phase.clear()
        self._clear_candidate()
        self._outside_count = 0
        self._gap_kind = None
        self._gap_started_at = None
        self._phase_entered_at = time.time()

    def _clear_candidate(self) -> None:
        self._candidate_key = None
        self._candidate_count = 0
        self._candidate_first_seen = 0.0

    def _reset_match_latches(self) -> None:
        self.last_round_num = None
        self.in_boss_tier = False
        self.in_hidden_tier = False
        self._last_track_by_phase.pop("boss_prep", None)

    @property
    def boss_round(self) -> int:
        if self.mode_name == "极速模拟":
            return int(self.preset.rules.boss_round_fast)
        return int(self.preset.rules.boss_round_default)

    @property
    def display_round_label(self) -> str:
        """Human-readable round indicator for the Home UI badge."""
        if self.in_hidden_tier:
            return "?? (隐藏)"
        if self.in_boss_tier:
            r = self.last_round_num if self.last_round_num is not None else self.boss_round
            return f"{r} (Boss)"
        if self.last_round_num is not None:
            return str(self.last_round_num)
        if self.phase in ("prep", "battle"):
            return "常规回合"
        return "-"

    def _can_enter_hidden_tier(self) -> bool:
        """
        Hidden Boss ('回合 ??') only appears in non-fast modes.
        With high-precision dual-skin '??' templates (0.94-1.00 vs <=0.58 noise),
        allow entering Hidden Boss whenever '回合 ??' is seen in any non-fast mode
        (even if Round 14 was missed while alt-tabbed).
        """
        return self.mode_name != "极速模拟"

    def _classify_target(self, sig: ScreenSignal, now: float) -> Tuple[Optional[str], Optional[bool]]:
        """
        Pure (side-effect-free!) classification of target (phase, muffled).
        Latches (`in_boss_tier`, `in_hidden_tier`, `last_round_num`) are ONLY mutated after
        hysteresis & timed soft-guards confirm.
        """
        if sig.kind == "BP_SELECT":
            return "bp", False

        if sig.kind == "VICTORY":
            return "victory", False

        if sig.kind == "OUTSIDE":
            return "idle", False

        boss_battle_elapsed = (now - self._phase_entered_at) if self.phase == "boss_battle" else 0.0
        hidden_battle_elapsed = (now - self._phase_entered_at) if self.phase == "hidden_battle" else 0.0
        eff_mode = sig.mode_name or self.mode_name

        # Strict game-flow rule: Decision popups ONLY exist after match start!
        if sig.kind == "DECISION":
            if self.phase in ("idle", "bp", "victory"):
                return None, None
            if self.phase == "hidden_battle" and hidden_battle_elapsed >= 10.0:
                return None, None
            if self.phase == "boss_battle" and boss_battle_elapsed >= 10.0:
                if eff_mode == "极速模拟":
                    return None, None
                return "hidden_prep", True
            if self.in_hidden_tier or self.phase in ("hidden_prep", "hidden_battle"):
                return "hidden_prep", True
            if self.in_boss_tier or self.phase in ("boss_prep", "boss_battle"):
                return "boss_prep", True
            return "prep", True

        if sig.kind in ("PREP", "BATTLE"):
            eff_boss_round = (
                int(self.preset.rules.boss_round_fast)
                if eff_mode == "极速模拟"
                else int(self.preset.rules.boss_round_default)
            )

            # Game-flow rule: once a real Boss Battle (>=10s) ends, you can NEVER return to boss_prep!
            # Any subsequent PREP screen can ONLY be Hidden Boss (non-fast modes); fast mode ends at Boss.
            if sig.kind == "PREP" and self.phase == "boss_battle" and boss_battle_elapsed >= 10.0:
                if eff_mode == "极速模拟":
                    return None, None
                if sig.round_num is None or sig.round_num != eff_boss_round:
                    return "hidden_prep", False

            # Game-flow rule: once a real Hidden Boss Battle (>=10s) ends, only Victory / Defeat can follow.
            if sig.kind == "PREP" and self.phase == "hidden_battle" and hidden_battle_elapsed >= 10.0:
                return None, None

            # 1. Explicit numeric Boss calibration (e.g. '14' template matched)
            if sig.round_num is not None:
                is_hidden = False
                is_boss = sig.round_num >= eff_boss_round
            # 2. Explicit Hidden Boss ('??') match (guarded by non-fast check)
            elif sig.is_hidden_round and self._can_enter_hidden_tier():
                is_hidden = True
                is_boss = False
            # 3. Preserve already-latched Boss / Hidden tier (essential during Boss Battle where '回合 14' hides!)
            else:
                is_hidden = self.in_hidden_tier
                is_boss = (not is_hidden) and self.in_boss_tier

            if sig.kind == "PREP":
                if is_hidden:
                    return "hidden_prep", False
                if is_boss:
                    return "boss_prep", False
                return "prep", False
            else:
                if is_hidden:
                    return "hidden_battle", False
                if is_boss:
                    return "boss_battle", False
                return "battle", False

        return None, None

    def _required_guard_sec(self, old_phase: str, target_phase: str) -> float:
        """
        Timed soft-guards prevent brief UI transition glitches WITHOUT causing permanent deadlocks
        on disconnects, reconnects, or skipped screens.
        """
        if old_phase == "bp" and target_phase in ("battle", "boss_battle", "hidden_battle"):
            return max(0.0, float(self.bp_to_battle_guard_sec))
        if old_phase in (
            "prep",
            "battle",
            "boss_prep",
            "boss_battle",
            "hidden_prep",
            "hidden_battle",
        ) and target_phase == "bp":
            return max(0.0, float(self.ingame_to_bp_guard_sec))
        if old_phase == "victory" and target_phase in (
            "prep",
            "battle",
            "boss_prep",
            "boss_battle",
            "hidden_prep",
            "hidden_battle",
        ):
            return max(0.0, float(self.victory_to_ingame_guard_sec))
        return 0.0

    def handle_capture_gap(self, gap_kind: str, now: Optional[float] = None) -> Optional[StateTransitionEvent]:
        """
        Called when the monitor loop cannot capture a valid game frame:
          - gap_kind == "no_window": game closed or minimized -> auto-reset after `no_window_timeout_sec` (10s)
          - gap_kind == "occluded":  game covered in background -> auto-reset after `occluded_timeout_sec` (150s)
        """
        if now is None:
            now = time.time()

        self._clear_candidate()
        self._outside_count = 0

        if self.phase == "idle":
            self._gap_kind = None
            self._gap_started_at = None
            return None

        if self._gap_kind != gap_kind or self._gap_started_at is None:
            self._gap_kind = gap_kind
            self._gap_started_at = now
            return None

        limit = self.no_window_timeout_sec if gap_kind == "no_window" else self.occluded_timeout_sec
        elapsed = now - self._gap_started_at
        if elapsed >= max(2.0, float(limit)):
            old = self.phase
            self.phase = "idle"
            self.muffled = False
            self.mode_name = None
            self._reset_match_latches()
            self._last_track_by_phase.clear()
            self._gap_kind = None
            self._gap_started_at = None
            self.engine.stop(fade_sec=1.6)
            reason = (
                f"游戏窗口关闭/最小化超过 {limit:.0f}s，自动待机"
                if gap_kind == "no_window"
                else f"后台未捕获画面超过 {limit:.0f}s，自动待机"
            )
            return StateTransitionEvent(old, "idle", False, None, reason)
        return None

    def force_phase(
        self,
        target_phase: str,
        reason: str = "手动切换",
        now: Optional[float] = None,
    ) -> Optional[StateTransitionEvent]:
        """Manual override from the Home timeline pills or Reset button."""
        if now is None:
            now = time.time()
        self._clear_candidate()
        self._outside_count = 0
        self._gap_kind = None
        self._gap_started_at = None
        self._last_known_time = now

        old_phase = self.phase
        if target_phase == "idle":
            self.phase = "idle"
            self.muffled = False
            self.mode_name = None
            self._reset_match_latches()
            self._last_track_by_phase.clear()
            self.engine.stop(fade_sec=0.8)
            return StateTransitionEvent(old_phase, "idle", False, None, reason)

        self.phase = target_phase
        self.muffled = False
        self._phase_entered_at = now

        if target_phase in ("bp", "victory"):
            self._reset_match_latches()
            if target_phase == "bp":
                self.mode_name = None
                self.engine.reset_match_progress()
        elif target_phase in ("boss_prep", "boss_battle"):
            self.in_boss_tier = True
            self.in_hidden_tier = False
            self.last_round_num = self.boss_round
        elif target_phase in ("hidden_prep", "hidden_battle"):
            self.in_hidden_tier = True
            self.in_boss_tier = False
            self.last_round_num = None
        else:
            self.in_boss_tier = False
            self.in_hidden_tier = False
            self.last_round_num = None

        pcfg = self.preset.phases.get(target_phase)
        exclude_path = None
        if pcfg and pcfg.avoid_same_as:
            exclude_path = self._last_track_by_phase.get(pcfg.avoid_same_as)

        chosen: Optional[ResolvedTrack] = self.engine.play_phase(
            target_phase,
            exclude_path=exclude_path,
            muffled=False,
        )
        if chosen is not None:
            self._last_track_by_phase[target_phase] = chosen.path
            return StateTransitionEvent(old_phase, target_phase, False, chosen.entry.display_name, reason)
        return StateTransitionEvent(old_phase, target_phase, False, "(该阶段无可用音频)", reason)

    def update(self, sig: ScreenSignal, now: Optional[float] = None) -> Optional[StateTransitionEvent]:
        if now is None:
            now = time.time()
        self._gap_kind = None
        self._gap_started_at = None
        timeout_sec = max(5.0, float(self.preset.rules.unknown_timeout_sec))

        if sig.kind == "UNKNOWN":
            self._clear_candidate()
            self._outside_count = 0
            if self.phase != "idle" and (now - self._last_known_time) >= timeout_sec:
                old = self.phase
                self.phase = "idle"
                self.muffled = False
                self.mode_name = None
                self._reset_match_latches()
                self._last_track_by_phase.clear()
                self.engine.stop(fade_sec=1.8)
                return StateTransitionEvent(old, "idle", False, None, f"超过 {timeout_sec:.0f}s 无局内画面")
            return None

        self._last_known_time = now

        if sig.kind == "OUTSIDE":
            self._outside_count += 1
            self._clear_candidate()
            if self.phase != "idle" and self._outside_count >= self.outside_confirm_frames:
                old = self.phase
                self.phase = "idle"
                self.muffled = False
                self.mode_name = None
                self._reset_match_latches()
                self._last_track_by_phase.clear()
                self.engine.stop(fade_sec=1.6)
                return StateTransitionEvent(old, "idle", False, None, f"退出/大厅 ({sig.detail})")
            return None

        self._outside_count = 0
        if sig.mode_name:
            self.mode_name = sig.mode_name

        target_phase, target_muffled = self._classify_target(sig, now)
        if target_phase is None or target_muffled is None:
            self._clear_candidate()
            return None

        if target_phase == self.phase and target_muffled == self.muffled:
            if sig.kind in ("PREP", "BATTLE") and sig.round_num is not None:
                self.last_round_num = sig.round_num
            self._clear_candidate()
            return None

        cand_key = f"{target_phase}:{int(target_muffled)}"
        if cand_key == self._candidate_key:
            self._candidate_count += 1
        else:
            self._candidate_key = cand_key
            self._candidate_count = 1
            self._candidate_first_seen = now

        needed = self.enter_confirm_frames
        if target_phase == self.phase and target_muffled != self.muffled:
            needed = max(1, self.enter_confirm_frames - 1)
        elif target_phase in ("hidden_prep", "hidden_battle") and not self.in_hidden_tier:
            needed = self.enter_confirm_frames + 1

        guard_sec = self._required_guard_sec(self.phase, target_phase)
        if self._candidate_count < needed or (now - self._candidate_first_seen) < guard_sec:
            return None

        old_phase = self.phase
        self.phase = target_phase
        self.muffled = target_muffled
        if target_phase != old_phase:
            self._phase_entered_at = now
        self._clear_candidate()

        # Commit match-sequence latches ONLY after hysteresis & timed guards confirm
        if target_phase in ("bp", "victory"):
            self._reset_match_latches()
            if target_phase == "bp":
                self.mode_name = None
        elif target_phase in ("hidden_prep", "hidden_battle"):
            self.in_hidden_tier = True
            self.in_boss_tier = False
        elif target_phase in ("boss_prep", "boss_battle"):
            self.in_boss_tier = True
            self.in_hidden_tier = False
            if sig.round_num is not None:
                self.last_round_num = sig.round_num
        elif target_phase in ("prep", "battle"):
            self.in_hidden_tier = False
            if old_phase == "victory":
                self.in_boss_tier = False
                self.last_round_num = None
            if sig.round_num is not None:
                self.last_round_num = sig.round_num

        # Same phase: toggle LPF muffle smoothly without restarting song
        if target_phase == old_phase:
            self.engine.set_muffled(target_muffled)
            status = self.engine.get_playback_status()
            tag = "低通下潜(悬赏/补给)" if target_muffled else "恢复清晰(回到准备)"
            return StateTransitionEvent(old_phase, target_phase, target_muffled, status.track_name or None, tag)

        # New phase transition
        if target_phase == "bp":
            self.engine.reset_match_progress()

        pcfg = self.preset.phases.get(target_phase)
        exclude_path = None
        if pcfg and pcfg.avoid_same_as:
            exclude_path = self._last_track_by_phase.get(pcfg.avoid_same_as)

        chosen: Optional[ResolvedTrack] = self.engine.play_phase(
            target_phase,
            exclude_path=exclude_path,
            muffled=target_muffled,
        )
        if chosen is not None:
            self._last_track_by_phase[target_phase] = chosen.path
            return StateTransitionEvent(
                old_phase, target_phase, target_muffled, chosen.entry.display_name, sig.detail or sig.kind
            )
        return StateTransitionEvent(old_phase, target_phase, target_muffled, "(该阶段无可用音频)", sig.detail or sig.kind)
