"""
General Settings Page:
- Light / Dark / Follow System appearance
- Window & Fullscreen capture engine selection
- Target process override (blank = auto Arknights.exe / emulators)
- Boss round rules (default 14, fast mode 9) & polling FPS
- Minimize to system tray on close
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    CardWidget,
    ComboBox,
    InfoBar,
    InfoBarPosition,
    LineEdit,
    ScrollArea,
    StrongBodyLabel,
    SubtitleLabel,
    SwitchButton,
)

from core.controller import AppController
from gui.widgets import CleanDoubleSpinBox as DoubleSpinBox, CleanSpinBox as SpinBox

THEME_OPTIONS = [("auto", "跟随系统"), ("light", "优雅浅色"), ("dark", "护眼深色")]
CAPTURE_OPTIONS = [
    ("auto", "自动选择（推荐：窗口与全屏均兼容）"),
    ("print_window", "PrintWindow（适合窗口化，半遮挡可用）"),
    ("mss", "MSS 屏幕捕获（适合全屏与多显示器）"),
]
FPS_OPTIONS = [(2.0, "省电 (2 FPS)"), (3.0, "均衡推荐 (3 FPS)"), (5.0, "高灵敏 (5 FPS)")]


class SettingsPage(ScrollArea):
    themeChanged = Signal(str)
    rulesChanged = Signal()

    def __init__(self, controller: AppController, parent=None) -> None:
        super().__init__(parent)
        self.ctrl = controller
        self.setObjectName("settingsPage")
        self.setWidgetResizable(True)
        self.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        container = QWidget()
        container.setStyleSheet("background: transparent;")
        self.setWidget(container)

        lay = QVBoxLayout(container)
        lay.setContentsMargins(28, 24, 28, 28)
        lay.setSpacing(16)

        lay.addWidget(SubtitleLabel("常规设置"))

        # Card 1: Appearance & Tray
        ui_card = CardWidget()
        u_lay = QVBoxLayout(ui_card)
        u_lay.setContentsMargins(22, 18, 22, 18)
        u_lay.setSpacing(14)
        u_lay.addWidget(StrongBodyLabel("外观与窗口行为"))

        r_theme = QHBoxLayout()
        r_theme.addWidget(BodyLabel("界面主题"))
        r_theme.addStretch(1)
        self.theme_combo = ComboBox()
        for _, label in THEME_OPTIONS:
            self.theme_combo.addItem(label)
        self.theme_combo.currentIndexChanged.connect(self._on_theme_changed)
        r_theme.addWidget(self.theme_combo)
        u_lay.addLayout(r_theme)

        r_tray = QHBoxLayout()
        t_col = QVBoxLayout()
        t_col.addWidget(BodyLabel("点击关闭按钮时最小化到系统托盘"))
        t_col.addWidget(CaptionLabel("在右下角托盘安静运行，右键托盘图标可随时退出程序。"))
        r_tray.addLayout(t_col, 1)
        self.tray_switch = SwitchButton()
        self.tray_switch.checkedChanged.connect(self._on_app_cfg_changed)
        r_tray.addWidget(self.tray_switch)
        u_lay.addLayout(r_tray)
        lay.addWidget(ui_card)

        # Card 2: Capture & Recognition
        cap_card = CardWidget()
        c_lay = QVBoxLayout(cap_card)
        c_lay.setContentsMargins(22, 18, 22, 18)
        c_lay.setSpacing(14)
        c_lay.addWidget(StrongBodyLabel("抓屏与识别引擎"))

        r_cap = QHBoxLayout()
        r_cap.addWidget(BodyLabel("抓屏方式"))
        r_cap.addStretch(1)
        self.cap_combo = ComboBox()
        self.cap_combo.setMinimumWidth(290)
        for _, label in CAPTURE_OPTIONS:
            self.cap_combo.addItem(label)
        self.cap_combo.currentIndexChanged.connect(self._on_app_cfg_changed)
        r_cap.addWidget(self.cap_combo)
        c_lay.addLayout(r_cap)

        r_fps = QHBoxLayout()
        r_fps.addWidget(BodyLabel("画面识别频率"))
        r_fps.addStretch(1)
        self.fps_combo = ComboBox()
        for _, label in FPS_OPTIONS:
            self.fps_combo.addItem(label)
        self.fps_combo.currentIndexChanged.connect(self._on_app_cfg_changed)
        r_fps.addWidget(self.fps_combo)
        c_lay.addLayout(r_fps)

        r_proc = QHBoxLayout()
        p_col = QVBoxLayout()
        p_col.addWidget(BodyLabel("手动指定进程名（可选）"))
        p_col.addWidget(CaptionLabel("留空则自动优先绑定 Arknights.exe，其次匹配 MuMu / 雷电等常见模拟器。"))
        r_proc.addLayout(p_col, 1)
        self.proc_edit = LineEdit()
        self.proc_edit.setFixedWidth(220)
        self.proc_edit.setPlaceholderText("例如 Arknights.exe")
        self.proc_edit.editingFinished.connect(self._on_app_cfg_changed)
        r_proc.addWidget(self.proc_edit)
        c_lay.addLayout(r_proc)
        lay.addWidget(cap_card)

        # Card 3: Match Rules (stored in Preset)
        rule_card = CardWidget()
        rl_lay = QVBoxLayout(rule_card)
        rl_lay.setContentsMargins(22, 18, 22, 18)
        rl_lay.setSpacing(14)
        rl_lay.addWidget(StrongBodyLabel("卫戍协议回合规则（随预设保存）"))

        r_boss = QHBoxLayout()
        r_boss.setSpacing(16)
        r_boss.addWidget(BodyLabel("常规/险境/绝境/终极 Boss 回合"))
        self.boss_default_spin = SpinBox()
        self.boss_default_spin.setRange(5, 30)
        self.boss_default_spin.valueChanged.connect(self._on_rules_changed)
        r_boss.addWidget(self.boss_default_spin)

        r_boss.addSpacing(12)
        r_boss.addWidget(BodyLabel("极速模拟 Boss 回合"))
        self.boss_fast_spin = SpinBox()
        self.boss_fast_spin.setRange(5, 20)
        self.boss_fast_spin.valueChanged.connect(self._on_rules_changed)
        r_boss.addWidget(self.boss_fast_spin)
        r_boss.addStretch(1)
        rl_lay.addLayout(r_boss)

        r_to = QHBoxLayout()
        r_to.addWidget(BodyLabel("无局内画面自动淡出超时 (秒)"))
        r_to.addStretch(1)
        self.timeout_spin = DoubleSpinBox()
        self.timeout_spin.setRange(10.0, 120.0)
        self.timeout_spin.setSingleStep(5.0)
        self.timeout_spin.setDecimals(0)
        self.timeout_spin.valueChanged.connect(self._on_rules_changed)
        r_to.addWidget(self.timeout_spin)
        rl_lay.addLayout(r_to)
        lay.addWidget(rule_card)

        lay.addStretch(1)
        self.load_all()

    def load_all(self) -> None:
        uc = self.ctrl.user_config
        rules = self.ctrl.preset.rules
        for w in (
            self.theme_combo,
            self.tray_switch,
            self.cap_combo,
            self.fps_combo,
            self.proc_edit,
            self.boss_default_spin,
            self.boss_fast_spin,
            self.timeout_spin,
        ):
            w.blockSignals(True)

        t_keys = [k for k, _ in THEME_OPTIONS]
        self.theme_combo.setCurrentIndex(t_keys.index(uc.theme) if uc.theme in t_keys else 0)
        self.tray_switch.setChecked(bool(uc.minimize_to_tray))

        c_keys = [k for k, _ in CAPTURE_OPTIONS]
        self.cap_combo.setCurrentIndex(c_keys.index(uc.capture_mode) if uc.capture_mode in c_keys else 0)

        fps_idx = min(range(len(FPS_OPTIONS)), key=lambda i: abs(FPS_OPTIONS[i][0] - uc.fps))
        self.fps_combo.setCurrentIndex(fps_idx)
        self.proc_edit.setText(uc.target_process or "")

        self.boss_default_spin.setValue(int(rules.boss_round_default))
        self.boss_fast_spin.setValue(int(rules.boss_round_fast))
        self.timeout_spin.setValue(float(rules.unknown_timeout_sec))

        for w in (
            self.theme_combo,
            self.tray_switch,
            self.cap_combo,
            self.fps_combo,
            self.proc_edit,
            self.boss_default_spin,
            self.boss_fast_spin,
            self.timeout_spin,
        ):
            w.blockSignals(False)

    def _on_theme_changed(self, idx: int) -> None:
        if 0 <= idx < len(THEME_OPTIONS):
            mode = THEME_OPTIONS[idx][0]
            self.ctrl.user_config.theme = mode
            self.ctrl.save_user_config()
            self.themeChanged.emit(mode)

    def _on_app_cfg_changed(self, *_args) -> None:
        uc = self.ctrl.user_config
        uc.minimize_to_tray = self.tray_switch.isChecked()
        uc.capture_mode = CAPTURE_OPTIONS[self.cap_combo.currentIndex()][0]
        uc.fps = FPS_OPTIONS[self.fps_combo.currentIndex()][0]
        uc.target_process = self.proc_edit.text().strip()
        self.ctrl.save_user_config()

    def _on_rules_changed(self, *_args) -> None:
        r = self.ctrl.preset.rules
        r.boss_round_default = int(self.boss_default_spin.value())
        r.boss_round_fast = int(self.boss_fast_spin.value())
        r.unknown_timeout_sec = float(self.timeout_spin.value())
        self.ctrl.sm.update_preset(self.ctrl.preset)
        self.rulesChanged.emit()
