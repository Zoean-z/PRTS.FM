# StrongholdBGM — AI Agent 一键配置指南

> 本文档专为 AI Agent（如 Antigravity、Claude Code、Cursor、Codex 等）编写。
> 当用户要求“帮我配置 / 启动 / 换歌 / 排查这个卫戍协议 BGM 工具”时，直接按本文档操作即可，无需翻查源码。

---

## 1. 程序概述与目录结构

本工具是《明日方舟》「卫戍协议」模式的**纯视觉识别动态 BGM 桌面客户端**（不注入进程、不修改游戏文件）。
便携版开箱即用，**无需安装 Python、ffmpeg 或 yt-dlp**。

```text
StrongholdBGM/
├── StrongholdBGM.exe          # 主程序（直接双击或由系统启动）
├── user_config.json           # 运行后生成（也可提前写入完成一键预配置）
├── presets/
│   └── lol_worlds_default.json # 默认预设：「英雄联盟 S 赛主题音乐集」
├── audio/                     # 本地音乐目录（默认按文件名递归自动匹配）
│   ├── bp/
│   ├── prep/
│   ├── battle/
│   ├── boss/
│   ├── hidden_prep/
│   ├── hidden_battle/
│   └── victory/
├── templates/                 # BP 与结算画面识别模板 PNG（勿删）
├── 使用说明.txt                # 面向普通用户的简明说明
└── AGENT_SETUP.md             # 本文件
```

---

## 2. 配置文件精确 Schema（Agent 可直接读写）

### A. `user_config.json`（位于 `StrongholdBGM.exe` 同级目录）

```json
{
  "music_dir": "./audio",
  "active_preset_path": "./presets/lol_worlds_default.json",
  "theme": "auto",
  "capture_mode": "auto",
  "fps": 3.0,
  "minimize_to_tray": true,
  "target_process": "",
  "onboarding_done": false
}
```

字段说明：
- `music_dir`：音乐文件夹路径（所有相对路径如 `./audio` 均严格以 **`StrongholdBGM.exe` 所在目录**为基准解析，不受快捷方式工作目录影响；留空也自动指向同级 `audio/`）。支持递归扫描 `.mp3` / `.wav` / `.flac` / `.ogg`。
- `active_preset_path`：当前激活的预设 `.json` 路径（同样以 `StrongholdBGM.exe` 所在目录为基准解析，默认指向 `presets/lol_worlds_default.json`）。
- `theme`：`"auto"`（跟随系统）| `"light"`（浅色）| `"dark"`（深色）。
- `capture_mode`：
  - `"auto"`（推荐：窗口化优先 `PrintWindow`，全屏自动切 `MSS`）
  - `"print_window"`（窗口化半遮挡仍可截）
  - `"mss"`（全屏 / 多显示器遇到黑屏时强制使用）
- `fps`：`2.0`（省电）| `3.0`（均衡推荐）| `5.0`（高灵敏）。
- `minimize_to_tray`：`true` 时点右上角 `×` 最小化到托盘；`false` 时直接退出。
- `target_process`：留空 `""` 时按优先级自动绑定 `Arknights.exe` > 常见模拟器（`MuMuPlayer.exe` / `dnplayer.exe` / `HD-Player.exe`）；如需指定其他模拟器可填进程名。
- `onboarding_done`：设为 `true` 可跳过首次启动的 4 步新手向导弹窗。

---

### B. 预设文件 `presets/<name>.json`

预设文件内化了所有曲目、无损裁剪点、播放策略、过渡与低通参数。修改后重启程序（或在软件里点「重新匹配」）即生效。

```json
{
  "preset_name": "英雄联盟 S 赛主题音乐集",
  "author": "默认预设",
  "version": "1.0",
  "description": "预设简介",
  "audio_fx": {
    "master_volume": 0.75,
    "fade_in_sec": 1.0,
    "fade_out_sec": 1.0,
    "switch_gap_sec": 0.5,
    "rewind_sec": 0.8,
    "lpf_enabled": true,
    "lpf_cutoff_hz": 1150.0,
    "lpf_gain_db": -1.2,
    "lpf_in_sec": 0.85,
    "lpf_out_sec": 1.45,
    "auto_loudness": true,
    "target_lufs": -14.0,
    "duck_game_audio": false,
    "duck_game_vol": 0.0
  },
  "rules": {
    "boss_round_default": 14,
    "boss_round_fast": 9,
    "unknown_timeout_sec": 30.0
  },
  "phases": {
    "bp": { "play_mode": "fixed_restart", "tracks": [ ... ] },
    "prep": { "play_mode": "resume_sequential", "tracks": [ ... ] },
    "battle": { "play_mode": "resume_sequential", "tracks": [ ... ] },
    "boss_prep": { "play_mode": "random_restart", "tracks": [ ... ] },
    "boss_battle": { "play_mode": "random_restart", "avoid_same_as": "boss_prep", "tracks": [ ... ] },
    "hidden_prep": { "play_mode": "fixed_restart", "tracks": [ ... ] },
    "hidden_battle": { "play_mode": "fixed_restart", "tracks": [ ... ] },
    "victory": { "play_mode": "fixed_restart", "tracks": [ ... ] }
  }
}
```

关键枚举与字段约束：
1. **8 个固定阶段 ID（`phases` 键名）**：
   - `bp`：选择阶段（4人准备就绪 + `1/3` ~ `3/3`）
   - `prep`：常规准备阶段（顶部出现「休息一下」）
   - `battle`：常规战斗阶段（顶部出现敌袭计数 `X/Y`）
   - `boss_prep`：Boss 准备阶段（常规/险境/绝境/终极第 `14` 回合，极速模拟第 `9` 回合）
   - `boss_battle`：Boss 战斗阶段（可配 `"avoid_same_as": "boss_prep"` 避免两阶段播同一首）
   - `hidden_prep`：隐藏 Boss 准备阶段（「回合 ??」）
   - `hidden_battle`：隐藏 Boss 战斗阶段（「回合 ??」）
   - `victory`：结算画面（「模拟完成」个人页与 4 人页连续播放）
2. **3 种播放策略（`play_mode`）**：
   - `"resume_sequential"`：列表循环（断点续播）— 推荐用于 `prep` 和 `battle`
   - `"random_restart"`：每次随机重播 — 推荐用于 `boss_prep` 和 `boss_battle`
   - `"fixed_restart"`：单曲从头循环 — 推荐用于 `bp`、`hidden_prep`、`hidden_battle`、`victory`
3. **单条曲目结构（`tracks[]`）**：
   ```json
   {
     "file": "song_name.mp3",
     "name": "界面显示名称",
     "start_sec": 0.0,
     "end_sec": null,
     "gain_db": 0.0
   }
   ```
   - `file`：只需写文件名（支持忽略大小写与扩展名自动匹配 `audio/` 下任意子目录中的文件）；也可写绝对路径。
   - `start_sec` / `end_sec`：**内存无损切片**（单位：秒，`end_sec: null` 表示播到曲尾）。同一长音频可在 `tracks` 中引用多次并设不同起止秒数。
   - `gain_db`：单曲音量微调（`-12.0` ~ `+12.0`）。
4. **声音协作（`audio_fx.duck_game_audio`）**：
   - 推荐保持 `false`，并提示用户在《明日方舟》设置里把「音乐」拉到 `0`（保留技能音效与干员语音）。
   - 如果用户不想改游戏设置，可把 `duck_game_audio` 改为 `true`（`duck_game_vol: 0.0` 或 `0.1`），程序会自动通过 Windows WASAPI 压低游戏进程音量，退出时自动恢复；**即使程序意外崩溃或被强杀，下次重新打开本软件也会通过 `.audio_duck_state.json` 自动恢复游戏音量**（也可点击「听感与过渡」页的「一键恢复游戏音量」，或右键系统右下角喇叭 → 打开音量混合器手动把明日方舟拉回 100%）。

---

## 3. Agent 常见一键操作剧本

### 剧本 1：帮懒人用户“零折腾一键配好并开玩”
1. 检查当前目录下 `presets/lol_worlds_default.json` 与 `audio/` 中的音频文件是否齐全（测试版已内置全部 15 首成品音频）。
2. 如用户不想看新手引导或想直接生效特定设置，写入 `user_config.json`（确保 `music_dir` 指向当前目录的 `audio` 绝对路径、`active_preset_path` 指向目标预设绝对路径、`onboarding_done: true`）。
3. 询问用户（或按其偏好）：
   - 推荐：提醒他在明日方舟里把「音乐」调为 0；
   - 彻底懒人：把预设里 `audio_fx.duck_game_audio` 改成 `true`，连游戏设置都不用改。
4. 直接启动 `StrongholdBGM.exe`（提醒用户在首页点击「开始监听」即可）。

### 剧本 2：帮用户把某个阶段的歌换成他自己的歌
1. 将用户指定的 `.mp3` / `.wav` / `.flac` / `.ogg` 复制到 `audio/`（或其子目录）。
2. 编辑当前激活的 `presets/*.json` 对应阶段（如 `prep` 或 `boss_battle`）的 `tracks` 数组，填好 `file`、`name` 及需要的 `start_sec` / `end_sec`。
3. 如软件正在运行，让用户在「预设与曲库」页点击「重新匹配」（或重启软件）。

### 剧本 3：调整低通闷声深度 / 切歌过渡速度
- 编辑预设的 `audio_fx`：
  - 想让悬赏/奖励弹窗更闷：把 `lpf_cutoff_hz` 调低（如 `700`~`900`）；觉得太闷就调高（如 `1400`~`1800`）；不想开低通则设 `lpf_enabled: false`。
  - 想切歌更快或更慢：调 `fade_in_sec` 和 `fade_out_sec`（建议 `0.8`~`2.0`）。

### 剧本 4：排查“没识别到 / 没播歌”
1. 确认游戏窗口**没有最小化**，且进程名是 `Arknights.exe`（若用模拟器，先查正在运行的模拟器进程名写入 `user_config.json` 的 `target_process`）。
2. 若用户是**全屏游玩**且识别无反应，将 `user_config.json` 的 `capture_mode` 改为 `"mss"` 后重启程序。
3. 可让用户在首页点击「保存当前游戏截屏」生成 `debug_capture.png`，Agent 直接查看该截图即可定位是黑屏抓屏问题还是分辨率/文案识别问题。
