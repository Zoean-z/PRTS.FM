"""
Stronghold Protocol Dynamic BGM Manager - Native Windows Desktop Application
Built with PySide6 + PySide6-Fluent-Widgets (100% Native GUI, Zero WebView/Browser).
"""
from __future__ import annotations

import os
import sys
import traceback


def _resolve_base_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def _install_crash_logger() -> None:
    def _hook(exc_type, exc_val, exc_tb):
        try:
            log_path = os.path.join(_resolve_base_dir(), "crash_report.log")
            with open(log_path, "w", encoding="utf-8") as f:
                f.write("".join(traceback.format_exception(exc_type, exc_val, exc_tb)))
        except Exception:
            pass
        if "--self-test" in sys.argv:
            os._exit(1)
        sys.__excepthook__(exc_type, exc_val, exc_tb)

    sys.excepthook = _hook


_install_crash_logger()

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QWidget
from qfluentwidgets import (
    FluentIcon,
    FluentWindow,
    NavigationItemPosition,
    Theme,
    ToolTip,
    ToolTipPosition,
    isDarkTheme,
    setTheme,
    setThemeColor,
)

from core.capture import enable_dpi_awareness
from core.controller import AppController
from gui.audio_fx_page import AudioFxPage
from gui.guide_dialog import GuideDialog
from gui.home_page import HomePage
from gui.presets_page import PresetsPage
from gui.settings_page import SettingsPage


def _create_app_icon() -> QIcon:
    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)

    grad = QLinearGradient(0, 0, 64, 64)
    grad.setColorAt(0.0, QColor("#0E9F8B"))
    grad.setColorAt(1.0, QColor("#2563EB"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(grad)
    p.drawRoundedRect(2, 2, 60, 60, 16, 16)

    p.setPen(QColor("#FFFFFF"))
    font = QFont("Segoe UI Symbol", 30, QFont.Weight.Bold)
    p.setFont(font)
    p.drawText(pix.rect(), Qt.AlignmentFlag.AlignCenter, "♪")
    p.end()
    return QIcon(pix)


class _GlobalFluentToolTipFilter(QObject):
    """
    Replaces Qt 6.12's native QToolTip (which renders as a black box on Win11 frameless/Mica
    windows) with qfluentwidgets' native Fluent ToolTip across the entire application.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._tip: ToolTip | None = None
        self._owner: QWidget | None = None

    def _hide(self) -> None:
        if self._tip is not None:
            try:
                self._tip.hide()
            except Exception:
                pass
        self._owner = None

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        etype = event.type()
        if etype == QEvent.Type.ToolTip:
            if isinstance(obj, QWidget) and obj.toolTip() and obj.isEnabled():
                win = obj.window()
                if self._tip is None or self._tip.parent() is not win:
                    if self._tip is not None:
                        self._tip.deleteLater()
                    self._tip = ToolTip(obj.toolTip(), win)
                    self._tip.setDuration(4000)
                else:
                    self._tip.setText(obj.toolTip())
                self._owner = obj
                self._tip.adjustPos(obj, ToolTipPosition.TOP)
                self._tip.show()
            return True  # Always block broken native Win11 QToolTip black box

        if obj is self._owner and etype in (
            QEvent.Type.Leave,
            QEvent.Type.MouseButtonPress,
            QEvent.Type.Hide,
            QEvent.Type.Destroy,
        ):
            self._hide()

        return False


def _apply_theme(mode: str) -> None:
    if mode == "light":
        setTheme(Theme.LIGHT)
    elif mode == "dark":
        setTheme(Theme.DARK)
    else:
        setTheme(Theme.AUTO)


class MainWindow(FluentWindow):
    def __init__(self, controller: AppController) -> None:
        super().__init__()
        self.ctrl = controller
        self._force_quit = False

        self.setWindowTitle("卫戍协议 · 动态 BGM 管理器")
        self.setWindowIcon(_create_app_icon())
        self.resize(1120, 720)
        self.setMinimumSize(940, 620)

        # Build 4 clean pages
        self.home_page = HomePage(self.ctrl, self)
        self.presets_page = PresetsPage(self.ctrl, self)
        self.audio_fx_page = AudioFxPage(self.ctrl, self)
        self.settings_page = SettingsPage(self.ctrl, self)

        # Connect cross-page sync signals
        self.presets_page.presetChanged.connect(self._on_preset_changed)
        self.home_page.presetSwitched.connect(self._on_preset_changed)
        self.home_page.requestOpenPresets.connect(lambda: self.switchTo(self.presets_page))
        self.audio_fx_page.fxChanged.connect(self._on_fx_or_rules_changed)
        self.home_page.presetDirtyChanged.connect(self._sync_save_buttons)
        self.settings_page.rulesChanged.connect(self._sync_save_buttons)
        self.settings_page.themeChanged.connect(self._on_theme_changed)
        self._sync_save_buttons()

        # Left navigation rail (minimal items + quick Onboarding Guide shortcut)
        self.addSubInterface(self.home_page, FluentIcon.MUSIC, "正在播放")
        self.addSubInterface(self.presets_page, FluentIcon.LIBRARY, "预设与曲库")
        self.addSubInterface(self.audio_fx_page, FluentIcon.MIX_VOLUMES, "听感与过渡")
        self.navigationInterface.addItem(
            routeKey="onboardingGuide",
            icon=FluentIcon.HELP,
            text="新手向导",
            onClick=self.open_guide_dialog,
            selectable=False,
            position=NavigationItemPosition.BOTTOM,
        )
        self.addSubInterface(
            self.settings_page,
            FluentIcon.SETTING,
            "常规设置",
            position=NavigationItemPosition.BOTTOM,
        )

        self.navigationInterface.setExpandWidth(185)
        self._setup_tray()

        # First-run onboarding guide (or missing-tracks prompt if already onboarded)
        if not self.ctrl.user_config.onboarding_done:
            QTimer.singleShot(450, self._show_first_run_guide)
        elif self.ctrl.match_report.missing_files:
            QTimer.singleShot(500, lambda: self.presets_page._show_missing_prompt_if_needed(self.ctrl.match_report))

    def _show_first_run_guide(self) -> None:
        self.open_guide_dialog()
        if self.ctrl.match_report.missing_files:
            self.presets_page._show_missing_prompt_if_needed(self.ctrl.match_report)

    def open_guide_dialog(self) -> None:
        mdir = self.ctrl.user_config.music_dir or os.path.join(self.ctrl.base_dir, "audio")
        dlg = GuideDialog(
            music_dir=mdir,
            dont_show_again_checked=True,
            on_open_audio_dir=self.presets_page._open_music_dir,
            parent=self,
        )
        dlg.exec()
        if dlg.dont_show_again and not self.ctrl.user_config.onboarding_done:
            self.ctrl.user_config.onboarding_done = True
            self.ctrl.save_user_config()

    def _sync_save_buttons(self) -> None:
        self.presets_page.sync_save_button()
        self.audio_fx_page.sync_save_button()

    def _on_fx_or_rules_changed(self) -> None:
        self.home_page.refresh_summary()
        self._sync_save_buttons()

    def _on_preset_changed(self) -> None:
        self.home_page.refresh_summary()
        self.presets_page.reload_all(notify_missing=False)
        self.audio_fx_page.load_from_preset()
        self.settings_page.load_all()
        self._sync_save_buttons()

    def _on_theme_changed(self, mode: str) -> None:
        _apply_theme(mode)
        try:
            self._onThemeChangedFinished()
        except Exception:
            pass
        self.home_page._on_theme_updated()
        self.presets_page.refresh_theme()

    def _setup_tray(self) -> None:
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setToolTip("卫戍协议 · 动态 BGM 管理器")

        menu = QMenu(self)
        act_show = QAction("显示主界面", self)
        act_show.triggered.connect(self._restore_from_tray)
        self.act_tray_toggle = QAction("开始 / 停止监听", self)
        self.act_tray_toggle.triggered.connect(self.home_page._toggle_monitoring)
        act_quit = QAction("彻底退出", self)
        act_quit.triggered.connect(self._quit_completely)

        menu.addAction(act_show)
        menu.addAction(self.act_tray_toggle)
        menu.addSeparator()
        menu.addAction(act_quit)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self._restore_from_tray()

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.activateWindow()
        self.raise_()

    def _quit_completely(self) -> None:
        self._force_quit = True
        self.tray.hide()
        self.ctrl.shutdown()
        QApplication.instance().quit()

    def closeEvent(self, event) -> None:
        if not self._force_quit and self.ctrl.user_config.minimize_to_tray and self.tray.isVisible():
            event.ignore()
            self.hide()
            self.tray.showMessage(
                "卫戍协议 · 动态 BGM 管理器",
                "已最小化到右下角系统托盘，右键托盘图标可彻底退出。",
                QSystemTrayIcon.MessageIcon.Information,
                2200,
            )
            return
        self.tray.hide()
        self.ctrl.shutdown()
        super().closeEvent(event)


def main() -> int:
    enable_dpi_awareness()
    base_dir = _resolve_base_dir()

    app = QApplication(sys.argv)
    app.setApplicationName("StrongholdBGM")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setQuitOnLastWindowClosed(False)
    tooltip_filter = _GlobalFluentToolTipFilter(app)
    app.installEventFilter(tooltip_filter)

    ctrl = AppController(base_dir)
    setThemeColor("#0E9F8B")
    _apply_theme(ctrl.user_config.theme)

    win = MainWindow(ctrl)
    if "--self-test" in sys.argv:
        idx = sys.argv.index("--self-test")
        out_file = sys.argv[idx + 1] if idx + 1 < len(sys.argv) else os.path.join(base_dir, ".self_test_ok")
        win.show()
        app.processEvents()
        ctrl._ensure_recognizer()
        with open(out_file, "w", encoding="utf-8") as f:
            f.write("SELF_TEST_OK")
        ctrl.shutdown()
        win.close()
        return 0

    win.show()

    rc = app.exec()
    ctrl.shutdown()
    return rc


if __name__ == "__main__":
    sys.exit(main())
