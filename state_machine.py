"""
Fixed-sequence state machine for Arknights Stronghold Protocol (卫戍协议) BGM Pack.

States & BGM Pools:
- IDLE          -> Stopped (fade out)
- BP_SELECT     -> pool "bp" (Way Too Long)
- NORMAL_PREP   -> pool "prep" (4 random tracks; supports Low-Pass muffle during Decision/Reward!)
- NORMAL_BATTLE -> pool "battle" (Hex compilation / user battle tracks)
- BOSS_PREP     -> pool "boss" (random from 3 Worlds anthems; remembers chosen track)
- BOSS_BATTLE   -> pool "boss" (random DIFFERENT track from the 3 Worlds anthems!)
- HIDDEN_PREP   -> pool "hidden_prep" (Silver Scrapes)
- HIDDEN_BATTLE -> pool "hidden_battle" (2023 Worlds Symphony)
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from audio_engine import BgmEngine
from recognizer import ScreenSignal


@dataclass
class StateTransitionEvent:
    old_state: str
    new_state: str
    muffled: bool
    track_name: Optional[str]
    reason: str


class StrongholdStateMachine:
    def __init__(
        self,
        engine: BgmEngine,
        boss_round_default: int = 14,
        boss_round_by_mode: Optional[Dict[str, int]] = None,
        enter_confirm_frames: int = 2,
        outside_confirm_frames: int = 3,
        unknown_timeout_sec: float = 30.0,
    ) -> None:
        self.engine = engine
        self.boss_round_default = boss_round_default
        self.boss_round_by_mode = boss_round_by_mode or {
            "极速模拟": 9,
            "标准模拟": 14,
            "险境模拟": 14,
            "绝境模拟": 14,
            "终极模拟": 14,
        }
        self.enter_confirm_frames = enter_confirm_frames
        self.outside_confirm_frames = outside_confirm_frames
        self.unknown_timeout_sec = unknown_timeout_sec

        self.state: str = "IDLE"
        self.muffled: bool = False
        self.mode_name: Optional[str] = None
        self.last_round_num: Optional[int] = None
        self.in_hidden_tier: bool = False
        self.boss_prep_track: Optional[str] = None

        self._candidate_key: Optional[str] = None
        self._candidate_count: int = 0
        self._outside_count: int = 0
        self._last_known_time: float = time.time()

    @property
    def boss_round(self) -> int:
        if self.mode_name and self.mode_name in self.boss_round_by_mode:
            return self.boss_round_by_mode[self.mode_name]
        return self.boss_round_default

    def _classify_target(self, sig: ScreenSignal) -> Tuple[Optional[str], Optional[bool]]:
        """
        Convert a raw ScreenSignal + remembered match sequence into (target_state, target_muffled).
        Returns (None, None) when screen is UNKNOWN / temporarily occluded.
        """
        if sig.mode_name:
            self.mode_name = sig.mode_name

        if sig.kind == "BP_SELECT":
            # New match starting -> reset round memory
            self.last_round_num = None
            self.in_hidden_tier = False
            self.boss_prep_track = None
            return "BP_SELECT", False

        if sig.kind == "VICTORY":
            # Match completed -> play victory anthem across personal + team settlement pages
            self.last_round_num = None
            self.in_hidden_tier = False
            self.boss_prep_track = None
            return "VICTORY", False

        if sig.kind == "OUTSIDE":
            return "IDLE", False

        if sig.kind == "DECISION":
            # Keep current prep tier if already in Boss/Hidden prep, else use Normal Prep muffled!
            if self.state in ("BOSS_PREP", "HIDDEN_PREP"):
                return self.state, True
            return "NORMAL_PREP", True

        if sig.kind in ("PREP", "BATTLE"):
            # Update round sequence memory
            if sig.is_hidden_round:
                self.in_hidden_tier = True
            elif sig.round_num is not None:
                self.last_round_num = sig.round_num
                if sig.round_num <= 2:
                    # Fresh match started without seeing BP (e.g. script launched mid-match)
                    self.in_hidden_tier = False
                    self.boss_prep_track = None

            # Determine tier (Hidden > Boss > Normal) using current signal + sequence memory
            is_hidden = sig.is_hidden_round or self.in_hidden_tier
            is_boss = (not is_hidden) and (
                (sig.round_num is not None and sig.round_num >= self.boss_round)
                or (
                    sig.round_num is None
                    and self.last_round_num is not None
                    and self.last_round_num >= self.boss_round
                )
            )

            if sig.kind == "PREP":
                if is_hidden:
                    return "HIDDEN_PREP", False
                if is_boss:
                    return "BOSS_PREP", False
                return "NORMAL_PREP", False
            else:
                if is_hidden:
                    return "HIDDEN_BATTLE", False
                if is_boss:
                    return "BOSS_BATTLE", False
                return "NORMAL_BATTLE", False

        return None, None

    def update(self, sig: ScreenSignal) -> Optional[StateTransitionEvent]:
        now = time.time()

        if sig.kind == "UNKNOWN":
            self._candidate_key = None
            self._candidate_count = 0
            self._outside_count = 0
            # Keep current BGM during popups/loading; only auto-stop after long timeout
            if self.state != "IDLE" and (now - self._last_known_time) >= self.unknown_timeout_sec:
                old = self.state
                self.state = "IDLE"
                self.muffled = False
                self.engine.stop(fade_sec=1.2)
                return StateTransitionEvent(old, "IDLE", False, None, f"超过 {self.unknown_timeout_sec:.0f}s 无局内画面")
            return None

        self._last_known_time = now

        if sig.kind == "OUTSIDE":
            self._outside_count += 1
            self._candidate_key = None
            self._candidate_count = 0
            if self.state != "IDLE" and self._outside_count >= self.outside_confirm_frames:
                old = self.state
                self.state = "IDLE"
                self.muffled = False
                self.last_round_num = None
                self.in_hidden_tier = False
                self.boss_prep_track = None
                self.engine.stop(fade_sec=1.0)
                return StateTransitionEvent(old, "IDLE", False, None, f"检测到退出/大厅 ({sig.detail})")
            return None

        self._outside_count = 0
        target_state, target_muffled = self._classify_target(sig)
        if target_state is None or target_muffled is None:
            return None

        # No change needed?
        if target_state == self.state and target_muffled == self.muffled:
            self._candidate_key = None
            self._candidate_count = 0
            return None

        # Hysteresis confirmation (require consecutive hits before switching)
        cand_key = f"{target_state}:{int(target_muffled)}"
        if cand_key == self._candidate_key:
            self._candidate_count += 1
        else:
            self._candidate_key = cand_key
            self._candidate_count = 1

        # Muffle on/off inside the same state can respond slightly faster (1-2 frames)
        needed = self.enter_confirm_frames
        if target_state == self.state and target_muffled != self.muffled:
            needed = max(1, self.enter_confirm_frames - 1)

        if self._candidate_count < needed:
            return None

        # Commit transition!
        old_state = self.state
        self.state = target_state
        self.muffled = target_muffled
        self._candidate_key = None
        self._candidate_count = 0

        # Case 1: Same state, only toggling Low-Pass muffle (Decision overlay <-> Prep)
        if target_state == old_state:
            self.engine.set_muffled(target_muffled)
            tname = os.path.basename(self.engine.current_track) if self.engine.current_track else None
            tag = "开启低通闷声(悬赏/奖励)" if target_muffled else "缓缓恢复正常音质(回到准备)"
            return StateTransitionEvent(old_state, target_state, target_muffled, tname, tag)

        # Case 2: Transition to a new phase state (smooth cosine S-curve crossfades)
        # Prep & Battle use intra-match single-track resume + auto-advance when song finishes.
        # BP / Boss / Hidden / Victory always start fresh from the beginning.
        track_path: Optional[str] = None
        if target_state == "BP_SELECT":
            self.engine.reset_match_progress()
            track_path = self.engine.play_pool("bp", fade_in_sec=1.2, fade_out_old_sec=1.6, muffled=False, resume=False)
        elif target_state == "NORMAL_PREP":
            track_path = self.engine.play_pool("prep", fade_in_sec=1.4, fade_out_old_sec=1.6, muffled=target_muffled, resume=True)
        elif target_state == "NORMAL_BATTLE":
            track_path = self.engine.play_pool("battle", fade_in_sec=1.2, fade_out_old_sec=1.6, muffled=False, resume=True)
        elif target_state == "BOSS_PREP":
            track_path = self.engine.play_pool("boss", fade_in_sec=1.4, fade_out_old_sec=1.8, muffled=target_muffled, resume=False)
            self.boss_prep_track = track_path
        elif target_state == "BOSS_BATTLE":
            # Guaranteed DIFFERENT song from Boss Prep!
            track_path = self.engine.play_pool(
                "boss",
                exclude_path=self.boss_prep_track,
                fade_in_sec=1.2,
                fade_out_old_sec=1.6,
                muffled=False,
                resume=False,
            )
        elif target_state == "HIDDEN_PREP":
            track_path = self.engine.play_pool("hidden_prep", fade_in_sec=1.4, fade_out_old_sec=1.8, muffled=target_muffled, resume=False)
        elif target_state == "HIDDEN_BATTLE":
            track_path = self.engine.play_pool("hidden_battle", fade_in_sec=1.2, fade_out_old_sec=1.8, muffled=False, resume=False)
        elif target_state == "VICTORY":
            track_path = self.engine.play_pool("victory", fade_in_sec=1.2, fade_out_old_sec=2.0, muffled=False, resume=False)

        tname = os.path.basename(track_path) if track_path else "(未找到音频)"
        return StateTransitionEvent(old_state, target_state, target_muffled, tname, sig.detail or sig.kind)
