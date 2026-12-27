# FarisMC

[English](README.md) | **简体中文** | [العربية](README.ar.md) | [Deutsch](README.de.md) | [Français](README.fr.md) | [Español](README.es.md)

<img src="https://raw.githubusercontent.com/Kboushi/farismc/main/src/farismc/assets/icon.png" width="120" alt="FarisMC 图标">

FarisMC 是一款用 Python、PySide6 和 NumPy 开发的 macOS 本地桌面音乐制作工具，原生支持 Apple Silicon 芯片，界面完整支持六种语言：简体中文、English、العربية（阿拉伯语，从右到左）、Deutsch、Français、Español。首次启动时手动选择界面语言（默认预选 macOS 系统语言），之后可以随时在**视图 → 语言**中切换，软件会记住你的选择。

## 截图

![FarisMC 主界面：轨道、钢琴卷帘、歌词、力度通道与音色检查器](docs/images/main-window.png)

![编排视图：整首 24 小节的片段、段落与标记](docs/images/arrangement-view.png)

![混音台：通道条、总线、混响与延迟返回、主限幅器与电平表](docs/images/mixer-view.png)

## 操作文档

- **在线手册**（默认英文，可在顶栏切换语言）：<https://kboushi.github.io/farismc/>
  - [简体中文](https://kboushi.github.io/farismc/zh/) · [العربية](https://kboushi.github.io/farismc/ar/) · [Deutsch](https://kboushi.github.io/farismc/de/) · [Français](https://kboushi.github.io/farismc/fr/) · [Español](https://kboushi.github.io/farismc/es/)
- **下载：** <https://github.com/Kboushi/farismc/releases>

## 下载与安装

下载最新版本：[FarisMC releases](https://github.com/Kboushi/farismc/releases/latest)。

1. 打开 `FarisMC-<版本>-arm64.dmg`。安装窗口为英文界面：把 **FarisMC** 拖到 **Applications** 文件夹上，然后推出磁盘映像。
2. 从启动台或「应用程序」打开 FarisMC。
3. 首次启动时在列表中选择界面语言（默认预选 macOS 系统语言），之后可在**视图 → 语言**中随时更改。

如果 macOS 弹出类似 **“Apple 无法验证‘FarisMC’是否包含恶意软件…”** 的警告，请点 **完成**（不要点「移到废纸篓」）。这是因为应用采用 ad-hoc 签名、未经 Apple 公证，并非检测到恶意软件。把 FarisMC 放入「应用程序」后，在终端执行下面的命令移除隔离标记，再重新打开应用：

```bash
xattr -dr com.apple.quarantine /Applications/FarisMC.app
```

需要 Apple Silicon 芯片的 Mac（M1/M2/M3/M4，arm64）以及 macOS 13 或更高版本。

## 从源码运行

```bash
uv sync
uv run farismc                                # 打开空白工程
uv run farismc path/to/project.fmc            # 启动时打开指定工程
uv run farismc path/to/song.mid               # 打开 MIDI 文件（等同于 文件 → 导入 MIDI…）
FARISMC_LANGUAGE=de uv run farismc            # 临时指定界面语言：zh / en / ar / de / fr / es
```

`uv` 会按 `.python-version` 自动使用 Python 3.15。

## 构建 DMG

```bash
zsh packaging/build_dmg.sh
```

脚本用 PyInstaller 构建独立的 `dist/FarisMC.app`（内置 Python、PySide6、NumPy、PortAudio、合唱采样、pyworld、三个语音扩展与示例工程），再用 `hdiutil` 生成带拖拽安装窗口的 `dist/FarisMC-<版本>-<架构>.dmg`。把 DMG 发给别人，拖进「应用程序」即可使用：系统人声、真人语音音色和「文件 → 示例工程」里的示例开箱即用。

## 功能

- **旋律轨：** 钢琴卷帘编辑，34 种音色（电钢琴、合成主音、贝斯、铺底、拨弦、钟声、风琴、失真主音、人声 Vocal、男声 Vocal、小提琴、大提琴、弦乐、竖琴、长笛、单簧管、萨克斯、小号、圆号、大号、原声钢琴、羽管键琴、马林巴、木琴、钟琴、管钟 等）。
- **人声与歌词：** 人声 Vocal 音色用内置真人合唱元音采样（ah/eh/ee/oh/oo）按音节演唱英文歌词，并按乐句连音（音节间 35 ms 交叉淡化）；男声 Vocal 音色用共振峰合成男声，适合说唱。两者都支持英文音节与日文假名（一个假名一个音符，如 き み を お も う）；歌词显示在钢琴卷帘的音符上。
- **歌词编辑器：** 编辑器下方的渐变歌词面板，播放时显示上一句 / 当前句 / 下一句；括号内写背景和声，如 `(ooh)`、`(ah)`；同一小节有多个音符或多条轨道演唱时显示复合人声；支持逐小节翻译；按小节表格化的歌词表带音节计数、逐小节试听以及 Enhanced LRC 导入 / 导出。
- **同步歌词（LRC）：** `src/farismc/lrc.py` 生成标准 LRC / Enhanced LRC（行时间戳、逐字时间戳、双语翻译行、`[ti:] [ar:] [length:] [offset:]` 标签）；歌词编辑器可导入、导出 `.lrc`（UTF-8 / GB18030）。
- **鼓组轨：** 步进网格鼓机，支持右键“复制第 N 小节到…”。
- **每轨效果：** 无 / 延迟 / 混响，以及音量、声像、静音和独奏。
- **混音台（v0.5）：** 每轨一条通道条（EQ / COMP 开关、M / S、声像、带 dB 读数的竖向推子、效果选择）以及带限幅器的主输出条。
- **三段均衡：** 低架（40–500 Hz）、中频峰值（200–8000 Hz，Q 0.3–4.0）、高架（2–12 kHz），±18 dB，可独立开关。
- **压缩器：** 阈值 −48–0 dB，压缩比 1–20:1，启动 1–200 ms，释放 20–1000 ms，补偿增益 0–24 dB，6 dB 软拐点。
- **主输出限幅器：** 默认开启；对超过 −1.9 dBFS 的峰值平滑限幅，使输出保持在 0 dBFS 以下。
- **总线与返回（v0.6）：** 最多 8 条总线轨，各自带音量、声像、EQ、压缩器和效果；两条返回轨（混响 / 延迟）由每轨发送（推子前 / 推子后，−∞–0 dB）送入；每轨效果干湿比。
- **侧链压缩（v0.6）：** 可选择侧链来源轨和侧链高通滤波（关闭或 80–300 Hz）；来源信号只用于检测，不会进入输出。
- **混音预设（v0.6）：** 5 个 EQ 预设和 5 个压缩器预设（平直 / 人声 / 鼓组 / 贝斯 / 钢琴）。
- **自动化曲线（v0.6）：** 可对音量、声像、EQ 增益、压缩阈值、效果干湿比和主音量绘制随时间变化的曲线，支持线性或保持插值以及网格吸附；导出的 WAV 按自动化曲线渲染。
- **编排视图：** 全曲时间线（轨道 × 小节），用于管理片段、段落标记（主歌 / 副歌 / 桥段 / 间奏 / 尾奏 / 自定义）、多节点速度映射（40–240 BPM，最多 8 个节点）和拍号映射；支持结构操作（复制 / 粘贴 / 插入 / 删除 / 移动小节，加倍 / 减半），以及带标记的 MIDI 导出。
- **通道电平表（v0.6）：** 每条通道、总线、返回和主输出条都有竖向峰值 + RMS 电平表，3 秒削波保持，一键复位混音（↺）。
- **录音（R）：** 播放并把虚拟键盘弹奏录入当前旋律轨（选中鼓组轨时新建“录音 N”轨），可选 1/16 量化。
- **多选与剪贴板：** Shift+点击、Shift+拖动框选、⌘A / ⌘C / ⌘X / ⌘V / ⌘D、批量拖动与删除。
- **力度编辑：** 力度条（显示 / 隐藏）、力度数值和常用力度预设。
- **轨道管理：** 添加、复制、上移 / 下移、重命名、删除（最多 16 条轨道）。
- **MIDI：** 导出（SMF Type 1，每轨一个通道，鼓组在第 10 通道，480 PPQ）和导入（`.mid` 作为轨道，或把 `.mid` 拖到应用图标）；通过 CoreMIDI 接入外接 MIDI 键盘，支持热插拔刷新。
- **音频轨与录音（v0.8）：** 可新建音频轨，选择输入设备、声道与 44.1 / 48 kHz 采样率，在播放中录音并显示输入监听与录音电平表，生成带波形的音频片段；首次使用会弹出 macOS 麦克风权限请求并给出说明。
- **音频导入与编辑（v0.8）：** 支持导入 WAV / AIFF（安装 soundfile 后还支持 FLAC / MP3）；波形片段可移动、从左右边缘裁剪、分割、复制、静音、淡入淡出、增益（dB）、缩放与吸附；每个片段支持 WSOLA 时间拉伸（0.5×–2.0×）与变调（±12 半音），可独立调整或跟随工程 BPM。
- **导出、分轨与母带（v0.8）：** 导出 WAV 可选 16 / 24-bit PCM 或 32-bit float、44.1 / 48 / 96 kHz、整首 / 循环区 / 选区，导出前显示峰值、真峰值与 LUFS 分析；分轨导出为每轨一个独立 WAV 加总混音，放在工程同名文件夹；安装外置 ffmpeg / lame 后可导出 MP3；母带链包含主均衡、总线压缩、砖墙限幅（上限 −6 至 −0.1 dBFS）与响度目标（−14 / −16 / −23 LUFS），导出真峰值始终 ≤ 0 dBTP。
- **音频工程数据（v0.8）：** `.fmc` 以相对路径引用外部音频，打开时若找不到文件会提示「定位…」；自动保存不复制音频原文件；「文件 → 收集文件并另存为…」会把工程和音频一起打包到目标文件夹。
- **MIDI 表现控制器（v0.9）：** 支持音符级弯音（±2 半音，可编辑曲线点）、调制（CC1）、通道 CC 与触后；钢琴卷帘新增弯音 / 调制控制器车道，可直接绘制曲线；外接 MIDI 键盘的弯音 / 调制在录音时实时记录；所有控制器在播放与导出时生效。
- **节奏与量化工具（v0.9）：** Swing（50–75%，按 8 / 16 分音符）、Groove 模板（从音符提取或内置模板）、量化强度 0–100% 与人性化（时间 / 力度 / 音长随机偏移）；作用于选中小节或整轨，可撤销。
- **琶音器（v0.9）：** 轨道级 Up / Down / UpDown / Random / As Played 琶音器，支持 1/8–1/32 步长、门限与八度范围；长音和弦自动展开，播放与导出即时生效。
- **和弦与音阶辅助（v0.9）：** 音阶锁定（大调 / 小调 / 五声 / 和声小调 / 多利亚 / 混合利底亚 / 布鲁斯）在钢琴卷帘中灰显非音阶音；和弦编辑器支持当前小节和弦标记、常用和弦预设与一键铺和弦；MIDI / 音频导出不强制跟随音阶。
- **乐器检查器与采样器（v0.9）：** 选中旋律轨可在检查器调整合成器宏参数（Attack / Decay / Sustain / Release、Cutoff、Resonance、Detune、Mix），实时作用于渲染并随工程保存；「采样器」乐器可载入 WAV / AIFF 采样并映射到音高范围，支持根音与循环点设置，采样以相对路径保存（采样缺失时仅该轨静音）。
- **工程：** 打开 / 保存 `.fmc`、导入工程（合并轨道）、最近打开（8 个）、自动保存与崩溃恢复。
- **外观：** 浅色 / 深色 / 跟随系统主题；界面文字、提示、对话框、菜单和鼓件名翻译为六种语言（简体中文、English、العربية、Deutsch、Français、Español）；阿拉伯语切换为从右到左排版。
- **图标：** Lucide 线性图标（ISC），运行时按主题前景色渲染。
- **示例工程：** `examples/柠檬风味_原创钢琴曲.fmc` —— 24 小节完整编曲，包含英文男声主歌、日文说唱段落、背景和声、中文逐小节翻译、双语 `.lrc` 文件以及歌词 / 翻译文档；旁边还有几个人声变体。DMG 里它们内置在应用中，可在 **文件 → 示例工程** 直接打开。
- **扩展：** 人声 / 音色扩展放在 `~/Library/Application Support/FarisMC/extensions/`，也会自动加载应用内置的 `assets/extensions/`（用户目录中的同名扩展优先）。仓库的 `extensions/` 文件夹包含三个随 DMG 内置的扩展：`macos_voice.py`（macOS `say`）、`sing_voice.py`（真人语音 + WORLD 调音）和 `neural_voice.py`（Kokoro-82M 神经人声 + WORLD）。详见 [`extensions/README.md`](extensions/README.md)。

## 键盘快捷键

| 快捷键 | 功能 |
| --- | --- |
| 空格 | 播放 / 暂停 |
| R | 开始 / 结束录音 |
| Return | 回到起点 |
| ⌘N / ⌘O / ⌘S / ⇧⌘S | 新建 / 打开 / 保存 / 另存为 |
| ⌘E | 导出音频（WAV / MP3 / 分轨） |
| ⇧⌘I | 导入工程（合并轨道） |
| ⌘Z / ⇧⌘Z | 撤销 / 重做 |
| Delete / Backspace | 删除选中音符 / 鼓点 |
| ⌘A / ⌘C / ⌘V / ⌘X / ⌘D | 全选 / 复制 / 粘贴 / 剪切 / 创建副本 |
| L / M | 循环 / 节拍器 |
| ⌘= / ⌘− | 放大 / 缩小时间轴 |
| A W S E D F T G Y H U J K | 虚拟钢琴（C 到高音 C） |
| Z / X | 虚拟钢琴降 / 升八度 |
| Esc | 取消当前拖动 / 选择 |

## 工程、MIDI 与扩展

- **导入工程：** 文件 → 导入工程（合并轨道）…（⇧⌘I）把另一个 `.fmc` 工程合并到当前工程；当前工程为空时整体采用它。
- **MIDI 导出：** 文件 → 导出 MIDI… 写出 SMF Type 1、480 PPQ，包含速度、拍号、轨道名和 GM 音色；每轨一个通道，鼓组在 GM 第 10 通道。
- **MIDI 导入：** 文件 → 导入 MIDI…（或在打开对话框中选 `.mid`，或在命令行传入 `.mid` 路径）。旋律音按 GM 音色映射到内置音色，鼓组通道映射到 24 个鼓件，超出音域或未知的音符会被跳过并提示数量。空工程直接采用该文件，否则追加轨道（可撤销）。
- **外接 MIDI 键盘：** 使用 macOS CoreMIDI，无需安装驱动。在 **MIDI 输入 → 启用外接 MIDI 输入** 中开启；开关状态会被记住。
- **扩展：** DMG 已内置 `macos_voice.py` 和 `sing_voice.py`，安装后「系统女声 / 男声 Vocal」和「真人女声 / 男声 / 合唱 Vocal」音色直接可用，无需额外步骤；`neural_voice.py` 也会内置，点「文件 → 下载神经人声运行库…」一键安装轻量运行库（约 121 MB）后即可使用；也可以从发布页下载同一个 zip 后用「文件 → 导入人声扩展包…」手动导入；源码环境装有 `kokoro`（PyTorch）时则改用进程内模型（`uv run farismc`）。要自己添加或覆盖扩展，执行 `mkdir -p "$HOME/Library/Application Support/FarisMC/extensions"`，把 `extensions/` 里的文件复制进去后重启 FarisMC（用户目录中的同名扩展优先；设置 `FARISMC_EXTENSIONS_DIR` 后只扫描该目录）。扩展音色会出现在音色列表末尾。扩展加载失败只记录日志，不会影响应用；也可以用「文件 → 导入人声扩展包…」直接导入 `.zip` 扩展包（安装到用户扩展 / 示例目录并立即生效、刷新音色与示例菜单，无需重启；同名扩展覆盖内置副本）；`uv run python packaging/build_voice_pack.py` 可构建可分享的 `dist/FarisMC-voice-pack-neural-<版本>.zip`（神经人声增强包）和 `dist/FarisMC-voice-pack-bundle-<版本>.zip`（三个扩展合集）；`uv run python packaging/build_neural_runtime.py` 构建自带轻量运行库的 `dist/FarisMC-voice-pack-neural-runtime.zip`（可搬迁 Python 3.12 + ONNX Kokoro 模型，约 121 MB，安装到 `~/Library/Application Support/FarisMC/runtimes/neural/`），供应用内一键下载或手动导入。移除扩展后，使用该音色的轨道会回退为电钢琴。详见 [`extensions/README.md`](extensions/README.md)。

## 工程结构

```text
src/farismc/__init__.py   入口（首次启动语言选择、启动流程）
src/farismc/i18n.py       六种语言的界面翻译
src/farismc/ui/           主窗口、编辑器、混音台、编排视图、音频对话框
src/farismc/audio_io.py   WAV / AIFF / FLAC / MP3 解码、WAV 写入、重采样
src/farismc/stretch.py    WSOLA 时间拉伸与变调
src/farismc/loudness.py   峰值 / 真峰值 / LUFS（BS.1770）分析
src/farismc/mastering.py  砖墙限幅器
src/farismc/assets/       图标、合唱采样与 Lucide 图标集
packaging/                DMG 构建脚本与安装说明
extensions/               随 DMG 内置的人声扩展（构建时打包进应用）
examples/                 示例工程、歌词与导出音频
docs/                     在线手册源码（GitHub Pages）
```

## 许可

- **FarisMC** —— Apache License 2.0。
- **Lucide 图标**（v0.544.0，ISC）—— SVG 文件位于 `src/farismc/assets/icons/`，见 [`src/farismc/assets/icons/LICENSE.txt`](src/farismc/assets/icons/LICENSE.txt)。
- **合唱采样**（CC BY 4.0）—— `src/farismc/assets/choir/` 包含来自 AgentSound **vocalset-choir** 的真人合唱元音采样，源自 VocalSet 数据集：

  > Choir samples derived from VocalSet (Wilkins, Seetharaman, Wahl, Pardo 2018), CC BY 4.0, https://doi.org/10.5281/zenodo.1442513

  CC BY 4.0 允许商用，但公开发布（包括用本软件导出的音乐）时必须保留上面的署名。FarisMC 对采样做了裁剪、单声道化与响度对齐，详见 [`src/farismc/assets/choir/ATTRIBUTION.txt`](src/farismc/assets/choir/ATTRIBUTION.txt)。
- **WORLD 声码器**（经 [pyworld](https://github.com/JeremyCCHsu/Python-Wrapper-for-World-Vocoder)，MIT；WORLD 本身为 HTS Working Group 的 modified BSD）—— 用于真人语音和神经人声扩展的变调演唱。
- **Kokoro-82M**（[hexgrad/Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M)，Apache-2.0）—— 神经人声扩展的语音模型；可选的神经人声运行库增强包内置其量化 ONNX 版本（`onnx-community/Kokoro-82M-v1.0-ONNX`），以及 ONNX Runtime（MIT）、kokoro-onnx（MIT）、phonemizer 与 espeak-ng（GPL-3.0），源码进程内模式则在首次使用时下载权重。
- **macOS `say` 系统语音** —— 真人语音扩展调用系统语音合成器（不随软件分发语音数据）；导出的音频须遵守 Apple 对系统语音的许可条款。
