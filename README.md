# FarisMC

A desktop music-making app for macOS, built with Python + PySide6（简体中文 / English 界面）.

## Documentation / 操作文档

- Online manual (default English, switch language in the top bar): <https://kboushi.github.io/farismc/>
  - 简体中文 <https://kboushi.github.io/farismc/zh/> · العربية <https://kboushi.github.io/farismc/ar/> · Deutsch <https://kboushi.github.io/farismc/de/> · Français <https://kboushi.github.io/farismc/fr/> · Español <https://kboushi.github.io/farismc/es/>
- Downloads / 历史版本安装包：<https://github.com/Kboushi/farismc/releases>

## Run

```bash
uv sync
uv run farismc                            # 打开空白工程
uv run farismc path/to/project.fmc        # 启动时直接打开指定工程
open FarisMC.app --args path/to/project.fmc  # 以 FarisMC.app 启动（Dock/菜单栏显示 FarisMC 与应用图标）
uv run farismc path/to/song.mid            # 也可以直接打开 .mid（等同于「导入 MIDI」）
FARISMC_LANGUAGE=en uv run farismc         # 临时指定界面语言（zh / en）
```

## 打包与分发（v0.6）

```bash
zsh packaging/build_dmg.sh
```

脚本用 PyInstaller 构建独立的 `dist/FarisMC.app`（已内置 Python、PySide6、NumPy、PortAudio、合唱采样与 pyworld），
再用 `hdiutil` 生成带安装引导窗口的 `dist/FarisMC-<版本>-<架构>.dmg`。
把 DMG 发给别人，拖进「应用程序」即可使用；首次打开若被 Gatekeeper 拦截，按 `packaging/安装说明.txt` 执行
`xattr -dr com.apple.quarantine /Applications/FarisMC.app`。

## Features（v0.6）

- 旋律轨：钢琴卷帘编辑，34 种音色（电钢琴 / 合成主音 / 贝斯 / 铺底 / 拨弦 / 钟声 / 风琴 / 失真主音 / 人声 Vocal / 男声 Vocal / 小提琴 / 大提琴 / 弦乐 / 竖琴 / 长笛 / 单簧管 / 萨克斯 / 小号 / 圆号 / 大号 / 原声钢琴 / 羽管键琴 / 马林巴 / 木琴 / 钟琴 / 管钟 等）
- 人声与歌词：人声 Vocal 音色用内置真人合唱元音采样（ah/eh/ee/oh/oo）按音节演唱英文歌词，同轨相接的音符自动按乐句**连音（legato）**：音节交界做 35 ms 交叉淡化、合唱采样读取位置沿乐句连续推进，整句平滑不断成一颗颗；男声 Vocal 音色用共振峰合成男声，适合说唱；两种人声都支持英文音节与日文假名歌词（一个假名一拍，如 き み を お も う）；钢琴卷帘音符上显示歌词（背景和声以斜体显示）
- 更好的人声（外接扩展，见下）：`extensions/sing_voice.py`「真人语音调音演唱」用 macOS 系统语音（Samantha / Daniel 等）合成音节，再用 WORLD 声码器把基频整条换成音符音高（长音带轻颤音），保留真人音色、共振峰与清辅音，提供 真人女声 Vocal / 真人男声 Vocal / 真人女声 + 合唱 三个音色；`extensions/neural_voice.py`「神经人声」用开源神经语音模型 Kokoro-82M 合成音节再经 WORLD 调音，提供 神经女声 Vocal / 神经男声 Vocal / 神经女声 + 合唱 三个音色。合成结果缓存到 `~/Library/Caches/FarisMC/`。扩展人声（含系统人声）在后台线程渲染：切换音色 / 打开工程时界面不会卡住（状态栏右侧显示「后台渲染人声：…」），渲染期间可继续编辑，按空格会等渲染完成后自动播放，连续切换只渲染最后一次；扩展人声的点击试听也在后台线程完成
- 专业歌词编排：编辑器下方是渐变卡片式歌词面板（强调色竖条 + 小节进度线），随播放显示上一句 / 当前主唱句（按拍高亮）/ 下一句；**背景和声**用括号括起来写，如 `(ooh)` `(ah)` `（啊）` `[ah]`，单独显示在浅蓝斜体一行并以一半音量演唱；同一小节叠放多个音符，或另一条旋律轨在同一小节同时演唱，面板会显示为**复合人声**层（如 `叠加「人声 Vocal」：(ooh)`）；**逐小节翻译**按小节填写（每个小节一行），随当前句显示在歌词下方；点面板上的铅笔按钮「编辑歌词…」（或菜单 轨道 → 编辑歌词…、右键音符）打开按小节表格化的编辑对话框：每行显示小节号、时间码与「已填 / 全部音节」计数，右侧填写歌词（空格分隔音节，背景和声加括号）与逐小节翻译；音节不足（黄色）或超出（红色）实时提示并在底部汇总，点 ▶ 或点选行可从该小节试听，回车跳到下一小节，并支持导入 / 导出 Enhanced LRC（逐字时间戳 + 双语翻译行）；翻译随工程保存（`Track.translation`），示例工程含英文/日文歌词与完整中文逐小节翻译
- 同步歌词 LRC：`src/farismc/lrc.py` 可从工程音符生成标准 LRC / Enhanced LRC（`[mm:ss.xx]` 行级时间码 + `<mm:ss.xx>` 逐字时间戳、双语翻译行、`[ti:] [ar:] [length:] [offset:]` 标签），编辑歌词对话框可直接导入 / 导出 `.lrc`（支持 UTF-8 / GB18030）
- 示例工程：`examples/柠檬风味_原创钢琴曲.fmc` 是 24 小节完整编曲，前 16 小节英文主歌（女声 Vocal，含 18 个 `(ooh)` / `(ah)` 背景和声长音）+ 后 8 小节日语说唱（男声 Vocal 说唱 + 女声合唱 `(ooh)` / `(ah)` 长垫叠成的复合人声，原创歌词），每个小节都有中文翻译；附双语 `.lrc` 同步歌词与 `_歌词.md` 逐字对齐歌词 / 翻译 / 和声编排文档；`examples/柠檬风味_原创钢琴曲_系统人声.fmc` 是同一编曲的变体，英文主唱与日语说唱两条人声轨改用外接扩展的「系统女声 Vocal」「系统男声 Vocal」（按音高演唱真实音节）；`_真人语音.fmc`、`_神经人声.fmc`、`_组合人声.fmc` 是同编曲分别换用「真人女声 Vocal」「神经女声 Vocal」「真人女声 + 合唱」的变体（每个 `.fmc` 旁附同名 `.wav` 导出可试听；均需先安装对应扩展）
- 外接扩展：核心只带通用扩展机制，不内置任何外接人声/音色；把扩展包放到 `~/Library/Application Support/FarisMC/extensions/` 重启即生效，删除即卸载。仓库 `extensions/` 提供三个示例扩展：`macos_voice.py`（用 macOS 自带 `say` 合成说唱/念白：系统女声 Vocal / 系统男声 Vocal）、`sing_voice.py`（真人语音 + WORLD 调音演唱：真人女声 / 真人男声 / 真人女声 + 合唱）、`neural_voice.py`（Kokoro 神经人声 + WORLD：神经女声 / 神经男声 / 神经女声 + 合唱）；API 与安装说明见 [`extensions/README.md`](extensions/README.md)
- 鼓组轨：步进网格鼓机，支持右键「复制第 N 小节到…」
- 每轨效果：无 / 延迟 / 混响；音量、声像、静音、独奏
- 混音台与通道条（v0.5）：工具栏「混音台」或 视图 → 混音台 切换到混音台视图——每轨一条通道条（轨道名 / 音色、EQ 与 COMP 开关、M / S、声像滑杆、竖向音量推子 + dB 读数、效果下拉框），右侧主输出条（主音量推子与工具栏同步、限幅器开关）；单击通道条选中轨道、双击（或点铅笔按钮 / 轨道 → 混音通道…）打开「混音通道」对话框
- 每轨三段均衡（EQ）：低架（40–500 Hz，±18 dB）、中频峰值（200–8000 Hz，±18 dB，Q 0.3–4.0）、高架（2–12 kHz，±18 dB），支持滑杆与数值双调，可独立开关；关闭或增益全 0 时逐样本直通；播放与导出 WAV 一致
- 每轨压缩器：阈值 −48–0 dB、压缩比 1–20:1、启动 1–200 ms、释放 20–1000 ms、补偿增益 0–24 dB，6 dB 软拐点；关闭或压缩比 = 1 时不处理
- 主输出限幅器：默认开启，对超过 −1.9 dBFS 的峰值做平滑软限幅（输出不超过 0 dBFS），可在主输出条一键开关（进入撤销栈并持久化）；`master_limiter: false` 时关闭
- 混音参数随工程保存（`eq` / `comp` / `master_limiter`，默认值不写入文件，旧工程直接兼容）；复制轨道会深拷贝 EQ / 压缩参数，全部修改可撤销 / 重做
- 总线轨（Bus，v0.6）：最多 8 条，混音台点「＋ 总线」新建，通道条下拉框把轨道路由到「主输出」或某条总线；总线条自带音量、声像、EQ、压缩与总线效果（延迟 / 混响）；双击总线条打开「混音通道」对话框；删除总线时其下轨道回到主输出（可撤销）
- 返回轨与发送（v0.6）：混音台固定两条返回轨（返回 · 混响 / 返回 · 延迟，独立电平、电平表，可随工程保存）；每条轨道可向混响 / 延迟发送（0–100 对应 −∞–0 dB 推子后发送，可切换推子前 Pre）；发送取干 / 湿信号后混入主输出，不改变轨道自身缓冲；效果干湿滑杆（`effect_mix`）控制每轨延迟 / 混响的默认湿度
- 侧链压缩（v0.6）：混音通道对话框右侧可选侧链来源轨道（「无（自身）」或其它轨道）与侧链高通滤波（0 = 关闭，开启后 80–300 Hz）；侧链信号只驱动压缩器检测，不进入输出，侧链源被静音 / 独奏隔离时仍可驱动（渲染时按原始轨道信号取值）；删除或替换侧链源时自动清理引用
- 混音预设（v0.6）：EQ 与压缩各带 5 个预设（平直 / 人声 / 鼓组 / 贝斯 / 钢琴），在「混音通道」对话框顶部一键套用；手动改动任一参数后预设框回到「选择预设…」
- 自动化曲线（v0.6）：工具栏「自动化」或 视图 → 自动化 进入自动化编辑页——参数下拉可选 音量 / 声像 / 低架增益 / 中频增益 / 高架增益 / 压缩阈值 / 效果干湿 / 主音量（工程），插值支持线性 / 保持，吸附支持无吸附 / 1/4 / 1/8 / 1/16 / 1/32；画布单击空白添加节点、拖动移动、右键或双击删除、Delete 删除选中；曲线以绝对值覆盖对应参数（存在主音量曲线时以曲线为准），随工程保存（`automation`），可撤销 / 重做；导出 WAV 与 MIDI 均按同一渲染管线处理（MIDI 导出不含总线 / 发送 / 自动化）
- 通道电平表（v0.6）：每条通道条、总线条、返回轨与主输出条都有 12×130 的竖向电平表（峰值 + RMS，0.8 衰减，削波保持 3 秒并显示红色削波指示），数据来自渲染管线 `collect` 采集的各通道缓冲；单击通道条上的复位按钮（↺）或 轨道 → 复位当前轨道混音参数 可一键复位该轨道的全部混音参数（保留总线路由，可撤销）
- 录音（R）：播放中把虚拟键盘弹奏写入当前旋律轨（鼓组轨时自动新建「录音 N」轨），可量化到 1/16
- 多选与剪贴板：Shift 点击加选、Shift 拖动框选、⌘A/⌘C/⌘X/⌘V/⌘D、批量拖动/删除
- 力度编辑：底部力度条（可显示/隐藏）、力度数值、常用力度预设
- 轨道管理：添加、复制、上下移动、重命名、删除
- 最近打开（8 个）、自动保存与崩溃恢复、深色/浅色主题（跟随系统）
- 导入工程（合并轨道）、导出 WAV
- MIDI 互通：文件 → 导出 MIDI…（每轨一个通道 `.mid`，鼓组走第 10 通道，SMF Type 1 / 480 PPQ，含速度、拍号、轨道名、GM 音色）；文件 → 导入 MIDI…（可撤销追加轨道，或把 `.mid` 直接拖到应用图标打开）
- 外接 MIDI 键盘：菜单「MIDI 输入 → 启用外接 MIDI 输入」，选中旋律轨时弹奏虚拟钢琴并可在录音时录入，选中鼓组轨时映射为鼓垫，设备热插拔自动刷新
- 多语言界面：视图 → 语言（简体中文 / English），立即切换并记住选择（`FARISMC_LANGUAGE` 可临时覆盖）；界面文字、提示、对话框、菜单、鼓件名全部有中英两套翻译
- 界面图标：工具栏、缩放、菜单动作、歌词面板与「添加轨道」采用 Lucide 线性图标（ISC 许可，源码在 `src/farismc/assets/icons/`，按主题前景色实时渲染，深浅主题与禁用态自动换色），代替原来的文字按钮
- 打包分发：`packaging/build_dmg.sh` → `dist/FarisMC.app` + `dist/FarisMC-0.6.0-<arch>.dmg`

## Shortcuts

| 快捷键 | 功能 |
| --- | --- |
| 空格 | 播放 / 暂停 |
| R | 开始 / 停止录音 |
| Return | 回到起点 |
| ⌘N / ⌘O / ⌘S / ⇧⌘S | 新建 / 打开 / 保存 / 另存为 |
| ⌘E | 导出 WAV |
| ⇧⌘I | 导入工程（合并轨道） |
| ⌘Z / ⇧⌘Z | 撤销 / 重做 |
| Delete / Backspace | 删除选中音符/鼓点 |
| ⌘A / ⌘C / ⌘V / ⌘X / ⌘D | 全选 / 复制 / 粘贴 / 剪切 / 创建副本 |
| L / M | 循环 / 节拍器 |
| ⌘+ / ⌘− | 编辑区横向缩放 |
| A W S E D F T G Y H U J K | 虚拟钢琴弹奏（C 到高音 C） |
| Z / X | 虚拟钢琴降 / 升八度 |
| Esc | 取消当前拖动/选择 |
| ⌘= / ⌘− | 放大 / 缩小时间轴 |

## Import

文件 → 导入工程（合并轨道）…（⇧⌘I）：把另一个 `.fmc` 工程合并进当前工程；当前工程为空白时直接采用其全部内容。

## MIDI

- 导出：文件 → 导出 MIDI…，SMF Type 1，480 PPQ，速度 / 拍号 / 轨道名 / GM Program 齐全，每轨一个通道，鼓组轨固定在 GM 第 10 通道。
- 导入：文件 → 导入 MIDI…（或打开对话框直接选 `.mid`，命令行传 `.mid` 路径也可以）。旋律音按 GM 音色映射到内置音色，鼓组通道按 24 个鼓件映射，超出音域或未识别的音符会被忽略并提示数量；当前工程为空时整体采用，否则追加轨道并可撤销。
- 外接 MIDI 键盘：macOS CoreMIDI（无需安装驱动），菜单「MIDI 输入 → 启用外接 MIDI 输入」，开关状态会记住。

## 外接扩展

音色/人声扩展不进入核心，也不打进安装包，而是放在用户目录：

```bash
mkdir -p "$HOME/Library/Application Support/FarisMC/extensions"
cp extensions/macos_voice.py extensions/sing_voice.py extensions/neural_voice.py \
  "$HOME/Library/Application Support/FarisMC/extensions/"
```

重启 FarisMC 后乐器下拉框末尾会出现扩展音色（本机已安装时：系统女声 Vocal / 系统男声 Vocal / 真人女声 Vocal /
真人男声 Vocal / 真人女声 + 合唱 / 神经女声 Vocal / 神经男声 Vocal / 神经女声 + 合唱）。
`sing_voice.py` 依赖 macOS `say` 与 `pyworld`，`neural_voice.py` 依赖 `kokoro`（+ PyTorch）与 `pyworld`——
三者都已列在 `pyproject.toml` 依赖中，`uv sync` 即安装；神经人声首次使用需经镜像下载 Kokoro-82M 模型
（默认 `HF_ENDPOINT=https://hf-mirror.com`，缓存到 `~/.cache/huggingface`）。DMG 安装包内置 `pyworld` 但不含 PyTorch，
神经人声在 DMG 版中自动跳过并回退内置人声，需要时用 `uv run farismc` 从源码运行。
扩展目录下的 `*.py` 或含 `__init__.py` 的子目录会被自动发现，也可通过 Python 包 entry point（组 `farismc.extensions`）分发；
环境变量 `FARISMC_EXTENSIONS_DIR` 可临时覆盖目录。单个扩展加载失败只记录日志，不影响主程序；
卸载扩展后，工程里引用扩展音色的轨道回退为内置电钢琴。完整 API 见 [`extensions/README.md`](extensions/README.md)。

## 图标授权（ISC）

工具栏与菜单使用的线性图标来自 [Lucide](https://lucide.dev)（v0.544.0，ISC 许可），SVG 位于 `src/farismc/assets/icons/`，许可全文见 [`src/farismc/assets/icons/LICENSE.txt`](src/farismc/assets/icons/LICENSE.txt)。

## 人声采样授权（CC BY 4.0）

`src/farismc/assets/choir/` 里的真人合唱元音采样来自 AgentSound **vocalset-choir**，源自 VocalSet 数据集：

> Choir samples derived from VocalSet (Wilkins, Seetharaman, Wahl, Pardo 2018), CC BY 4.0, https://doi.org/10.5281/zenodo.1442513

CC BY 4.0 允许免费商用，但公开发布（含用本软件导出的音乐）时请保留上面的署名。FarisMC 对采样做了裁剪、单声道化与响度对齐，详见 [`src/farismc/assets/choir/ATTRIBUTION.txt`](src/farismc/assets/choir/ATTRIBUTION.txt)。

## 其他人声组件授权

- **WORLD 声码器**（经 [pyworld](https://github.com/JeremyCCHsu/Python-Wrapper-for-World-Vocoder)，MIT）：WORLD 本体 [MMDAgent-EX / HTS Working Group](https://github.com/mmdagent-ex/world) 采用 modified BSD 许可，用于真人语音 / 神经人声扩展的变调演唱。
- **Kokoro-82M**（[hexgrad/Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M)，Apache-2.0）：神经人声扩展的语音合成模型，权重在首次使用时下载。
- **macOS `say` 系统语音**：真人语音扩展直接调用系统自带语音合成（不随软件分发语音数据），输出的音频请遵守 Apple 对系统语音的许可条款。
