"""
Qt 6.12-compatible Fluent-styled numeric input widgets.

Why this exists:
PySide6 6.12 + qfluentwidgets 1.11.3 has a layout bug in qfluentwidgets.SpinBox / DoubleSpinBox
where the internal QLineEdit collapses to 1px width (hiding all numbers and breaking input).
These clean native QSpinBox / QDoubleSpinBox subclasses render crisply in Light & Dark themes
with reliable keyboard input, mouse-wheel, and working up/down step buttons.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractSpinBox, QDoubleSpinBox, QSpinBox
from qfluentwidgets import isDarkTheme, qconfig


def _spin_qss(dark: bool) -> str:
    if dark:
        return """
        QSpinBox, QDoubleSpinBox {
            background-color: rgba(255, 255, 255, 0.06);
            color: #F1F5F9;
            border: 1px solid rgba(255, 255, 255, 0.14);
            border-bottom: 1px solid rgba(255, 255, 255, 0.28);
            border-radius: 6px;
            padding: 4px 8px;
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
            width: 24px;
            border-left: 1px solid rgba(255, 255, 255, 0.10);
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
        border: 1px solid rgba(15, 23, 42, 0.14);
        border-bottom: 1px solid rgba(15, 23, 42, 0.28);
        border-radius: 6px;
        padding: 4px 8px;
        font-size: 13px;
        selection-background-color: #0E9F8B;
        selection-color: #FFFFFF;
    }
    QSpinBox:hover, QDoubleSpinBox:hover {
        background-color: #F8FAFC;
        border: 1px solid rgba(15, 23, 42, 0.24);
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
        width: 24px;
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


class CleanDoubleSpinBox(QDoubleSpinBox):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedHeight(33)
        self.setMinimumWidth(96)
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.UpDownArrows)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._apply_theme()
        qconfig.themeChanged.connect(self._apply_theme)

    def _apply_theme(self, *_args) -> None:
        self.setStyleSheet(_spin_qss(isDarkTheme()))


class CleanSpinBox(QSpinBox):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedHeight(33)
        self.setMinimumWidth(96)
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.UpDownArrows)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._apply_theme()
        qconfig.themeChanged.connect(self._apply_theme)

    def _apply_theme(self, *_args) -> None:
        self.setStyleSheet(_spin_qss(isDarkTheme()))
