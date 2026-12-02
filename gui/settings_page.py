"""
General Settings Page:
Clean Windows 11 Settings-style layout with centered max-width column and 1px section dividers:
- Appearance & System Tray behavior
- Screen capture engine, polling FPS, and optional process filter
- Match timeout & Boss round rules
"""
from __future__ import annotations

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QVBoxLayout
from qfluentwidgets import (
    CaptionLabel,
    CardWidget,
    ComboBox,
    FluentIcon,
    InfoBar,
    InfoBarPosition,
    LineEdit,
    PushButton,
    ScrollArea,
    StrongBodyLabel,
    SubtitleLabel,
    SwitchButton,
    isDarkTheme,
    qconfig,
)

from core.controller import AppController
from gui.widgets import (
    CardDivider,
    CleanDoubleSpinBox as DoubleSpinBox,
    CleanSpinBox as SpinBox,
    SettingRow,
    make_centered_scroll_body,
)

THEME_OPTIONS = [("auto", "跟随系统"), ("light", "优雅浅色"), ("dark", "深邃暗色")]
CAPTURE_OPTIONS = [
    ("auto", "自动选择（推荐：窗口与全屏均兼容）"),
    ("print_window", "PrintWindow（适合窗口化后台抓取）"),
    ("mss", "MSS 屏幕捕获（仅前台全屏抓取）"),
]
FPS_OPTIONS = [(2.0, "省电 (2 FPS)"), (3.0, "均衡推荐 (3 FPS)"), (5.0, "高灵敏 (5 FPS)")]


class SettingsPage(ScrollArea):
    themeChanged = Signal(str)
    rulesChanged = Signal()

    def __init__(self, controller: AppController, parent=None) -> None:
        super().__init__(parent)
        self.ctrl = controller
        self.setObjectName("settingsPage")

        lay = make_centered_scroll_body(self, max_width=900, margins=(32, 22, 32, 28), spacing=16)

        hdr = QVBoxLayout()
        hdr.setSpacing(2)
        hdr.addWidget(SubtitleLabel("常规设置"))
        self.hdr_sub = CaptionLabel("应用外观、窗口抓屏策略与无画面自动待机规则。")
        hdr.addWidget(self.hdr_sub)
        lay.addLayout(hdr)

        # Card 1: Appearance & Tray
        ui_card = CardWidget()
        u_lay = QVBoxLayout(ui_card)
        u_lay.setContentsMargins(22, 18, 22, 18)
        u_lay.setSpacing(12)
        u_lay.addWidget(StrongBodyLabel("外观与窗口行为"))

        r_theme = SettingRow("界面主题", "切换浅色、暗色或自动跟随 Windows 系统配色")
        self.theme_combo = ComboBox()
        self.theme_combo.setMinimumWidth(160)
        for _, label in THEME_OPTIONS:
            self.theme_combo.addItem(label)
        self.theme_combo.currentIndexChanged.connect(self._on_theme_changed)
        r_theme.add_control(self.theme_combo)
        u_lay.addWidget(r_theme)

        u_lay.addWidget(CardDivider())

        r_tray = SettingRow(
            "点击关闭按钮时最小化到系统托盘",
            "在右下角托盘安静运行，右键托盘图标可随时彻底退出程序",
        )
        self.tray_switch = SwitchButton()
        self.tray_switch.setOnText("")
        self.tray_switch.setOffText("")
        self.tray_switch.checkedChanged.connect(self._on_app_cfg_changed)
        r_tray.add_control(self.tray_switch)
        u_lay.addWidget(r_tray)
        lay.addWidget(ui_card)

        # Card 2: Capture & Recognition
        cap_card = CardWidget()
        c_lay = QVBoxLayout(cap_card)
        c_lay.setContentsMargins(22, 18, 22, 18)
        c_lay.setSpacing(12)
        c_lay.addWidget(StrongBodyLabel("抓屏与识别引擎"))

        r_cap = SettingRow("抓屏方式", "自动模式兼容窗口与全屏，切后台遮挡时自动防误判")
        self.cap_combo = ComboBox()
        self.cap_combo.setMinimumWidth(285)
        for _, label in CAPTURE_OPTIONS:
            self.cap_combo.addItem(label)
        self.cap_combo.currentIndexChanged.connect(self._on_app_cfg_changed)
        r_cap.add_control(self.cap_combo)
        c_lay.addWidget(r_cap)

        c_lay.addWidget(CardDivider())

        r_fps = SettingRow("画面识别频率", "纯 NumPy 零 OCR 模板引擎极低占用，推荐保持 3 FPS")
        self.fps_combo = ComboBox()
        self.fps_combo.setMinimumWidth(180)
        for _, label in FPS_OPTIONS:
            self.fps_combo.addItem(label)
        self.fps_combo.currentIndexChanged.connect(self._on_app_cfg_changed)
        r_fps.add_control(self.fps_combo)
        c_lay.addWidget(r_fps)

        c_lay.addWidget(CardDivider())

        r_proc = SettingRow(
            "手动指定进程名（可选）",
            "留空将自动优先绑定官方 PC 端 Arknights.exe，其次匹配 MuMu / 雷电等模拟器",
        )
        self.proc_edit = LineEdit()
        self.proc_edit.setFixedWidth(220)
        self.proc_edit.setPlaceholderText("例如 Arknights.exe")
        self.proc_edit.editingFinished.connect(self._on_app_cfg_changed)
        r_proc.add_control(self.proc_edit)
        c_lay.addWidget(r_proc)
        lay.addWidget(cap_card)

        # Card 3: Match Rules (stored in Preset)
        rule_card = CardWidget()
        rl_lay = QVBoxLayout(rule_card)
        rl_lay.setContentsMargins(22, 18, 22, 18)
        rl_lay.setSpacing(12)
        rl_lay.addWidget(StrongBodyLabel("对局超时与回合规则（随预设保存）"))

        r_to = SettingRow(
            "无局内画面自动淡出超时",
            "离开局内界面超过此时长后自动淡出停播（最小化窗口 10 秒自动待机）",
        )
        self.timeout_spin = DoubleSpinBox()
        self.timeout_spin.setFixedWidth(116)
        self.timeout_spin.setRange(10.0, 120.0)
        self.timeout_spin.setSingleStep(5.0)
        self.timeout_spin.setDecimals(0)
        self.timeout_spin.setSuffix(" 秒")
        self.timeout_spin.valueChanged.connect(self._on_rules_changed)
        r_to.add_control(self.timeout_spin)
        rl_lay.addWidget(r_to)

        rl_lay.addWidget(CardDivider())

        r_boss1 = SettingRow("常规 / 险境 / 绝境 / 终极 Boss 回合", "识别到顶栏对应回合数字时切入 Boss 准备与决战")
        self.boss_default_spin = SpinBox()
        self.boss_default_spin.setFixedWidth(116)
        self.boss_default_spin.setRange(5, 30)
        self.boss_default_spin.setPrefix("第 ")
        self.boss_default_spin.setSuffix(" 回合")
        self.boss_default_spin.valueChanged.connect(self._on_rules_changed)
        r_boss1.add_control(self.boss_default_spin)
        rl_lay.addWidget(r_boss1)

        rl_lay.addWidget(CardDivider())

        r_boss2 = SettingRow("极速模拟 Boss 回合", "检测到左上角「极速模拟」标识时采用的领袖回合阈值")
        self.boss_fast_spin = SpinBox()
        self.boss_fast_spin.setFixedWidth(116)
        self.boss_fast_spin.setRange(5, 20)
        self.boss_fast_spin.setPrefix("第 ")
        self.boss_fast_spin.setSuffix(" 回合")
        self.boss_fast_spin.valueChanged.connect(self._on_rules_changed)
        r_boss2.add_control(self.boss_fast_spin)
        rl_lay.addWidget(r_boss2)

        lay.addWidget(rule_card)

        # Card 4: About PRTS.FM
        about_card = CardWidget()
        ab_lay = QVBoxLayout(about_card)
        ab_lay.setContentsMargins(22, 18, 22, 18)
        ab_lay.setSpacing(12)
        ab_lay.addWidget(StrongBodyLabel("关于 PRTS.FM"))

        r_ver = SettingRow(
            "PRTS.FM · 明日方舟「卫戍协议」动态 BGM 电台",
            "纯视觉零注入识别 · 实时低通下潜与无损切片音频引擎",
        )
        ver_lbl = CaptionLabel("v1.1.1")
        ver_lbl.setStyleSheet(
            "background: rgba(14, 159, 139, 0.14); color: #0E9F8B; "
            "border-radius: 6px; padding: 3px 10px; font-weight: 600;"
        )
        r_ver.add_control(ver_lbl)
        ab_lay.addWidget(r_ver)

        ab_lay.addWidget(CardDivider())

        r_bili = SettingRow("作者 B 站账号", "Bilibili：@Zoean_（欢迎关注反馈与分享歌单预设）")
        btn_copy_bili = PushButton(FluentIcon.COPY, "复制 @Zoean_")
        btn_copy_bili.setFixedHeight(32)
        btn_copy_bili.clicked.connect(self._copy_bilibili_id)
        btn_open_bili = PushButton(FluentIcon.LINK, "前往 B 站")
        btn_open_bili.setFixedHeight(32)
        btn_open_bili.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl("https://search.bilibili.com/upuser?keyword=Zoean_"))
        )
        r_bili.add_control(btn_copy_bili)
        r_bili.add_control(btn_open_bili)
        ab_lay.addWidget(r_bili)

        ab_lay.addWidget(CardDivider())

        r_gh = SettingRow("GitHub 开源仓库", "https://github.com/Zoean-z/PRTS.FM")
        gh_icon = getattr(FluentIcon, "GITHUB", FluentIcon.LINK)
        btn_open_gh = PushButton(gh_icon, "打开 GitHub")
        btn_open_gh.setFixedHeight(32)
        btn_open_gh.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl("https://github.com/Zoean-z/PRTS.FM"))
        )
        r_gh.add_control(btn_open_gh)
        ab_lay.addWidget(r_gh)

        lay.addWidget(about_card)
        lay.addStretch(1)

        self._apply_muted_colors()
        qconfig.themeChanged.connect(self._apply_muted_colors)
        self.load_all()

    def _apply_muted_colors(self, *_args) -> None:
        self.hdr_sub.setStyleSheet("color: #94A3B8;" if isDarkTheme() else "color: #64748B;")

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

    def _copy_bilibili_id(self) -> None:
        QApplication.clipboard().setText("@Zoean_")
        InfoBar.success(
            "已复制账号",
            "已复制 @Zoean_ 到剪贴板",
            position=InfoBarPosition.TOP_RIGHT,
            duration=2000,
            parent=self.window(),
        )

    def _on_rules_changed(self, *_args) -> None:
        r = self.ctrl.preset.rules
        r.boss_round_default = int(self.boss_default_spin.value())
        r.boss_round_fast = int(self.boss_fast_spin.value())
        r.unknown_timeout_sec = float(self.timeout_spin.value())
        self.ctrl.sm.update_preset(self.ctrl.preset)
        self.rulesChanged.emit()
