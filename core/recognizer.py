"""
Ultra-lightweight Zero-OCR, Zero-OpenCV Screen Recognizer for Arknights Stronghold Protocol (卫戍协议).

Uses pure Pillow + NumPy FFT Normalized Cross-Correlation (exact TM_CCOEFF_NORMED equivalent):
- Standard UI templates run at half-resolution (640x360 Unity CanvasScaler baseline) for ~4-18ms total latency.
- Tiny round-number calibration anchors ('14' and '??') run at crisp 1280x720 scale ONLY on a compact
  top-bar patch (~140x60 px) when an in-game frame is detected.
- Zero ML models, zero OpenCV, <0.5% CPU at 2 FPS.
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
    roi: Tuple[float, float, float, float]  # (x1, y1, x2, y2) relative to frame
    threshold: float
    scales: Tuple[float, ...] = (1.0, 0.92, 1.08)
    full_res: bool = False  # True = match at 1280x720 scale; False = match at 640x360 (0.5x)


@dataclass(frozen=True)
class _PreparedTemplate:
    zero_mean: np.ndarray  # float32 (th, tw)
    norm: float
    height: int
    width: int


# ---------------------------------------------------------------------------
# Template Groups (calibrated on 1280x720 Unity CanvasScaler baseline)
# ---------------------------------------------------------------------------
BP_TEMPLATES: List[_TemplateSpec] = [
    _TemplateSpec("phase_1_info", "phase_1_info.png", (0.18, 0.00, 0.62, 0.14), 0.68),
    _TemplateSpec("phase_2_strategy", "phase_2_strategy.png", (0.22, 0.00, 0.68, 0.14), 0.68),
    _TemplateSpec("phase_3_squad", "phase_3_squad.png", (0.22, 0.00, 0.68, 0.14), 0.68),
    _TemplateSpec("phase_ready", "phase_ready.png", (0.28, 0.70, 0.72, 0.99), 0.65),
]

VICTORY_TEMPLATES: List[_TemplateSpec] = [
    _TemplateSpec("victory_complete", "victory_complete.png", (0.03, 0.20, 0.40, 0.55), 0.70),
    _TemplateSpec("victory_complete_team", "victory_complete_team.png", (0.00, 0.82, 0.30, 1.00), 0.70),
]

# Shared across all 3 multiplayer/solo decision screens (悬赏决策 / 道具补给 / 战术决策)
DECISION_TEMPLATES: List[_TemplateSpec] = [
    _TemplateSpec("decision_auto_assign", "decision_auto_assign.png", (0.20, 0.03, 0.56, 0.12), 0.62),
    _TemplateSpec("decision_choosing", "decision_choosing.png", (0.62, 0.01, 0.84, 0.11), 0.68),
    _TemplateSpec("decision_bounty", "decision_bounty.png", (0.08, 0.00, 0.32, 0.12), 0.68),
]

# In-game top status bar anchors (half-res 640x360)
INGAME_REST_SPEC = _TemplateSpec("ingame_rest", "ingame_rest.png", (0.41, 0.00, 0.60, 0.10), 0.65)
INGAME_ROUND_SPEC = _TemplateSpec("ingame_round", "ingame_round.png", (0.31, 0.00, 0.45, 0.10), 0.68)
INGAME_ENEMY_SPEC = _TemplateSpec("ingame_enemy_icon", "ingame_enemy_icon.png", (0.42, 0.00, 0.54, 0.09), 0.62)
INGAME_COUNTDOWN_SPEC = _TemplateSpec("ingame_countdown", "ingame_countdown.png", (0.82, 0.05, 0.99, 0.13), 0.62)
MODE_FAST_SPEC = _TemplateSpec("mode_fast", "mode_fast.png", (0.06, 0.01, 0.22, 0.11), 0.70)

# Tiny round-number calibration anchors (evaluated at full 1280x720 scale on a small patch)
ROUND_BOX_ROI = (0.35, 0.01, 0.47, 0.10)
ROUND_14_SPEC = _TemplateSpec(
    "round_14", "round_14.png", ROUND_BOX_ROI, 0.78, scales=(1.0, 0.93, 1.07), full_res=True
)
ROUND_HIDDEN_QQ_SPEC = _TemplateSpec(
    "round_hidden_qq", "round_hidden_qq.png", ROUND_BOX_ROI, 0.74, scales=(1.0, 0.93, 1.07), full_res=True
)

# Lobby ("开始搜寻" bottom-right button)
OUTSIDE_TEMPLATES: List[_TemplateSpec] = [
    _TemplateSpec("lobby_start_search", "lobby_start_search.png", (0.74, 0.80, 1.00, 1.00), 0.72),
]

ALL_SPECS: List[_TemplateSpec] = (
    BP_TEMPLATES
    + VICTORY_TEMPLATES
    + DECISION_TEMPLATES
    + [
        INGAME_REST_SPEC,
        INGAME_ROUND_SPEC,
        INGAME_ENEMY_SPEC,
        INGAME_COUNTDOWN_SPEC,
        MODE_FAST_SPEC,
        ROUND_14_SPEC,
        ROUND_HIDDEN_QQ_SPEC,
    ]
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

    # 1. Cross-correlation sum(I * T_zm) via 2D rFFT
    fh = _next_pow2(rh)
    fw = _next_pow2(rw)
    f_roi = np.fft.rfft2(roi_f32, s=(fh, fw))
    f_tpl = np.fft.rfft2(tpl.zero_mean, s=(fh, fw))
    corr = np.fft.irfft2(f_roi * np.conj(f_tpl), s=(fh, fw))[:out_h, :out_w]

    # 2. Local window sum(I) and sum(I^2) via padded 2D prefix sums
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

    def _crop_round_box_fullres(self, gray_pil: Image.Image) -> np.ndarray:
        """Crop ONLY the tiny round-number box and scale it to 1280x720 baseline (~140x65 px)."""
        w, h = gray_pil.size
        x1, y1, x2, y2 = ROUND_BOX_ROI
        px1 = max(0, int(x1 * w))
        py1 = max(0, int(y1 * h))
        px2 = min(w, int(x2 * w))
        py2 = min(h, int(y2 * h))
        patch = gray_pil.crop((px1, py1, px2, py2))
        scale = min(w / float(self.ref_width), h / float(self.ref_height))
        if abs(scale - 1.0) > 1e-3:
            nw = max(8, int(round(patch.width / scale)))
            nh = max(8, int(round(patch.height / scale)))
            patch = patch.resize((nw, nh), Image.Resampling.BILINEAR)
        return np.asarray(patch, dtype=np.float32)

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

    def _score_spec(self, gray: np.ndarray, spec: _TemplateSpec) -> float:
        h, w = gray.shape
        x1 = max(0, int(spec.roi[0] * w))
        y1 = max(0, int(spec.roi[1] * h))
        x2 = min(w, int(spec.roi[2] * w))
        y2 = min(h, int(spec.roi[3] * h))
        if x2 <= x1 or y2 <= y1:
            return 0.0
        return self._score_patch(gray[y1:y2, x1:x2], spec)

    def _match_group(self, gray: np.ndarray, specs: List[_TemplateSpec]) -> Tuple[Optional[str], float]:
        best_name: Optional[str] = None
        best_score = 0.0
        for spec in specs:
            sc = self._score_spec(gray, spec)
            if sc >= spec.threshold and sc > best_score:
                best_score = sc
                best_name = spec.name
                if sc >= spec.threshold + 0.14:
                    break
        return best_name, best_score

    def _make_thumb(self, gray: np.ndarray) -> np.ndarray:
        """Tiny thumbnail of UI-bearing areas (top 14% + bottom 18%) for instant static-frame skip."""
        h, w = gray.shape
        top = gray[0 : max(1, int(0.14 * h)), :: max(1, w // 48)]
        bot = gray[int(0.82 * h) :, :: max(1, w // 48)]
        t_row = top[:: max(1, top.shape[0] // 6), :48]
        b_row = bot[:: max(1, bot.shape[0] // 5), :48]
        return np.concatenate([t_row.ravel(), b_row.ravel()])

    def analyze(self, frame: Image.Image, force_ocr: bool = False) -> ScreenSignal:
        t0 = time.perf_counter()
        gray_pil = frame.convert("L") if frame.mode != "L" else frame
        gray_half = self._normalize_half_gray(gray_pil)

        # Ultra-fast static-frame skip (~1.5ms when UI hasn't changed at all)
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

    def _evaluate(self, gray: np.ndarray, full_gray_pil: Image.Image) -> ScreenSignal:
        diag: List[str] = []

        # 1. Fast In-Game Check FIRST (90%+ of match time; tiny ROIs take ~1-2ms!)
        rest_score = self._score_spec(gray, INGAME_REST_SPEC)
        round_score = self._score_spec(gray, INGAME_ROUND_SPEC)
        diag.append(f"rest={rest_score:.2f}")
        diag.append(f"round={round_score:.2f}")

        if rest_score >= INGAME_REST_SPEC.threshold:
            mode_name, round_num, is_hidden = self._read_ingame_anchors(gray, full_gray_pil, diag)
            r_label = "??" if is_hidden else (str(round_num) if round_num is not None else "计数")
            return ScreenSignal(
                kind="PREP",
                detail=f"休息一下({rest_score:.2f}, R{r_label})",
                round_num=round_num,
                is_hidden_round=is_hidden,
                mode_name=mode_name,
                raw_texts=diag,
            )

        if round_score >= INGAME_ROUND_SPEC.threshold:
            enemy_score = self._score_spec(gray, INGAME_ENEMY_SPEC)
            cd_score = self._score_spec(gray, INGAME_COUNTDOWN_SPEC)
            diag.append(f"enemy={enemy_score:.2f}")
            diag.append(f"cd={cd_score:.2f}")
            if enemy_score >= INGAME_ENEMY_SPEC.threshold or cd_score >= INGAME_COUNTDOWN_SPEC.threshold:
                mode_name, round_num, is_hidden = self._read_ingame_anchors(gray, full_gray_pil, diag)
                r_label = "??" if is_hidden else (str(round_num) if round_num is not None else "计数")
                return ScreenSignal(
                    kind="BATTLE",
                    detail=f"战斗中(e={enemy_score:.2f}, R{r_label})",
                    round_num=round_num,
                    is_hidden_round=is_hidden,
                    mode_name=mode_name,
                    raw_texts=diag,
                )

        # 2. Decision Popups (悬赏决策 / 道具补给 / 战术决策)
        dec_name, dec_score = self._match_group(gray, DECISION_TEMPLATES)
        if dec_name is not None:
            return ScreenSignal(
                kind="DECISION",
                detail=f"{dec_name}({dec_score:.2f})",
                raw_texts=[f"{dec_name}={dec_score:.2f}"],
            )

        # 3. BP Select
        bp_name, bp_score = self._match_group(gray, BP_TEMPLATES)
        if bp_name is not None:
            return ScreenSignal(
                kind="BP_SELECT",
                detail=f"{bp_name}({bp_score:.2f})",
                raw_texts=[f"{bp_name}={bp_score:.2f}"],
            )

        # 4. Victory / Settlement
        vic_name, vic_score = self._match_group(gray, VICTORY_TEMPLATES)
        if vic_name is not None:
            return ScreenSignal(
                kind="VICTORY",
                detail=f"{vic_name}({vic_score:.2f})",
                raw_texts=[f"{vic_name}={vic_score:.2f}"],
            )

        # 5. Lobby / Outside
        out_name, out_score = self._match_group(gray, OUTSIDE_TEMPLATES)
        if out_name is not None:
            diag.append(f"{out_name}={out_score:.2f}")
            return ScreenSignal(
                kind="OUTSIDE",
                detail=f"大厅({out_score:.2f})",
                raw_texts=diag,
            )

        return ScreenSignal(kind="UNKNOWN", detail="", raw_texts=diag)

    def _read_ingame_anchors(
        self, gray_half: np.ndarray, full_gray_pil: Image.Image, diag: List[str]
    ) -> Tuple[Optional[str], Optional[int], bool]:
        """Check fast-mode badge, Round 14 ('14'), and Hidden Boss ('??') inside active in-game frames."""
        mode_name: Optional[str] = None
        round_num: Optional[int] = None
        is_hidden = False

        fast_score = self._score_spec(gray_half, MODE_FAST_SPEC)
        if fast_score >= MODE_FAST_SPEC.threshold:
            mode_name = "极速模拟"
            diag.append(f"fast={fast_score:.2f}")

        # Full-res tiny patch for crisp '14' and '??' glyph matching
        rb_patch = self._crop_round_box_fullres(full_gray_pil)
        qq_score = self._score_patch(rb_patch, ROUND_HIDDEN_QQ_SPEC)
        r14_score = self._score_patch(rb_patch, ROUND_14_SPEC)
        diag.append(f"r14={r14_score:.2f}")
        diag.append(f"r??={qq_score:.2f}")

        if qq_score >= ROUND_HIDDEN_QQ_SPEC.threshold and qq_score >= r14_score:
            is_hidden = True
        elif r14_score >= ROUND_14_SPEC.threshold:
            round_num = 14

        return mode_name, round_num, is_hidden
