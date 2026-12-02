"""
Presets & Music Library Page (精简层级、现代曲库工作台):
- Clean two-tier top bar: Preset selector & primary actions above, quiet music-folder strip below
- Custom 8-phase sidebar navigation tabs with right-aligned track count pills (replaces plain QListWidget)
- Uncluttered track rows: Index badge + Title/Meta + [▷ 试听] [裁剪] [⋯ 更多菜单] (replaces 7 cramped buttons!)
"""
from __future__ import annotations

import os
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    Action,
    BodyLabel,
    CaptionLabel,
    CardWidget,
    CheckBox,
    ComboBox,
    FluentIcon,
    InfoBar,
    InfoBarPosition,
    MessageBox,
    PrimaryPushButton,
    PushButton,
    RoundMenu,
    ScrollArea,
    StrongBodyLabel,
    SubtitleLabel,
    ToolButton,
    isDarkTheme,
    qconfig,
)

from core.controller import AppController
from core.presets import (
    PHASE_DESCS,
    PHASE_LABELS,
    PHASE_ORDER,
    PLAY_MODE_OPTIONS,
    SUPPORTED_AUDIO_EXTS,
    PresetMatchReport,
    TrackEntry,
)
from gui.trimmer_dialog import TrimmerDialog, fmt_mmss
from gui.widgets import CardDivider


class AudioDropArea(QWidget):
    """Drag-and-drop container that accepts local audio files into the selected phase."""

    filesDropped = Signal(list)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for u in event.mimeData().urls():
                if u.isLocalFile() and os.path.splitext(u.toLocalFile())[1].lower() in SUPPORTED_AUDIO_EXTS:
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        paths = []
        for u in event.mimeData().urls():
            if u.isLocalFile():
                p = u.toLocalFile()
                if os.path.splitext(p)[1].lower() in SUPPORTED_AUDIO_EXTS:
                    paths.append(p)
        if paths:
            self.filesDropped.emit(paths)
            event.acceptProposedAction()


class _PhaseSidebarItem(QFrame):
    """Custom clean sidebar tab for each of the 8 Stronghold Protocol phases."""

    clicked = Signal(str)

    def __init__(self, phase_id: str, index_num: int, label: str, parent=None) -> None:
        super().__init__(parent)
        self.phase_id = phase_id
        self._selected = False
        self._hovered = False
        self._n_ok = 0
        self._n_total = 0

        self.setFixedHeight(38)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 0, 10, 0)
        lay.setSpacing(8)

        self.accent_bar = QFrame()
        self.accent_bar.setFixedSize(3, 18)
        lay.addWidget(self.accent_bar)

        self.title_lbl = QLabel(f"{index_num}. {label}")
        lay.addWidget(self.title_lbl, 1)

        self.count_pill = QLabel("0")
        self.count_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.count_pill.setFixedSize(44, 20)
        lay.addWidget(self.count_pill)

        self.apply_style()

    def set_counts(self, n_ok: int, n_total: int) -> None:
        self._n_ok = n_ok
        self._n_total = n_total
        self.count_pill.setText(f"{n_ok}/{n_total}" if n_total > 0 else "空")
        self.apply_style()

    def set_selected(self, sel: bool) -> None:
        if self._selected != sel:
            self._selected = sel
            self.apply_style()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.apply_style()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.apply_style()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.phase_id)
        super().mousePressEvent(event)

    def apply_style(self) -> None:
        dark = isDarkTheme()
        if self._selected:
            bg = "rgba(14, 159, 139, 0.14)" if dark else "rgba(14, 159, 139, 0.10)"
            fg = "#F8FAFC" if dark else "#0F172A"
            weight = "600"
            bar_col = "#0E9F8B"
        elif self._hovered:
            bg = "rgba(255, 255, 255, 0.06)" if dark else "rgba(15, 23, 42, 0.04)"
            fg = "#E2E8F0" if dark else "#1E293B"
            weight = "500"
            bar_col = "transparent"
        else:
            bg = "transparent"
            fg = "#CBD5E1" if dark else "#475569"
            weight = "500"
            bar_col = "transparent"

        self.setStyleSheet(f"_PhaseSidebarItem {{ background: {bg}; border-radius: 8px; border: none; }}")
        self.accent_bar.setStyleSheet(f"QFrame {{ background: {bar_col}; border-radius: 1px; border: none; }}")
        self.title_lbl.setStyleSheet(
            f"QLabel {{ background: transparent; color: {fg}; font-size: 13px; font-weight: {weight}; }}"
        )

        if self._n_total == 0:
            p_bg = "rgba(255,255,255,0.06)" if dark else "rgba(15,23,42,0.05)"
            p_fg = "#64748B" if dark else "#94A3B8"
        elif self._n_ok < self._n_total:
            p_bg = "rgba(245, 158, 11, 0.18)"
            p_fg = "#D97706"
        elif self._selected:
            p_bg = "rgba(14, 159, 139, 0.24)"
            p_fg = "#14B8A6" if dark else "#0E9F8B"
        else:
            p_bg = "rgba(255,255,255,0.07)" if dark else "rgba(15,23,42,0.06)"
            p_fg = "#94A3B8" if dark else "#64748B"

        self.count_pill.setStyleSheet(
            f"QLabel {{ background: {p_bg}; color: {p_fg}; border-radius: 10px; "
            "padding: 0 7px; font-size: 11px; font-weight: 600; }}"
        )


class PresetsPage(QWidget):
    presetChanged = Signal()

    def __init__(self, controller: AppController, parent=None) -> None:
        super().__init__(parent)
        self.ctrl = controller
        self.setObjectName("presetsPage")
        self._preset_paths: List[str] = []
        self._current_phase_id: str = "bp"
        self._play_buttons: Dict[Tuple[str, int], Tuple[PushButton, QLabel, str]] = {}
        self._previewing_key: Optional[str] = None
        self._phase_items: Dict[str, _PhaseSidebarItem] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 20, 28, 22)
        root.setSpacing(14)

        # ==================================================================
        # 1. Clean Two-Tier Top Toolbar Card
        # ==================================================================
        top_card = CardWidget()
        top_lay = QVBoxLayout(top_card)
        top_lay.setContentsMargins(20, 14, 20, 12)
        top_lay.setSpacing(10)

        # Tier 1: Active Preset + Primary Actions
        row_a = QHBoxLayout()
        row_a.setSpacing(10)
        row_a.addWidget(StrongBodyLabel("当前预设"))

        self.preset_combo = ComboBox()
        self.preset_combo.setMinimumWidth(240)
        self.preset_combo.currentIndexChanged.connect(self._on_preset_selected)
        row_a.addWidget(self.preset_combo)

        self.match_pill = QLabel("")
        self.match_pill.setFixedHeight(26)
        row_a.addWidget(self.match_pill)
        row_a.addStretch(1)

        btn_new = PushButton(FluentIcon.ADD, "新建")
        btn_new.setFixedHeight(32)
        btn_new.clicked.connect(self._new_preset)
        btn_import = PushButton(FluentIcon.FOLDER_ADD, "导入")
        btn_import.setFixedHeight(32)
        btn_import.setToolTip("导入外部 .json 预设文件")
        btn_import.clicked.connect(self._import_preset)
        btn_export = PushButton(FluentIcon.SHARE, "导出")
        btn_export.setFixedHeight(32)
        btn_export.setToolTip("导出当前预设为 .json 文件分享给好友")
        btn_export.clicked.connect(self._export_preset)
        self.btn_save = PrimaryPushButton(FluentIcon.SAVE, "保存预设")
        self.btn_save.setFixedHeight(32)
        self.btn_save.clicked.connect(self._save_preset)
        self.btn_save.setEnabled(False)

        row_a.addWidget(btn_new)
        row_a.addWidget(btn_import)
        row_a.addWidget(btn_export)
        row_a.addWidget(self.btn_save)
        top_lay.addLayout(row_a)

        top_lay.addWidget(CardDivider())

        # Tier 2: Quiet Music Library Directory Strip
        row_b = QHBoxLayout()
        row_b.setSpacing(10)
        self.dir_prefix_lbl = CaptionLabel("本地曲库目录：")
        self.dir_lbl = CaptionLabel("")
        self.dir_lbl.setWordWrap(False)
        row_b.addWidget(self.dir_prefix_lbl)
        row_b.addWidget(self.dir_lbl, 1)

        btn_open_dir = PushButton(FluentIcon.FOLDER, "打开目录")
        btn_open_dir.setFixedHeight(28)
        btn_open_dir.setToolTip("在资源管理器中打开音频目录，直接把歌放进去即可")
        btn_open_dir.clicked.connect(self._open_music_dir)
        btn_pick_dir = PushButton("更换目录")
        btn_pick_dir.setFixedHeight(28)
        btn_pick_dir.clicked.connect(self._pick_music_dir)
        btn_rescan = ToolButton(FluentIcon.SYNC)
        btn_rescan.setFixedSize(28, 28)
        btn_rescan.setToolTip("重新扫描匹配音频文件")
        btn_rescan.clicked.connect(self._rescan_music)

        row_b.addWidget(btn_open_dir)
        row_b.addWidget(btn_pick_dir)
        row_b.addWidget(btn_rescan)
        top_lay.addLayout(row_b)

        root.addWidget(top_card)

        # ==================================================================
        # 2. Split Workspace: Left 8-Phase Sidebar | Right Track Editor
        # ==================================================================
        split = QHBoxLayout()
        split.setSpacing(14)

        # Left phase sidebar
        left_card = CardWidget()
        left_card.setFixedWidth(254)
        l_lay = QVBoxLayout(left_card)
        l_lay.setContentsMargins(12, 14, 12, 14)
        l_lay.setSpacing(4)

        l_hdr = QHBoxLayout()
        l_hdr.setContentsMargins(6, 0, 6, 6)
        l_hdr.addWidget(StrongBodyLabel("卫戍协议 · 8 阶段"))
        l_lay.addLayout(l_hdr)

        SHORT_NAV_LABELS = {
            "bp": "选择阶段 (BP)",
            "prep": "常规准备",
            "battle": "常规战斗",
            "boss_prep": "Boss 准备",
            "boss_battle": "Boss 战斗",
            "hidden_prep": "隐藏 Boss 准备",
            "hidden_battle": "隐藏 Boss 战斗",
            "victory": "结算画面",
        }
        for idx, (pid, label, _) in enumerate(PHASE_ORDER, start=1):
            nav_item = _PhaseSidebarItem(pid, idx, SHORT_NAV_LABELS.get(pid, label))
            nav_item.clicked.connect(self._on_phase_selected)
            self._phase_items[pid] = nav_item
            l_lay.addWidget(nav_item)

        l_lay.addStretch(1)
        split.addWidget(left_card)

        # Right phase detail & drag-drop track editor
        self.drop_host = AudioDropArea()
        self.drop_host.filesDropped.connect(self._on_files_dropped)
        r_outer = QVBoxLayout(self.drop_host)
        r_outer.setContentsMargins(0, 0, 0, 0)

        right_card = CardWidget()
        r_lay = QVBoxLayout(right_card)
        r_lay.setContentsMargins(22, 18, 22, 16)
        r_lay.setSpacing(12)

        # Phase header
        hdr = QHBoxLayout()
        hdr_text = QVBoxLayout()
        hdr_text.setSpacing(2)
        self.phase_title = SubtitleLabel("")
        self.phase_desc = CaptionLabel("")
        hdr_text.addWidget(self.phase_title)
        hdr_text.addWidget(self.phase_desc)
        hdr.addLayout(hdr_text, 1)

        btn_add_trk = PrimaryPushButton(FluentIcon.ADD, "添加音频")
        btn_add_trk.setFixedHeight(34)
        btn_add_trk.clicked.connect(self._add_local_tracks)
        hdr.addWidget(btn_add_trk)
        r_lay.addLayout(hdr)

        # Play mode strip
        mode_row = QHBoxLayout()
        mode_row.setSpacing(12)
        mode_row.addWidget(BodyLabel("播放策略"))
        self.mode_combo = ComboBox()
        self.mode_combo.setMinimumWidth(195)
        for _mk, mlabel in PLAY_MODE_OPTIONS:
            self.mode_combo.addItem(mlabel)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        mode_row.addWidget(self.mode_combo)

        self.avoid_boss_chk = CheckBox("自动避开 Boss 准备阶段已播曲目")
        self.avoid_boss_chk.toggled.connect(self._on_avoid_boss_toggled)
        mode_row.addWidget(self.avoid_boss_chk)
        mode_row.addStretch(1)
        r_lay.addLayout(mode_row)

        r_lay.addWidget(CardDivider())

        # Scrollable track cards
        self.tracks_scroll = ScrollArea()
        self.tracks_scroll.setWidgetResizable(True)
        self.tracks_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tracks_scroll.enableTransparentBackground()
        self.tracks_container = QWidget()
        self.tracks_container.setStyleSheet("background: transparent;")
        self.tracks_lay = QVBoxLayout(self.tracks_container)
        self.tracks_lay.setContentsMargins(0, 2, 4, 4)
        self.tracks_lay.setSpacing(8)
        self.tracks_scroll.setWidget(self.tracks_container)
        r_lay.addWidget(self.tracks_scroll, 1)

        self.tip_lbl = CaptionLabel("支持直接将本地 .mp3 / .wav / .flac / .ogg 音频拖入此区域；点击右侧「···」可排序、复制片段或移除。")
        r_lay.addWidget(self.tip_lbl)

        r_outer.addWidget(right_card)
        split.addWidget(self.drop_host, 1)
        root.addLayout(split, 1)

        qconfig.themeChanged.connect(self.refresh_theme)
        self._apply_muted_colors()
        self.reload_all(notify_missing=False)

        self._sync_timer = QTimer(self)
        self._sync_timer.setInterval(300)
        self._sync_timer.timeout.connect(self._sync_play_buttons)
        self._sync_timer.start()

    # ------------------------------------------------------------------
    # Theme & Refresh
    # ------------------------------------------------------------------
    def _apply_muted_colors(self) -> None:
        muted = "#94A3B8" if isDarkTheme() else "#64748B"
        self.dir_prefix_lbl.setStyleSheet(f"color: {muted};")
        self.dir_lbl.setStyleSheet(f"color: {muted};")
        self.phase_desc.setStyleSheet(f"color: {muted};")
        self.tip_lbl.setStyleSheet(f"color: {muted};")

    def refresh_theme(self, *_args) -> None:
        self._apply_muted_colors()
        for item in self._phase_items.values():
            item.apply_style()
        self._refresh_phase_editor()

    def reload_all(self, notify_missing: bool = False) -> None:
        self._refresh_preset_combo()
        self._refresh_dir_and_status()
        self._refresh_phase_list()
        self._refresh_phase_editor()
        if notify_missing:
            self._show_missing_prompt_if_needed(self.ctrl.match_report)

    def _refresh_preset_combo(self) -> None:
        self.preset_combo.blockSignals(True)
        self.preset_combo.clear()
        self._preset_paths.clear()
        items = self.ctrl.list_saved_presets()
        active_norm = os.path.normcase(os.path.abspath(self.ctrl.user_config.active_preset_path or ""))
        active_idx = 0
        for i, (pname, ppath) in enumerate(items):
            self.preset_combo.addItem(pname)
            self._preset_paths.append(ppath)
            if os.path.normcase(os.path.abspath(ppath)) == active_norm:
                active_idx = i
        if self._preset_paths:
            self.preset_combo.setCurrentIndex(active_idx)
        self.preset_combo.blockSignals(False)

    def _refresh_dir_and_status(self) -> None:
        mdir = self.ctrl.user_config.music_dir
        self.dir_lbl.setText(mdir if mdir else "（未选择目录 — 请点击右侧「更换目录」）")
        rep = self.ctrl.match_report
        if rep.missing_files:
            self.match_pill.setText(f"缺失 {len(rep.missing_files)} 首 ({rep.matched_tracks}/{rep.total_tracks})")
            self.match_pill.setStyleSheet(
                "QLabel { background: rgba(245, 158, 11, 0.16); color: #D97706; "
                "border: 1px solid rgba(245, 158, 11, 0.45); border-radius: 8px; "
                "padding: 0 10px; font-size: 12px; font-weight: 600; }"
            )
        else:
            self.match_pill.setText(f"● 全部就绪 ({rep.matched_tracks}/{rep.total_tracks})")
            self.match_pill.setStyleSheet(
                "QLabel { background: rgba(14, 159, 139, 0.14); color: #0E9F8B; "
                "border: 1px solid rgba(14, 159, 139, 0.38); border-radius: 8px; "
                "padding: 0 10px; font-size: 12px; font-weight: 600; }"
            )

    def _refresh_phase_list(self) -> None:
        rep = self.ctrl.match_report
        for pid, _, _ in PHASE_ORDER:
            tracks = self.ctrl.preset.phases[pid].tracks
            n_total = len(tracks)
            n_ok = sum(1 for i in range(n_total) if rep.resolved.get((pid, i)))
            item = self._phase_items[pid]
            item.set_counts(n_ok, n_total)
            item.set_selected(pid == self._current_phase_id)

    def _refresh_phase_editor(self) -> None:
        pid = self._current_phase_id
        pcfg = self.ctrl.preset.phases[pid]
        rep = self.ctrl.match_report

        self.phase_title.setText(PHASE_LABELS.get(pid, pid))
        self.phase_desc.setText(PHASE_DESCS.get(pid, ""))

        self.mode_combo.blockSignals(True)
        mode_keys = [k for k, _ in PLAY_MODE_OPTIONS]
        self.mode_combo.setCurrentIndex(mode_keys.index(pcfg.play_mode) if pcfg.play_mode in mode_keys else 0)
        self.mode_combo.blockSignals(False)

        self.avoid_boss_chk.blockSignals(True)
        self.avoid_boss_chk.setVisible(pid == "boss_battle")
        self.avoid_boss_chk.setChecked(pcfg.avoid_same_as == "boss_prep")
        self.avoid_boss_chk.blockSignals(False)

        self._play_buttons.clear()
        while self.tracks_lay.count():
            child = self.tracks_lay.takeAt(0)
            w = child.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        if not pcfg.tracks:
            empty = CaptionLabel("当前阶段暂无曲目。点击右上角「添加音频」，或直接将音频文件拖入此处。")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setContentsMargins(0, 48, 0, 48)
            empty.setStyleSheet("color: #94A3B8;" if isDarkTheme() else "color: #64748B;")
            self.tracks_lay.addWidget(empty)
        else:
            for idx, trk in enumerate(pcfg.tracks):
                resolved_path = rep.resolved.get((pid, idx))
                self.tracks_lay.addWidget(self._build_track_card(pid, idx, trk, resolved_path))

        self.tracks_lay.addStretch(1)

    def _style_index_badge(self, lbl: QLabel, idx: int, resolved: bool, playing: bool) -> None:
        dark = isDarkTheme()
        if not resolved:
            lbl.setText("缺失")
            lbl.setStyleSheet(
                "QLabel { background: rgba(245,158,11,0.18); color: #D97706; border-radius: 6px; "
                "font-size: 11px; font-weight: 600; }"
            )
        elif playing:
            lbl.setText("♪")
            lbl.setStyleSheet(
                "QLabel { background: #0E9F8B; color: #FFFFFF; border-radius: 7px; "
                "font-size: 13px; font-weight: 700; }"
            )
        else:
            lbl.setText(f"{idx + 1:02d}")
            bg = "rgba(255,255,255,0.06)" if dark else "rgba(15,23,42,0.05)"
            fg = "#94A3B8" if dark else "#64748B"
            lbl.setStyleSheet(
                f"QLabel {{ background: {bg}; color: {fg}; border-radius: 7px; "
                "font-size: 12px; font-weight: 600; }"
            )

    def _build_track_card(
        self,
        pid: str,
        idx: int,
        trk: TrackEntry,
        resolved_path: Optional[str],
    ) -> QWidget:
        dark = isDarkTheme()
        card = CardWidget()
        lay = QHBoxLayout(card)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(12)

        trk_key = f"{resolved_path}|{trk.start_sec:.2f}|{trk.end_sec}" if resolved_path else ""
        is_this_playing = bool(trk_key and self._previewing_key == trk_key)

        # 1. Clean numeric / status badge
        idx_lbl = QLabel()
        idx_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        idx_lbl.setFixedSize(32, 28)
        self._style_index_badge(idx_lbl, idx, bool(resolved_path), is_this_playing)
        lay.addWidget(idx_lbl)

        # 2. Track title + inline tags + filename subtitle
        info_col = QVBoxLayout()
        info_col.setSpacing(2)

        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        title_lbl = StrongBodyLabel(trk.display_name)
        title_lbl.setMinimumWidth(80)
        title_row.addWidget(title_lbl)

        is_trimmed = trk.start_sec > 0.05 or trk.end_sec is not None
        if is_trimmed:
            t_str = f"{fmt_mmss(trk.start_sec)} → {fmt_mmss(trk.end_sec) if trk.end_sec is not None else '曲尾'}"
            t_pill = QLabel(t_str)
            t_pill.setStyleSheet(
                "QLabel { background: rgba(14, 159, 139, 0.14); color: #0E9F8B; "
                "border-radius: 5px; padding: 1px 6px; font-size: 11px; font-weight: 600; }"
            )
            title_row.addWidget(t_pill)

        if abs(trk.gain_db) > 0.05:
            g_pill = QLabel(f"{trk.gain_db:+.1f} dB")
            g_bg = "rgba(255,255,255,0.08)" if dark else "rgba(15,23,42,0.06)"
            g_fg = "#CBD5E1" if dark else "#475569"
            g_pill.setStyleSheet(
                f"QLabel {{ background: {g_bg}; color: {g_fg}; border-radius: 5px; "
                "padding: 1px 6px; font-size: 11px; font-weight: 600; }"
            )
            title_row.addWidget(g_pill)

        title_row.addStretch(1)
        info_col.addLayout(title_row)

        sub_txt = os.path.basename(trk.file) + ("" if is_trimmed else " · 完整曲目")
        sub_lbl = CaptionLabel(sub_txt)
        sub_lbl.setStyleSheet(f"color: {'#94A3B8' if dark else '#64748B'};")
        info_col.addWidget(sub_lbl)
        lay.addLayout(info_col, 1)

        # 3. Clean 3-button action group: [▷ 试听] [裁剪] [⋯]
        btn_play = PushButton(FluentIcon.PAUSE if is_this_playing else FluentIcon.PLAY, "暂停" if is_this_playing else "试听")
        btn_play.setFixedHeight(30)
        btn_play.setEnabled(bool(resolved_path))
        btn_play.clicked.connect(lambda _, p=resolved_path, t=trk, k=trk_key: self._toggle_preview_track(p, t, k))
        if resolved_path:
            self._play_buttons[(pid, idx)] = (btn_play, idx_lbl, trk_key)

        btn_trim = PushButton("裁剪")
        btn_trim.setFixedHeight(30)
        btn_trim.setEnabled(bool(resolved_path))
        btn_trim.setToolTip("打开可视化波形裁剪器（无损设置起止点与音量增益）")
        btn_trim.clicked.connect(lambda _, i=idx, p=resolved_path: self._open_trimmer(pid, i, p))

        btn_more = ToolButton(FluentIcon.MORE)
        btn_more.setFixedSize(30, 30)
        btn_more.setToolTip("更多操作（排序 / 复制片段 / 替换 / 移除）")
        btn_more.clicked.connect(lambda _, b=btn_more, i=idx: self._show_track_menu(b, pid, i))

        lay.addWidget(btn_play)
        lay.addWidget(btn_trim)
        lay.addWidget(btn_more)

        return card

    def _show_track_menu(self, anchor_btn: QWidget, pid: str, idx: int) -> None:
        total = len(self.ctrl.preset.phases[pid].tracks)
        menu = RoundMenu(parent=self)

        act_up = Action(FluentIcon.UP, "上移一位")
        act_up.setEnabled(idx > 0)
        act_up.triggered.connect(lambda: self._move_track(pid, idx, -1))

        act_down = Action(FluentIcon.DOWN, "下移一位")
        act_down.setEnabled(idx < total - 1)
        act_down.triggered.connect(lambda: self._move_track(pid, idx, 1))

        act_dup = Action(FluentIcon.COPY, "复制为新片段（切分同一音频另一段）")
        act_dup.triggered.connect(lambda: self._duplicate_track(pid, idx))

        act_rep = Action(FluentIcon.FOLDER, "手动替换音频文件...")
        act_rep.triggered.connect(lambda: self._replace_track_file(pid, idx))

        act_del = Action(FluentIcon.DELETE, "从此阶段移除")
        act_del.triggered.connect(lambda: self._delete_track(pid, idx))

        menu.addAction(act_up)
        menu.addAction(act_down)
        menu.addSeparator()
        menu.addAction(act_dup)
        menu.addAction(act_rep)
        menu.addSeparator()
        menu.addAction(act_del)

        pos = anchor_btn.mapToGlobal(QPoint(0, anchor_btn.height() + 4))
        menu.exec(pos)

    def _show_missing_prompt_if_needed(self, rep: PresetMatchReport) -> None:
        if not rep.missing_files:
            return
        missing_str = "，".join(rep.missing_files)
        box = MessageBox(
            "预设曲目缺失提示",
            f"缺失以下歌曲：{missing_str}\n\n"
            "请确认已选择正确的本地音乐目录，或在对应阶段中手动补选/拖入音频文件。\n"
            "（缺失曲目在监听时会自动跳过，不影响其他已匹配曲目正常播放。）",
            self.window(),
        )
        box.cancelButton.hide()
        box.yesButton.setText("知道了")
        box.exec()

    # ------------------------------------------------------------------
    # Handlers
    # ------------------------------------------------------------------
    def _on_phase_selected(self, pid: str) -> None:
        if pid == self._current_phase_id:
            return
        self._current_phase_id = pid
        for k, item in self._phase_items.items():
            item.set_selected(k == pid)
        self._refresh_phase_editor()

    def _on_preset_selected(self, idx: int) -> None:
        if idx < 0 or idx >= len(self._preset_paths):
            return
        path = self._preset_paths[idx]
        cur_norm = os.path.normcase(os.path.abspath(self.ctrl.user_config.active_preset_path or ""))
        if os.path.normcase(os.path.abspath(path)) == cur_norm:
            return
        try:
            rep = self.ctrl.select_preset_file(path)
            self.reload_all(notify_missing=False)
            self.presetChanged.emit()
            if rep.missing_files:
                self._show_missing_prompt_if_needed(rep)
            else:
                InfoBar.success("已切换预设", f"「{self.ctrl.preset.preset_name}」全部曲目已匹配就绪。", position=InfoBarPosition.TOP_RIGHT, duration=2200, parent=self.window())
        except Exception as exc:
            InfoBar.error("预设加载失败", str(exc), position=InfoBarPosition.TOP_RIGHT, duration=3500, parent=self.window())

    def _import_preset(self) -> None:
        fp, _ = QFileDialog.getOpenFileName(
            self, "导入预设 JSON 文件", self.ctrl.presets_dir, "JSON 预设文件 (*.json)"
        )
        if not fp:
            return
        try:
            rep = self.ctrl.select_preset_file(fp)
            self.reload_all(notify_missing=False)
            self.presetChanged.emit()
            if rep.missing_files:
                self._show_missing_prompt_if_needed(rep)
            else:
                InfoBar.success("导入成功", f"已导入预设「{self.ctrl.preset.preset_name}」，所有曲目已按文件名自动匹配！", position=InfoBarPosition.TOP_RIGHT, duration=3000, parent=self.window())
        except Exception as exc:
            InfoBar.error("导入失败", f"JSON 格式有误：{exc}", position=InfoBarPosition.TOP_RIGHT, duration=4000, parent=self.window())

    def _export_preset(self) -> None:
        default_name = os.path.join(self.ctrl.presets_dir, f"{self.ctrl.preset.preset_name}.json")
        fp, _ = QFileDialog.getSaveFileName(self, "导出预设 JSON 文件", default_name, "JSON 预设文件 (*.json)")
        if not fp:
            return
        try:
            self.ctrl.save_active_preset(fp)
            InfoBar.success("导出成功", f"预设已保存至：{fp}", position=InfoBarPosition.TOP_RIGHT, duration=3000, parent=self.window())
        except Exception as exc:
            InfoBar.error("导出失败", str(exc), position=InfoBarPosition.TOP_RIGHT, duration=3500, parent=self.window())

    def _new_preset(self) -> None:
        name, ok = QInputDialog.getText(self, "新建空白预设", "请输入新音乐集名称：")
        if not ok or not name.strip():
            return
        self.ctrl.create_new_preset(name.strip())
        self.reload_all(notify_missing=False)
        self.presetChanged.emit()
        InfoBar.success("已创建新预设", "现在可以往各阶段拖入本地音频了。", position=InfoBarPosition.TOP_RIGHT, duration=2500, parent=self.window())

    def sync_save_button(self) -> None:
        self.btn_save.setEnabled(self.ctrl.is_preset_dirty)

    def _save_preset(self) -> None:
        out = self.ctrl.save_active_preset()
        self.sync_save_button()
        self.presetChanged.emit()
        InfoBar.success("已保存预设", f"配置已写入：{os.path.basename(out)}", position=InfoBarPosition.TOP_RIGHT, duration=2200, parent=self.window())

    def _open_music_dir(self) -> None:
        mdir = self.ctrl.user_config.music_dir or os.path.join(self.ctrl.base_dir, "audio")
        os.makedirs(mdir, exist_ok=True)
        try:
            os.startfile(mdir)
        except Exception as exc:
            InfoBar.error("打开目录失败", str(exc), position=InfoBarPosition.TOP_RIGHT, duration=3000, parent=self.window())

    def _pick_music_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "选择本地音乐文件夹（直接读取，不复制原文件）", self.ctrl.user_config.music_dir or self.ctrl.base_dir
        )
        if not folder:
            return
        rep = self.ctrl.set_music_dir(folder)
        self.reload_all(notify_missing=False)
        self.presetChanged.emit()
        if rep.missing_files:
            self._show_missing_prompt_if_needed(rep)
        else:
            InfoBar.success("匹配完成", f"已成功匹配全部 {rep.matched_tracks} 首曲目！", position=InfoBarPosition.TOP_RIGHT, duration=2500, parent=self.window())

    def _rescan_music(self) -> None:
        rep = self.ctrl.refresh_preset_binding()
        self.reload_all(notify_missing=False)
        self.presetChanged.emit()
        if rep.missing_files:
            self._show_missing_prompt_if_needed(rep)
        else:
            InfoBar.success("重新匹配完成", f"全部 {rep.matched_tracks} 首曲目已就绪。", position=InfoBarPosition.TOP_RIGHT, duration=2000, parent=self.window())

    def _on_mode_changed(self, idx: int) -> None:
        if 0 <= idx < len(PLAY_MODE_OPTIONS):
            self.ctrl.preset.phases[self._current_phase_id].play_mode = PLAY_MODE_OPTIONS[idx][0]
            self.ctrl.refresh_preset_binding()
            self.presetChanged.emit()

    def _on_avoid_boss_toggled(self, checked: bool) -> None:
        self.ctrl.preset.phases["boss_battle"].avoid_same_as = "boss_prep" if checked else None
        self.ctrl.refresh_preset_binding()
        self.presetChanged.emit()

    def _add_local_tracks(self) -> None:
        filt = "音频文件 (*.mp3 *.wav *.flac *.ogg *.m4a)"
        files, _ = QFileDialog.getOpenFileNames(
            self, "选择要添加的本地音频", self.ctrl.user_config.music_dir or self.ctrl.base_dir, filt
        )
        if files:
            self._append_track_paths(files)

    def _on_files_dropped(self, files: List[str]) -> None:
        self._append_track_paths(files)

    def _append_track_paths(self, files: List[str]) -> None:
        pid = self._current_phase_id
        mdir = os.path.abspath(self.ctrl.user_config.music_dir) if self.ctrl.user_config.music_dir else ""
        for fp in files:
            abs_fp = os.path.abspath(fp)
            if mdir and os.path.commonpath([mdir, abs_fp]) == mdir:
                file_ref = os.path.basename(abs_fp)
            else:
                file_ref = abs_fp
            stem = os.path.splitext(os.path.basename(abs_fp))[0]
            self.ctrl.preset.phases[pid].tracks.append(TrackEntry(file=file_ref, name=stem))

        self.ctrl.refresh_preset_binding()
        self.reload_all(notify_missing=False)
        self.presetChanged.emit()

    def _toggle_preview_track(self, path: Optional[str], trk: TrackEntry, trk_key: str) -> None:
        if not path:
            return
        st = self.ctrl.engine.get_playback_status()
        if st.playing and st.is_preview and self._previewing_key == trk_key:
            self.ctrl.engine.stop(fade_sec=0.18)
            self._previewing_key = None
            self._apply_play_button_icons()
            return

        try:
            self.ctrl.engine.preview_segment(
                path, trk.display_name, trk.start_sec, trk.end_sec, trk.gain_db
            )
            self._previewing_key = trk_key
            self._apply_play_button_icons()
        except Exception as exc:
            self._previewing_key = None
            self._apply_play_button_icons()
            InfoBar.error(
                "试听失败",
                f"无法解码音频 {os.path.basename(path)}：{exc}",
                position=InfoBarPosition.TOP_RIGHT,
                duration=3500,
                parent=self.window(),
            )

    def _sync_play_buttons(self) -> None:
        if self._previewing_key is None:
            return
        st = self.ctrl.engine.get_playback_status()
        if not (st.playing and st.is_preview):
            self._previewing_key = None
            self._apply_play_button_icons()

    def _apply_play_button_icons(self) -> None:
        for (_, idx), (btn, idx_lbl, k) in self._play_buttons.items():
            playing = bool(self._previewing_key and k == self._previewing_key)
            btn.setIcon(FluentIcon.PAUSE if playing else FluentIcon.PLAY)
            btn.setText("暂停" if playing else "试听")
            self._style_index_badge(idx_lbl, idx, True, playing)

    def _open_trimmer(self, pid: str, idx: int, resolved_path: Optional[str]) -> None:
        if not resolved_path:
            return
        trk = self.ctrl.preset.phases[pid].tracks[idx]
        dlg = TrimmerDialog(self.ctrl.engine, trk, resolved_path, parent=self.window())
        if dlg.exec():
            self.ctrl.preset.phases[pid].tracks[idx] = dlg.result_entry()
            self.ctrl.refresh_preset_binding()
            self._refresh_phase_editor()
            self.presetChanged.emit()

    def _duplicate_track(self, pid: str, idx: int) -> None:
        tracks = self.ctrl.preset.phases[pid].tracks
        orig = tracks[idx]
        copy_trk = TrackEntry(
            file=orig.file,
            name=f"{orig.display_name} (片段)",
            start_sec=orig.start_sec,
            end_sec=orig.end_sec,
            gain_db=orig.gain_db,
        )
        tracks.insert(idx + 1, copy_trk)
        self.ctrl.refresh_preset_binding()
        self.reload_all(notify_missing=False)
        self.presetChanged.emit()

    def _replace_track_file(self, pid: str, idx: int) -> None:
        filt = "音频文件 (*.mp3 *.wav *.flac *.ogg *.m4a)"
        fp, _ = QFileDialog.getOpenFileName(
            self, "替换本地音频文件", self.ctrl.user_config.music_dir or self.ctrl.base_dir, filt
        )
        if not fp:
            return
        abs_fp = os.path.abspath(fp)
        mdir = os.path.abspath(self.ctrl.user_config.music_dir) if self.ctrl.user_config.music_dir else ""
        if mdir and os.path.commonpath([mdir, abs_fp]) == mdir:
            self.ctrl.preset.phases[pid].tracks[idx].file = os.path.basename(abs_fp)
        else:
            self.ctrl.preset.phases[pid].tracks[idx].file = abs_fp
        self.ctrl.refresh_preset_binding()
        self.reload_all(notify_missing=False)
        self.presetChanged.emit()

    def _move_track(self, pid: str, idx: int, delta: int) -> None:
        tracks = self.ctrl.preset.phases[pid].tracks
        nxt = idx + delta
        if 0 <= nxt < len(tracks):
            tracks[idx], tracks[nxt] = tracks[nxt], tracks[idx]
            self.ctrl.refresh_preset_binding()
            self._refresh_phase_editor()
            self.presetChanged.emit()

    def _delete_track(self, pid: str, idx: int) -> None:
        tracks = self.ctrl.preset.phases[pid].tracks
        if 0 <= idx < len(tracks):
            tracks.pop(idx)
            self.ctrl.refresh_preset_binding()
            self.reload_all(notify_missing=False)
            self.presetChanged.emit()
