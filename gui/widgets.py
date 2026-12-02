"""
Reusable Qt 6.12-compatible Fluent UI building blocks:
- CleanSpinBox / CleanDoubleSpinBox (fixes qfluentwidgets 1px QLineEdit collapse bug on PySide6 6.12)
- CenteredScrollPage (responsive max-width centered scroll container for balanced wide-screen layout)
- CardDivider & SettingRow (clean Windows 11 Settings-style rows with subtle 1px hairlines)
- NowPlayingDiscWidget (custom-painted vector vinyl/audio disc with smooth live equalizer animation)
"""
from __future__ import annotations

import math
from typing import Tuple

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import BodyLabel, CaptionLabel, ScrollArea, isDarkTheme, qconfig


# ---------------------------------------------------------------------------
# 1. Qt 6.12-Safe SpinBoxes
# ---------------------------------------------------------------------------
def _spin_qss(dark: bool) -> str:
    if dark:
        return """
        QSpinBox, QDoubleSpinBox {
            background-color: rgba(255, 255, 255, 0.06);
            color: #F1F5F9;
            border: 1px solid rgba(255, 255, 255, 0.13);
            border-bottom: 1px solid rgba(255, 255, 255, 0.26);
            border-radius: 6px;
            padding: 4px 10px;
            font-size: 13px;
            selection-background-color: #0E9F8B;
        }
        QSpinBox:hover, QDoubleSpinBox:hover {
            background-color: rgba(255, 255, 255, 0.09);
            border: 1px solid rgba(255, 255, 255, 0.22);
        }
        QSpinBox:focus, QDoubleSpinBox:focus {
            background-color: rgba(255, 255, 255, 0.04);
            border: 1px solid #0E9F8B;
            border-bottom: 2px solid #0E9F8B;
        }
        QSpinBox:disabled, QDoubleSpinBox:disabled {
            color: rgba(255, 255, 255, 0.35);
            background-color: rgba(255, 255, 255, 0.03);
        }
        QSpinBox::up-button, QDoubleSpinBox::up-button,
        QSpinBox::down-button, QDoubleSpinBox::down-button {
            subcontrol-origin: border;
            width: 22px;
            border-left: 1px solid rgba(255, 255, 255, 0.09);
            background: transparent;
        }
        QSpinBox::up-button, QDoubleSpinBox::up-button {
            subcontrol-position: top right;
            border-top-right-radius: 5px;
        }
        QSpinBox::down-button, QDoubleSpinBox::down-button {
            subcontrol-position: bottom right;
            border-bottom-right-radius: 5px;
        }
        QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
        QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {
            background: rgba(255, 255, 255, 0.12);
        }
        """
    return """
    QSpinBox, QDoubleSpinBox {
        background-color: #FFFFFF;
        color: #1E293B;
        border: 1px solid rgba(15, 23, 42, 0.13);
        border-bottom: 1px solid rgba(15, 23, 42, 0.25);
        border-radius: 6px;
        padding: 4px 10px;
        font-size: 13px;
        selection-background-color: #0E9F8B;
        selection-color: #FFFFFF;
    }
    QSpinBox:hover, QDoubleSpinBox:hover {
        background-color: #F8FAFC;
        border: 1px solid rgba(15, 23, 42, 0.22);
    }
    QSpinBox:focus, QDoubleSpinBox:focus {
        background-color: #FFFFFF;
        border: 1px solid #0E9F8B;
        border-bottom: 2px solid #0E9F8B;
    }
    QSpinBox:disabled, QDoubleSpinBox:disabled {
        color: rgba(15, 23, 42, 0.35);
        background-color: rgba(15, 23, 42, 0.04);
    }
    QSpinBox::up-button, QDoubleSpinBox::up-button,
    QSpinBox::down-button, QDoubleSpinBox::down-button {
        subcontrol-origin: border;
        width: 22px;
        border-left: 1px solid rgba(15, 23, 42, 0.08);
        background: transparent;
    }
    QSpinBox::up-button, QDoubleSpinBox::up-button {
        subcontrol-position: top right;
        border-top-right-radius: 5px;
    }
    QSpinBox::down-button, QDoubleSpinBox::down-button {
        subcontrol-position: bottom right;
        border-bottom-right-radius: 5px;
    }
    QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
    QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {
        background: rgba(15, 23, 42, 0.06);
    }
    """


def _paint_spin_chevrons(widget: QWidget) -> None:
    """Draw crisp antialiased up/down chevrons in the right 22px button column."""
    p = QPainter(widget)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    dark = isDarkTheme()
    if not widget.isEnabled():
        col = QColor(255, 255, 255, 60) if dark else QColor(15, 23, 42, 60)
    else:
        col = QColor("#CBD5E1") if dark else QColor("#475569")

    pen = QPen(col, 1.4)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)

    cx = widget.width() - 11.5
    h = float(widget.height())

    # Up chevron
    cy_up = h * 0.30
    up_path = QPainterPath()
    up_path.moveTo(QPointF(cx - 3.3, cy_up + 1.6))
    up_path.lineTo(QPointF(cx, cy_up - 1.7))
    up_path.lineTo(QPointF(cx + 3.3, cy_up + 1.6))
    p.drawPath(up_path)

    # Down chevron
    cy_dn = h * 0.70
    dn_path = QPainterPath()
    dn_path.moveTo(QPointF(cx - 3.3, cy_dn - 1.6))
    dn_path.lineTo(QPointF(cx, cy_dn + 1.7))
    dn_path.lineTo(QPointF(cx + 3.3, cy_dn - 1.6))
    p.drawPath(dn_path)


class CleanDoubleSpinBox(QDoubleSpinBox):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedHeight(34)
        self.setMinimumWidth(108)
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.UpDownArrows)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._apply_theme()
        qconfig.themeChanged.connect(self._apply_theme)

    def _apply_theme(self, *_args) -> None:
        self.setStyleSheet(_spin_qss(isDarkTheme()))
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        _paint_spin_chevrons(self)


class CleanSpinBox(QSpinBox):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedHeight(34)
        self.setMinimumWidth(98)
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.UpDownArrows)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._apply_theme()
        qconfig.themeChanged.connect(self._apply_theme)

    def _apply_theme(self, *_args) -> None:
        self.setStyleSheet(_spin_qss(isDarkTheme()))
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        _paint_spin_chevrons(self)


# ---------------------------------------------------------------------------
# 2. Responsive Max-Width Centered Scroll Container & Dividers
# ---------------------------------------------------------------------------
def make_centered_scroll_body(
    scroll: ScrollArea,
    max_width: int = 920,
    margins: Tuple[int, int, int, int] = (32, 24, 32, 28),
    spacing: int = 16,
) -> QVBoxLayout:
    """
    Configure `scroll` with a horizontally centered content column capped at `max_width`,
    preventing awkward ultra-wide stretching while remaining responsive on compact windows.
    """
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    if hasattr(scroll, "enableTransparentBackground"):
        scroll.enableTransparentBackground()
    else:
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

    outer = QWidget()
    outer.setStyleSheet("background: transparent;")
    outer_lay = QHBoxLayout(outer)
    outer_lay.setContentsMargins(*margins)
    outer_lay.setSpacing(0)

    inner = QWidget()
    inner.setStyleSheet("background: transparent;")
    inner.setMaximumWidth(max_width)
    inner.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    body_lay = QVBoxLayout(inner)
    body_lay.setContentsMargins(0, 0, 0, 0)
    body_lay.setSpacing(spacing)

    outer_lay.addStretch(1)
    outer_lay.addWidget(inner, 100)
    outer_lay.addStretch(1)

    scroll.setWidget(outer)
    return body_lay


class CardDivider(QFrame):
    """Subtle 1px theme-aware horizontal divider inside grouped cards."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedHeight(1)
        self._apply_theme()
        qconfig.themeChanged.connect(self._apply_theme)

    def _apply_theme(self, *_args) -> None:
        col = "rgba(255, 255, 255, 0.07)" if isDarkTheme() else "rgba(15, 23, 42, 0.07)"
        self.setStyleSheet(f"QFrame {{ background-color: {col}; border: none; }}")


class SettingRow(QWidget):
    """Clean Windows 11-style row: Title + optional subtle caption on left, control(s) on right."""

    def __init__(self, title: str, subtitle: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setStyleSheet("background: transparent;")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(16)

        txt_col = QVBoxLayout()
        txt_col.setContentsMargins(0, 0, 0, 0)
        txt_col.setSpacing(2)
        t_lbl = BodyLabel(title)
        txt_col.addWidget(t_lbl)
        if subtitle:
            s_lbl = CaptionLabel(subtitle)
            s_lbl.setWordWrap(True)
            s_lbl.setStyleSheet(
                "color: #94A3B8;" if isDarkTheme() else "color: #64748B;"
            )
            qconfig.themeChanged.connect(
                lambda *_: s_lbl.setStyleSheet("color: #94A3B8;" if isDarkTheme() else "color: #64748B;")
            )
            txt_col.addWidget(s_lbl)
        lay.addLayout(txt_col, 1)

        self.right_layout = QHBoxLayout()
        self.right_layout.setContentsMargins(0, 0, 0, 0)
        self.right_layout.setSpacing(10)
        lay.addLayout(self.right_layout)

    def add_control(self, widget: QWidget) -> None:
        self.right_layout.addWidget(widget)


# ---------------------------------------------------------------------------
# 3. Custom-Painted Tactical Audio Vinyl / Equalizer Widget
# ---------------------------------------------------------------------------
class NowPlayingDiscWidget(QWidget):
    """
    Antialiased vector vinyl & live equalizer artwork for the Home player card.
    - Idle / Paused: calm obsidian-teal disc with concentric acoustic grooves and crisp note icon.
    - Playing: gentle 4-bar equalizer animation (changes to deep ocean-indigo tint when Low-Pass muffled).
    """

    def __init__(self, size: int = 84, parent=None) -> None:
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._playing = False
        self._muffled = False
        self._tick = 0.0

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(75)  # ~13 FPS: smooth visual motion with near-zero CPU
        self._anim_timer.timeout.connect(self._step_anim)

    def set_state(self, playing: bool, muffled: bool) -> None:
        changed = (playing != self._playing) or (muffled != self._muffled)
        self._playing = playing
        self._muffled = muffled
        if playing and not self._anim_timer.isActive():
            self._anim_timer.start()
        elif not playing and self._anim_timer.isActive():
            self._anim_timer.stop()
        if changed:
            self.update()

    def _step_anim(self) -> None:
        self._tick += 0.26
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = float(self.width())
        h = float(self.height())
        cx, cy = w * 0.5, h * 0.5

        # Outer rounded-square album sleeve
        bg = QLinearGradient(0, 0, w, h)
        if self._muffled and self._playing:
            bg.setColorAt(0.0, QColor("#0F172A"))
            bg.setColorAt(1.0, QColor("#1E3A5F"))
            accent = QColor("#38BDF8")
        elif self._playing:
            bg.setColorAt(0.0, QColor("#0B2926"))
            bg.setColorAt(1.0, QColor("#0F4C5C"))
            accent = QColor("#14B8A6")
        else:
            dark = isDarkTheme()
            bg.setColorAt(0.0, QColor("#1E293B" if dark else "#E2E8F0"))
            bg.setColorAt(1.0, QColor("#0F172A" if dark else "#CBD5E1"))
            accent = QColor("#0E9F8B")

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(QRectF(1.0, 1.0, w - 2.0, h - 2.0), 18.0, 18.0)

        # Subtle radial glow when playing
        if self._playing:
            glow = QRadialGradient(cx, cy, w * 0.46)
            glow_c = QColor(accent)
            glow_c.setAlpha(55)
            glow_zero = QColor(accent)
            glow_zero.setAlpha(0)
            glow.setColorAt(0.0, glow_c)
            glow.setColorAt(1.0, glow_zero)
            p.setBrush(glow)
            p.drawEllipse(QRectF(4.0, 4.0, w - 8.0, h - 8.0))

        # Concentric vinyl grooves
        groove_col = QColor(255, 255, 255, 26) if (self._playing or isDarkTheme()) else QColor(15, 23, 42, 22)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for r_fac in (0.39, 0.31):
            p.setPen(QPen(groove_col, 1.1))
            r = w * r_fac
            p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))

        # Accent ring
        ring_col = QColor(accent)
        ring_col.setAlpha(200 if self._playing else 110)
        p.setPen(QPen(ring_col, 1.8))
        r_ring = w * 0.43
        p.drawEllipse(QRectF(cx - r_ring, cy - r_ring, r_ring * 2, r_ring * 2))

        if self._playing:
            # Draw 4 smooth animated equalizer bars in center
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#FFFFFF"))
            bar_w = 4.2
            gap = 3.8
            total_w = 4 * bar_w + 3 * gap
            start_x = cx - total_w * 0.5
            max_h = h * 0.34
            min_h = 6.0
            amps = (0.78, 1.0, 0.86, 0.68) if not self._muffled else (0.42, 0.55, 0.48, 0.36)
            phases = (0.0, 1.3, 2.5, 3.7)
            for i in range(4):
                wave = 0.5 + 0.5 * math.sin(self._tick + phases[i])
                bh = min_h + (max_h - min_h) * wave * amps[i]
                bx = start_x + i * (bar_w + gap)
                by = cy + max_h * 0.45 - bh
                p.drawRoundedRect(QRectF(bx, by, bar_w, bh), 2.0, 2.0)
        else:
            # Calm musical note glyph when idle
            note_col = QColor("#94A3B8") if isDarkTheme() else QColor("#475569")
            p.setPen(note_col)
            f = QFont("Segoe UI Symbol", 22, QFont.Weight.DemiBold)
            p.setFont(f)
            p.drawText(QRectF(0, -1, w, h), Qt.AlignmentFlag.AlignCenter, "♪")
