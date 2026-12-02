"""
Audio & Transition FX Page:
Structured, max-width-centered Windows 11 / Linear-style settings layout:
- 2x2 aligned grid for Crossfade & Breath-Gap parameters (with unit suffixes)
- Real-time Decision Low-Pass Filter card with live audition
- Loudness normalization & crash-safe WASAPI game volume collaboration
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QVBoxLayout, QWidget
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    CardWidget,
    FluentIcon,
    InfoBar,
    InfoBarPosition,
    PrimaryPushButton,
    PushButton,
    ScrollArea,
    Slider,
    StrongBodyLabel,
    SubtitleLabel,
    SwitchButton,
    isDarkTheme,
    qconfig,
)

from core.controller import AppController
from core.presets import AudioFxConfig
from gui.widgets import (
    CardDivider,
    CleanDoubleSpinBox as DoubleSpinBox,
    SettingRow,
    make_centered_scroll_body,
)


def _mini_param_cell(title: str, hint: str, spin: DoubleSpinBox) -> QWidget:
    cell = QWidget()
    cell.setStyleSheet("background: transparent;")
    lay = QHBoxLayout(cell)
    lay.setContentsMargins(0, 2, 0, 2)
    lay.setSpacing(12)

    col = QVBoxLayout()
    col.setContentsMargins(0, 0, 0, 0)
    col.setSpacing(2)
    col.addWidget(BodyLabel(title))
    cap = CaptionLabel(hint)
    cap.setStyleSheet("color: #94A3B8;" if isDarkTheme() else "color: #64748B;")
    qconfig.themeChanged.connect(
        lambda *_: cap.setStyleSheet("color: #94A3B8;" if isDarkTheme() else "color: #64748B;")
    )
    col.addWidget(cap)
    lay.addLayout(col, 1)
    lay.addWidget(spin)
    return cell


class AudioFxPage(ScrollArea):
    fxChanged = Signal()

    def __init__(self, controller: AppController, parent=None) -> None:
        super().__init__(parent)
        self.ctrl = controller
        self.setObjectName("audioFxPage")

        lay = make_centered_scroll_body(self, max_width=900, margins=(32, 22, 32, 28), spacing=16)

        # Header + live audition bar
        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        hdr_text = QVBoxLayout()
        hdr_text.setSpacing(2)
        hdr_text.addWidget(SubtitleLabel("听感与过渡"))
        self.hdr_sub = CaptionLabel("所有参数随当前预设一同保存，拖动滑块可实时听出变化。")
        hdr_text.addWidget(self.hdr_sub)
        hdr.addLayout(hdr_text, 1)

        self.aud_play_btn = PushButton(FluentIcon.PLAY, "试听准备曲")
        self.aud_play_btn.setFixedHeight(34)
        self.aud_play_btn.clicked.connect(self._toggle_audition)

        self.aud_lpf_btn = PushButton("切换低通")
        self.aud_lpf_btn.setFixedHeight(34)
        self.aud_lpf_btn.clicked.connect(self._toggle_audition_lpf)

        btn_reset = PushButton("恢复默认")
        btn_reset.setFixedHeight(34)
        btn_reset.clicked.connect(self._reset_defaults)

        self.btn_save = PrimaryPushButton(FluentIcon.SAVE, "保存预设")
        self.btn_save.setFixedHeight(34)
        self.btn_save.clicked.connect(self._save_to_preset)
        self.btn_save.setEnabled(False)

        hdr.addWidget(self.aud_play_btn)
        hdr.addWidget(self.aud_lpf_btn)
        hdr.addWidget(btn_reset)
        hdr.addWidget(self.btn_save)
        lay.addLayout(hdr)

        # ==================================================================
        # Card 1: Crossfade & Pause Transition (2x2 Structured Grid)
        # ==================================================================
        fade_card = CardWidget()
        f_lay = QVBoxLayout(fade_card)
        f_lay.setContentsMargins(22, 18, 22, 18)
        f_lay.setSpacing(12)
        f_lay.addWidget(StrongBodyLabel("切歌平滑过渡"))

        self.fade_out_spin = DoubleSpinBox()
        self.fade_out_spin.setFixedWidth(116)
        self.fade_out_spin.setRange(0.2, 4.0)
        self.fade_out_spin.setSingleStep(0.1)
        self.fade_out_spin.setDecimals(1)
        self.fade_out_spin.setSuffix(" 秒")
        self.fade_out_spin.valueChanged.connect(self._on_any_changed)

        self.gap_spin = DoubleSpinBox()
        self.gap_spin.setFixedWidth(116)
        self.gap_spin.setRange(0.0, 3.0)
        self.gap_spin.setSingleStep(0.1)
        self.gap_spin.setDecimals(1)
        self.gap_spin.setSuffix(" 秒")
        self.gap_spin.valueChanged.connect(self._on_any_changed)

        self.fade_in_spin = DoubleSpinBox()
        self.fade_in_spin.setFixedWidth(116)
        self.fade_in_spin.setRange(0.2, 4.0)
        self.fade_in_spin.setSingleStep(0.1)
        self.fade_in_spin.setDecimals(1)
        self.fade_in_spin.setSuffix(" 秒")
        self.fade_in_spin.valueChanged.connect(self._on_any_changed)

        self.rewind_spin = DoubleSpinBox()
        self.rewind_spin.setFixedWidth(116)
        self.rewind_spin.setRange(0.0, 3.0)
        self.rewind_spin.setSingleStep(0.1)
        self.rewind_spin.setDecimals(1)
        self.rewind_spin.setSuffix(" 秒")
        self.rewind_spin.valueChanged.connect(self._on_any_changed)

        grid = QGridLayout()
        grid.setHorizontalSpacing(36)
        grid.setVerticalSpacing(10)
        grid.addWidget(_mini_param_cell("淡出时长", "旧曲退出时的平滑衰减时间", self.fade_out_spin), 0, 0)
        grid.addWidget(_mini_param_cell("切歌呼吸停顿", "两首歌之间的短暂留白，避免旋律打架", self.gap_spin), 0, 1)
        grid.addWidget(CardDivider(), 1, 0, 1, 2)
        grid.addWidget(_mini_param_cell("淡入时长", "新曲切入时的柔和推起时间", self.fade_in_spin), 2, 0)
        grid.addWidget(_mini_param_cell("断点续播回退", "回到准备/战斗续播时轻微回退更连贯", self.rewind_spin), 2, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        f_lay.addLayout(grid)
        lay.addWidget(fade_card)

        # ==================================================================
        # Card 2: Decision Low-Pass Filter
        # ==================================================================
        lpf_card = CardWidget()
        l_lay = QVBoxLayout(lpf_card)
        l_lay.setContentsMargins(22, 18, 22, 18)
        l_lay.setSpacing(12)

        lpf_top = SettingRow(
            "悬赏 / 补给弹窗低通下潜",
            "进入「悬赏决策 / 道具补给 / 战术决策」时柔和滤除高频，返回准备界面后恢复清晰",
        )
        self.lpf_switch = SwitchButton()
        self.lpf_switch.setOnText("")
        self.lpf_switch.setOffText("")
        self.lpf_switch.checkedChanged.connect(self._on_any_changed)
        lpf_top.add_control(self.lpf_switch)
        l_lay.addWidget(lpf_top)
        l_lay.addWidget(CardDivider())

        hz_row = QHBoxLayout()
        hz_row.setSpacing(12)
        hz_row.addWidget(BodyLabel("截止频率"))
        self.hz_low_lbl = CaptionLabel("较闷 450Hz")
        hz_row.addWidget(self.hz_low_lbl)
        self.cutoff_slider = Slider(Qt.Orientation.Horizontal)
        self.cutoff_slider.setRange(450, 2400)
        self.cutoff_slider.valueChanged.connect(self._on_cutoff_changed)
        hz_row.addWidget(self.cutoff_slider, 1)
        self.hz_high_lbl = CaptionLabel("轻柔 2400Hz")
        hz_row.addWidget(self.hz_high_lbl)
        self.cutoff_val = StrongBodyLabel("1150 Hz")
        self.cutoff_val.setFixedWidth(72)
        self.cutoff_val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        hz_row.addWidget(self.cutoff_val)
        l_lay.addLayout(hz_row)
        l_lay.addWidget(CardDivider())

        self.lpf_gain_spin = DoubleSpinBox()
        self.lpf_gain_spin.setFixedWidth(116)
        self.lpf_gain_spin.setRange(-6.0, 0.0)
        self.lpf_gain_spin.setSingleStep(0.3)
        self.lpf_gain_spin.setDecimals(1)
        self.lpf_gain_spin.setSuffix(" dB")
        self.lpf_gain_spin.valueChanged.connect(self._on_any_changed)

        self.lpf_in_spin = DoubleSpinBox()
        self.lpf_in_spin.setFixedWidth(116)
        self.lpf_in_spin.setRange(0.2, 2.5)
        self.lpf_in_spin.setSingleStep(0.1)
        self.lpf_in_spin.setDecimals(2)
        self.lpf_in_spin.setSuffix(" 秒")
        self.lpf_in_spin.valueChanged.connect(self._on_any_changed)

        self.lpf_out_spin = DoubleSpinBox()
        self.lpf_out_spin.setFixedWidth(116)
        self.lpf_out_spin.setRange(0.2, 3.0)
        self.lpf_out_spin.setSingleStep(0.1)
        self.lpf_out_spin.setDecimals(2)
        self.lpf_out_spin.setSuffix(" 秒")
        self.lpf_out_spin.valueChanged.connect(self._on_any_changed)

        l_grid = QGridLayout()
        l_grid.setHorizontalSpacing(36)
        l_grid.setVerticalSpacing(10)
        l_grid.addWidget(_mini_param_cell("进入下潜耗时", "弹窗出现时高频柔和滤除时间", self.lpf_in_spin), 0, 0)
        l_grid.addWidget(_mini_param_cell("恢复清晰耗时", "回到准备界面时高频恢复时间", self.lpf_out_spin), 0, 1)
        l_grid.addWidget(CardDivider(), 1, 0, 1, 2)
        l_grid.addWidget(_mini_param_cell("下潜音量衰减", "进入决策弹窗时顺带轻微压低音量", self.lpf_gain_spin), 2, 0, 1, 2)
        l_grid.setColumnStretch(0, 1)
        l_grid.setColumnStretch(1, 1)
        l_lay.addLayout(l_grid)
        lay.addWidget(lpf_card)

        # ==================================================================
        # Card 3: Loudness & Game Audio Collaboration
        # ==================================================================
        loud_card = CardWidget()
        ld_lay = QVBoxLayout(loud_card)
        ld_lay.setContentsMargins(22, 18, 22, 18)
        ld_lay.setSpacing(12)
        ld_lay.addWidget(StrongBodyLabel("响度平衡与游戏音量协同"))

        r_loud = SettingRow(
            "自动平衡各首歌曲响度（推荐开启）",
            "实时对齐不同来源曲目的听感响度，防止切歌时忽大忽小",
        )
        self.lufs_spin = DoubleSpinBox()
        self.lufs_spin.setFixedWidth(130)
        self.lufs_spin.setRange(-20.0, -9.0)
        self.lufs_spin.setSingleStep(0.5)
        self.lufs_spin.setDecimals(1)
        self.lufs_spin.setSuffix(" LUFS")
        self.lufs_spin.valueChanged.connect(self._on_any_changed)
        self.loud_switch = SwitchButton()
        self.loud_switch.setOnText("")
        self.loud_switch.setOffText("")
        self.loud_switch.checkedChanged.connect(self._on_any_changed)
        r_loud.add_control(self.lufs_spin)
        r_loud.add_control(self.loud_switch)
        ld_lay.addWidget(r_loud)

        ld_lay.addWidget(CardDivider())

        r_duck = SettingRow(
            "兼容模式：自动压低游戏进程音量",
            "默认关闭（推荐在游戏设置中将音乐设为 0）；若意外退出导致静音，重开软件会自动恢复",
        )
        btn_restore_vol = PushButton("恢复游戏音量")
        btn_restore_vol.setFixedHeight(32)
        btn_restore_vol.clicked.connect(self._restore_game_vol)
        self.duck_switch = SwitchButton()
        self.duck_switch.setOnText("")
        self.duck_switch.setOffText("")
        self.duck_switch.checkedChanged.connect(self._on_any_changed)
        r_duck.add_control(btn_restore_vol)
        r_duck.add_control(self.duck_switch)
        ld_lay.addWidget(r_duck)

        lay.addWidget(loud_card)
        lay.addStretch(1)

        self._apply_muted_colors()
        qconfig.themeChanged.connect(self._apply_muted_colors)
        self.load_from_preset()

    def _apply_muted_colors(self, *_args) -> None:
        muted = "#94A3B8" if isDarkTheme() else "#64748B"
        self.hdr_sub.setStyleSheet(f"color: {muted};")
        self.hz_low_lbl.setStyleSheet(f"color: {muted};")
        self.hz_high_lbl.setStyleSheet(f"color: {muted};")

    def load_from_preset(self) -> None:
        fx = self.ctrl.preset.audio_fx
        widgets = (
            self.fade_in_spin,
            self.fade_out_spin,
            self.gap_spin,
            self.rewind_spin,
            self.lpf_switch,
            self.cutoff_slider,
            self.lpf_gain_spin,
            self.lpf_in_spin,
            self.lpf_out_spin,
            self.loud_switch,
            self.lufs_spin,
            self.duck_switch,
        )
        for w in widgets:
            w.blockSignals(True)

        self.fade_in_spin.setValue(float(fx.fade_in_sec))
        self.fade_out_spin.setValue(float(fx.fade_out_sec))
        self.gap_spin.setValue(float(fx.switch_gap_sec))
        self.rewind_spin.setValue(float(fx.rewind_sec))
        self.lpf_switch.setChecked(bool(fx.lpf_enabled))
        hz = int(round(fx.lpf_cutoff_hz))
        self.cutoff_slider.setValue(max(450, min(2400, hz)))
        self.cutoff_val.setText(f"{self.cutoff_slider.value()} Hz")
        self.lpf_gain_spin.setValue(float(fx.lpf_gain_db))
        self.lpf_in_spin.setValue(float(fx.lpf_in_sec))
        self.lpf_out_spin.setValue(float(fx.lpf_out_sec))
        self.loud_switch.setChecked(bool(fx.auto_loudness))
        self.lufs_spin.setValue(float(fx.target_lufs))
        self.duck_switch.setChecked(bool(fx.duck_game_audio))

        for w in widgets:
            w.blockSignals(False)

    def _on_cutoff_changed(self, val: int) -> None:
        self.cutoff_val.setText(f"{val} Hz")
        self._on_any_changed()

    def _on_any_changed(self, *_args) -> None:
        fx = self.ctrl.preset.audio_fx
        fx.fade_in_sec = round(self.fade_in_spin.value(), 2)
        fx.fade_out_sec = round(self.fade_out_spin.value(), 2)
        fx.switch_gap_sec = round(self.gap_spin.value(), 2)
        fx.rewind_sec = round(self.rewind_spin.value(), 2)
        fx.lpf_enabled = self.lpf_switch.isChecked()
        fx.lpf_cutoff_hz = float(self.cutoff_slider.value())
        fx.lpf_gain_db = round(self.lpf_gain_spin.value(), 2)
        fx.lpf_in_sec = round(self.lpf_in_spin.value(), 2)
        fx.lpf_out_sec = round(self.lpf_out_spin.value(), 2)
        fx.auto_loudness = self.loud_switch.isChecked()
        fx.target_lufs = round(self.lufs_spin.value(), 1)
        fx.duck_game_audio = self.duck_switch.isChecked()
        self.ctrl.apply_fx_live()
        self.fxChanged.emit()

    def _toggle_audition(self) -> None:
        st = self.ctrl.engine.get_playback_status()
        if st.playing:
            self.ctrl.engine.stop(fade_sec=0.3)
            self.aud_play_btn.setText("试听准备曲")
        else:
            trk = self.ctrl.engine.play_phase("prep", muffled=False)
            if trk:
                self.aud_play_btn.setText("停止试听")
            else:
                InfoBar.warning("无可试听曲目", "请先在「预设与曲库」中匹配准备阶段音频。", position=InfoBarPosition.TOP_RIGHT, duration=2500, parent=self.window())

    def _toggle_audition_lpf(self) -> None:
        st = self.ctrl.engine.get_playback_status()
        if not st.playing:
            trk = self.ctrl.engine.play_phase("prep", muffled=True)
            if trk:
                self.aud_play_btn.setText("停止试听")
            return
        self.ctrl.engine.set_muffled(not st.muffled)

    def _restore_game_vol(self) -> None:
        ok = self.ctrl.restore_game_volume_now()
        if ok:
            InfoBar.success("已恢复游戏音量", "已将明日方舟 Windows 音量混合器恢复至 100%。", position=InfoBarPosition.TOP_RIGHT, duration=2500, parent=self.window())
        else:
            InfoBar.info("未检测到游戏音频会话", "请确认明日方舟已启动；也可右键系统托盘喇叭 → 打开音量混合器手动拉回。", position=InfoBarPosition.TOP_RIGHT, duration=3500, parent=self.window())

    def _reset_defaults(self) -> None:
        self.ctrl.preset.audio_fx = AudioFxConfig()
        self.load_from_preset()
        self.ctrl.apply_fx_live()
        self.fxChanged.emit()
        InfoBar.success("已恢复推荐默认值", "淡出1.0s / 停顿0.5s / 淡入1.0s / 低通1150Hz / 响度-14.0 LUFS", position=InfoBarPosition.TOP_RIGHT, duration=2500, parent=self.window())

    def sync_save_button(self) -> None:
        self.btn_save.setEnabled(self.ctrl.is_preset_dirty)

    def _save_to_preset(self) -> None:
        out = self.ctrl.save_active_preset()
        self.sync_save_button()
        self.fxChanged.emit()
        InfoBar.success("已保存预设", f"音效与过渡参数已写入 {out}", position=InfoBarPosition.TOP_RIGHT, duration=2200, parent=self.window())
