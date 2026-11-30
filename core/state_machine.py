"""
Preset-driven Battle-Counter + Template-Calibrated State Machine for Arknights Stronghold Protocol (卫戍协议).

Uses canonical phase IDs matching `core.presets.PHASE_ORDER`:
  "idle" | "bp" | "prep" | "battle" | "boss_prep" | "boss_battle"
  | "hidden_prep" | "hidden_battle" | "victory"

How round progression works without OCR:
  1. Counts completed battles (battle -> prep/decision transitions after >= min_battle_sec dwell).
     - Standard / 险境 / 绝境 / 终极: after (boss_round_default - 1) = 13 battles -> Boss Prep/Battle (R14).
     - 极速模拟 (detected via `mode_fast` badge): after (boss_round_fast - 1) = 8 battles -> Boss Prep/Battle (R9).
     - After Boss Battle completes in non-fast modes: entering Prep (`休息一下`) -> Hidden Boss Prep/Battle.
  2. Dual template calibration:
     - Direct `round_14` match (`sig.round_num == 14`) immediately calibrates to Boss tier (handles mid-match start).
     - Direct `round_hidden_qq` match (`sig.is_hidden_round`) calibrates to Hidden Boss tier (with post-boss/idle guard).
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
        min_battle_sec: float = 3.0,
    ) -> None:
        self.engine = engine
        self.preset = preset
        self.enter_confirm_frames = enter_confirm_frames
        self.outside_confirm_frames = outside_confirm_frames
        self.min_battle_sec = min_battle_sec

        self.phase: str = "idle"
        self.muffled: bool = False
        self.mode_name: Optional[str] = None
        self.last_round_num: Optional[int] = None
        self.completed_battles: int = 0
        self.in_boss_tier: bool = False
        self.in_hidden_tier: bool = False
        self._battle_entered_at: Optional[float] = None
        self._last_track_by_phase: Dict[str, str] = {}  # phase_id -> resolved path

        self._candidate_key: Optional[str] = None
        self._candidate_count: int = 0
        self._outside_count: int = 0
        self._last_known_time: float = time.time()

    def update_preset(self, preset: Preset) -> None:
        self.preset = preset

    def reset(self) -> None:
        self.phase = "idle"
        self.muffled = False
        self.mode_name = None
        self.last_round_num = None
        self.completed_battles = 0
        self.in_boss_tier = False
        self.in_hidden_tier = False
        self._battle_entered_at = None
        self._last_track_by_phase.clear()
        self._candidate_key = None
        self._candidate_count = 0
        self._outside_count = 0

    def _reset_match_counters(self) -> None:
        self.last_round_num = None
        self.completed_battles = 0
        self.in_boss_tier = False
        self.in_hidden_tier = False
        self._battle_entered_at = None
        self._last_track_by_phase.pop("boss_prep", None)

    @property
    def boss_round(self) -> int:
        if self.mode_name == "极速模拟":
            return int(self.preset.rules.boss_round_fast)
        return int(self.preset.rules.boss_round_default)

    @property
    def display_round_label(self) -> str:
        """Human-readable round indicator for the UI badge."""
        if self.in_hidden_tier:
            return "??"
        if self.last_round_num is not None:
            return str(self.last_round_num)
        if self.phase in ("prep", "battle", "boss_prep", "boss_battle"):
            return f"{self.completed_battles + 1} (计数)"
        return "-"

    def _battle_dwell_satisfied(self, now: float) -> bool:
        if self._battle_entered_at is None:
            return False
        return (now - self._battle_entered_at) >= self.min_battle_sec

    def _can_enter_hidden_tier(self) -> bool:
        """
        Hidden Boss ('回合 ??') only appears AFTER Boss round in non-fast modes
        (or if the app was launched mid-Hidden-Boss while phase == 'idle').
        """
        if self.mode_name == "极速模拟":
            return False
        if self.phase in ("idle", "boss_prep", "boss_battle", "hidden_prep", "hidden_battle"):
            return True
        if self.in_boss_tier or (self.last_round_num is not None and self.last_round_num >= self.boss_round):
            return True
        return False

    def _classify_target(self, sig: ScreenSignal, now: float) -> Tuple[Optional[str], Optional[bool]]:
        """
        Pure (side-effect-free!) classification of target (phase, muffled).
        Counters and tier latches are ONLY mutated after hysteresis confirms,
        so a single glitch frame can NEVER corrupt battle counts or latch boss/hidden tiers.
        """
        if sig.kind == "BP_SELECT":
            return "bp", False

        if sig.kind == "VICTORY":
            return "victory", False

        if sig.kind == "OUTSIDE":
            return "idle", False

        # Compute effective progression if we are exiting a completed battle
        exiting_normal_battle = self.phase == "battle" and self._battle_dwell_satisfied(now)
        exiting_boss_battle = self.phase == "boss_battle" and self._battle_dwell_satisfied(now)
        effective_completed = self.completed_battles + (1 if exiting_normal_battle else 0)
        eff_mode = sig.mode_name or self.mode_name
        eff_boss_round = (
            int(self.preset.rules.boss_round_fast)
            if eff_mode == "极速模拟"
            else int(self.preset.rules.boss_round_default)
        )

        if sig.kind == "DECISION":
            if self.in_hidden_tier or self.phase in ("hidden_prep", "hidden_battle"):
                return "hidden_prep", True
            if exiting_boss_battle and eff_mode != "极速模拟":
                return "hidden_prep", True
            if self.in_boss_tier or self.phase == "boss_prep" or effective_completed >= (eff_boss_round - 1):
                return "boss_prep", True
            return "prep", True

        if sig.kind in ("PREP", "BATTLE"):
            # 1. Explicit numeric calibration (e.g. round_14 template matched)
            if sig.round_num is not None:
                is_hidden = False
                is_boss = sig.round_num >= eff_boss_round
            # 2. Explicit Hidden Boss ('??') template match (guarded by post-boss / idle check)
            elif sig.is_hidden_round and self._can_enter_hidden_tier():
                is_hidden = True
                is_boss = False
            # 3. Post-Boss-Battle -> Prep automatically unlocks Hidden Boss tier (non-fast modes)
            elif sig.kind == "PREP" and exiting_boss_battle and eff_mode != "极速模拟":
                is_hidden = True
                is_boss = False
            else:
                is_hidden = self.in_hidden_tier
                is_boss = (not is_hidden) and (
                    self.in_boss_tier
                    or (self.last_round_num is not None and self.last_round_num >= eff_boss_round)
                    or (effective_completed >= eff_boss_round - 1)
                )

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

    def update(self, sig: ScreenSignal, now: Optional[float] = None) -> Optional[StateTransitionEvent]:
        if now is None:
            now = time.time()
        timeout_sec = max(5.0, float(self.preset.rules.unknown_timeout_sec))

        if sig.kind == "UNKNOWN":
            self._candidate_key = None
            self._candidate_count = 0
            self._outside_count = 0
            if self.phase != "idle" and (now - self._last_known_time) >= timeout_sec:
                old = self.phase
                self.phase = "idle"
                self.muffled = False
                self._battle_entered_at = None
                self.engine.stop(fade_sec=1.8)
                return StateTransitionEvent(old, "idle", False, None, f"超过 {timeout_sec:.0f}s 无局内画面")
            return None

        self._last_known_time = now

        if sig.kind == "OUTSIDE":
            self._outside_count += 1
            self._candidate_key = None
            self._candidate_count = 0
            if self.phase != "idle" and self._outside_count >= self.outside_confirm_frames:
                old = self.phase
                self.phase = "idle"
                self.muffled = False
                self.mode_name = None
                self._reset_match_counters()
                self._last_track_by_phase.clear()
                self.engine.stop(fade_sec=1.6)
                return StateTransitionEvent(old, "idle", False, None, f"退出/大厅 ({sig.detail})")
            return None

        self._outside_count = 0
        if sig.mode_name:
            self.mode_name = sig.mode_name

        target_phase, target_muffled = self._classify_target(sig, now)
        if target_phase is None or target_muffled is None:
            return None

        if target_phase == self.phase and target_muffled == self.muffled:
            if sig.kind in ("PREP", "BATTLE") and sig.round_num is not None:
                self.last_round_num = sig.round_num
            self._candidate_key = None
            self._candidate_count = 0
            return None

        cand_key = f"{target_phase}:{int(target_muffled)}"
        if cand_key == self._candidate_key:
            self._candidate_count += 1
        else:
            self._candidate_key = cand_key
            self._candidate_count = 1

        needed = self.enter_confirm_frames
        if target_phase == self.phase and target_muffled != self.muffled:
            needed = max(1, self.enter_confirm_frames - 1)
        elif target_phase in ("hidden_prep", "hidden_battle") and not self.in_hidden_tier:
            # Require 1 extra confirmation frame before latching into Hidden Boss tier
            needed = self.enter_confirm_frames + 1

        if self._candidate_count < needed:
            return None

        old_phase = self.phase
        exiting_normal_battle = old_phase == "battle" and target_phase != "battle" and self._battle_dwell_satisfied(now)

        self.phase = target_phase
        self.muffled = target_muffled
        self._candidate_key = None
        self._candidate_count = 0

        # Commit match-sequence counters & latches ONLY after hysteresis confirms
        if target_phase in ("bp", "victory"):
            self._reset_match_counters()
            if target_phase == "bp":
                self.mode_name = None
        else:
            if exiting_normal_battle:
                self.completed_battles += 1

            if target_phase in ("battle", "boss_battle", "hidden_battle"):
                if old_phase != target_phase:
                    self._battle_entered_at = now
            else:
                self._battle_entered_at = None

            if target_phase in ("hidden_prep", "hidden_battle"):
                self.in_hidden_tier = True
                self.in_boss_tier = False
            elif target_phase in ("boss_prep", "boss_battle"):
                self.in_boss_tier = True
                self.in_hidden_tier = False
                self.completed_battles = max(self.completed_battles, self.boss_round - 1)
                if sig.round_num is not None:
                    self.last_round_num = sig.round_num
            elif target_phase in ("prep", "battle"):
                self.in_hidden_tier = False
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
