"""
Hybrid Screen Recognizer for Arknights Stronghold Protocol (卫戍协议):
1. Fast OpenCV template matching (~2ms) for fixed BP selection screens (准备就绪 / 1/3 / 2/3 / 3/3)
2. Local RapidOCR (PP-OCRv6_small) on the compact top status strip to read:
   - Mode label (极速模拟 / 险境模拟 / 绝境模拟 / ...)
   - Round number (回合 1..14 or 回合 ??)
   - Phase indicator (休息一下 vs enemy counter X/Y)
   - Decision / Bounty / Reward overlays (悬赏决策 / 战术决策 / 道具补给 / 奖励选择)
   - Outside / Lobby / Settlement screens
"""
from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image


@dataclass
class ScreenSignal:
    # One of: "BP_SELECT", "PREP", "BATTLE", "DECISION", "OUTSIDE", "UNKNOWN"
    kind: str = "UNKNOWN"
    detail: str = ""
    round_num: Optional[int] = None
    is_hidden_round: bool = False
    mode_name: Optional[str] = None
    raw_texts: List[str] = field(default_factory=list)
    elapsed_ms: float = 0.0


@dataclass(frozen=True)
class _BpTemplate:
    name: str
    filename: str
    roi: Tuple[float, float, float, float]
    threshold: float


BP_TEMPLATES: List[_BpTemplate] = [
    _BpTemplate("phase_1_info", "phase_1_info.png", (0.20, 0.00, 0.60, 0.13), 0.68),
    _BpTemplate("phase_2_strategy", "phase_2_strategy.png", (0.25, 0.00, 0.65, 0.13), 0.68),
    _BpTemplate("phase_3_squad", "phase_3_squad.png", (0.25, 0.00, 0.65, 0.13), 0.68),
    _BpTemplate("phase_ready", "phase_ready.png", (0.30, 0.72, 0.70, 0.98), 0.65),
]

VICTORY_TEMPLATES: List[_BpTemplate] = [
    _BpTemplate("victory_complete", "victory_complete.png", (0.04, 0.22, 0.38, 0.52), 0.72),
    _BpTemplate("victory_complete_team", "victory_complete_team.png", (0.00, 0.84, 0.28, 1.00), 0.72),
]

DECISION_KEYWORDS = (
    "悬赏决策",
    "战术决策",
    "道具补给",
    "奖励选择",
    "选择奖励",
    "选择悬赏",
    "补给选择",
    "机变",
    "决策",
)
OUTSIDE_KEYWORDS = (
    "请选择模拟难度",
    "开始搜寻",
    "搜寻成功",
    "快速搜寻",
    "模拟结束",
    "模拟失败",
    "功勋兑换",
    "卫戍认证",
    "采购中心",
    "招募",
)
MODE_KEYWORDS = ("极速模拟", "绝境模拟", "险境模拟", "终极模拟", "标准模拟", "独立模拟")
BATTLE_COUNTER_RE = re.compile(r"^\d{1,3}\s*/\s*\d{1,3}$")
ROUND_INLINE_RE = re.compile(r"回合\s*(\d{1,2}(?!\s*/)|[?？]{1,2})")


class HybridRecognizer:
    def __init__(
        self,
        template_dir: str,
        ref_width: int = 1280,
        ref_height: int = 720,
        bp_scales: Tuple[float, ...] = (1.0, 0.92, 1.08),
        ocr_min_interval: float = 0.35,
        ocr_max_cache_age: float = 1.2,
    ) -> None:
        self.ref_width = ref_width
        self.ref_height = ref_height
        self.ocr_min_interval = ocr_min_interval
        self.ocr_max_cache_age = ocr_max_cache_age

        # Load BP & Victory templates (OpenCV grayscale uint8)
        self._bp_templates: Dict[str, List[np.ndarray]] = {}
        self._victory_templates: Dict[str, List[np.ndarray]] = {}
        for specs, store in ((BP_TEMPLATES, self._bp_templates), (VICTORY_TEMPLATES, self._victory_templates)):
            for spec in specs:
                path = os.path.join(template_dir, spec.filename)
                if not os.path.isfile(path):
                    continue
                img = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
                if img is None:
                    continue
                variants: List[np.ndarray] = []
                for sc in bp_scales:
                    if abs(sc - 1.0) < 1e-3:
                        variants.append(img)
                    else:
                        tw = max(8, int(round(img.shape[1] * sc)))
                        th = max(8, int(round(img.shape[0] * sc)))
                        variants.append(cv2.resize(img, (tw, th), interpolation=cv2.INTER_LINEAR))
                store[spec.name] = variants

        # Initialize RapidOCR (PP-OCRv4 mobile: ~30x faster than v6_small with full accuracy on UI text)
        from rapidocr import ModelType, OCRVersion, RapidOCR

        self._ocr = RapidOCR(
            params={
                "Global.use_cls": False,
                "Det.ocr_version": OCRVersion.PPOCRV4,
                "Det.model_type": ModelType.MOBILE,
                "Rec.ocr_version": OCRVersion.PPOCRV4,
                "Rec.model_type": ModelType.MOBILE,
                "Det.limit_side_len": 512,
                "Det.box_thresh": 0.35,
                "Det.unclip_ratio": 1.8,
                "EngineConfig.onnxruntime.intra_op_num_threads": 8,
                "EngineConfig.onnxruntime.inter_op_num_threads": 1,
            }
        )

        # Frame-diff cache for top strip OCR
        self._last_top_strip_small: Optional[np.ndarray] = None
        self._last_ocr_time: float = 0.0
        self._last_ocr_signal: Optional[ScreenSignal] = None

    def normalize_bgr(self, frame: Image.Image) -> np.ndarray:
        """Normalize PIL RGB frame using Unity CanvasScaler 'Expand' rule (1280x720 ref)."""
        rgb = np.asarray(frame.convert("RGB"))
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        h, w = bgr.shape[:2]
        scale = min(w / float(self.ref_width), h / float(self.ref_height))
        if abs(scale - 1.0) > 1e-3:
            new_w = max(1, int(round(w / scale)))
            new_h = max(1, int(round(h / scale)))
            bgr = cv2.resize(bgr, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
        return bgr

    def _match_templates(
        self,
        gray: np.ndarray,
        specs: List[_BpTemplate],
        store: Dict[str, List[np.ndarray]],
    ) -> Tuple[Optional[str], float]:
        h, w = gray.shape
        best_name: Optional[str] = None
        best_score = 0.0

        for spec in specs:
            variants = store.get(spec.name)
            if not variants:
                continue
            x1 = max(0, int(spec.roi[0] * w))
            y1 = max(0, int(spec.roi[1] * h))
            x2 = min(w, int(spec.roi[2] * w))
            y2 = min(h, int(spec.roi[3] * h))
            roi = gray[y1:y2, x1:x2]

            score = 0.0
            for tpl in variants:
                if roi.shape[0] < tpl.shape[0] or roi.shape[1] < tpl.shape[1]:
                    continue
                res = cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED)
                _, max_val, _, _ = cv2.minMaxLoc(res)
                if max_val > score:
                    score = float(max_val)
                if score >= spec.threshold + 0.12:
                    break

            if score >= spec.threshold and score > best_score:
                best_score = score
                best_name = spec.name

        return best_name, best_score

    def _parse_ocr_texts(self, texts: List[str]) -> ScreenSignal:
        joined = " ".join(texts)

        # 1. Detect mode badge if present
        mode_name: Optional[str] = None
        for mk in MODE_KEYWORDS:
            if mk in joined:
                mode_name = mk
                break

        # 2. Check explicit outside/lobby/settlement keywords
        for ok in OUTSIDE_KEYWORDS:
            if ok in joined:
                return ScreenSignal(kind="OUTSIDE", detail=ok, mode_name=mode_name, raw_texts=texts)

        # 3. Check Decision / Bounty / Reward overlay
        for dk in DECISION_KEYWORDS:
            if dk in joined:
                return ScreenSignal(kind="DECISION", detail=dk, mode_name=mode_name, raw_texts=texts)

        # 4. Extract round number or hidden '??'
        round_num: Optional[int] = None
        is_hidden = False

        # Case A: "回合14" or "回合??" in a single OCR box
        m_inline = ROUND_INLINE_RE.search(joined)
        if m_inline:
            tok = m_inline.group(1)
            if "?" in tok or "？" in tok:
                is_hidden = True
            elif tok.isdigit():
                v = int(tok)
                if 1 <= v <= 30:
                    round_num = v

        # Case B: "回合" in box i, value in box i+1 (most common in screenshots!)
        if round_num is None and not is_hidden:
            for i, t in enumerate(texts):
                t_clean = t.strip()
                if "回合" in t_clean and i + 1 < len(texts):
                    nxt = texts[i + 1].strip()
                    if "?" in nxt or "？" in nxt:
                        is_hidden = True
                        break
                    elif nxt.isdigit():
                        v = int(nxt)
                        if 1 <= v <= 30:
                            round_num = v
                            break

        # Fallback: standalone "??" anywhere in top bar alongside "回合" or "休息"
        if not is_hidden and round_num is None and ("回合" in joined or "休息" in joined):
            for t in texts:
                if "??" in t or "？？" in t or "？?" in t or "?？" in t:
                    is_hidden = True
                    break

        # 5. Prep ("休息一下") vs Battle (enemy counter "X/Y")
        has_prep = ("休息一下" in joined) or ("休息一" in joined) or ("息一下" in joined)
        battle_counter = None
        for t in texts:
            tc = t.strip()
            if BATTLE_COUNTER_RE.match(tc):
                battle_counter = tc
                break

        if has_prep:
            r_label = "??" if is_hidden else (str(round_num) if round_num is not None else "?")
            return ScreenSignal(
                kind="PREP",
                detail=f"休息一下(R{r_label})",
                round_num=round_num,
                is_hidden_round=is_hidden,
                mode_name=mode_name,
                raw_texts=texts,
            )

        if battle_counter is not None:
            r_label = "??" if is_hidden else (str(round_num) if round_num is not None else "?")
            return ScreenSignal(
                kind="BATTLE",
                detail=f"战斗 {battle_counter}(R{r_label})",
                round_num=round_num,
                is_hidden_round=is_hidden,
                mode_name=mode_name,
                raw_texts=texts,
            )

        # Also catch BP text via OCR as secondary backup (e.g. if UI skin changes)
        if any(k in joined for k in ("确认本局信息", "选择策略", "确定自选编队")):
            return ScreenSignal(kind="BP_SELECT", detail="OCR_BP", mode_name=mode_name, raw_texts=texts)

        return ScreenSignal(
            kind="UNKNOWN",
            detail="",
            round_num=round_num,
            is_hidden_round=is_hidden,
            mode_name=mode_name,
            raw_texts=texts,
        )

    def analyze(self, frame: Image.Image, force_ocr: bool = False) -> ScreenSignal:
        t0 = time.perf_counter()
        bgr = self.normalize_bgr(frame)
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)

        # 1a. Fast OpenCV BP template match (~2ms)
        bp_name, bp_score = self._match_templates(gray, BP_TEMPLATES, self._bp_templates)
        if bp_name is not None:
            self._last_top_strip_small = None
            return ScreenSignal(
                kind="BP_SELECT",
                detail=f"{bp_name}({bp_score:.2f})",
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            )

        # 1b. Fast OpenCV Victory / Settlement screen match (~2ms)
        vic_name, vic_score = self._match_templates(gray, VICTORY_TEMPLATES, self._victory_templates)
        if vic_name is not None:
            self._last_top_strip_small = None
            return ScreenSignal(
                kind="VICTORY",
                detail=f"{vic_name}({vic_score:.2f})",
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            )

        # 2. Extract compact top status strip (covers mode, 回合, 休息一下, X/Y, and 悬赏决策!)
        h, w = bgr.shape[:2]
        top_strip = bgr[0 : int(0.12 * h), int(0.04 * w) : int(0.78 * w)]
        ocr_input = cv2.resize(top_strip, (0, 0), fx=0.72, fy=0.72, interpolation=cv2.INTER_AREA)

        # Smart frame-diff cache: skip redundant OCR if top bar hasn't changed
        small = cv2.resize(top_strip, (160, 24), interpolation=cv2.INTER_AREA)
        now = time.perf_counter()
        if not force_ocr and self._last_top_strip_small is not None and self._last_ocr_signal is not None:
            diff = float(np.mean(np.abs(small.astype(np.float32) - self._last_top_strip_small.astype(np.float32))))
            age = now - self._last_ocr_time
            if (diff < 2.2 and age < self.ocr_max_cache_age) or age < self.ocr_min_interval:
                cached = self._last_ocr_signal
                return ScreenSignal(
                    kind=cached.kind,
                    detail=cached.detail,
                    round_num=cached.round_num,
                    is_hidden_round=cached.is_hidden_round,
                    mode_name=cached.mode_name,
                    raw_texts=cached.raw_texts,
                    elapsed_ms=(time.perf_counter() - t0) * 1000.0,
                )

        res = self._ocr(ocr_input)
        texts: List[str] = []
        if hasattr(res, "txts") and res.txts:
            scores = res.scores if hasattr(res, "scores") and res.scores is not None else [1.0] * len(res.txts)
            for txt, sc in zip(res.txts, scores):
                if float(sc) >= 0.50:
                    texts.append(str(txt))

        sig = self._parse_ocr_texts(texts)
        sig.elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self._last_top_strip_small = small
        self._last_ocr_time = time.perf_counter()
        self._last_ocr_signal = sig
        return sig
