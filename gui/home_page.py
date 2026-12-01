"""
Home / Now Playing Page (现代极简音乐播放器风格):
- Clean hero bar: Active Preset name, Game binding status badge, prominent Start/Stop toggle
- Visual 6-node Stronghold Protocol match timeline (highlights active phase + Low-Pass badge)
- Elevated Now Playing music player card with progress bar, master volume slider, mute/next/LPF test
- Collapsible diagnostic drawer (hidden by default for zero clutter)
"""
from __future__ import annotations

import os
from typing import Dict, List

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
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
    SubtitleLabel,
    TitleLabel,
    ToolButton,
    isDarkTheme,
)

from core.controller import AppController
from core.presets import PHASE_LABELS
from gui.trimmer_dialog import fmt_mmss

TIMELINE_NODES = [
    ("bp", "BP 选人", ("bp",)),
    ("prep", "常规准备", ("prep",)),
    ("battle", "常规战斗", ("battle",)),
    ("boss", "Boss 决战", ("boss_prep", "boss_battle")),
    ("hidden", "隐藏 Boss", ("hidden_prep", "hidden_battle")),
    ("victory", "模拟完成", ("victory",)),
]


class HomePage(ScrollArea):
    requestOpenPresets = Signal()
    presetDirtyChanged = Signal()

    def __init__(self, controller: AppController, parent=None) -> None:
        super().__init__(parent)
        self.ctrl = controller
        self.setObjectName("homePage")
        self.setWidgetResizable(True)
        self.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        container = QWidget()
        container.setStyleSheet("background: transparent;")
        self.setWidget(container)

        layout = QVBoxLayout(container)
        layout.setContentsMargins(28, 24, 28, 28)
        layout.setSpacing(18)

        # 1. Hero Header Card
        hero = ElevatedCardWidget()
        hero_lay = QHBoxLayout(hero)
        hero_lay.setContentsMargins(24, 20, 24, 20)
        hero_lay.setSpacing(16)

        left_col = QVBoxLayout()
        left_col.setSpacing(6)
        self.preset_title = TitleLabel(self.ctrl.preset.preset_name)
        self.bind_status = BodyLabel("○ 等待启动监听（推荐在游戏设置中将「音乐」调为 0）")
        self.match_hint = CaptionLabel("")
        left_col.addWidget(self.preset_title)
        left_col.addWidget(self.bind_status)
        left_col.addWidget(self.match_hint)
        hero_lay.addLayout(left_col, 1)

        right_col = QVBoxLayout()
        right_col.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        right_col.setSpacing(8)
        self.toggle_btn = PrimaryPushButton(FluentIcon.PLAY, "开始监听")
        self.toggle_btn.setFixedSize(156, 44)
        self.toggle_btn.clicked.connect(self._toggle_monitoring)
        right_col.addWidget(self.toggle_btn)
        hero_lay.addLayout(right_col)
        layout.addWidget(hero)

        # 2. Match Timeline Card
        tl_card = CardWidget()
        tl_lay = QVBoxLayout(tl_card)
        tl_lay.setContentsMargins(22, 16, 22, 18)
        tl_lay.setSpacing(12)

        tl_top = QHBoxLayout()
        tl_top.addWidget(StrongBodyLabel("卫戍协议 · 实时流程"))
        tl_top.addStretch(1)
        self.round_badge = CaptionLabel("当前回合：-")
        self.lpf_pill = QLabel("低通下潜生效中")
        self.lpf_pill.setVisible(False)
        self.lpf_pill.setStyleSheet(
            "QLabel { background: rgba(14, 159, 139, 0.18); color: #0E9F8B; "
            "border: 1px solid rgba(14, 159, 139, 0.45); border-radius: 10px; "
            "padding: 2px 10px; font-size: 12px; font-weight: 600; }"
        )
        tl_top.addWidget(self.lpf_pill)
        tl_top.addSpacing(8)
        tl_top.addWidget(self.round_badge)
        self.reset_state_btn = ToolButton(FluentIcon.SYNC)
        self.reset_state_btn.setFixedSize(26, 26)
        self.reset_state_btn.setToolTip("手动重置状态回到待机（异常卡住时一键恢复）")
        self.reset_state_btn.clicked.connect(self._reset_to_idle)
        tl_top.addSpacing(4)
        tl_top.addWidget(self.reset_state_btn)
        tl_lay.addLayout(tl_top)

        nodes_row = QHBoxLayout()
        nodes_row.setSpacing(8)
        self._node_buttons: Dict[str, QPushButton] = {}
        for i, (nid, label, phases) in enumerate(TIMELINE_NODES):
            pill = QPushButton(label)
            pill.setFixedHeight(34)
            pill.setCursor(Qt.CursorShape.PointingHandCursor)
            pill.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            tip = (
                f"点击手动切换到「{label}」（再次点击在准备/战斗间切换）"
                if len(phases) > 1
                else f"点击手动切换到「{label}」"
            )
            pill.setToolTip(tip)
            pill.clicked.connect(lambda _=False, n=nid, ps=phases: self._on_timeline_pill_clicked(n, ps))
            self._node_buttons[nid] = pill
            nodes_row.addWidget(pill, 1)
            if i < len(TIMELINE_NODES) - 1:
                arr = CaptionLabel("→")
                arr.setAlignment(Qt.AlignmentFlag.AlignCenter)
                nodes_row.addWidget(arr)
        tl_lay.addLayout(nodes_row)
        layout.addWidget(tl_card)

        # 3. Modern Music Player Card
        player_card = ElevatedCardWidget()
        pl_lay = QVBoxLayout(player_card)
        pl_lay.setContentsMargins(24, 22, 24, 22)
        pl_lay.setSpacing(14)

        top_info = QHBoxLayout()
        top_info.setSpacing(16)

        self.cover_tile = QLabel("♪")
        self.cover_tile.setFixedSize(64, 64)
        self.cover_tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cover_tile.setStyleSheet(
            "QLabel { background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #0E9F8B, stop:1 #2563EB); "
            "color: white; font-size: 28px; font-weight: bold; border-radius: 14px; }"
        )
        top_info.addWidget(self.cover_tile)

        meta_col = QVBoxLayout()
        meta_col.setSpacing(4)
        self.track_label = SubtitleLabel("等待进入卫戍协议...")
        self.phase_sublabel = CaptionLabel("当前待机 · 点击右上角「开始监听」自动匹配游戏阶段")
        meta_col.addWidget(self.track_label)
        meta_col.addWidget(self.phase_sublabel)
        top_info.addLayout(meta_col, 1)

        # Quick controls
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.mute_btn = ToolButton(FluentIcon.VOLUME)
        self.mute_btn.setToolTip("静音 / 取消静音")
        self.mute_btn.clicked.connect(self._toggle_mute)
        self.next_btn = ToolButton(FluentIcon.RIGHT_ARROW)
        self.next_btn.setToolTip("顺切下一首")
        self.next_btn.clicked.connect(self._skip_next)
        self.lpf_test_btn = PushButton("手动切换低通")
        self.lpf_test_btn.setToolTip("临时开关低通滤波，直观听一下下潜效果")
        self.lpf_test_btn.clicked.connect(self._toggle_manual_lpf)
        btn_row.addWidget(self.lpf_test_btn)
        btn_row.addWidget(self.next_btn)
        btn_row.addWidget(self.mute_btn)
        top_info.addLayout(btn_row)
        pl_lay.addLayout(top_info)

        # Progress bar + timestamps
        prog_row = QHBoxLayout()
        prog_row.setSpacing(10)
        self.pos_lbl = CaptionLabel("00:00.0")
        self.dur_lbl = CaptionLabel("00:00.0")
        self.prog_bar = QProgressBar()
        self.prog_bar.setRange(0, 1000)
        self.prog_bar.setValue(0)
        self.prog_bar.setTextVisible(False)
        self.prog_bar.setFixedHeight(6)
        self.prog_bar.setStyleSheet(
            "QProgressBar { background: rgba(128,128,128,0.2); border-radius: 3px; border: none; }"
            "QProgressBar::chunk { background: #0E9F8B; border-radius: 3px; }"
        )
        prog_row.addWidget(self.pos_lbl)
        prog_row.addWidget(self.prog_bar, 1)
        prog_row.addWidget(self.dur_lbl)
        pl_lay.addLayout(prog_row)

        # Master volume slider row
        vol_row = QHBoxLayout()
        vol_row.setSpacing(12)
        vol_row.addWidget(CaptionLabel("主音量"))
        self.vol_slider = Slider(Qt.Orientation.Horizontal)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setValue(int(round(self.ctrl.preset.audio_fx.master_volume * 100)))
        self.vol_slider.valueChanged.connect(self._on_volume_changed)
        self.vol_val = CaptionLabel(f"{self.vol_slider.value()}%")
        self.vol_val.setFixedWidth(40)
        vol_row.addWidget(self.vol_slider, 1)
        vol_row.addWidget(self.vol_val)
        pl_lay.addLayout(vol_row)
        layout.addWidget(player_card)

        # 4. Collapsible Diagnostics Drawer (Collapsed by default)
        diag_header = QHBoxLayout()
        self.diag_toggle = PushButton("展开识别诊断与日志")
        self.diag_toggle.setCheckable(True)
        self.diag_toggle.toggled.connect(self._toggle_diag)
        self.dbg_shot_btn = PushButton("保存当前游戏截屏")
        self.dbg_shot_btn.clicked.connect(self._save_debug_shot)
        diag_header.addWidget(self.diag_toggle)
        diag_header.addWidget(self.dbg_shot_btn)
        diag_header.addStretch(1)
        layout.addLayout(diag_header)

        self.diag_card = CardWidget()
        self.diag_card.setVisible(False)
        d_lay = QVBoxLayout(self.diag_card)
        d_lay.setContentsMargins(18, 14, 18, 14)
        d_lay.setSpacing(8)
        self.diag_ocr_lbl = CaptionLabel("最新画面识别：-")
        self.diag_log = PlainTextEdit()
        self.diag_log.setReadOnly(True)
        self.diag_log.setMaximumHeight(150)
        d_lay.addWidget(self.diag_ocr_lbl)
        d_lay.addWidget(self.diag_log)
        layout.addWidget(self.diag_card)

        layout.addStretch(1)

        self._style_timeline("idle")
        self.refresh_summary()

        # Live UI refresh timer (250ms)
        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._refresh_live)
        self._timer.start()

    def refresh_summary(self) -> None:
        self.preset_title.setText(self.ctrl.preset.preset_name)
        rep = self.ctrl.match_report
        if rep.missing_files:
            self.match_hint.setText(
                f"曲库状态：{rep.matched_tracks}/{rep.total_tracks} 首已就绪（缺失 {len(rep.missing_files)} 首，请前往「预设与曲库」查看）"
            )
        else:
            self.match_hint.setText(f"曲库状态：{rep.matched_tracks}/{rep.total_tracks} 首已全部就绪")

        self.vol_slider.blockSignals(True)
        v = int(round(self.ctrl.preset.audio_fx.master_volume * 100))
        self.vol_slider.setValue(v)
        self.vol_val.setText(f"{v}%")
        self.vol_slider.blockSignals(False)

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
                content="进入任意游戏阶段后即可快捷切歌。",
                position=InfoBarPosition.TOP_RIGHT,
                duration=1800,
                parent=self.window(),
            )

    def _toggle_manual_lpf(self) -> None:
        st = self.ctrl.engine.get_playback_status()
        if not st.playing:
            # Start a quick preview of prep track so user can hear it!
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
        self.diag_toggle.setText("收起识别诊断与日志" if checked else "展开识别诊断与日志")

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
        idle_bg = "rgba(255,255,255,0.06)" if dark else "rgba(15,23,42,0.05)"
        idle_hover = "rgba(255,255,255,0.12)" if dark else "rgba(15,23,42,0.10)"
        idle_fg = "#94A3B8" if dark else "#64748B"
        for nid, _, phases in TIMELINE_NODES:
            btn = self._node_buttons[nid]
            is_act = active_phase in phases
            if is_act:
                btn.setStyleSheet(
                    "QPushButton { background: #0E9F8B; color: #FFFFFF; border: none; border-radius: 10px; "
                    "font-size: 13px; font-weight: 600; padding: 0 8px; }"
                    "QPushButton:hover { background: #0B8A79; }"
                )
            else:
                btn.setStyleSheet(
                    f"QPushButton {{ background: {idle_bg}; color: {idle_fg}; border: none; border-radius: 10px; "
                    f"font-size: 12px; font-weight: 500; padding: 0 8px; }}"
                    f"QPushButton:hover {{ background: {idle_hover}; color: {'#E2E8F0' if dark else '#1E293B'}; }}"
                )

    def _refresh_live(self) -> None:
        snap = self.ctrl.get_snapshot()

        # Sync button state if stopped externally
        if snap.monitoring and self.toggle_btn.text() != "停止监听":
            self.toggle_btn.setText("停止监听")
            self.toggle_btn.setIcon(FluentIcon.PAUSE)
        elif not snap.monitoring and self.toggle_btn.text() != "开始监听":
            self.toggle_btn.setText("开始监听")
            self.toggle_btn.setIcon(FluentIcon.PLAY)

        if snap.initializing:
            self.bind_status.setText("⏳ 正在初始化轻量化画面模板引擎...")
        elif not snap.monitoring:
            self.bind_status.setText("○ 未开启监听（推荐在游戏设置中将「音乐」调为 0）")
        elif snap.window_info is not None:
            w = snap.window_info
            mode_s = f" · {snap.mode_name}" if snap.mode_name else ""
            self.bind_status.setText(
                f"● 已连接 {w.title or w.process_name}（{w.mode_label} {w.width}×{w.height}{mode_s}）"
            )
        else:
            self.bind_status.setText("○ 监听中：等待检测明日方舟窗口（请确认游戏未最小化）...")

        self._style_timeline(snap.phase)
        self.round_badge.setText(f"当前回合：{snap.round_label}")

        pb = snap.playback
        self.lpf_pill.setVisible(pb.playing and pb.muffled)

        if pb.playing:
            self.track_label.setText(pb.track_name or "正在播放")
            p_label = "预览试听" if pb.is_preview else PHASE_LABELS.get(pb.phase_id or "", "播放中")
            muf_s = " · 低通下潜中" if pb.muffled else ""
            self.phase_sublabel.setText(f"{p_label}{muf_s}")
            self.pos_lbl.setText(fmt_mmss(pb.position_sec))
            self.dur_lbl.setText(fmt_mmss(pb.duration_sec))
            ratio = int(max(0, min(1000, (pb.position_sec / max(0.1, pb.duration_sec)) * 1000)))
            self.prog_bar.setValue(ratio)
        else:
            self.track_label.setText("等待进入卫戍协议..." if snap.monitoring else "未播放")
            self.phase_sublabel.setText("进入选人 / 准备 / 战斗 / Boss / 结算阶段后自动衔接播放")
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
