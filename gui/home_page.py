"""
Home / Now Playing Page (现代桌面音乐播放器 + 战术阶段面板):
- Top Control Bar: Live game connection badge, inline Quick Preset Switcher, readiness pill, Start/Stop CTA
- Hero Player Stage: Custom-painted animated vinyl/equalizer disc, clear track hierarchy, progress bar,
  and proper desktop-player transport + compact right-aligned volume deck
- Interactive 6-Stage Match Stepper: Click any node for instant manual override + 1-click idle reset
- Subtle Integrated Diagnostics Bar: Collapsed by default for zero visual clutter
"""
from __future__ import annotations

import os
from typing import Dict, List

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    CardWidget,
    ComboBox,
    ElevatedCardWidget,
    FluentIcon,
    InfoBar,
    InfoBarPosition,
    PlainTextEdit,
    PrimaryPushButton,
    PushButton,
    ScrollArea,
    Slider,
    StrongBodyLabel,
    TitleLabel,
    ToolButton,
    isDarkTheme,
    qconfig,
)

from core.controller import AppController
from core.presets import PHASE_LABELS
from gui.trimmer_dialog import fmt_mmss
from gui.widgets import CardDivider, NowPlayingDiscWidget, make_centered_scroll_body

TIMELINE_NODES = [
    ("bp", "1 · BP 选人", ("bp",)),
    ("prep", "2 · 常规准备", ("prep",)),
    ("battle", "3 · 常规战斗", ("battle",)),
    ("boss", "4 · Boss 决战", ("boss_prep", "boss_battle")),
    ("hidden", "5 · 隐藏 Boss", ("hidden_prep", "hidden_battle")),
    ("victory", "6 · 模拟完成", ("victory",)),
]

PLAY_MODE_SHORT = {
    "fixed_restart": "固定重播",
    "resume_sequential": "断点续播",
    "random_restart": "随机重播",
}


class HomePage(ScrollArea):
    requestOpenPresets = Signal()
    presetDirtyChanged = Signal()
    presetSwitched = Signal()

    def __init__(self, controller: AppController, parent=None) -> None:
        super().__init__(parent)
        self.ctrl = controller
        self.setObjectName("homePage")
        self._preset_paths: List[str] = []
        self._raw_track_title: str = "等待进入卫戍协议..."

        layout = make_centered_scroll_body(self, max_width=940, margins=(32, 22, 32, 24), spacing=16)

        # ==================================================================
        # 1. Top Control & Quick-Preset Bar
        # ==================================================================
        top_card = CardWidget()
        top_lay = QHBoxLayout(top_card)
        top_lay.setContentsMargins(20, 14, 20, 14)
        top_lay.setSpacing(14)

        # Left: Connection status dot + status text
        status_col = QVBoxLayout()
        status_col.setSpacing(3)
        status_row = QHBoxLayout()
        status_row.setSpacing(8)
        self.status_dot = QLabel("●")
        self.status_dot.setFixedWidth(14)
        self.bind_status = StrongBodyLabel("未开启监听")
        status_row.addWidget(self.status_dot)
        status_row.addWidget(self.bind_status)
        status_row.addStretch(1)

        self.bind_sub = CaptionLabel("推荐在游戏设置中将「音乐」调为 0，保留音效与语音")
        status_col.addLayout(status_row)
        status_col.addWidget(self.bind_sub)
        top_lay.addLayout(status_col, 1)

        # Right: Quick Preset Switcher + Readiness Pill + Primary Start/Stop CTA
        self.quick_preset_combo = ComboBox()
        self.quick_preset_combo.setMinimumWidth(195)
        self.quick_preset_combo.setToolTip("快速切换音乐预设")
        self.quick_preset_combo.currentIndexChanged.connect(self._on_quick_preset_changed)
        top_lay.addWidget(self.quick_preset_combo)

        self.match_pill = QPushButton("")
        self.match_pill.setFixedHeight(30)
        self.match_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.match_pill.setToolTip("点击前往「预设与曲库」查看曲目详情")
        self.match_pill.clicked.connect(self.requestOpenPresets.emit)
        top_lay.addWidget(self.match_pill)

        self.toggle_btn = PrimaryPushButton(FluentIcon.PLAY, "开始监听")
        self.toggle_btn.setFixedSize(134, 38)
        self.toggle_btn.clicked.connect(self._toggle_monitoring)
        top_lay.addWidget(self.toggle_btn)

        layout.addWidget(top_card)

        # ==================================================================
        # 2. Hero "Now Playing" Music Player Stage
        # ==================================================================
        player_card = ElevatedCardWidget()
        pl_lay = QVBoxLayout(player_card)
        pl_lay.setContentsMargins(24, 22, 24, 18)
        pl_lay.setSpacing(16)

        # Upper deck: Disc Artwork + Track Metadata
        upper = QHBoxLayout()
        upper.setSpacing(20)

        self.disc_widget = NowPlayingDiscWidget(size=86)
        upper.addWidget(self.disc_widget)

        meta_col = QVBoxLayout()
        meta_col.setSpacing(5)
        meta_col.setAlignment(Qt.AlignmentFlag.AlignVCenter)

        # Eyebrow badges row
        badges_row = QHBoxLayout()
        badges_row.setSpacing(8)
        self.phase_pill = QLabel("待机中")
        self.phase_pill.setFixedHeight(22)
        self.lpf_pill = QLabel("低通下潜中")
        self.lpf_pill.setFixedHeight(22)
        self.lpf_pill.setVisible(False)
        self.lpf_pill.setStyleSheet(
            "QLabel { background: rgba(56, 189, 248, 0.16); color: #0284C7; "
            "border: 1px solid rgba(56, 189, 248, 0.40); border-radius: 6px; "
            "padding: 0 8px; font-size: 11px; font-weight: 600; }"
        )
        badges_row.addWidget(self.phase_pill)
        badges_row.addWidget(self.lpf_pill)
        badges_row.addStretch(1)
        meta_col.addLayout(badges_row)

        self.track_label = TitleLabel("等待进入卫戍协议...")
        self.track_label.setMinimumWidth(200)
        self.phase_sublabel = CaptionLabel("点击右上角「开始监听」，进入选人 / 准备 / 战斗后自动衔接播放")
        meta_col.addWidget(self.track_label)
        meta_col.addWidget(self.phase_sublabel)
        upper.addLayout(meta_col, 1)
        pl_lay.addLayout(upper)

        # Middle deck: Sleek Progress Bar
        prog_row = QHBoxLayout()
        prog_row.setSpacing(12)
        self.pos_lbl = CaptionLabel("00:00.0")
        self.pos_lbl.setFixedWidth(48)
        self.dur_lbl = CaptionLabel("00:00.0")
        self.dur_lbl.setFixedWidth(48)
        self.dur_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.prog_bar = QProgressBar()
        self.prog_bar.setRange(0, 1000)
        self.prog_bar.setValue(0)
        self.prog_bar.setTextVisible(False)
        self.prog_bar.setFixedHeight(6)
        prog_row.addWidget(self.pos_lbl)
        prog_row.addWidget(self.prog_bar, 1)
        prog_row.addWidget(self.dur_lbl)
        pl_lay.addLayout(prog_row)

        pl_lay.addWidget(CardDivider())

        # Lower deck: Transport Actions (left) + Compact Volume Bar (right)
        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(10)

        self.next_btn = PushButton(FluentIcon.RIGHT_ARROW, "切下一首")
        self.next_btn.setFixedHeight(32)
        self.next_btn.setToolTip("在当前阶段歌单中顺切下一首")
        self.next_btn.clicked.connect(self._skip_next)

        self.lpf_test_btn = PushButton("低通下潜试听")
        self.lpf_test_btn.setFixedHeight(32)
        self.lpf_test_btn.setToolTip("临时开关低通滤波，直观感受悬赏/补给弹窗时的柔和下潜效果")
        self.lpf_test_btn.clicked.connect(self._toggle_manual_lpf)

        ctrl_row.addWidget(self.next_btn)
        ctrl_row.addWidget(self.lpf_test_btn)
        ctrl_row.addStretch(1)

        # Compact right-aligned speaker + slider (classic desktop music player ergonomics)
        self.mute_btn = ToolButton(FluentIcon.VOLUME)
        self.mute_btn.setFixedSize(32, 32)
        self.mute_btn.setToolTip("静音 / 取消静音")
        self.mute_btn.clicked.connect(self._toggle_mute)

        self.vol_slider = Slider(Qt.Orientation.Horizontal)
        self.vol_slider.setFixedWidth(150)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setValue(int(round(self.ctrl.preset.audio_fx.master_volume * 100)))
        self.vol_slider.valueChanged.connect(self._on_volume_changed)

        self.vol_val = CaptionLabel(f"{self.vol_slider.value()}%")
        self.vol_val.setFixedWidth(36)
        self.vol_val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        ctrl_row.addWidget(self.mute_btn)
        ctrl_row.addWidget(self.vol_slider)
        ctrl_row.addWidget(self.vol_val)
        pl_lay.addLayout(ctrl_row)

        layout.addWidget(player_card)

        # ==================================================================
        # 3. Match Stage Stepper Card
        # ==================================================================
        tl_card = CardWidget()
        tl_lay = QVBoxLayout(tl_card)
        tl_lay.setContentsMargins(22, 16, 22, 18)
        tl_lay.setSpacing(12)

        tl_top = QHBoxLayout()
        tl_top.setSpacing(8)
        tl_top.addWidget(StrongBodyLabel("卫戍协议 · 阶段流转"))
        self.tl_hint = CaptionLabel("点击任意阶段可手动切换纠偏")
        tl_top.addWidget(self.tl_hint)
        tl_top.addStretch(1)

        self.round_badge = QLabel("当前回合：-")
        self.round_badge.setFixedHeight(24)
        tl_top.addWidget(self.round_badge)

        self.reset_state_btn = ToolButton(FluentIcon.SYNC)
        self.reset_state_btn.setFixedSize(28, 28)
        self.reset_state_btn.setToolTip("手动重置回待机状态（清空锁定并停止当前播放）")
        self.reset_state_btn.clicked.connect(self._reset_to_idle)
        tl_top.addWidget(self.reset_state_btn)
        tl_lay.addLayout(tl_top)

        nodes_row = QHBoxLayout()
        nodes_row.setSpacing(6)
        self._node_buttons: Dict[str, QPushButton] = {}
        for i, (nid, label, phases) in enumerate(TIMELINE_NODES):
            pill = QPushButton(label)
            pill.setFixedHeight(36)
            pill.setCursor(Qt.CursorShape.PointingHandCursor)
            pill.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            tip = (
                f"点击手动切换到「{label[4:]}」（再次点击在准备/战斗间切换）"
                if len(phases) > 1
                else f"点击手动切换到「{label[4:]}」"
            )
            pill.setToolTip(tip)
            pill.clicked.connect(lambda _=False, n=nid, ps=phases: self._on_timeline_pill_clicked(n, ps))
            self._node_buttons[nid] = pill
            nodes_row.addWidget(pill, 1)
            if i < len(TIMELINE_NODES) - 1:
                arr = CaptionLabel("›")
                arr.setAlignment(Qt.AlignmentFlag.AlignCenter)
                nodes_row.addWidget(arr)
        tl_lay.addLayout(nodes_row)
        layout.addWidget(tl_card)

        # ==================================================================
        # 4. Subtle Footer Diagnostics Bar & Collapsible Drawer
        # ==================================================================
        diag_bar = QHBoxLayout()
        diag_bar.setContentsMargins(4, 2, 4, 0)
        diag_bar.setSpacing(10)
        self.diag_toggle = PushButton("展开识别诊断与运行日志")
        self.diag_toggle.setFixedHeight(30)
        self.diag_toggle.setCheckable(True)
        self.diag_toggle.toggled.connect(self._toggle_diag)

        self.dbg_shot_btn = PushButton(FluentIcon.CAMERA, "保存当前游戏截屏")
        self.dbg_shot_btn.setFixedHeight(30)
        self.dbg_shot_btn.clicked.connect(self._save_debug_shot)

        diag_bar.addWidget(self.diag_toggle)
        diag_bar.addStretch(1)
        diag_bar.addWidget(self.dbg_shot_btn)
        layout.addLayout(diag_bar)

        self.diag_card = CardWidget()
        self.diag_card.setVisible(False)
        d_lay = QVBoxLayout(self.diag_card)
        d_lay.setContentsMargins(18, 14, 18, 14)
        d_lay.setSpacing(8)
        self.diag_ocr_lbl = CaptionLabel("最新画面识别：-")
        self.diag_log = PlainTextEdit()
        self.diag_log.setReadOnly(True)
        self.diag_log.setMaximumHeight(140)
        d_lay.addWidget(self.diag_ocr_lbl)
        d_lay.addWidget(self.diag_log)
        layout.addWidget(self.diag_card)

        layout.addStretch(1)

        self._apply_theme_styles()
        self._style_timeline("idle")
        self.refresh_summary()
        qconfig.themeChanged.connect(self._on_theme_updated)

        # Live UI refresh timer (250ms)
        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._refresh_live)
        self._timer.start()

    # ------------------------------------------------------------------
    # Theme & Styling
    # ------------------------------------------------------------------
    def _on_theme_updated(self, *_args) -> None:
        self._apply_theme_styles()
        self._style_timeline(self.ctrl.sm.phase)
        self.refresh_summary()

    def _apply_theme_styles(self) -> None:
        dark = isDarkTheme()
        muted = "#94A3B8" if dark else "#64748B"
        self.bind_sub.setStyleSheet(f"color: {muted};")
        self.phase_sublabel.setStyleSheet(f"color: {muted};")
        self.tl_hint.setStyleSheet(f"color: {muted};")
        self.pos_lbl.setStyleSheet(f"color: {muted};")
        self.dur_lbl.setStyleSheet(f"color: {muted};")

        track_bg = "rgba(255,255,255,0.10)" if dark else "rgba(15,23,42,0.08)"
        self.prog_bar.setStyleSheet(
            f"QProgressBar {{ background: {track_bg}; border-radius: 3px; border: none; }}"
            "QProgressBar::chunk { background: #0E9F8B; border-radius: 3px; }"
        )

        rb_bg = "rgba(255,255,255,0.06)" if dark else "rgba(15,23,42,0.05)"
        rb_fg = "#CBD5E1" if dark else "#475569"
        self.round_badge.setStyleSheet(
            f"QLabel {{ background: {rb_bg}; color: {rb_fg}; border-radius: 6px; "
            "padding: 0 10px; font-size: 12px; font-weight: 500; }"
        )
        self._style_phase_pill(active=False)

    def _style_phase_pill(self, active: bool) -> None:
        dark = isDarkTheme()
        if active:
            self.phase_pill.setStyleSheet(
                "QLabel { background: rgba(14, 159, 139, 0.18); color: #0E9F8B; "
                "border: 1px solid rgba(14, 159, 139, 0.42); border-radius: 6px; "
                "padding: 0 8px; font-size: 11px; font-weight: 600; }"
            )
        else:
            bg = "rgba(255,255,255,0.07)" if dark else "rgba(15,23,42,0.06)"
            fg = "#94A3B8" if dark else "#64748B"
            self.phase_pill.setStyleSheet(
                f"QLabel {{ background: {bg}; color: {fg}; border-radius: 6px; "
                "padding: 0 8px; font-size: 11px; font-weight: 600; }"
            )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._elide_track_title()

    def _set_track_title(self, text: str) -> None:
        self._raw_track_title = text
        self._elide_track_title()

    def _elide_track_title(self) -> None:
        avail = max(180, self.track_label.width() - 8)
        fm = QFontMetrics(self.track_label.font())
        self.track_label.setText(fm.elidedText(self._raw_track_title, Qt.TextElideMode.ElideRight, avail))

    # ------------------------------------------------------------------
    # Data Sync & Actions
    # ------------------------------------------------------------------
    def refresh_summary(self) -> None:
        # Sync quick preset selector
        self.quick_preset_combo.blockSignals(True)
        self.quick_preset_combo.clear()
        self._preset_paths.clear()
        items = self.ctrl.list_saved_presets()
        active_norm = os.path.normcase(os.path.abspath(self.ctrl.user_config.active_preset_path or ""))
        active_idx = 0
        for i, (pname, ppath) in enumerate(items):
            self.quick_preset_combo.addItem(pname)
            self._preset_paths.append(ppath)
            if os.path.normcase(os.path.abspath(ppath)) == active_norm:
                active_idx = i
        if self._preset_paths:
            self.quick_preset_combo.setCurrentIndex(active_idx)
        self.quick_preset_combo.blockSignals(False)

        # Sync readiness pill
        rep = self.ctrl.match_report
        if rep.missing_files:
            self.match_pill.setText(f"缺失 {len(rep.missing_files)} 首 ({rep.matched_tracks}/{rep.total_tracks})")
            self.match_pill.setStyleSheet(
                "QPushButton { background: rgba(245, 158, 11, 0.16); color: #D97706; "
                "border: 1px solid rgba(245, 158, 11, 0.42); border-radius: 8px; "
                "padding: 0 10px; font-size: 12px; font-weight: 600; }"
                "QPushButton:hover { background: rgba(245, 158, 11, 0.25); }"
            )
        else:
            self.match_pill.setText(f"● {rep.matched_tracks}/{rep.total_tracks} 已就绪")
            self.match_pill.setStyleSheet(
                "QPushButton { background: rgba(14, 159, 139, 0.14); color: #0E9F8B; "
                "border: 1px solid rgba(14, 159, 139, 0.35); border-radius: 8px; "
                "padding: 0 10px; font-size: 12px; font-weight: 600; }"
                "QPushButton:hover { background: rgba(14, 159, 139, 0.22); }"
            )

        self.vol_slider.blockSignals(True)
        v = int(round(self.ctrl.preset.audio_fx.master_volume * 100))
        self.vol_slider.setValue(v)
        self.vol_val.setText(f"{v}%")
        self.vol_slider.blockSignals(False)

    def _on_quick_preset_changed(self, idx: int) -> None:
        if idx < 0 or idx >= len(self._preset_paths):
            return
        path = self._preset_paths[idx]
        cur_norm = os.path.normcase(os.path.abspath(self.ctrl.user_config.active_preset_path or ""))
        if os.path.normcase(os.path.abspath(path)) == cur_norm:
            return
        try:
            self.ctrl.select_preset_file(path)
            self.refresh_summary()
            self.presetSwitched.emit()
            InfoBar.success(
                "已切换预设",
                f"当前生效：「{self.ctrl.preset.preset_name}」",
                position=InfoBarPosition.TOP_RIGHT,
                duration=2000,
                parent=self.window(),
            )
        except Exception as exc:
            InfoBar.error("切换预设失败", str(exc), position=InfoBarPosition.TOP_RIGHT, duration=3000, parent=self.window())

    def _toggle_monitoring(self) -> None:
        if self.ctrl.is_monitoring:
            self.ctrl.stop_monitoring()
            self.toggle_btn.setText("开始监听")
            self.toggle_btn.setIcon(FluentIcon.PLAY)
        else:
            self.ctrl.start_monitoring()
            self.toggle_btn.setText("停止监听")
            self.toggle_btn.setIcon(FluentIcon.PAUSE)
            InfoBar.success(
                title="已开始监听",
                content="正在后台自动识别明日方舟「卫戍协议」窗口与阶段。",
                orient=Qt.Orientation.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP_RIGHT,
                duration=2500,
                parent=self.window(),
            )

    def _toggle_mute(self) -> None:
        muted = not self.ctrl.engine.is_muted
        self.ctrl.engine.set_muted(muted)
        self.mute_btn.setIcon(FluentIcon.MUTE if muted else FluentIcon.VOLUME)

    def _skip_next(self) -> None:
        trk = self.ctrl.engine.skip_next()
        if trk is None:
            InfoBar.info(
                title="当前未在播放",
                content="进入任意游戏阶段（或点击下方阶段节点）后即可切歌。",
                position=InfoBarPosition.TOP_RIGHT,
                duration=1800,
                parent=self.window(),
            )

    def _toggle_manual_lpf(self) -> None:
        st = self.ctrl.engine.get_playback_status()
        if not st.playing:
            self.ctrl.engine.play_phase("prep", muffled=True)
            return
        self.ctrl.engine.set_muffled(not st.muffled)

    def _on_volume_changed(self, val: int) -> None:
        self.vol_val.setText(f"{val}%")
        self.ctrl.preset.audio_fx.master_volume = val / 100.0
        self.ctrl.apply_fx_live()
        self.presetDirtyChanged.emit()

    def _toggle_diag(self, checked: bool) -> None:
        self.diag_card.setVisible(checked)
        self.diag_toggle.setText("收起识别诊断与运行日志" if checked else "展开识别诊断与运行日志")

    def _save_debug_shot(self) -> None:
        out = os.path.join(self.ctrl.base_dir, "debug_capture.png")
        ok = self.ctrl.save_debug_screenshot(out)
        if ok:
            InfoBar.success("已保存截屏", f"文件位置：{out}", position=InfoBarPosition.TOP_RIGHT, duration=3000, parent=self.window())
        else:
            InfoBar.warning("未检测到游戏窗口", "请确认明日方舟已启动且未最小化。", position=InfoBarPosition.TOP_RIGHT, duration=3000, parent=self.window())

    def _on_timeline_pill_clicked(self, nid: str, phases: tuple) -> None:
        cur = self.ctrl.sm.phase
        if len(phases) > 1 and cur == phases[0]:
            target = phases[1]
        else:
            target = phases[0]
        self.ctrl.manual_set_phase(target)
        self._refresh_live()

    def _reset_to_idle(self) -> None:
        self.ctrl.manual_set_phase("idle")
        self._refresh_live()
        InfoBar.info(
            title="已重置为待机",
            content="状态锁定已清空，回到游戏画面后将自动重新识别。",
            position=InfoBarPosition.TOP_RIGHT,
            duration=2200,
            parent=self.window(),
        )

    def _style_timeline(self, active_phase: str) -> None:
        dark = isDarkTheme()
        idle_bg = "rgba(255,255,255,0.05)" if dark else "rgba(15,23,42,0.04)"
        idle_border = "rgba(255,255,255,0.09)" if dark else "rgba(15,23,42,0.08)"
        idle_hover = "rgba(255,255,255,0.11)" if dark else "rgba(15,23,42,0.09)"
        idle_fg = "#94A3B8" if dark else "#475569"
        for nid, _, phases in TIMELINE_NODES:
            btn = self._node_buttons[nid]
            is_act = active_phase in phases
            if is_act:
                btn.setStyleSheet(
                    "QPushButton { background: #0E9F8B; color: #FFFFFF; border: 1px solid #0E9F8B; "
                    "border-radius: 8px; font-size: 12px; font-weight: 600; padding: 0 6px; }"
                    "QPushButton:hover { background: #0B8A79; }"
                )
            else:
                btn.setStyleSheet(
                    f"QPushButton {{ background: {idle_bg}; color: {idle_fg}; border: 1px solid {idle_border}; "
                    f"border-radius: 8px; font-size: 12px; font-weight: 500; padding: 0 6px; }}"
                    f"QPushButton:hover {{ background: {idle_hover}; color: {'#F1F5F9' if dark else '#0F172A'}; }}"
                )

    def _refresh_live(self) -> None:
        snap = self.ctrl.get_snapshot()

        if snap.monitoring and self.toggle_btn.text() != "停止监听":
            self.toggle_btn.setText("停止监听")
            self.toggle_btn.setIcon(FluentIcon.PAUSE)
        elif not snap.monitoring and self.toggle_btn.text() != "开始监听":
            self.toggle_btn.setText("开始监听")
            self.toggle_btn.setIcon(FluentIcon.PLAY)

        if snap.initializing:
            self.status_dot.setStyleSheet("color: #F59E0B; font-size: 13px;")
            self.bind_status.setText("正在初始化画面模板引擎...")
            self.bind_sub.setText("仅需数十毫秒即可就绪")
        elif not snap.monitoring:
            self.status_dot.setStyleSheet("color: #94A3B8; font-size: 13px;")
            self.bind_status.setText("未开启监听")
            self.bind_sub.setText("推荐在游戏设置中将「音乐」调为 0，保留音效与语音")
        elif snap.window_info is not None:
            w = snap.window_info
            mode_s = f" · {snap.mode_name}" if snap.mode_name else ""
            self.status_dot.setStyleSheet("color: #10B981; font-size: 13px;")
            self.bind_status.setText(f"已连接 {w.title or w.process_name}")
            self.bind_sub.setText(f"{w.mode_label} {w.width}×{w.height}{mode_s} · 后台实时识别中")
        else:
            self.status_dot.setStyleSheet("color: #F59E0B; font-size: 13px;")
            self.bind_status.setText("等待检测明日方舟窗口...")
            self.bind_sub.setText("请确认游戏已启动且未最小化")

        self._style_timeline(snap.phase)
        self.round_badge.setText(f"当前回合：{snap.round_label}")

        pb = snap.playback
        self.disc_widget.set_state(pb.playing, pb.muffled)
        self.lpf_pill.setVisible(pb.playing and pb.muffled)

        if pb.playing:
            self._set_track_title(pb.track_name or "正在播放")
            if pb.is_preview:
                p_label = "片段试听"
                mode_hint = "手动预览中"
            else:
                p_label = PHASE_LABELS.get(pb.phase_id or "", "播放中")
                pmode = self.ctrl.preset.phases.get(pb.phase_id or "")
                mode_hint = PLAY_MODE_SHORT.get(pmode.play_mode, "") if pmode else ""
            self.phase_pill.setText(p_label)
            self._style_phase_pill(active=True)

            sub_parts = [self.ctrl.preset.preset_name]
            if mode_hint:
                sub_parts.append(mode_hint)
            self.phase_sublabel.setText(" · ".join(sub_parts))

            self.pos_lbl.setText(fmt_mmss(pb.position_sec))
            self.dur_lbl.setText(fmt_mmss(pb.duration_sec))
            ratio = int(max(0, min(1000, (pb.position_sec / max(0.1, pb.duration_sec)) * 1000)))
            self.prog_bar.setValue(ratio)
        else:
            self.phase_pill.setText("监听待机" if snap.monitoring else "未播放")
            self._style_phase_pill(active=False)
            self._set_track_title("等待进入卫戍协议..." if snap.monitoring else "准备就绪")
            self.phase_sublabel.setText(
                f"当前预设：{self.ctrl.preset.preset_name} · 进入对局阶段后自动播放"
            )
            self.pos_lbl.setText("00:00.0")
            self.dur_lbl.setText("00:00.0")
            self.prog_bar.setValue(0)

        if self.diag_card.isVisible():
            sig = snap.last_signal
            if sig:
                raw_s = " | ".join(sig.raw_texts[:8])
                self.diag_ocr_lbl.setText(
                    f"最新画面：{sig.kind} ({sig.detail}) · 耗时 {sig.elapsed_ms:.1f}ms · 匹配=[{raw_s}]"
                )
            logs = "\n".join(self.ctrl.get_recent_logs())
            if logs != self.diag_log.toPlainText():
                self.diag_log.setPlainText(logs)
                self.diag_log.verticalScrollBar().setValue(self.diag_log.verticalScrollBar().maximum())
