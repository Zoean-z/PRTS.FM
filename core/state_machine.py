"""
Preset-driven Fixed-Sequence State Machine for Arknights Stronghold Protocol (卫戍协议).

Uses canonical phase IDs matching `core.presets.PHASE_ORDER`:
  "idle" | "bp" | "prep" | "battle" | "boss_prep" | "boss_battle"
  | "hidden_prep" | "hidden_battle" | "victory"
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
        self.last_round_num = None
        self.in_hidden_tier = False
        self._last_track_by_phase.clear()
        self._candidate_key = None
        self._candidate_count = 0
        self._outside_count = 0

    @property
    def boss_round(self) -> int:
        if self.mode_name == "极速模拟":
            return int(self.preset.rules.boss_round_fast)
        return int(self.preset.rules.boss_round_default)

    def _can_enter_hidden_tier(self) -> bool:
        """
        Hidden Boss ('回合 ??') only appears AFTER Boss round in non-fast modes
        (or if the app was launched mid-Hidden-Boss while phase == 'idle').
        """
        if self.mode_name == "极速模拟":
            return False
        if self.phase in ("idle", "boss_prep", "boss_battle", "hidden_prep", "hidden_battle"):
            return True
        if self.last_round_num is not None and self.last_round_num >= self.boss_round:
            return True
        return False

    def _classify_target(self, sig: ScreenSignal) -> Tuple[Optional[str], Optional[bool]]:
        """
        Pure (side-effect-free!) classification of target (phase, muffled).
        Memory fields (last_round_num, in_hidden_tier) are ONLY updated after hysteresis confirms,
        so a single glitchy OCR frame can NEVER permanently latch hidden_tier or wrong rounds.
        """
        if sig.kind == "BP_SELECT":
            return "bp", False

        if sig.kind == "VICTORY":
            return "victory", False

        if sig.kind == "OUTSIDE":
            return "idle", False

        if sig.kind == "DECISION":
            if self.phase in ("boss_prep", "hidden_prep"):
                return self.phase, True
            return "prep", True

        if sig.kind in ("PREP", "BATTLE"):
            # Clear numeric round (1..boss_round) overrides any stale hidden state
            if sig.round_num is not None:
                is_hidden = False
                is_boss = sig.round_num >= self.boss_round
            elif sig.is_hidden_round and self._can_enter_hidden_tier():
                is_hidden = True
                is_boss = False
            else:
                is_hidden = self.in_hidden_tier
                is_boss = (not is_hidden) and (
                    self.last_round_num is not None and self.last_round_num >= self.boss_round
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

    def update(self, sig: ScreenSignal) -> Optional[StateTransitionEvent]:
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
                self.last_round_num = None
                self.in_hidden_tier = False
                self._last_track_by_phase.clear()
                self.engine.stop(fade_sec=1.6)
                return StateTransitionEvent(old, "idle", False, None, f"退出/大厅 ({sig.detail})")
            return None

        self._outside_count = 0
        if sig.mode_name:
            self.mode_name = sig.mode_name

        # Safely update numeric round memory when OCR reads a valid round in-phase
        if sig.kind in ("PREP", "BATTLE") and sig.round_num is not None:
            self.last_round_num = sig.round_num
            self.in_hidden_tier = False
            if sig.round_num <= 2:
                self._last_track_by_phase.pop("boss_prep", None)

        target_phase, target_muffled = self._classify_target(sig)
        if target_phase is None or target_muffled is None:
            return None

        if target_phase == self.phase and target_muffled == self.muffled:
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

        # Commit match-sequence memory ONLY after hysteresis confirms the transition
        if target_phase in ("bp", "victory"):
            self.last_round_num = None
            self.in_hidden_tier = False
            self._last_track_by_phase.pop("boss_prep", None)
        elif target_phase in ("hidden_prep", "hidden_battle"):
            self.in_hidden_tier = True
        elif target_phase in ("prep", "battle", "boss_prep", "boss_battle"):
            self.in_hidden_tier = False

        # Same phase: toggle LPF muffle smoothly without restarting song
        if target_phase == old_phase:
            self.engine.set_muffled(target_muffled)
            status = self.engine.get_playback_status()
            tag = "低通下潜(悬赏/奖励)" if target_muffled else "恢复清晰(回到准备)"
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
