# FarisMC

[English](README.md) | **简体中文** | [العربية](README.ar.md) | [Deutsch](README.de.md) | [Français](README.fr.md) | [Español](README.es.md)

<img src="https://kboushi.github.io/farismc/images/icon.png" width="120" alt="FarisMC 图标">

FarisMC 是一款用 Python、PySide6 和 NumPy 开发的 macOS 本地桌面音乐制作工具，原生支持 Apple Silicon 芯片，界面完整支持六种语言：简体中文、English、العربية（阿拉伯语，从右到左）、Deutsch、Français、Español。首次启动时手动选择界面语言（默认预选 macOS 系统语言），之后可以随时在**视图 → 语言**中切换，软件会记住你的选择。

## 截图

![FarisMC 主界面：轨道、钢琴卷帘、歌词、力度通道与音色检查器](https://kboushi.github.io/farismc/images/main-window.png)

![编排视图：整首 24 小节的片段、段落与标记](https://kboushi.github.io/farismc/images/arrangement-view.png)

![混音台：通道条、总线、混响与延迟返回、主限幅器与电平表](https://kboushi.github.io/farismc/images/mixer-view.png)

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

脚本用 PyInstaller 构建独立的 `dist/FarisMC.app`（内置 Python、PySide6、NumPy、PortAudio、合唱采样、pyworld、三个语音扩展、Ableton Link 绑定（`aalink`）、VST3 宿主绑定（`pedalboard`）、插件宿主子进程与示例工程），再用 `hdiutil` 生成带拖拽安装窗口的 `dist/FarisMC-<版本>-<架构>.dmg`。把 DMG 发给别人，拖进「应用程序」即可使用：系统人声、真人语音音色和「文件 → 示例工程」里的示例开箱即用。

## 功能

- **旋律轨：** 钢琴卷帘编辑，62 种音色，按分类折叠显示（键盘、合成器、弦乐、木管、铜管、打击乐、民族乐器与人声，涵盖电钢琴、管风琴、木吉他、古筝、二胡、西塔琴、杜读克等）。
- **人声与歌词：** 人声 Vocal 音色用内置真人合唱元音采样（ah/eh/ee/oh/oo）按音节演唱英文歌词，并按乐句连音（音节间 35 ms 交叉淡化）；男声 Vocal 音色用共振峰合成男声，适合说唱。两者都支持英文音节与日文假名（一个假名一个音符，如 き み を お も う）；歌词显示在钢琴卷帘的音符上。
- **歌词编辑器：** 编辑器下方的渐变歌词面板，播放时显示上一句 / 当前句 / 下一句；括号内写背景和声，如 `(ooh)`、`(ah)`；同一小节有多个音符或多条轨道演唱时显示复合人声；支持逐小节翻译；按小节表格化的歌词表带音节计数、逐小节试听以及 Enhanced LRC 导入 / 导出。
- **同步歌词（LRC）：** `src/farismc/lrc.py` 生成标准 LRC / Enhanced LRC（行时间戳、逐字时间戳、双语翻译行、`[ti:] [ar:] [length:] [offset:]` 标签）；歌词编辑器可导入、导出 `.lrc`（UTF-8 / GB18030）。
- **鼓组轨：** 步进网格鼓机，支持右键“复制第 N 小节到…”；Shift+拖动或 Shift+单击加选鼓点，Delete / Backspace 删除所选，Esc 清除选择。
- **每轨效果：** 无 / 延迟 / 混响，以及音量、声像、静音和独奏。
- **混音台（v0.5）：** 每轨一条通道条（EQ / COMP 开关、M / S、声像、带 dB 读数的竖向推子、效果选择）以及带限幅器的主输出条。
- **三段均衡：** 低架（40–500 Hz）、中频峰值（200–8000 Hz，Q 0.3–4.0）、高架（2–12 kHz），±18 dB，可独立开关。
- **压缩器：** 阈值 −48–0 dB，压缩比 1–20:1，启动 1–200 ms，释放 20–1000 ms，补偿增益 0–24 dB，6 dB 软拐点。
- **主输出限幅器：** 默认开启；对超过 −1.9 dBFS 的峰值平滑限幅，使输出保持在 0 dBFS 以下。
- **总线与返回（v0.6）：** 最多 8 条总线轨，各自带音量、声像、EQ、压缩器和效果；两条返回轨（混响 / 延迟）由每轨发送（推子前 / 推子后，−∞–0 dB）送入；每轨效果干湿比。
- **侧链压缩（v0.6）：** 可选择侧链来源轨和侧链高通滤波（关闭或 80–300 Hz）；来源信号只用于检测，不会进入输出。
- **混音预设（v0.6）：** 5 个 EQ 预设和 5 个压缩器预设（平直 / 人声 / 鼓组 / 贝斯 / 钢琴）。
- **自动化曲线（v0.6）：** 可对音量、声像、EQ 增益、压缩阈值、效果干湿比和主音量绘制随时间变化的曲线，支持线性或保持插值以及网格吸附；导出的 WAV 按自动化曲线渲染。
- **编排视图：** 全曲时间线（轨道 × 小节），用于管理片段、段落标记（主歌 / 副歌 / 桥段 / 间奏 / 尾奏 / 自定义）、多节点速度映射（40–240 BPM，最多 8 个节点，可设在小节内任意拍位）和拍号映射（预设与自定义拍号）；支持结构操作（复制 / 粘贴 / 插入 / 删除 / 移动小节，加倍 / 减半），以及带标记的 MIDI 导出。
- **通道电平表（v0.6）：** 每条通道、总线、返回和主输出条都有竖向峰值 + RMS 电平表，3 秒削波保持，一键复位混音（↺）。
- **录音（R）：** 播放并把虚拟键盘弹奏录入当前旋律轨（选中鼓组轨时新建“录音 N”轨），可选 1/16 量化。
- **多选与剪贴板：** Shift+点击、Shift+拖动框选、⌘A / ⌘C / ⌘X / ⌘V / ⌘D、批量拖动与删除。
- **力度编辑：** 力度条（显示 / 隐藏）、力度数值和常用力度预设。
- **轨道管理：** 添加、复制、上移 / 下移、重命名、删除（最多 16 条轨道）。
- **MIDI：** 导出（SMF Type 1，每轨一个通道，鼓组在第 10 通道，480 PPQ）和导入（`.mid` 作为轨道，或把 `.mid` 拖到应用图标）；通过 CoreMIDI 接入外接 MIDI 键盘，支持热插拔刷新。
- **音频轨与录音（v0.8）：** 可新建音频轨，选择输入设备、声道与 44.1 / 48 kHz 采样率，在播放中录音并显示输入监听与录音电平表，生成带波形的音频片段；首次使用会弹出 macOS 麦克风权限请求并给出说明。
- **音频导入与编辑（v0.8）：** 支持导入 WAV / AIFF / FLAC / MP3（FLAC / MP3 由内置的 pedalboard 解码）；波形片段可移动、从左右边缘裁剪、分割、复制、静音、淡入淡出、增益（dB）、缩放与吸附；每个片段支持 WSOLA 时间拉伸（0.5×–2.0×）与变调（±12 半音），可独立调整或跟随工程 BPM。
- **音频波形编辑（v1.2.4）：** 音频片段可在片段右键菜单或片段对话框的「片段处理」中倒放、反相（均为可撤销开关）以及归一化到 −1 dB 峰值；拖动波形片段顶部边缘的白色淡变手柄可设置淡入 / 淡出（吸附到 1/4 拍），调整增益或淡变时显示包络叠加。
- **极简录音面板（v1.2.4）：** 工具栏「录制音频…」打开紧凑录音面板：选择目标轨道与范围，开始 / 停止，实时显示最近 12 秒波形、输入电平表与已录时长；「更多选项」可设预备拍（关闭 / 1 小节 / 2 小节，默认 1 小节）、到工程末尾自动停止、输入设备 / 声道 / 采样率、监听、参考播放，以及可选的「录音后清理噪音」（默认人声预设）。输入过载时会警告并启用软限幅；播放、参考与预备拍结束后才开始录音。
- **导出、分轨与母带（v0.8）：** 导出 WAV 可选 16 / 24-bit PCM 或 32-bit float、44.1 / 48 / 96 kHz、整首 / 循环区 / 选区，导出前显示峰值、真峰值与 LUFS 分析；分轨导出为每轨一个独立 WAV 加总混音，放在工程同名文件夹；安装外置 ffmpeg / lame 后可导出 MP3；母带链包含主均衡、总线压缩、砖墙限幅（上限 −6 至 −0.1 dBFS）与响度目标（−14 / −16 / −23 LUFS），导出真峰值始终 ≤ 0 dBTP。
- **音频工程数据（v0.8）：** `.fmc` 以相对路径引用外部音频，打开时若找不到文件会提示「定位…」；自动保存不复制音频原文件；「文件 → 收集文件并另存为…」会把工程和音频一起打包到目标文件夹。
- **MIDI 表现控制器（v0.9）：** 支持音符级弯音（±2 半音，可编辑曲线点）、调制（CC1）、通道 CC 与触后；钢琴卷帘新增弯音 / 调制控制器车道，可直接绘制曲线；外接 MIDI 键盘的弯音 / 调制在录音时实时记录；所有控制器在播放与导出时生效。
- **节奏与量化工具（v0.9）：** Swing（50–75%，按 8 / 16 分音符）、Groove 模板（从音符提取或内置模板）、量化强度 0–100% 与人性化（时间 / 力度 / 音长随机偏移）；作用于选中小节或整轨，可撤销。
- **琶音器（v0.9）：** 轨道级 Up / Down / UpDown / Random / As Played 琶音器，支持 1/8–1/32 步长、门限与八度范围；长音和弦自动展开，播放与导出即时生效。
- **和弦与音阶辅助（v0.9）：** 音阶锁定（大调 / 小调 / 五声 / 和声小调 / 多利亚 / 混合利底亚 / 布鲁斯）在钢琴卷帘中灰显非音阶音；和弦编辑器支持当前小节和弦标记、常用和弦预设与一键铺和弦；MIDI / 音频导出不强制跟随音阶。
- **乐器检查器与采样器（v0.9）：** 选中旋律轨可在检查器调整合成器宏参数（Attack / Decay / Sustain / Release、Cutoff、Resonance、Detune、Tone、Vibrato、Vibrato Rate、Mix；Tone、Vibrato、Vibrato Rate 为 v1.2.4 新增），实时作用于渲染并随工程保存；「采样器」乐器可载入 WAV / AIFF 采样并映射到音高范围，支持根音与循环点设置，采样以相对路径保存（采样缺失时仅该轨静音）。
- **插件宿主（v1.0）：** 在「插件 → 插件管理…」中扫描、加载和编辑 macOS Audio Unit（系统原生乐器与效果；启用 / 停用、仅从 FarisMC 列表卸载、恢复、重新扫描）；VST3 插件通过内置的 `pedalboard` 包扫描与加载。乐器插件可在检查器中替换旋律轨的内置合成器；每条轨道最多两个插入效果插件，通过「插件 → 添加效果插件…」/「编辑效果插件…」或检查器的「添加… / 参数… / 移除」按钮管理。插件编辑器列出全部参数，并可按插件保存、调用、删除预设。插件在隔离的工作子进程中运行：没有插件时应用照常运行；插件崩溃、缺失或被停用时只旁通该插件，状态栏会提示发生了什么，工程仍可继续编辑与保存。
- **素材库（v1.0）：** 左侧面板的「素材库」标签内置四类原创素材：9 个鼓循环、6 个和弦进行、7 个 MIDI 片段和 4 个模板工程。可试听任意条目，点「插入」（或双击）放入当前轨道，也可拖到钢琴卷帘、鼓机、编排视图或轨道列表（落点自动对齐网格；拖到类型不匹配的轨道会新建合适的轨道）。模板条目（以及自己的 `.fmc` 文件）可通过「从模板新建」或双击新建工程。「导入素材」把自有的 WAV / AIFF / FLAC / MP3 / MIDI / `.fmc` 文件复制到用户素材目录 `~/Library/Application Support/FarisMC/library/`（显示在「我的素材」下），文件夹按钮可在访达中打开该目录。
- **MIDI 时钟与虚拟端口（v1.0）：**「MIDI → MIDI 时钟输出（24 PPQ）」让 FarisMC 成为 MIDI Clock Master，向所有 MIDI 输出目标发送 Start / Continue / Stop / Song Position Pointer 与 24 PPQ 脉冲，并跟随播放与速度变化；「MIDI → 虚拟 MIDI 输出端口（FarisMC Out）」创建一个 CoreMIDI 源，其他软件可连接接收同步信号。外接 MIDI 键盘可直接用常规录音命令（R）实时录制到当前轨道，无需依赖屏幕钢琴。
- **Ableton Link（v1.0）：**「MIDI → 启用 Ableton Link（节拍同步）」通过内置的 `aalink` 绑定加入 Link 会话，仅同步速度与节拍相位（不传输音频）；「MIDI」菜单会显示 Link 是否已连接、当前速度和参与人数。
- **工程互操作（v1.0）：**「文件 → 批量导出多轨 MIDI…」把完整工程 MIDI 与每条轨道的单独 MIDI 文件写入一个文件夹；「文件 → 批量导入 MIDI 文件…」可一次合并导入多个 `.mid` 为轨道；「文件 → 导出 DAWproject…」导出 DAWproject 1.0 包（`project.xml`、`metadata.xml`，音频内嵌在 `audio/` 下），支持 DAWproject 的软件可直接打开。
- **声明式扩展包（v1.1）：** 现代扩展包无需编写 Python——一个 `pack.json`（格式 v2）加上 WAV 采样或 ONNX 运行库目录即可。内置两个声音引擎：`samples`（WAV 采样，支持按元音或名字映射、根音移调、力度缩放、循环延长长音与音域限制）和 `onnx-tts`（Kokoro ONNX 运行库 + WORLD 按音符音高重唱，按歌词缓存）。「文件 → 制作扩展包…」向导依次选择引擎、填写元信息、添加采样或运行库，并导出可分享的 `.fmcpkg` / `.zip`；「文件 → 导入扩展包…」统一导入 v2、旧版 Python 与混合扩展包并立即生效（无需重启）——声明式包安装到 `~/Library/Application Support/FarisMC/packs/<id>/`，不安全条目与路径会被拒绝或跳过，含 `extensions/*.py` 的包会提示可执行脚本。格式说明见 `extensions/README.md`，可复制模板见 `packaging/templates/`；旧版 Python 扩展包保持完全兼容。
- **音频分析（v1.2）：** 「文件 → 音频分析…」打开完全离线（NumPy + pyworld，不联网、不上传音频）的三标签页窗口，可处理工程中的音频片段或 WAV / AIFF / FLAC / MP3 文件，后台线程计算，结果可撤销地应用到工程：**音频分离**把混音分成 2 轨（人声 + 伴奏）或 4 轨（人声 / 鼓 / 贝斯 / 其他），生成对齐的音频轨和 / 或导出 24-bit WAV；**自动扒谱**把旋律转为旋律轨（可选先分离人声，支持灵敏度、量化 1/16–1/4 或不量化、音域、目标音色并估算调性）或把鼓点转为鼓轨（可选先分离鼓，映射为底鼓 / 军鼓 / 踩镲 / 其他）；**歌词识别**检测人声音节并分类元音（a / e / i / o / u），可新建人声轨、写入当前旋律轨或导出 Enhanced LRC 文件。
- **录音噪音处理（v1.2）：** 录音窗口提供「噪音处理（录音设备）」：停止录音时按场景预设自动净化——关闭 / 人声 / 语音 / 乐器 / 环境 / 强力——并可微调降噪强度；「一键优化」分析底噪、动态范围与电源哼声并自动调整参数；「采集环境底噪」采集 1.5 秒房间噪声；「专业模式」展开干湿混合、自适应底噪、谱分析窗（1024–4096）、立体声联动、高通滤波（0–300 Hz，2–6 阶）、50/60 Hz 电源哼声消除与谐波次数、噪声门（阈值 / 比例 / 启动 / 保持 / 释放 / 范围）、去咔哒与去齿音。对比视图叠加显示原始 / 降噪后波形，可试听原始、降噪后以及专业模式下的「去除的噪音」；最终保存处理后的录音（24-bit WAV），实时监听保持原始输入以降低延迟。
- **自然歌声合成（v1.2）：** 神经人声与真人语音扩展改为乐句级整句演唱，不再逐音拼接：连续歌词按乐句整句合成一次，用精确词时间戳（Kokoro）或前缀 DTW（ONNX 运行库）定位词边界，再按帧显著度把每个词重定时到音符时值（元音获得更多时值，闭塞与词间空洞被压缩），并加入约 60 ms 高斯滑音与起音下滑、长音渐入渐出的颤音、音符间平滑过渡的响度、高频非周期成分整形与自然释放尾音；自动声区把整句移到舒适音域，合唱音色叠加柔和合唱铺底，`pack.json` 新增 `speed` / `phrase_speed` 字段。扩展 API 新增乐句级 `phrase_render`（`PhraseNote`），可直接接入专用歌声模型。原创多人声示例 `examples/星光回声_原创多人声.fmc`（神经女声 / 男声、真人女声与合唱，96 BPM，16 小节，附 WAV）内置在 **文件 → 示例工程**。
- **工程：** 打开 / 保存 `.fmc`、导入工程（合并轨道）、最近打开（8 个）、自动保存与崩溃恢复。
- **外观：** 浅色 / 深色 / 跟随系统主题；界面文字、提示、对话框、菜单和鼓件名翻译为六种语言（简体中文、English、العربية、Deutsch、Français、Español）；阿拉伯语切换为从右到左排版。
- **图标：** Lucide 线性图标（ISC），运行时按主题前景色渲染。
- **示例工程：** `examples/柠檬风味_原创钢琴曲.fmc` —— 24 小节完整编曲，包含英文男声主歌、日文说唱段落、背景和声、中文逐小节翻译、双语 `.lrc` 文件以及歌词 / 翻译文档；旁边还有几个人声变体；另附原创多人声示例 `examples/星光回声_原创多人声.fmc`（16 小节、96 BPM，神经女声 / 男声、真人女声与合唱，附 WAV）。DMG 里它们内置在应用中，可在 **文件 → 示例工程** 直接打开。
- **扩展：** 人声 / 音色扩展放在 `~/Library/Application Support/FarisMC/extensions/`，也会自动加载应用内置的 `assets/extensions/`（用户目录中的同名扩展优先）。仓库的 `extensions/` 文件夹包含三个随 DMG 内置的扩展：`macos_voice.py`（macOS `say`）、`sing_voice.py`（真人语音 + WORLD 调音）和 `neural_voice.py`（Kokoro-82M 神经人声 + WORLD）。详见 [`extensions/README.md`](extensions/README.md)。
- **图形化速度渐变：** 在**编排 → 速度与拍号映射…**中，每个速度节点的起始位置由「小节 + 拍」设置（可在全曲任意拍位开始变速，不必局限小节起点），并可选择**保持 / 线性 / 缓入缓出**，在小节网格上实时查看 BPM 曲线；播放、播放头、循环、WAV 与 MIDI 导出都遵循平滑渐变，MIDI 导出会在渐变段写入密集 tempo 事件。
- **按拍定位速度节点（v1.3.2）：** 速度映射的**起始位置**由小节框与拍框组成（精确到 0.01 拍、步进 0.25 拍，上限随小节拍数变化），速度变化可落在全曲任意拍位而不只在小节线；曲线、播放、循环、WAV / MIDI 导出以及小节编辑都遵循小数拍位置。
- **更多导出格式与导出进度（v1.3.3）：** **导出音频**现在支持 **WAV、FLAC、AIFF、OGG Vorbis 与 MP3**，MP3 / OGG 可选 128 / 192 / 256 / 320 kbps 码率，FLAC / AIFF 支持 16/24-bit 与 TPDF 抖动；音频与分轨导出都会弹出模态**进度对话框**，实时显示百分比、当前阶段文字和**取消**按钮（也可按 Esc），取消后停止渲染并清理临时文件，目标文件仍采用原子替换，不会留下写坏的文件。
- **普通 / 专业录音分页与旋钮控制（v1.3.4）：** **录制音频…**将常用设置放在**普通**页，将全部精细降噪参数与残差试听放在**专业**页（移除**更多选项**折叠区与**专业模式**勾选框）；所有降噪参数改为旋钮 + 可编辑数值框（拖动、按住 Shift 精细调节、滚轮、Ctrl+滚轮大步进、方向键、直接输入，双击恢复默认），预设 / 开关 / 降噪强度在两个分页间同步；**自然变化 Natural** 的逐音失谐上限收敛到 ±3 音分，钢琴与吉他更自然稳定。
- **自动化缓入缓出：** **自动化**编辑器的**插值**新增**缓入缓出**选项，在控制点之间绘制平滑 S 曲线；播放与导出使用相同的 smoothstep 数值。
- **插件延迟补偿与抖动：** 自动测量插件延迟（AU 上报延迟、VST3 脉冲响应）并在插入效果链与乐器插件间补偿对齐；16/24-bit WAV 导出默认启用确定性 TPDF 抖动（可在导出对话框取消，32-bit 浮点与 MP3 禁用）。
- **卷积混响与更平滑的采样器：** 内置混响为双频段立体声卷积脉冲响应，并带稀疏早期反射；采样器使用 Catmull-Rom 三次插值重采样，移调更干净。
- **母带参考匹配：** 在**文件 → 母带处理…**的**参考匹配**中载入参考音频（WAV / AIFF / FLAC / MP3），后台分析后在频谱对比图上查看当前混音与参考曲线，一键应用建议的低 / 中 / 高 EQ 增益与响度目标。
- **多 Take 录制与 Take 拼接：** 右键音频片段选择**录制新 Take（从片段起点）…**边播边录，再打开**Take 拼接 / 管理…**，在每条 Take 行上拖动选择该段使用哪条录音（吸附 1/16、1/8、1/4 拍、一小节或关闭）；右键拼接分段可恢复原始音频，编排画布用金色叠加显示 Take 波形与已用区间。Take 与拼接范围在分割、裁剪、复制 / 删除小节后保持对齐并随工程保存（缺失的 Take 文件可重新定位，「收集文件」也会一并打包）；取消对话框会清理刚录制的新 Take。
- **贝塞尔自动化：** **自动化**编辑器的**插值**新增**贝塞尔**，每段显示两个可拖动控制柄；播放与导出使用同一条三次贝塞尔曲线，增删或移动节点时控制柄自动跟随。
- **低延迟监听：** 在**录制音频…**中开启**输入监听**并选择**监听缓冲**：**低延迟（16 ms）**（默认）、**标准（32 ms）**或**稳定（64 ms）**；监听时输入以 128 帧小块经过有界抖动缓冲，起音带 64 帧无爆音淡入，设备与工程采样率不同时实时平滑重采样。
- **过采样导出：** 导出对话框新增**过采样**（关闭 / 2× / 4×），适用于 WAV、分轨导出与导出前分析——先升频做真峰值限幅，再用抗混叠 FFT 重采样还原，高频更干净；MP3 禁用。
- **逐音自然变化（v1.3.1）：** 检查器的**乐器参数**组新增**自然变化 Natural**（0–100 %，默认 0 % = 关闭）——按每个音符确定性地产生微失谐（自 v1.3.4 起最多 ±3 音分）、音量（±1–3 dB）、明暗、余音长度与一点起音噪声，古筝、琵琶、钢琴、吉他等音色重复的旋律不再一模一样；随轨道保存在工程中。
- **可在任意小节前或后添加（v1.3.5–v1.3.6）：** 编排视图工具栏有醒目的 **＋ 添加小节** 按钮，始终弹出对话框——选择任意参考小节，再选 **在此小节前** 或 **在此小节后** 并设置数量（也可在末尾追加）。旋律、鼓组、音频所有轨道联动后移，新小节为空白，插入后清除小节选择，可撤销。再次点击标尺上已选中的小节（或按 Esc）可取消小节范围选择。歌曲最大长度为 256 小节（默认 8）。鼓机鼓件名称与 #1–#24 编号适配各语言；M（静音，实心红）与 S（独奏，实心金）选中状态在浅色和深色主题下都清晰可辨。
- **删除小节与段落（v1.3.5）：** 选中小节范围后按 Delete / Backspace（或右键标尺 → 删除所选小节）；Esc 或再次点击已选中的小节会清除范围。段落标记可在编辑对话框的「删除段落」按钮、标尺右键菜单或「Markers」窗口中删除；插入或删除小节时，段落、和弦、速度 / 拍号节点与循环范围会同步移动。顶部主工具栏也有整个工程通用的撤销 / 重做按钮。
- **更明显的鼓机 Shift 多选（v1.3.6）：** 用 Shift+点击或 Shift+拖动选中的鼓点显示带对勾的实心强调色高亮（浅色主题蓝色、深色主题淡紫蓝色），框选虚线也更醒目。
- **自由拍号（v1.3.7）：** 工具栏拍号选择器与速度 / 拍号映射现在除 4/4、3/4、2/4、5/4、6/4 外新增 **6/8、7/8、9/8、12/8、2/2**，并支持 **自定义…**：分子 1–32、分母 1 / 2 / 4 / 8 / 16 任选。小节长度按分母计算，网格、标尺、节拍器重音、录音预备拍、位置显示、自动化轨道、MIDI 导入导出和结构操作全部跟随当前拍号；6/8、9/8、12/8 等复拍子每三个八分音符拍加重音，映射对话框的拍号框也可直接输入拍号。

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
- **扩展：** DMG 已内置 `macos_voice.py` 和 `sing_voice.py`，安装后「系统女声 / 男声 Vocal」和「真人女声 / 男声 / 合唱 Vocal」音色直接可用，无需额外步骤；`neural_voice.py` 也会内置，点「文件 → 下载神经人声运行库…」一键安装轻量运行库（约 121 MB）后即可使用；也可以从发布页下载同一个 zip 后用「文件 → 导入扩展包…」手动导入；源码环境装有 `kokoro`（PyTorch）时则改用进程内模型（`uv run farismc`）。要自己添加或覆盖扩展，执行 `mkdir -p "$HOME/Library/Application Support/FarisMC/extensions"`，把 `extensions/` 里的文件复制进去后重启 FarisMC（用户目录中的同名扩展优先；设置 `FARISMC_EXTENSIONS_DIR` 后只扫描该目录）。扩展音色会出现在音色列表末尾。扩展加载失败只记录日志，不会影响应用；也可以用「文件 → 导入扩展包…」直接导入 `.zip` 扩展包（安装到用户扩展 / 示例目录并立即生效、刷新音色与示例菜单，无需重启；同名扩展覆盖内置副本）；`uv run python packaging/build_voice_pack.py` 可构建可分享的 `dist/FarisMC-voice-pack-neural-<版本>.zip`（神经人声增强包）和 `dist/FarisMC-voice-pack-bundle-<版本>.zip`（三个扩展合集）；`uv run python packaging/build_neural_runtime.py` 构建自带轻量运行库的 `dist/FarisMC-voice-pack-neural-runtime.zip`（可搬迁 Python 3.12 + ONNX Kokoro 模型，约 121 MB，安装到 `~/Library/Application Support/FarisMC/runtimes/neural/`），供应用内一键下载或手动导入。移除扩展后，使用该音色的轨道会回退为电钢琴。详见 [`extensions/README.md`](extensions/README.md)。

## 工程结构

```text
src/farismc/__init__.py   入口（首次启动语言选择、启动流程）
src/farismc/i18n.py       六种语言的界面翻译
src/farismc/ui/           主窗口、编辑器、混音台、编排视图、音频对话框、素材库、扩展包向导与插件窗口
src/farismc/plugins.py    AU / VST3 插件扫描、注册表、预设与宿主客户端
src/farismc/au.py         macOS Audio Unit 调用（AudioToolbox）
src/farismc/plugin_worker.py 隔离的插件工作子进程
src/farismc/library.py    内置素材库与用户素材目录
src/farismc/midi_clock.py MIDI 时钟输出与虚拟 MIDI 端口
src/farismc/link_sync.py  Ableton Link 节拍同步
src/farismc/dawproject.py DAWproject 1.0 导出
src/farismc/voice_packs.py 声明式扩展包（pack.json v2）与内置 samples / ONNX-TTS 引擎
src/farismc/audio_analysis.py 离线音频分离、旋律 / 鼓点扒谱与歌词元音识别
src/farismc/audio_cleanup.py 录音噪音处理（谱降噪、噪声门、电源哼声、去咔哒、去齿音）
src/farismc/audio_io.py   WAV / AIFF / FLAC / MP3 解码、WAV 写入、重采样
src/farismc/stretch.py    WSOLA 时间拉伸与变调
src/farismc/loudness.py   峰值 / 真峰值 / LUFS（BS.1770）分析
src/farismc/mastering.py  砖墙限幅器
src/farismc/assets/       图标、合唱采样与 Lucide 图标集
packaging/                DMG 构建脚本、扩展包模板与安装说明
extensions/               随 DMG 内置的人声扩展（构建时打包进应用）
examples/                 示例工程、歌词与导出音频（含星光回声多人声示例）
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
- **aalink**（[aalink](https://pypi.org/project/aalink/)，GPL-3.0-or-later）—— Ableton Link 的 Python 绑定，用于速度与节拍相位同步。
- **pedalboard**（[pedalboard](https://pypi.org/project/pedalboard/)，GPL-3.0）—— 插件宿主子进程用于 VST3 插件的加载与处理。
