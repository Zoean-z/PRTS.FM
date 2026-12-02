"""
Zero-OCR, Zero-OpenCV Pure-Grayscale Screen Recognizer for Arknights Stronghold Protocol (卫戍协议).

Architecture:
- Pure Pillow + NumPy 2D rFFT Normalized Cross-Correlation (TM_CCOEFF_NORMED), zero color heuristics
  (fully compatible with Default, Orange, and Closure HUD skins).
- Top-strip HUD templates (Decision, Prep/Battle, HP Tower ♜, Round 14 / ??) run at crisp FULL 1280x720
  resolution on only the top 14% strip (~1280x105 px) to eliminate small-text false matches.
- Full-screen large templates (BP Select, Victory, Lobby) run at 640x360 half resolution for speed.
- Strict game-flow priority: BP_SELECT -> VICTORY -> DECISION -> IN-GAME (PREP/BATTLE) -> OUTSIDE.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image


@dataclass
class ScreenSignal:
    # One of: "BP_SELECT", "PREP", "BATTLE", "DECISION", "VICTORY", "OUTSIDE", "UNKNOWN"
    kind: str = "UNKNOWN"
    detail: str = ""
    round_num: Optional[int] = None
    is_hidden_round: bool = False
    mode_name: Optional[str] = None
    raw_texts: List[str] = field(default_factory=list)
    elapsed_ms: float = 0.0


@dataclass(frozen=True)
class _TemplateSpec:
    name: str
    filename: str
    roi: Tuple[float, float, float, float]  # (x1, y1, x2, y2) relative to full frame (0..1)
    threshold: float
    scales: Tuple[float, ...] = (1.0, 0.92, 1.08)
    full_res: bool = False  # True = match on full-res 1280x720 top strip; False = 640x360 half-res


@dataclass(frozen=True)
class _PreparedTemplate:
    zero_mean: np.ndarray  # float32 (th, tw)
    norm: float
    height: int
    width: int


TOP_STRIP_FRAC = 0.14  # Top 14% of frame evaluated at full 1280x720 scale

# ---------------------------------------------------------------------------
# 1. BP Select (half-res 640x360; checked FIRST — never hijacked by Decision)
# ---------------------------------------------------------------------------
BP_TEMPLATES: List[_TemplateSpec] = [
    _TemplateSpec("phase_1_info", "phase_1_info.png", (0.18, 0.00, 0.62, 0.14), 0.76),
    _TemplateSpec("phase_2_strategy", "phase_2_strategy.png", (0.22, 0.00, 0.68, 0.14), 0.78),
    _TemplateSpec("phase_3_squad", "phase_3_squad.png", (0.22, 0.00, 0.68, 0.14), 0.78),
    _TemplateSpec("phase_ready", "phase_ready.png", (0.28, 0.70, 0.72, 0.99), 0.72),
]

# ---------------------------------------------------------------------------
# 2. Victory vs Defeat Settlement (half-res 640x360, competitive check!)
# ---------------------------------------------------------------------------
VICTORY_TEMPLATES: List[_TemplateSpec] = [
    _TemplateSpec("victory_complete", "victory_complete.png", (0.03, 0.20, 0.40, 0.55), 0.82),
    _TemplateSpec("victory_complete_team", "victory_complete_team.png", (0.00, 0.82, 0.30, 1.00), 0.78),
]
DEFEAT_TEMPLATES: List[_TemplateSpec] = [
    _TemplateSpec("defeat_interrupted", "defeat_interrupted.png", (0.03, 0.20, 0.40, 0.55), 0.82),
]

# ---------------------------------------------------------------------------
# 3. Decision Popups (full-res top strip — shared across 悬赏决策 / 道具补给 / 战术决策)
# ---------------------------------------------------------------------------
DECISION_TEMPLATES: List[_TemplateSpec] = [
    _TemplateSpec(
        "decision_auto_assign",
        "decision_auto_assign.png",
        (0.20, 0.03, 0.56, 0.12),
        0.70,
        scales=(1.0, 1.16, 0.90),
        full_res=True,
    ),
    _TemplateSpec(
        "decision_bounty",
        "decision_bounty.png",
        (0.08, 0.00, 0.32, 0.12),
        0.74,
        scales=(1.0, 1.16, 0.90),
        full_res=True,
    ),
]

# ---------------------------------------------------------------------------
# 4. In-Game Top Status Bar (full-res top strip — works across all 3 skins + Boss HP bar)
# ---------------------------------------------------------------------------
INGAME_REST_SPEC = _TemplateSpec(
    "ingame_rest", "ingame_rest.png", (0.41, 0.00, 0.62, 0.10), 0.75, scales=(1.0, 0.93, 1.07), full_res=True
)
INGAME_HP_TOWER_SPEC = _TemplateSpec(
    "ingame_hp_tower", "ingame_hp_tower.png", (0.55, 0.00, 0.72, 0.11), 0.80, scales=(1.0, 0.92, 1.08), full_res=True
)
INGAME_ROUND_SPEC = _TemplateSpec(
    "ingame_round", "ingame_round.png", (0.29, 0.00, 0.45, 0.10), 0.78, scales=(1.0, 0.93, 1.07), full_res=True
)
MODE_FAST_SPEC = _TemplateSpec(
    "mode_fast", "mode_fast.png", (0.05, 0.01, 0.22, 0.11), 0.85, scales=(1.0, 0.93, 1.07), full_res=True
)
MODE_ULTIMATE_SPEC = _TemplateSpec(
    "mode_ultimate", "mode_ultimate.png", (0.05, 0.01, 0.22, 0.11), 0.85, scales=(1.0, 0.93, 1.07), full_res=True
)

# Explicit Boss ('14') and Hidden Boss ('??') glyph anchors (full-res top strip)
ROUND_BOX_ROI = (0.33, 0.00, 0.49, 0.10)
ROUND_14_SPECS: List[_TemplateSpec] = [
    _TemplateSpec("round_14", "round_14.png", ROUND_BOX_ROI, 0.80, scales=(1.0, 0.93, 1.07), full_res=True),
    _TemplateSpec(
        "round_14_closure", "round_14_closure.png", ROUND_BOX_ROI, 0.80, scales=(1.0, 0.93, 1.07), full_res=True
    ),
]
ROUND_HIDDEN_QQ_SPECS: List[_TemplateSpec] = [
    _TemplateSpec("round_hidden_qq", "round_hidden_qq.png", ROUND_BOX_ROI, 0.80, scales=(1.0, 0.92, 1.08), full_res=True),
    _TemplateSpec(
        "round_hidden_qq_default",
        "round_hidden_qq_default.png",
        ROUND_BOX_ROI,
        0.80,
        scales=(1.0, 0.92, 1.08),
        full_res=True,
    ),
]

# ---------------------------------------------------------------------------
# 5. Lobby / Main Hub / Outside (half-res 640x360)
# ---------------------------------------------------------------------------
OUTSIDE_TEMPLATES: List[_TemplateSpec] = [
    _TemplateSpec("lobby_start_search", "lobby_start_search.png", (0.74, 0.80, 1.00, 1.00), 0.78),
    _TemplateSpec("lobby_protocol_db", "lobby_protocol_db.png", (0.00, 0.14, 0.28, 0.32), 0.78),
    _TemplateSpec("lobby_sweep_report", "lobby_sweep_report.png", (0.76, 0.05, 1.00, 0.20), 0.78),
]

ALL_SPECS: List[_TemplateSpec] = (
    BP_TEMPLATES
    + VICTORY_TEMPLATES
    + DEFEAT_TEMPLATES
    + DECISION_TEMPLATES
    + [
        INGAME_REST_SPEC,
        INGAME_HP_TOWER_SPEC,
        INGAME_ROUND_SPEC,
        MODE_FAST_SPEC,
        MODE_ULTIMATE_SPEC,
    ]
    + ROUND_14_SPECS
    + ROUND_HIDDEN_QQ_SPECS
    + OUTSIDE_TEMPLATES
)


def _next_pow2(n: int) -> int:
    p = 1
    while p < n:
        p <<= 1
    return p


def _ncc_max_score(roi_f32: np.ndarray, tpl: _PreparedTemplate) -> float:
    """
    Pure-NumPy exact Normalized Cross-Correlation (TM_CCOEFF_NORMED) via 2D rFFT + integral images.
    Includes a local variance floor so flat/blank patches never produce spurious high scores.
    """
    rh, rw = roi_f32.shape
    th, tw = tpl.height, tpl.width
    if rh < th or rw < tw or tpl.norm < 1e-3:
        return 0.0

    out_h = rh - th + 1
    out_w = rw - tw + 1

    fh = _next_pow2(rh)
    fw = _next_pow2(rw)
    f_roi = np.fft.rfft2(roi_f32, s=(fh, fw))
    f_tpl = np.fft.rfft2(tpl.zero_mean, s=(fh, fw))
    corr = np.fft.irfft2(f_roi * np.conj(f_tpl), s=(fh, fw))[:out_h, :out_w]

    pad_i = np.zeros((rh + 1, rw + 1), dtype=np.float64)
    pad_i[1:, 1:] = roi_f32
    cs1 = pad_i.cumsum(axis=0).cumsum(axis=1)

    pad_sq = np.zeros((rh + 1, rw + 1), dtype=np.float64)
    pad_sq[1:, 1:] = roi_f32.astype(np.float64) ** 2
    cs2 = pad_sq.cumsum(axis=0).cumsum(axis=1)

    win_sum = cs1[th:, tw:] - cs1[:-th, tw:] - cs1[th:, :-tw] + cs1[:-th, :-tw]
    win_sq = cs2[th:, tw:] - cs2[:-th, tw:] - cs2[th:, :-tw] + cs2[:-th, :-tw]

    n = float(th * tw)
    win_var = win_sq - (win_sum * win_sum) / n

    # Reject nearly-flat patches (std < 3.0 in 0..255 grayscale)
    valid = win_var > (n * 9.0)
    if not np.any(valid):
        return 0.0

    denom = np.sqrt(np.maximum(win_var, 1e-6)) * tpl.norm
    scores = np.where(valid, corr / denom, 0.0)
    best = float(np.max(scores))
    return max(-1.0, min(1.0, best))


class HybridRecognizer:
    """
    Zero-OCR template recognizer (keeps class name `HybridRecognizer` for seamless compatibility).
    """

    def __init__(
        self,
        template_dir: str,
        ref_width: int = 1280,
        ref_height: int = 720,
        bp_scales: Tuple[float, ...] = (1.0, 0.92, 1.08),
        ocr_min_interval: float = 0.0,
        ocr_max_cache_age: float = 1.0,
    ) -> None:
        self.ref_width = ref_width
        self.ref_height = ref_height
        self.half_width = ref_width // 2
        self.half_height = ref_height // 2
        self.cache_max_age = ocr_max_cache_age

        self._templates: Dict[str, List[_PreparedTemplate]] = {}
        for spec in ALL_SPECS:
            path = os.path.join(template_dir, spec.filename)
            if not os.path.isfile(path):
                continue
            try:
                pil_img = Image.open(path).convert("L")
            except Exception:
                continue

            base_factor = 1.0 if spec.full_res else 0.5
            scales = bp_scales if spec in BP_TEMPLATES else spec.scales
            variants: List[_PreparedTemplate] = []
            for sc in scales:
                eff = base_factor * sc
                if abs(eff - 1.0) < 1e-3:
                    arr = np.asarray(pil_img, dtype=np.float32)
                else:
                    tw = max(6, int(round(pil_img.width * eff)))
                    th = max(6, int(round(pil_img.height * eff)))
                    resized = pil_img.resize((tw, th), Image.Resampling.BILINEAR)
                    arr = np.asarray(resized, dtype=np.float32)
                zm = arr - float(np.mean(arr))
                norm = float(np.linalg.norm(zm))
                if norm > 1e-3:
                    variants.append(
                        _PreparedTemplate(
                            zero_mean=zm,
                            norm=norm,
                            height=int(arr.shape[0]),
                            width=int(arr.shape[1]),
                        )
                    )
            if variants:
                self._templates[spec.name] = variants

        self._last_thumb: Optional[np.ndarray] = None
        self._last_sig: Optional[ScreenSignal] = None
        self._last_eval_time: float = 0.0

    def invalidate_cache(self) -> None:
        """Clear static-frame thumbnail cache (e.g. after returning from background/reconnect)."""
        self._last_thumb = None
        self._last_sig = None
        self._last_eval_time = 0.0

    def _normalize_half_gray(self, gray_pil: Image.Image) -> np.ndarray:
        """Normalize grayscale frame to half-res (640x360 Unity CanvasScaler baseline)."""
        w, h = gray_pil.size
        scale = min(w / float(self.half_width), h / float(self.half_height))
        if abs(scale - 1.0) > 1e-3:
            new_w = max(1, int(round(w / scale)))
            new_h = max(1, int(round(h / scale)))
            resized = gray_pil.resize((new_w, new_h), Image.Resampling.BILINEAR)
            return np.asarray(resized, dtype=np.float32)
        return np.asarray(gray_pil, dtype=np.float32)

    def _normalize_top_strip_fullres(self, gray_pil: Image.Image) -> Tuple[np.ndarray, int, int]:
        """
        Crop ONLY the top 14% of the frame and scale to crisp 1280x720 Unity baseline.
        Returns (top_strip_f32, full_norm_w, full_norm_h).
        """
        w, h = gray_pil.size
        scale = min(w / float(self.ref_width), h / float(self.ref_height))
        full_norm_w = max(1, int(round(w / scale)))
        full_norm_h = max(1, int(round(h / scale)))

        src_top_h = max(1, int(round(h * TOP_STRIP_FRAC)))
        strip = gray_pil.crop((0, 0, w, src_top_h))
        dst_top_h = max(1, int(round(src_top_h / scale)))
        if abs(scale - 1.0) > 1e-3:
            strip = strip.resize((full_norm_w, dst_top_h), Image.Resampling.BILINEAR)
        return np.asarray(strip, dtype=np.float32), full_norm_w, full_norm_h

    def _score_patch(self, roi_f32: np.ndarray, spec: _TemplateSpec) -> float:
        variants = self._templates.get(spec.name)
        if not variants:
            return 0.0
        best = 0.0
        for tpl in variants:
            sc = _ncc_max_score(roi_f32, tpl)
            if sc > best:
                best = sc
            if best >= spec.threshold + 0.10:
                break
        return best

    def _score_half(self, gray_half: np.ndarray, spec: _TemplateSpec) -> float:
        h, w = gray_half.shape
        x1 = max(0, int(spec.roi[0] * w))
        y1 = max(0, int(spec.roi[1] * h))
        x2 = min(w, int(spec.roi[2] * w))
        y2 = min(h, int(spec.roi[3] * h))
        if x2 <= x1 or y2 <= y1:
            return 0.0
        return self._score_patch(gray_half[y1:y2, x1:x2], spec)

    def _score_top(
        self, top_strip: np.ndarray, full_w: int, full_h: int, spec: _TemplateSpec
    ) -> float:
        th, tw = top_strip.shape
        x1 = max(0, int(spec.roi[0] * full_w))
        y1 = max(0, int(spec.roi[1] * full_h))
        x2 = min(tw, int(spec.roi[2] * full_w))
        y2 = min(th, int(spec.roi[3] * full_h))
        if x2 <= x1 or y2 <= y1:
            return 0.0
        return self._score_patch(top_strip[y1:y2, x1:x2], spec)

    def _match_half_group(self, gray_half: np.ndarray, specs: List[_TemplateSpec]) -> Tuple[Optional[str], float]:
        best_name: Optional[str] = None
        best_score = 0.0
        for spec in specs:
            sc = self._score_half(gray_half, spec)
            if sc >= spec.threshold and sc > best_score:
                best_score = sc
                best_name = spec.name
                if sc >= spec.threshold + 0.14:
                    break
        return best_name, best_score

    def _match_top_group(
        self, top_strip: np.ndarray, full_w: int, full_h: int, specs: List[_TemplateSpec]
    ) -> Tuple[Optional[str], float]:
        best_name: Optional[str] = None
        best_score = 0.0
        for spec in specs:
            sc = self._score_top(top_strip, full_w, full_h, spec)
            if sc >= spec.threshold and sc > best_score:
                best_score = sc
                best_name = spec.name
                if sc >= spec.threshold + 0.14:
                    break
        return best_name, best_score

    def _make_thumb(self, gray_half: np.ndarray) -> np.ndarray:
        """Tiny thumbnail of UI-bearing areas (top 14% + bottom 18%) for instant static-frame skip."""
        h, w = gray_half.shape
        top = gray_half[0 : max(1, int(0.14 * h)), :: max(1, w // 48)]
        bot = gray_half[int(0.82 * h) :, :: max(1, w // 48)]
        t_row = top[:: max(1, top.shape[0] // 6), :48]
        b_row = bot[:: max(1, bot.shape[0] // 5), :48]
        return np.concatenate([t_row.ravel(), b_row.ravel()])

    def analyze(self, frame: Image.Image, force_ocr: bool = False) -> ScreenSignal:
        t0 = time.perf_counter()
        gray_pil = frame.convert("L") if frame.mode != "L" else frame
        gray_half = self._normalize_half_gray(gray_pil)

        # Ultra-fast static-frame skip (~1.5-2.5ms when UI hasn't changed at all)
        now = time.perf_counter()
        thumb = self._make_thumb(gray_half)
        if (
            not force_ocr
            and self._last_thumb is not None
            and self._last_sig is not None
            and thumb.shape == self._last_thumb.shape
            and (now - self._last_eval_time) < self.cache_max_age
        ):
            diff = float(np.mean(np.abs(thumb - self._last_thumb)))
            if diff < 0.85:
                cached = self._last_sig
                return ScreenSignal(
                    kind=cached.kind,
                    detail=cached.detail,
                    round_num=cached.round_num,
                    is_hidden_round=cached.is_hidden_round,
                    mode_name=cached.mode_name,
                    raw_texts=list(cached.raw_texts),
                    elapsed_ms=(time.perf_counter() - t0) * 1000.0,
                )

        sig = self._evaluate(gray_half, gray_pil)
        sig.elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self._last_thumb = thumb
        self._last_sig = sig
        self._last_eval_time = time.perf_counter()
        return sig

    def _evaluate(self, gray_half: np.ndarray, full_gray_pil: Image.Image) -> ScreenSignal:
        diag: List[str] = []

        # 1. BP Select FIRST (always at match start; vetoed if in-game top HUD is visibly present)
        top_strip: Optional[np.ndarray] = None
        full_w = full_h = 0
        bp_name, bp_score = self._match_half_group(gray_half, BP_TEMPLATES)
        if bp_name is not None:
            top_strip, full_w, full_h = self._normalize_top_strip_fullres(full_gray_pil)
            hp_veto = self._score_top(top_strip, full_w, full_h, INGAME_HP_TOWER_SPEC)
            rd_veto = self._score_top(top_strip, full_w, full_h, INGAME_ROUND_SPEC)
            rst_veto = self._score_top(top_strip, full_w, full_h, INGAME_REST_SPEC)
            if (
                hp_veto < INGAME_HP_TOWER_SPEC.threshold
                and rd_veto < INGAME_ROUND_SPEC.threshold
                and rst_veto < INGAME_REST_SPEC.threshold
            ):
                return ScreenSignal(
                    kind="BP_SELECT",
                    detail=f"{bp_name}({bp_score:.2f})",
                    raw_texts=[f"{bp_name}={bp_score:.2f}"],
                )

        # 2. Victory vs Defeat Settlement (competitive check prevents '模拟中断' from matching '模拟完成')
        vic_name, vic_score = self._match_half_group(gray_half, VICTORY_TEMPLATES)
        def_name, def_score = self._match_half_group(gray_half, DEFEAT_TEMPLATES)
        if def_name is not None and def_score >= vic_score:
            return ScreenSignal(
                kind="OUTSIDE",
                detail=f"模拟中断({def_score:.2f})",
                raw_texts=[f"{def_name}={def_score:.2f}", f"vic={vic_score:.2f}"],
            )
        if vic_name is not None:
            return ScreenSignal(
                kind="VICTORY",
                detail=f"{vic_name}({vic_score:.2f})",
                raw_texts=[f"{vic_name}={vic_score:.2f}"],
            )

        # 3. Lobby / Main Hub (check before in-game so hub icons never false-trigger Battle)
        out_name, out_score = self._match_half_group(gray_half, OUTSIDE_TEMPLATES)
        if out_name is not None:
            return ScreenSignal(
                kind="OUTSIDE",
                detail=f"大厅({out_name}={out_score:.2f})",
                raw_texts=[f"{out_name}={out_score:.2f}"],
            )

        # Prepare crisp full-res 1280x720 top strip (only top 14% of frame!)
        if top_strip is None:
            top_strip, full_w, full_h = self._normalize_top_strip_fullres(full_gray_pil)

        # 4. Decision Popups (悬赏决策 / 道具补给 / 战术决策)
        dec_name, dec_score = self._match_top_group(top_strip, full_w, full_h, DECISION_TEMPLATES)
        if dec_name is not None:
            return ScreenSignal(
                kind="DECISION",
                detail=f"{dec_name}({dec_score:.2f})",
                raw_texts=[f"{dec_name}={dec_score:.2f}"],
            )

        # 5. In-Game Prep vs Battle (pure grayscale, skin-agnostic across Default / Orange / Closure)
        rest_score = self._score_top(top_strip, full_w, full_h, INGAME_REST_SPEC)
        tower_score = self._score_top(top_strip, full_w, full_h, INGAME_HP_TOWER_SPEC)
        round_score = self._score_top(top_strip, full_w, full_h, INGAME_ROUND_SPEC)
        diag.append(f"rest={rest_score:.2f}")
        diag.append(f"hp={tower_score:.2f}")
        diag.append(f"round={round_score:.2f}")

        if rest_score >= INGAME_REST_SPEC.threshold:
            mode_name, round_num, is_hidden = self._read_ingame_anchors(top_strip, full_w, full_h, diag)
            r_label = "??" if is_hidden else (str(round_num) if round_num is not None else "-")
            return ScreenSignal(
                kind="PREP",
                detail=f"休息一下({rest_score:.2f}, R{r_label})",
                round_num=round_num,
                is_hidden_round=is_hidden,
                mode_name=mode_name,
                raw_texts=diag,
            )

        # Battle: HP tower ♜ (present in ALL 3 skins + Boss HP bar!) OR '回合' present, while '休息一下' absent
        if (
            tower_score >= INGAME_HP_TOWER_SPEC.threshold
            or round_score >= INGAME_ROUND_SPEC.threshold
        ) and rest_score < 0.52:
            mode_name, round_num, is_hidden = self._read_ingame_anchors(top_strip, full_w, full_h, diag)
            r_label = "??" if is_hidden else (str(round_num) if round_num is not None else "-")
            return ScreenSignal(
                kind="BATTLE",
                detail=f"战斗中(hp={tower_score:.2f}, R{r_label})",
                round_num=round_num,
                is_hidden_round=is_hidden,
                mode_name=mode_name,
                raw_texts=diag,
            )

        return ScreenSignal(kind="UNKNOWN", detail="", raw_texts=diag)

    def _read_ingame_anchors(
        self, top_strip: np.ndarray, full_w: int, full_h: int, diag: List[str]
    ) -> Tuple[Optional[str], Optional[int], bool]:
        """Read mode badge ('极速模拟') and explicit Boss ('14') / Hidden Boss ('??') anchors."""
        mode_name: Optional[str] = None
        round_num: Optional[int] = None
        is_hidden = False

        fast_score = self._score_top(top_strip, full_w, full_h, MODE_FAST_SPEC)
        ult_score = self._score_top(top_strip, full_w, full_h, MODE_ULTIMATE_SPEC)
        if ult_score >= MODE_ULTIMATE_SPEC.threshold and ult_score >= fast_score:
            mode_name = "终极模拟"
            diag.append(f"ult={ult_score:.2f}")
        elif fast_score >= MODE_FAST_SPEC.threshold and fast_score > ult_score + 0.04:
            mode_name = "极速模拟"
            diag.append(f"fast={fast_score:.2f}")

        qq_score = max(self._score_top(top_strip, full_w, full_h, sp) for sp in ROUND_HIDDEN_QQ_SPECS)
        r14_score = max(self._score_top(top_strip, full_w, full_h, sp) for sp in ROUND_14_SPECS)
        diag.append(f"r14={r14_score:.2f}")
        diag.append(f"r??={qq_score:.2f}")

        if qq_score >= ROUND_HIDDEN_QQ_SPECS[0].threshold and qq_score >= r14_score:
            is_hidden = True
        elif r14_score >= ROUND_14_SPECS[0].threshold:
            round_num = 14

        return mode_name, round_num, is_hidden
