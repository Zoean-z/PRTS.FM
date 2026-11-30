"""
Lightweight MAA-style ROI template matcher using pure NumPy + Pillow.
Implements exact Normalized Cross-Correlation (NCC, equivalent to OpenCV TM_CCOEFF_NORMED)
via 2D FFT for fast (~2-5ms/frame) matching without requiring OpenCV.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image


@dataclass(frozen=True)
class TemplateSpec:
    name: str
    filename: str
    # Normalized ROI (x1, y1, x2, y2) relative to a height=720 frame.
    # Wide horizontal bounds handle 16:9, 16:10, and 21:9 aspect ratios gracefully.
    roi: Tuple[float, float, float, float]
    threshold: float = 0.68


DEFAULT_TEMPLATES: List[TemplateSpec] = [
    TemplateSpec("phase_1_info", "phase_1_info.png", (0.20, 0.00, 0.60, 0.13), 0.68),
    TemplateSpec("phase_2_strategy", "phase_2_strategy.png", (0.25, 0.00, 0.65, 0.13), 0.68),
    TemplateSpec("phase_3_squad", "phase_3_squad.png", (0.25, 0.00, 0.65, 0.13), 0.68),
    TemplateSpec("phase_ready", "phase_ready.png", (0.30, 0.72, 0.70, 0.98), 0.65),
]


def _to_gray_float(img: Image.Image) -> np.ndarray:
    return np.asarray(img.convert("L"), dtype=np.float32) / 255.0


def _ncc_max_score(image: np.ndarray, template: np.ndarray) -> float:
    """Compute max Normalized Cross-Correlation (TM_CCOEFF_NORMED) using 2D FFT."""
    ih, iw = image.shape
    th, tw = template.shape
    if ih < th or iw < tw:
        return 0.0

    t = template - template.mean()
    t_norm = float(np.sqrt(np.sum(t * t)))
    if t_norm < 1e-6:
        return 0.0

    # FFT cross-correlation of image with zero-mean template
    fft_h = 1 << (ih + th - 2).bit_length()
    fft_w = 1 << (iw + tw - 2).bit_length()

    f_img = np.fft.rfft2(image, s=(fft_h, fft_w))
    f_tpl = np.fft.rfft2(t[::-1, ::-1], s=(fft_h, fft_w))
    corr_full = np.fft.irfft2(f_img * f_tpl, s=(fft_h, fft_w))

    # Valid region corresponds to top-left positions (0..ih-th, 0..iw-tw)
    corr = corr_full[th - 1 : ih, tw - 1 : iw]

    # Local mean and variance of image patches via integral images
    pad_img = np.pad(image, ((1, 0), (1, 0)), mode="constant")
    s1 = pad_img.cumsum(axis=0).cumsum(axis=1)
    s2 = (pad_img * pad_img).cumsum(axis=0).cumsum(axis=1)

    area = float(th * tw)
    patch_sum = s1[th:, tw:] - s1[:-th, tw:] - s1[th:, :-tw] + s1[:-th, :-tw]
    patch_sq = s2[th:, tw:] - s2[:-th, tw:] - s2[th:, :-tw] + s2[:-th, :-tw]
    patch_var = np.maximum(patch_sq - (patch_sum * patch_sum) / area, 0.0)
    patch_norm = np.sqrt(patch_var)

    denom = patch_norm * t_norm
    valid = denom > 1e-5
    if not np.any(valid):
        return 0.0

    ncc = np.zeros_like(corr)
    ncc[valid] = corr[valid] / denom[valid]
    return float(np.max(ncc))


class PhaseMatcher:
    def __init__(
        self,
        template_dir: str,
        specs: Optional[List[TemplateSpec]] = None,
        ref_width: int = 1280,
        ref_height: int = 720,
        scales: Tuple[float, ...] = (1.0, 0.92, 1.08),
    ) -> None:
        self.ref_width = ref_width
        self.ref_height = ref_height
        self.specs = specs or list(DEFAULT_TEMPLATES)
        self.templates: Dict[str, List[np.ndarray]] = {}
        for spec in self.specs:
            path = os.path.join(template_dir, spec.filename)
            if os.path.isfile(path):
                img = Image.open(path)
                variants: List[np.ndarray] = []
                for sc in scales:
                    if abs(sc - 1.0) < 1e-3:
                        variants.append(_to_gray_float(img))
                    else:
                        tw = max(8, int(round(img.width * sc)))
                        th = max(8, int(round(img.height * sc)))
                        variants.append(_to_gray_float(img.resize((tw, th), Image.Resampling.BILINEAR)))
                self.templates[spec.name] = variants

        if not self.templates:
            raise FileNotFoundError(f"No template PNGs found in {template_dir}")

    def normalize_frame(self, frame: Image.Image) -> Image.Image:
        """
        Normalize using Unity CanvasScaler 'Expand' rule (reference 1280x720):
        - aspect >= 16:9 -> scale by height (h -> 720)
        - aspect <  16:9 -> scale by width  (w -> 1280), e.g. 16:10 / windowed
        """
        w, h = frame.size
        scale = min(w / float(self.ref_width), h / float(self.ref_height))
        if abs(scale - 1.0) < 1e-3:
            return frame
        new_w = max(1, int(round(w / scale)))
        new_h = max(1, int(round(h / scale)))
        return frame.resize((new_w, new_h), Image.Resampling.BILINEAR)

    def match(self, frame: Image.Image) -> Tuple[Optional[str], float, Dict[str, float]]:
        """
        Return (best_matched_phase_or_None, best_score, all_scores).
        """
        norm = self.normalize_frame(frame)
        gray = _to_gray_float(norm)
        h, w = gray.shape

        scores: Dict[str, float] = {}
        best_match: Optional[str] = None
        best_score = 0.0

        for spec in self.specs:
            variants = self.templates.get(spec.name)
            if not variants:
                continue
            x1 = max(0, int(spec.roi[0] * w))
            y1 = max(0, int(spec.roi[1] * h))
            x2 = min(w, int(spec.roi[2] * w))
            y2 = min(h, int(spec.roi[3] * h))
            roi_img = gray[y1:y2, x1:x2]

            score = 0.0
            for tpl in variants:
                sc = _ncc_max_score(roi_img, tpl)
                if sc > score:
                    score = sc
                if score >= spec.threshold + 0.10:
                    break  # Fast-path early exit on high-confidence match

            scores[spec.name] = score
            if score >= spec.threshold and score > best_score:
                best_score = score
                best_match = spec.name

        return best_match, best_score, scores
