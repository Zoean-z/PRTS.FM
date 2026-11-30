"""
4-Step First-Run Onboarding Guide Dialog (新手向导).
Explains in 4 concise, visual cards how to:
1. Drop downloaded music into the built-in `audio/` folder
2. Switch/import `.json` presets & use the waveform arrow-key trimmer
3. Mute in-game music (keep SFX & voices) in Arknights settings
4. Start monitoring and enjoy automatic 8-phase BGM + Low-Pass muffle
"""
from __future__ import annotations

import os
from typing import Callable, List, Tuple

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    CardWidget,
    CheckBox,
    FluentIcon,
    PrimaryPushButton,
    PushButton,
    StrongBodyLabel,
    SubtitleLabel,
    TitleLabel,
    isDarkTheme,
)

GUIDE_STEPS: List[Tuple[str, str, str, List[str]]] = [
    (
        "1 / 4",
        "把音乐放进软件自带的 audio 文件夹",
        "无需复杂配置，下载好的音乐直接放进软件目录下的 audio 文件夹即可。",
        [
            "• 支持 .mp3 / .wav / .flac / .ogg 等常见本地音频格式。",
            "• 软件会自动按「文件名」递归匹配（放在子文件夹里也能认出来）。",
            "• 不会改动你的原始音频文件；如果以后想换别的电脑目录，也可以在「预设与曲库」里随时更换。",
        ],
    ),
    (
        "2 / 4",
        "预设即整套配置，支持一键导入与无损裁剪",
        "内置默认「英雄联盟 S 赛主题音乐集」预设，也支持导入/导出 .json 分享给朋友。",
        [
            "• 导入别人的 .json 预设后，软件会自动匹配同名音频并同步全部裁剪点与过渡参数。",
            "• 若本地缺少某几首歌，选中预设时会明确提示缺失曲目清单，不会影响其他歌曲正常播放。",
            "• 点击曲目旁的「裁剪」可打开波形裁剪器，拖动起点/终点后可用 ← / → 方向键按 0.1 秒精细微调。",
        ],
    ),
    (
        "3 / 4",
        "推荐在游戏内关闭「音乐」，保留音效与语音",
        "这样既能听到干员技能音效和语音，又能让本工具全程接管各阶段 BGM。",
        [
            "• 打开《明日方舟》设置 → 声音 → 将「音乐」拉到 0，保留「音效」与「语音」。",
            "• 如果暂时不想改游戏设置，也可以在左侧「听感与过渡」中开启兼容模式，让软件自动压低游戏进程音量。",
            "• 软件采用纯视觉图像识别，不修改任何游戏文件、不注入进程，安全无风险。",
        ],
    ),
    (
        "4 / 4",
        "点击「开始监听」，直接开打！",
        "支持官方 PC 端窗口化与全屏游玩，自动识别 8 个阶段并丝滑过渡。",
        [
            "• 常规准备 / 战斗默认「列表循环（断点续播）」，整局连贯听完整首歌不跳戏。",
            "• 进入「悬赏决策 / 道具补给 / 奖励选择」弹窗时，音乐自动低通下潜，返回准备后缓缓恢复清晰。",
            "• 点击窗口右上角关闭时可自动缩小到右下角系统托盘，安静在后台陪伴对局。",
        ],
    ),
]


class GuideDialog(QDialog):
    def __init__(
        self,
        music_dir: str,
        dont_show_again_checked: bool = True,
        on_open_audio_dir: Callable[[], None] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.music_dir = music_dir
        self._on_open_audio_dir = on_open_audio_dir
        self._step = 0

        self.setWindowTitle("新手向导 · 卫戍协议动态 BGM 管理器")
        self.resize(620, 430)

        dark = isDarkTheme()
        self.setStyleSheet(
            "QDialog { background-color: #181B20; color: #F1F5F9; }"
            if dark
            else "QDialog { background-color: #FAFBFD; color: #1E293B; }"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(26, 22, 26, 20)
        root.setSpacing(14)

        # Header
        hdr = QHBoxLayout()
        hdr.addWidget(TitleLabel("欢迎使用 · 快速上手"))
        hdr.addStretch(1)
        self.step_pill = QLabel("1 / 4")
        self.step_pill.setStyleSheet(
            "QLabel { background: rgba(14, 159, 139, 0.16); color: #0E9F8B; "
            "border: 1px solid rgba(14, 159, 139, 0.4); border-radius: 10px; "
            "padding: 3px 12px; font-size: 12px; font-weight: 600; }"
        )
        hdr.addWidget(self.step_pill)
        root.addLayout(hdr)

        # Stacked step cards
        self.stack = QStackedWidget()
        for idx, (_tag, heading, lead, bullets) in enumerate(GUIDE_STEPS):
            page = QWidget()
            p_lay = QVBoxLayout(page)
            p_lay.setContentsMargins(0, 0, 0, 0)

            card = CardWidget()
            c_lay = QVBoxLayout(card)
            c_lay.setContentsMargins(22, 20, 22, 20)
            c_lay.setSpacing(10)

            c_lay.addWidget(SubtitleLabel(heading))
            lead_lbl = StrongBodyLabel(lead)
            lead_lbl.setWordWrap(True)
            c_lay.addWidget(lead_lbl)
            c_lay.addSpacing(4)

            for b in bullets:
                bl = BodyLabel(b)
                bl.setWordWrap(True)
                c_lay.addWidget(bl)

            if idx == 0:
                c_lay.addSpacing(6)
                open_row = QHBoxLayout()
                btn_open = PushButton(FluentIcon.FOLDER, "立即打开 audio 文件夹")
                btn_open.clicked.connect(self._open_dir)
                dir_cap = CaptionLabel(self.music_dir)
                open_row.addWidget(btn_open)
                open_row.addSpacing(8)
                open_row.addWidget(dir_cap, 1)
                c_lay.addLayout(open_row)

            c_lay.addStretch(1)
            p_lay.addWidget(card)
            self.stack.addWidget(page)

        root.addWidget(self.stack, 1)

        # Step indicator dots
        dots_row = QHBoxLayout()
        dots_row.addStretch(1)
        self._dots: List[QLabel] = []
        for _ in range(len(GUIDE_STEPS)):
            dot = QLabel("●")
            dot.setAlignment(Qt.AlignmentFlag.AlignCenter)
            dots_row.addWidget(dot)
            self._dots.append(dot)
        dots_row.addStretch(1)
        root.addLayout(dots_row)

        # Footer controls
        foot = QHBoxLayout()
        self.skip_chk = CheckBox("下次启动不再自动弹出")
        self.skip_chk.setChecked(dont_show_again_checked)
        foot.addWidget(self.skip_chk)
        foot.addStretch(1)

        self.btn_prev = PushButton("上一步")
        self.btn_prev.clicked.connect(self._prev)
        self.btn_next = PrimaryPushButton("下一步")
        self.btn_next.clicked.connect(self._next)
        foot.addWidget(self.btn_prev)
        foot.addWidget(self.btn_next)
        root.addLayout(foot)

        self._update_step_ui()

    def _open_dir(self) -> None:
        os.makedirs(self.music_dir, exist_ok=True)
        if self._on_open_audio_dir:
            self._on_open_audio_dir()
        else:
            try:
                os.startfile(self.music_dir)
            except Exception:
                pass

    def _prev(self) -> None:
        if self._step > 0:
            self._step -= 1
            self._update_step_ui()

    def _next(self) -> None:
        if self._step < len(GUIDE_STEPS) - 1:
            self._step += 1
            self._update_step_ui()
        else:
            self.accept()

    def _update_step_ui(self) -> None:
        self.stack.setCurrentIndex(self._step)
        self.step_pill.setText(GUIDE_STEPS[self._step][0])
        self.btn_prev.setVisible(self._step > 0)
        self.btn_next.setText("开始使用" if self._step == len(GUIDE_STEPS) - 1 else "下一步")
        for i, dot in enumerate(self._dots):
            if i == self._step:
                dot.setStyleSheet("color: #0E9F8B; font-size: 13px; padding: 0 3px;")
            else:
                dot.setStyleSheet("color: rgba(148, 163, 184, 0.45); font-size: 10px; padding: 0 3px;")

    @property
    def dont_show_again(self) -> bool:
        return self.skip_chk.isChecked()
