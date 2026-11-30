"""
Audio & Transition FX Page:
Every audio transition and DSP parameter internalized as clean, real-time sliders:
- Crossfade fade-in / fade-out / resume rewind
- Decision overlay Low-Pass Filter (enable, cutoff Hz, gain drop, sweep durations)
  with LIVE audition so user hears slider changes immediately
- Auto-loudness target LUFS & optional game-audio WASAPI ducking compat mode
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget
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
)

from core.controller import AppController
from core.presets import AudioFxConfig
from gui.widgets import CleanDoubleSpinBox as DoubleSpinBox


class AudioFxPage(ScrollArea):
    fxChanged = Signal()

    def __init__(self, controller: AppController, parent=None) -> None:
        super().__init__(parent)
        self.ctrl = controller
        self.setObjectName("audioFxPage")
        self.setWidgetResizable(True)
        self.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        container = QWidget()
        container.setStyleSheet("background: transparent;")
        self.setWidget(container)

        lay = QVBoxLayout(container)
        lay.setContentsMargins(28, 24, 28, 28)
        lay.setSpacing(16)

        # Header + live audition bar
        hdr = QHBoxLayout()
        hdr_text = QVBoxLayout()
        hdr_text.addWidget(SubtitleLabel("听感与过渡设置"))
        hdr_text.addWidget(CaptionLabel("所有参数均会随「导出预设」一同保存，拖动滑块可实时听出变化。"))
        hdr.addLayout(hdr_text, 1)

        self.aud_play_btn = PushButton(FluentIcon.PLAY, "试听准备曲目")
        self.aud_play_btn.clicked.connect(self._toggle_audition)
        self.aud_lpf_btn = PushButton("切换低通试听")
        self.aud_lpf_btn.clicked.connect(self._toggle_audition_lpf)
        btn_reset = PushButton("恢复推荐默认")
        btn_reset.clicked.connect(self._reset_defaults)
        self.btn_save = PrimaryPushButton(FluentIcon.SAVE, "写入当前预设")
        self.btn_save.clicked.connect(self._save_to_preset)
        self.btn_save.setEnabled(False)
        hdr.addWidget(self.aud_play_btn)
        hdr.addWidget(self.aud_lpf_btn)
        hdr.addWidget(btn_reset)
        hdr.addWidget(self.btn_save)
        lay.addLayout(hdr)

        # Card 1: Crossfade & Pause Transition
        fade_card = CardWidget()
        f_lay = QVBoxLayout(fade_card)
        f_lay.setContentsMargins(22, 18, 22, 18)
        f_lay.setSpacing(12)
        f_lay.addWidget(StrongBodyLabel("切歌平滑过渡（淡出 → 短暂停顿 → 淡入）"))
        f_lay.addWidget(CaptionLabel("设置「切歌停顿」> 0 时，会先将旧曲淡出并留出片刻呼吸停顿再推入新曲，避免两首歌旋律打架；设为 0 则重叠交叉淡化。"))

        r1 = QHBoxLayout()
        r1.setSpacing(12)
        r1.addWidget(BodyLabel("淡出 (秒)"))
        self.fade_out_spin = DoubleSpinBox()
        self.fade_out_spin.setFixedWidth(105)
        self.fade_out_spin.setRange(0.2, 4.0)
        self.fade_out_spin.setSingleStep(0.1)
        self.fade_out_spin.setDecimals(1)
        self.fade_out_spin.valueChanged.connect(self._on_any_changed)
        r1.addWidget(self.fade_out_spin)

        r1.addSpacing(4)
        r1.addWidget(BodyLabel("切歌停顿 (秒)"))
        self.gap_spin = DoubleSpinBox()
        self.gap_spin.setFixedWidth(105)
        self.gap_spin.setRange(0.0, 3.0)
        self.gap_spin.setSingleStep(0.1)
        self.gap_spin.setDecimals(1)
        self.gap_spin.valueChanged.connect(self._on_any_changed)
        r1.addWidget(self.gap_spin)

        r1.addSpacing(4)
        r1.addWidget(BodyLabel("淡入 (秒)"))
        self.fade_in_spin = DoubleSpinBox()
        self.fade_in_spin.setFixedWidth(105)
        self.fade_in_spin.setRange(0.2, 4.0)
        self.fade_in_spin.setSingleStep(0.1)
        self.fade_in_spin.setDecimals(1)
        self.fade_in_spin.valueChanged.connect(self._on_any_changed)
        r1.addWidget(self.fade_in_spin)

        r1.addSpacing(4)
        r1.addWidget(BodyLabel("续播回退 (秒)"))
        self.rewind_spin = DoubleSpinBox()
        self.rewind_spin.setFixedWidth(105)
        self.rewind_spin.setRange(0.0, 3.0)
        self.rewind_spin.setSingleStep(0.1)
        self.rewind_spin.setDecimals(1)
        self.rewind_spin.valueChanged.connect(self._on_any_changed)
        r1.addWidget(self.rewind_spin)
        r1.addStretch(1)
        f_lay.addLayout(r1)
        lay.addWidget(fade_card)

        # Card 2: Decision Low-Pass Filter
        lpf_card = CardWidget()
        l_lay = QVBoxLayout(lpf_card)
        l_lay.setContentsMargins(22, 18, 22, 18)
        l_lay.setSpacing(14)

        l_hdr = QHBoxLayout()
        l_hdr_col = QVBoxLayout()
        l_hdr_col.addWidget(StrongBodyLabel("悬赏 / 奖励弹窗低通下潜效果"))
        l_hdr_col.addWidget(CaptionLabel("进入「悬赏决策 / 道具补给 / 奖励选择」时柔和削减高频，回到准备界面后缓缓恢复清晰。"))
        l_hdr.addLayout(l_hdr_col, 1)
        self.lpf_switch = SwitchButton()
        self.lpf_switch.checkedChanged.connect(self._on_any_changed)
        l_hdr.addWidget(self.lpf_switch)
        l_lay.addLayout(l_hdr)

        # Cutoff slider
        hz_row = QHBoxLayout()
        hz_row.setSpacing(12)
        hz_row.addWidget(BodyLabel("截止频率"))
        hz_row.addWidget(CaptionLabel("较闷 450Hz"))
        self.cutoff_slider = Slider(Qt.Orientation.Horizontal)
        self.cutoff_slider.setRange(450, 2400)
        self.cutoff_slider.valueChanged.connect(self._on_cutoff_changed)
        hz_row.addWidget(self.cutoff_slider, 1)
        hz_row.addWidget(CaptionLabel("轻柔 2400Hz"))
        self.cutoff_val = StrongBodyLabel("1150 Hz")
        self.cutoff_val.setFixedWidth(72)
        hz_row.addWidget(self.cutoff_val)
        l_lay.addLayout(hz_row)

        # LPF gain & sweep durations
        l_sub = QHBoxLayout()
        l_sub.setSpacing(12)
        l_sub.addWidget(BodyLabel("压低音量 (dB)"))
        self.lpf_gain_spin = DoubleSpinBox()
        self.lpf_gain_spin.setFixedWidth(120)
        self.lpf_gain_spin.setRange(-6.0, 0.0)
        self.lpf_gain_spin.setSingleStep(0.3)
        self.lpf_gain_spin.setDecimals(1)
        self.lpf_gain_spin.valueChanged.connect(self._on_any_changed)
        l_sub.addWidget(self.lpf_gain_spin)

        l_sub.addSpacing(8)
        l_sub.addWidget(BodyLabel("进入耗时 (秒)"))
        self.lpf_in_spin = DoubleSpinBox()
        self.lpf_in_spin.setFixedWidth(120)
        self.lpf_in_spin.setRange(0.2, 2.5)
        self.lpf_in_spin.setSingleStep(0.1)
        self.lpf_in_spin.setDecimals(2)
        self.lpf_in_spin.valueChanged.connect(self._on_any_changed)
        l_sub.addWidget(self.lpf_in_spin)

        l_sub.addSpacing(8)
        l_sub.addWidget(BodyLabel("恢复耗时 (秒)"))
        self.lpf_out_spin = DoubleSpinBox()
        self.lpf_out_spin.setFixedWidth(120)
        self.lpf_out_spin.setRange(0.2, 3.0)
        self.lpf_out_spin.setSingleStep(0.1)
        self.lpf_out_spin.setDecimals(2)
        self.lpf_out_spin.valueChanged.connect(self._on_any_changed)
        l_sub.addWidget(self.lpf_out_spin)
        l_sub.addStretch(1)
        l_lay.addLayout(l_sub)
        lay.addWidget(lpf_card)

        # Card 3: Loudness & Game Audio Collaboration
        loud_card = CardWidget()
        ld_lay = QVBoxLayout(loud_card)
        ld_lay.setContentsMargins(22, 18, 22, 18)
        ld_lay.setSpacing(14)
        ld_lay.addWidget(StrongBodyLabel("响度统一与游戏音频协同"))

        r_loud = QHBoxLayout()
        r_loud.setSpacing(14)
        r_loud_txt = QVBoxLayout()
        r_loud_txt.addWidget(BodyLabel("自动平衡各首歌曲响度（推荐开启）"))
        r_loud_txt.addWidget(CaptionLabel("免重编码实时补偿不同来源曲目的响度差异，防止某首歌突然偏响或偏轻。"))
        r_loud.addLayout(r_loud_txt, 1)
        self.loud_switch = SwitchButton()
        self.loud_switch.checkedChanged.connect(self._on_any_changed)
        r_loud.addWidget(self.loud_switch)
        r_loud.addWidget(BodyLabel("目标"))
        self.lufs_spin = DoubleSpinBox()
        self.lufs_spin.setFixedWidth(125)
        self.lufs_spin.setRange(-20.0, -9.0)
        self.lufs_spin.setSingleStep(0.5)
        self.lufs_spin.setDecimals(1)
        self.lufs_spin.setSuffix(" LUFS")
        self.lufs_spin.valueChanged.connect(self._on_any_changed)
        r_loud.addWidget(self.lufs_spin)
        ld_lay.addLayout(r_loud)

        r_duck = QHBoxLayout()
        r_duck.setSpacing(14)
        r_duck_txt = QVBoxLayout()
        r_duck_txt.addWidget(BodyLabel("兼容模式：自动压低游戏进程音量"))
        r_duck_txt.addWidget(CaptionLabel("默认关闭（推荐游戏内将「音乐」调为 0）。若意外崩溃导致游戏静音，重新打开本软件会自动恢复，也可点右侧按钮手动恢复。"))
        r_duck.addLayout(r_duck_txt, 1)
        self.duck_switch = SwitchButton()
        self.duck_switch.checkedChanged.connect(self._on_any_changed)
        btn_restore_vol = PushButton("一键恢复游戏音量")
        btn_restore_vol.clicked.connect(self._restore_game_vol)
        r_duck.addWidget(self.duck_switch)
        r_duck.addWidget(btn_restore_vol)
        ld_lay.addLayout(r_duck)
        lay.addWidget(loud_card)

        lay.addStretch(1)
        self.load_from_preset()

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
            self.aud_play_btn.setText("试听准备曲目")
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
        InfoBar.success("已写入预设", f"音效与过渡参数已保存到 {out}", position=InfoBarPosition.TOP_RIGHT, duration=2200, parent=self.window())
