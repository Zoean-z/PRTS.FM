"""
Preset-driven Explicit-Anchor State Machine for Arknights Stronghold Protocol (卫戍协议).

Uses canonical phase IDs matching `core.presets.PHASE_ORDER`:
  "idle" | "bp" | "prep" | "battle" | "boss_prep" | "boss_battle"
  | "hidden_prep" | "hidden_battle" | "victory"

Design principles (zero blind guessing, strict game-flow enforcement):
  1. DECISION popups (悬赏决策 / 道具补给 / 战术决策) are ONLY valid after entering a match
     (ignored in `idle` / `bp` / `victory`).
  2. Boss tier (`boss_prep` / `boss_battle`) is ONLY entered when explicit round anchor (`14`) is
     confirmed (2 consecutive frames), then latched through Boss Battle (where the HUD hides '回合 14'
     in favor of the Boss HP bar).
  3. Hidden Boss tier (`hidden_prep` / `hidden_battle`) is ONLY entered when explicit `??` anchor is
     confirmed (3 consecutive frames) after Boss tier (or on mid-match launch from `idle`).
  4. All tier latches reset cleanly on `bp`, `victory`, or confirmed `outside`.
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
    ) -> None:
        self.engine = engine
        self.preset = preset
        self.enter_confirm_frames = enter_confirm_frames
        self.outside_confirm_frames = outside_confirm_frames

        self.phase: str = "idle"
        self.muffled: bool = False
        self.mode_name: Optional[str] = None
        self.last_round_num: Optional[int] = None
        self.in_boss_tier: bool = False
        self.in_hidden_tier: bool = False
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
        self._reset_match_latches()
        self._last_track_by_phase.clear()
        self._candidate_key = None
        self._candidate_count = 0
        self._outside_count = 0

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

    def _classify_target(self, sig: ScreenSignal) -> Tuple[Optional[str], Optional[bool]]:
        """
        Pure (side-effect-free!) classification of target (phase, muffled).
        Latches (`in_boss_tier`, `in_hidden_tier`, `last_round_num`) are ONLY mutated after
        hysteresis confirms, so a single glitch frame can NEVER corrupt match state.
        """
        if sig.kind == "BP_SELECT":
            return "bp", False

        if sig.kind == "VICTORY":
            return "victory", False

        if sig.kind == "OUTSIDE":
            return "idle", False

        # Strict game-flow rule: After settlement ('victory'), ONLY 'idle' (lobby) or 'bp' (new match) are valid!
        # Never jump directly from settlement back into battle/prep during lobby transition fades.
        if self.phase == "victory":
            return None, None

        # Strict game-flow rule: Decision popups (悬赏决策/道具补给/战术决策) ONLY exist after match start!
        if sig.kind == "DECISION":
            if self.phase in ("idle", "bp"):
                return None, None
            if self.in_hidden_tier or self.phase in ("hidden_prep", "hidden_battle"):
                return "hidden_prep", True
            if self.in_boss_tier or self.phase in ("boss_prep", "boss_battle"):
                return "boss_prep", True
            return "prep", True

        # Strict game-flow rule: After BP ('bp'), a match ALWAYS enters Round 1 PREP first, never BATTLE!
        # Prevents brief pre-prep title transition frames (e.g. teapots before '休息一下') from triggering battle BGM.
        if self.phase == "bp" and sig.kind == "BATTLE":
            return None, None

        if sig.kind in ("PREP", "BATTLE"):
            eff_mode = sig.mode_name or self.mode_name
            eff_boss_round = (
                int(self.preset.rules.boss_round_fast)
                if eff_mode == "极速模拟"
                else int(self.preset.rules.boss_round_default)
            )

            # 1. Explicit numeric Boss calibration (e.g. '14' template matched)
            if sig.round_num is not None:
                is_hidden = False
                is_boss = sig.round_num >= eff_boss_round
            # 2. Explicit Hidden Boss ('??') match (guarded by post-boss / idle check)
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
                self._reset_match_latches()
                self._last_track_by_phase.clear()
                self.engine.stop(fade_sec=1.6)
                return StateTransitionEvent(old, "idle", False, None, f"退出/大厅 ({sig.detail})")
            return None

        self._outside_count = 0
        if sig.mode_name:
            self.mode_name = sig.mode_name

        target_phase, target_muffled = self._classify_target(sig)
        if target_phase is None or target_muffled is None:
            self._candidate_key = None
            self._candidate_count = 0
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
        self.phase = target_phase
        self.muffled = target_muffled
        self._candidate_key = None
        self._candidate_count = 0

        # Commit match-sequence latches ONLY after hysteresis confirms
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
