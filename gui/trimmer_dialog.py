"""
Visual Waveform Non-Destructive Audio Trimmer Dialog.
Features:
- Interactive waveform with draggable start/end handles and live playhead
- Active-handle highlighting + Keyboard Left/Right arrow fine-tuning (±0.1s, Shift+Arrow ±1.0s)
- Spacebar shortcut to toggle Play/Pause audition
- Zero file modification, zero ffmpeg required
"""
from __future__ import annotations

import os
from typing import List, Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    CheckBox,
    FluentIcon,
    LineEdit,
    PrimaryPushButton,
    PushButton,
    SubtitleLabel,
    isDarkTheme,
)

from core.audio_engine import BgmEngine
from core.presets import TrackEntry
from gui.widgets import CleanDoubleSpinBox as DoubleSpinBox


def fmt_mmss(sec: float) -> str:
    sec = max(0.0, float(sec))
    m = int(sec // 60)
    s = sec - m * 60
    return f"{m:02d}:{s:04.1f}"


class WaveformWidget(QWidget):
    """Interactive waveform widget with active-handle tracking and live playhead."""

    rangeChanged = Signal(float, float)
    activeHandleChanged = Signal(str)  # "start" | "end"

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(118)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self.duration: float = 1.0
        self.peaks: List[float] = []
        self.start_sec: float = 0.0
        self.end_sec: float = 1.0
        self.playhead_sec: Optional[float] = None
        self.active_handle: str = "start"  # tracks last-moved handle for arrow-key fine-tuning
        self._dragging: Optional[str] = None

    def set_waveform(self, duration: float, peaks: List[float], start_sec: float, end_sec: float) -> None:
        self.duration = max(0.1, duration)
        self.peaks = peaks
        self.start_sec = max(0.0, min(self.duration, start_sec))
        self.end_sec = max(self.start_sec + 0.2, min(self.duration, end_sec))
        self.update()

    def set_range(self, start_sec: float, end_sec: float) -> None:
        self.start_sec = max(0.0, min(self.duration, start_sec))
        self.end_sec = max(self.start_sec + 0.2, min(self.duration, end_sec))
        self.update()

    def set_active_handle(self, which: str) -> None:
        if which in ("start", "end") and self.active_handle != which:
            self.active_handle = which
            self.activeHandleChanged.emit(which)
            self.update()

    def nudge_active_handle(self, delta_sec: float) -> None:
        if self.active_handle == "start":
            self.start_sec = round(max(0.0, min(self.end_sec - 0.3, self.start_sec + delta_sec)), 2)
        else:
            self.end_sec = round(max(self.start_sec + 0.3, min(self.duration, self.end_sec + delta_sec)), 2)
        self.update()
        self.rangeChanged.emit(self.start_sec, self.end_sec)

    def set_playhead(self, sec: Optional[float]) -> None:
        self.playhead_sec = sec
        self.update()

    def _x_for_sec(self, sec: float) -> float:
        pad = 12.0
        usable = max(1.0, self.width() - 2 * pad)
        return pad + (sec / max(0.1, self.duration)) * usable

    def _sec_for_x(self, x: float) -> float:
        pad = 12.0
        usable = max(1.0, self.width() - 2 * pad)
        ratio = max(0.0, min(1.0, (x - pad) / usable))
        return ratio * self.duration

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.setFocus()
        x = event.position().x()
        sx = self._x_for_sec(self.start_sec)
        ex = self._x_for_sec(self.end_sec)
        which = "start" if abs(x - sx) <= abs(x - ex) else "end"
        self._dragging = which
        self.set_active_handle(which)
        self._apply_drag(x)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging:
            self._apply_drag(event.position().x())

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._dragging = None

    def _apply_drag(self, x: float) -> None:
        sec = round(self._sec_for_x(x), 1)
        if self._dragging == "start":
            self.start_sec = max(0.0, min(self.end_sec - 0.3, sec))
        elif self._dragging == "end":
            self.end_sec = max(self.start_sec + 0.3, min(self.duration, sec))
        self.update()
        self.rangeChanged.emit(self.start_sec, self.end_sec)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        dark = isDarkTheme()
        bg = QColor("#1E2228") if dark else QColor("#F3F5F8")
        bar_dim = QColor("#3D4450") if dark else QColor("#CBD2DC")
        bar_active = QColor("#10B981") if dark else QColor("#0E9F8B")
        sel_fill = QColor(16, 185, 129, 34) if dark else QColor(14, 159, 139, 32)
        idle_handle = QColor("#64748B") if dark else QColor("#64748B")
        active_handle = QColor("#F59E0B")  # bright amber highlights whichever handle arrow keys will nudge!
        play_col = QColor("#3B82F6")

        w, h = self.width(), self.height()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(0, 0, w, h, 10, 10)

        sx = self._x_for_sec(self.start_sec)
        ex = self._x_for_sec(self.end_sec)

        p.setBrush(sel_fill)
        p.drawRect(int(sx), 4, max(1, int(ex - sx)), h - 8)

        if self.peaks:
            n = len(self.peaks)
            pad = 12.0
            usable = max(1.0, w - 2 * pad)
            step = usable / n
            mid_y = h / 2.0
            max_bar_h = (h - 26) / 2.0
            for i, pk in enumerate(self.peaks):
                bx = pad + (i + 0.5) * step
                bh = max(2.0, pk * max_bar_h)
                in_sel = sx <= bx <= ex
                p.setPen(QPen(bar_active if in_sel else bar_dim, max(1.5, step * 0.55)))
                p.drawLine(int(bx), int(mid_y - bh), int(bx), int(mid_y + bh))

        # Start handle (highlighted in amber if active)
        s_col = active_handle if self.active_handle == "start" else idle_handle
        e_col = active_handle if self.active_handle == "end" else idle_handle

        p.setPen(QPen(s_col, 3.0 if self.active_handle == "start" else 2.0))
        p.drawLine(int(sx), 4, int(sx), h - 4)
        p.setPen(QPen(e_col, 3.0 if self.active_handle == "end" else 2.0))
        p.drawLine(int(ex), 4, int(ex), h - 4)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(s_col)
        p.drawRoundedRect(int(sx - 5), 2, 10, 16, 4, 4)
        p.setBrush(e_col)
        p.drawRoundedRect(int(ex - 5), h - 18, 10, 16, 4, 4)

        if self.playhead_sec is not None:
            px = self._x_for_sec(self.playhead_sec)
            p.setPen(QPen(play_col, 2.2))
            p.drawLine(int(px), 4, int(px), h - 4)


class TrimmerDialog(QDialog):
    def __init__(
        self,
        engine: BgmEngine,
        entry: TrackEntry,
        resolved_path: str,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.engine = engine
        self.entry = entry
        self.resolved_path = resolved_path
        self.setWindowTitle(f"无损片段裁剪 - {entry.display_name}")
        self.resize(700, 455)

        dark = isDarkTheme()
        self.setStyleSheet(
            "QDialog { background-color: #181B20; color: #F1F5F9; }"
            if dark
            else "QDialog { background-color: #FAFBFD; color: #1E293B; }"
        )

        dur, peaks = self.engine.get_waveform_peaks(resolved_path, num_bins=180)
        self.duration = max(0.5, dur)
        init_start = min(self.duration - 0.5, max(0.0, float(entry.start_sec)))
        init_end = (
            min(self.duration, max(init_start + 0.5, float(entry.end_sec)))
            if entry.end_sec is not None
            else self.duration
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 20)
        root.setSpacing(12)

        hdr = QHBoxLayout()
        hdr_col = QVBoxLayout()
        hdr_col.setSpacing(2)
        hdr_col.addWidget(SubtitleLabel("✂ 无损片段裁剪（不改动原文件）"))
        hdr_col.addWidget(CaptionLabel(f"源文件：{os.path.basename(resolved_path)} · 总时长 {fmt_mmss(self.duration)}"))
        hdr.addLayout(hdr_col, 1)

        self.active_badge = QLabel("当前方向键微调：起始点")
        self.active_badge.setStyleSheet(
            "QLabel { background: rgba(245, 158, 11, 0.16); color: #D97706; "
            "border: 1px solid rgba(245, 158, 11, 0.45); border-radius: 10px; "
            "padding: 3px 10px; font-size: 12px; font-weight: 600; }"
        )
        hdr.addWidget(self.active_badge)
        root.addLayout(hdr)

        # Display name row
        name_row = QHBoxLayout()
        name_row.addWidget(BodyLabel("显示名称"))
        self.name_edit = LineEdit()
        self.name_edit.setText(entry.name or entry.display_name)
        self.name_edit.setPlaceholderText("可自定义名称，如：海克斯合集 - 片段1")
        name_row.addWidget(self.name_edit, 1)
        root.addLayout(name_row)

        # Waveform canvas
        self.wave = WaveformWidget()
        self.wave.set_waveform(self.duration, peaks, init_start, init_end)
        self.wave.rangeChanged.connect(self._on_wave_drag)
        self.wave.activeHandleChanged.connect(self._on_active_handle_changed)
        root.addWidget(self.wave)

        kb_hint = CaptionLabel("⌨ 键盘微调：拖动或点击波形起点/终点后，按 ← / → 微调 ±0.1秒（按住 Shift ±1.0秒），空格键播放/暂停")
        root.addWidget(kb_hint)

        # Numeric range & gain controls
        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(10)

        ctrl_row.addWidget(BodyLabel("起始(秒)"))
        self.start_spin = DoubleSpinBox()
        self.start_spin.setFixedWidth(115)
        self.start_spin.setRange(0.0, max(0.0, self.duration - 0.3))
        self.start_spin.setDecimals(1)
        self.start_spin.setSingleStep(0.1)
        self.start_spin.setValue(init_start)
        self.start_spin.valueChanged.connect(self._on_start_spin_changed)
        ctrl_row.addWidget(self.start_spin)

        ctrl_row.addWidget(BodyLabel("结束(秒)"))
        self.end_spin = DoubleSpinBox()
        self.end_spin.setFixedWidth(115)
        self.end_spin.setRange(0.3, self.duration)
        self.end_spin.setDecimals(1)
        self.end_spin.setSingleStep(0.1)
        self.end_spin.setValue(init_end)
        self.end_spin.valueChanged.connect(self._on_end_spin_changed)
        ctrl_row.addWidget(self.end_spin)

        self.to_end_chk = CheckBox("到曲尾")
        self.to_end_chk.setChecked(entry.end_sec is None)
        self.to_end_chk.toggled.connect(self._on_to_end_toggled)
        self.end_spin.setEnabled(entry.end_sec is not None)
        ctrl_row.addWidget(self.to_end_chk)

        ctrl_row.addWidget(BodyLabel("增益(dB)"))
        self.gain_spin = DoubleSpinBox()
        self.gain_spin.setFixedWidth(110)
        self.gain_spin.setRange(-12.0, 12.0)
        self.gain_spin.setDecimals(1)
        self.gain_spin.setSingleStep(0.5)
        self.gain_spin.setValue(float(entry.gain_db))
        ctrl_row.addWidget(self.gain_spin)
        ctrl_row.addStretch(1)
        root.addLayout(ctrl_row)

        self.range_info = CaptionLabel("")
        self._update_range_info()
        root.addWidget(self.range_info)

        # Audition + quick nudge buttons
        aud_row = QHBoxLayout()
        aud_row.setSpacing(8)
        self.btn_play_toggle = PushButton(FluentIcon.PLAY, "试听开头")
        self.btn_play_toggle.clicked.connect(self._toggle_play_start)
        btn_end = PushButton(FluentIcon.PLAY, "试听结尾前 5 秒")
        btn_end.clicked.connect(self._preview_tail)
        btn_nudge_l = PushButton("← -0.1s")
        btn_nudge_l.setToolTip("微调当前高亮裁剪点 -0.1 秒")
        btn_nudge_l.clicked.connect(lambda: self._nudge(-0.1))
        btn_nudge_r = PushButton("+0.1s →")
        btn_nudge_r.setToolTip("微调当前高亮裁剪点 +0.1 秒")
        btn_nudge_r.clicked.connect(lambda: self._nudge(0.1))

        aud_row.addWidget(self.btn_play_toggle)
        aud_row.addWidget(btn_end)
        aud_row.addSpacing(8)
        aud_row.addWidget(btn_nudge_l)
        aud_row.addWidget(btn_nudge_r)
        aud_row.addStretch(1)
        root.addLayout(aud_row)

        # Save / Cancel
        foot = QHBoxLayout()
        foot.addStretch(1)
        btn_cancel = PushButton("取消")
        btn_cancel.clicked.connect(self.reject)
        btn_ok = PrimaryPushButton("应用裁剪")
        btn_ok.clicked.connect(self.accept)
        foot.addWidget(btn_cancel)
        foot.addWidget(btn_ok)
        root.addLayout(foot)

        self._timer = QTimer(self)
        self._timer.setInterval(80)
        self._timer.timeout.connect(self._tick_playhead)
        self._timer.start()

        self.wave.setFocus()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        # Don't hijack typing inside the name text box
        if self.focusWidget() is self.name_edit:
            super().keyPressEvent(event)
            return

        key = event.key()
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            step = 1.0 if (event.modifiers() & Qt.KeyboardModifier.ShiftModifier) else 0.1
            delta = -step if key == Qt.Key.Key_Left else step
            self._nudge(delta)
            event.accept()
            return
        if key == Qt.Key.Key_Space:
            self._toggle_play_start()
            event.accept()
            return
        super().keyPressEvent(event)

    def _nudge(self, delta: float) -> None:
        if self.wave.active_handle == "end" and self.to_end_chk.isChecked():
            self.to_end_chk.setChecked(False)
            self.end_spin.setEnabled(True)
        self.wave.nudge_active_handle(delta)

    def _on_active_handle_changed(self, which: str) -> None:
        self.active_badge.setText("当前方向键微调：起始点" if which == "start" else "当前方向键微调：结束点")

    def _on_wave_drag(self, s: float, e: float) -> None:
        self.start_spin.blockSignals(True)
        self.end_spin.blockSignals(True)
        self.start_spin.setValue(s)
        self.end_spin.setValue(e)
        if abs(e - self.duration) > 0.35:
            self.to_end_chk.blockSignals(True)
            self.to_end_chk.setChecked(False)
            self.to_end_chk.blockSignals(False)
            self.end_spin.setEnabled(True)
        self.start_spin.blockSignals(False)
        self.end_spin.blockSignals(False)
        self._update_range_info()

    def _on_start_spin_changed(self) -> None:
        self.wave.set_active_handle("start")
        self._sync_spins_to_wave()

    def _on_end_spin_changed(self) -> None:
        self.wave.set_active_handle("end")
        self._sync_spins_to_wave()

    def _sync_spins_to_wave(self) -> None:
        s = self.start_spin.value()
        e = self.duration if self.to_end_chk.isChecked() else self.end_spin.value()
        if e <= s + 0.3:
            e = min(self.duration, s + 0.3)
            self.end_spin.blockSignals(True)
            self.end_spin.setValue(e)
            self.end_spin.blockSignals(False)
        self.wave.set_range(s, e)
        self._update_range_info()

    def _on_to_end_toggled(self, checked: bool) -> None:
        self.end_spin.setEnabled(not checked)
        if checked:
            self.end_spin.blockSignals(True)
            self.end_spin.setValue(self.duration)
            self.end_spin.blockSignals(False)
        else:
            self.wave.set_active_handle("end")
        self._sync_spins_to_wave()

    def _update_range_info(self) -> None:
        s = self.start_spin.value()
        e = self.duration if self.to_end_chk.isChecked() else self.end_spin.value()
        self.range_info.setText(
            f"选中片段：{fmt_mmss(s)}  →  {fmt_mmss(e)}（有效时长 {fmt_mmss(max(0.0, e - s))}）"
        )

    def _current_bounds(self) -> tuple[float, Optional[float]]:
        s = round(self.start_spin.value(), 2)
        e = None if self.to_end_chk.isChecked() else round(self.end_spin.value(), 2)
        return s, e

    def _is_previewing_self(self) -> bool:
        st = self.engine.get_playback_status()
        return bool(st.playing and st.is_preview and st.file_path == self.resolved_path)

    def _toggle_play_start(self) -> None:
        if self._is_previewing_self():
            self._stop_preview()
            return
        s, e = self._current_bounds()
        self.engine.preview_segment(
            self.resolved_path,
            self.name_edit.text().strip() or self.entry.display_name,
            start_sec=s,
            end_sec=e,
            gain_db=self.gain_spin.value(),
            offset_from_start=0.0,
        )
        self.btn_play_toggle.setIcon(FluentIcon.PAUSE)
        self.btn_play_toggle.setText("暂停试听")

    def _preview_tail(self) -> None:
        s, e = self._current_bounds()
        eff_end = e if e is not None else self.duration
        seg_len = max(0.5, eff_end - s)
        offset = max(0.0, seg_len - 5.0)
        self.engine.preview_segment(
            self.resolved_path,
            self.name_edit.text().strip() or self.entry.display_name,
            start_sec=s,
            end_sec=e,
            gain_db=self.gain_spin.value(),
            offset_from_start=offset,
        )
        self.btn_play_toggle.setIcon(FluentIcon.PAUSE)
        self.btn_play_toggle.setText("暂停试听")

    def _stop_preview(self) -> None:
        self.engine.stop(fade_sec=0.18)
        self.wave.set_playhead(None)
        self.btn_play_toggle.setIcon(FluentIcon.PLAY)
        self.btn_play_toggle.setText("试听开头")

    def _tick_playhead(self) -> None:
        st = self.engine.get_playback_status()
        if st.playing and st.is_preview and st.file_path == self.resolved_path:
            s, _ = self._current_bounds()
            self.wave.set_playhead(s + st.position_sec)
            if self.btn_play_toggle.text() != "暂停试听":
                self.btn_play_toggle.setIcon(FluentIcon.PAUSE)
                self.btn_play_toggle.setText("暂停试听")
        else:
            self.wave.set_playhead(None)
            if self.btn_play_toggle.text() != "试听开头":
                self.btn_play_toggle.setIcon(FluentIcon.PLAY)
                self.btn_play_toggle.setText("试听开头")

    def closeEvent(self, event) -> None:
        self._stop_preview()
        super().closeEvent(event)

    def reject(self) -> None:
        self._stop_preview()
        super().reject()

    def accept(self) -> None:
        self._stop_preview()
        super().accept()

    def result_entry(self) -> TrackEntry:
        s, e = self._current_bounds()
        return TrackEntry(
            file=self.entry.file,
            name=self.name_edit.text().strip(),
            start_sec=s,
            end_sec=e,
            gain_db=round(self.gain_spin.value(), 2),
        )
