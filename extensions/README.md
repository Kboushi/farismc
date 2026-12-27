# FarisMC 外接扩展

扩展包独立于 FarisMC 核心。构建 DMG 时 `macos_voice.py`、`sing_voice.py`、`neural_voice.py` 会内置进应用的 `assets/extensions/`，
安装后系统人声 / 真人语音音色开箱即用；用户目录里的扩展优先于内置副本。

## 安装 / 卸载

DMG 版已内置全部三个扩展，无需手动安装（`neural_voice.py` 优先用已安装的「神经人声运行库」，源码环境有 `kokoro`/PyTorch 时用进程内模型，两者都没有时自动跳过；可以在应用里点「文件 → 下载神经人声运行库…」一键装好）。
想覆盖内置扩展、开发自己的扩展或源码运行时升级扩展，可以手动复制文件（见下），也可以用「文件 → 导入扩展包…」导入 zip 扩展包（见下一节），或自己用「文件 → 制作扩展包…」打包：

```bash
mkdir -p "$HOME/Library/Application Support/FarisMC/extensions"
# 安装全部示例扩展：系统语音说唱 / 真人语音调音演唱 / 神经人声
cp extensions/macos_voice.py extensions/sing_voice.py extensions/neural_voice.py \
  "$HOME/Library/Application Support/FarisMC/extensions/"
# 更新后重新复制；卸载：删除对应文件后重启 FarisMC
```

重启 FarisMC 后，新增的音色会出现在轨道音色下拉框里（排在 34 种内置音色之后）。
环境变量 `FARISMC_EXTENSIONS_DIR` 可临时指定其它扩展目录（设置后只扫描该目录，测试或便携使用）。
注意扩展目录下所有 `*.py` 都会被导入，不要把测试脚本或临时文件放进该目录。

## 扩展包（一键导入）

扩展包就是一个 `.zip`（或 `.fmcpkg`）文件。在 FarisMC 里点「文件 → 导入扩展包…」即可安装，安装后立即生效，无需重启。
支持两种包，也可以在同一个 zip 里同时包含：

- **声明式扩展包 v2（推荐）**：只放一个 `pack.json` + 音频采样 / 模型 / 运行库文件，使用应用内置引擎（`samples` / `onnx-tts`），**不需要写 Python**，任何人都能看懂和修改；
- **旧版 Python 扩展包 v1**：包含 `extensions/*.py`（可选 `manifest.json`），仍然完全兼容；包内带 `.py` 时导入结果会提示确认来源可信。

### 声明式扩展包 v2（`pack.json`）

目录布局（放在 zip 根目录，或统一包在一个顶层文件夹里）：

```text
pack.json              # 必需，format = 2
samples/a.wav ...      # samples 引擎的采样文件（可选子目录）
runtime/<名称>/**      # onnx-tts 引擎的运行库（或指向已安装的运行库名称）
examples/*.fmc ...     # 可选：示例工程 / 说明文档
extensions/*.py        # 可选：同时携带旧版脚本扩展
```

`pack.json` 示例（`samples` 引擎，按元音 `a/e/i/o/u` 选采样）：

```json
{
  "format": 2,
  "id": "my-sample-voice",
  "name": "我的采样人声",
  "version": "1.0.0",
  "description": "用录好的 WAV 采样演唱",
  "license": "",
  "instruments": [
    {
      "key": "my-sample-voice-voice",
      "label": "我的采样人声",
      "vocal": true,
      "engine": "samples",
      "samples": {"a": "samples/a.wav", "e": "samples/e.wav", "i": "samples/i.wav", "o": "samples/o.wav", "u": "samples/u.wav"},
      "root_note": 60,
      "loop": true
    }
  ]
}
```

也可以省略 `instruments`，把单个乐器的 `engine` / `vocal` / `samples` 等直接写在顶层（`key` 默认取 `id`，`label` 默认取 `name`）。
`pack.json` 字段：

| 字段 | 说明 |
| --- | --- |
| `format` | 必需，固定为 `2`；更高版本会被拒绝并提示更新 FarisMC |
| `id` | 唯一标识（建议英文 / 数字 / 短横线），安装到 `~/Library/Application Support/FarisMC/packs/<id>/`，同 id 覆盖安装 |
| `name` / `version` / `description` / `license` | 显示名、版本、简介、许可证（可选） |
| `min_app_version` | 可选，例如 `"1.1.0"`；当前 FarisMC 更旧时拒绝安装 |
| `requires` | 可选字符串数组，扩展不可用 / 无法加载时在导入结果里提示 |
| `instruments` | 乐器数组；每个乐器含 `key`（工程保存的唯一音色键）、`label`（下拉框显示名）、`vocal`（是否唱歌词）、`engine`（`samples` / `onnx-tts`）及引擎配置 |

内置引擎：

- **`samples`**：把 WAV 采样按音高 / 时值 / 力度渲染。
  - `samples`：单个相对路径字符串，或 `{名字: 相对路径}` 映射（如 `{"a": "samples/a.wav", "o": "samples/o.wav"}`）。文件名 / 键叫 `a` `e` `i` `o` `u` 或 `default` 时，按歌词里出现的元音选采样；没有匹配时用 `default`，再没有就用第一个采样。
  - `root_note`：采样本身的 MIDI 音高（默认 `60` = C4）；`low_note` / `high_note` 限制发声音域（默认 0–127）。
  - `loop`：是否循环延长长音（默认 `false`）；`loop_start` / `loop_end` 为循环区间（秒，默认整段采样）。
- **`onnx-tts`**：调用 Kokoro ONNX 运行库子进程（JSON 行协议，`kokoro_helper.py --server`）合成语音，再用 WORLD 调音演唱。v1.2 起默认走**乐句级自然歌声**：把同一轨上连续的音符连成整句，以较慢语速一次合成整句（保留连读、词间过渡与完整语调），同时合成前 1..n-1 个词的前缀，用 40 维 log-mel 前缀 DTW 定位每个词的边界（`phrase_sing` 也接受声码器返回的精确词时间戳）；WORLD 分析整句后按帧显著度（浊音元音 1.0 / 轻浊过渡 0.65 / 清辅音 0.42 / 低能量闭塞与停顿 0.10）把每个音符重定时——元音获得更多时值，闭塞与词间空洞被压缩，减少拼接处的「切片」感——再替换为连续音高（约 60 ms 对称高斯滑音、乐句首音轻微下滑起音、长音 > 0.32 s 的 5.2 Hz ±0.24 半音颤音带 0.16 s 渐入 / 0.07 s 渐出，保留清辅音）；整句只合成一次，力度与逐音 RMS 平衡在相邻音符中心之间线性插值并做 70 ms Hann 平滑，避免音符边界处音量突变；v1.2.2 起对浊音帧做高频非周期成分上限整形（减少拉长元音时的「吹气」噪声，清辅音不变），并在句末追加 0.16 s 自然释放尾音（元音延续 + 轻微下行 + 指数衰减，末词辅音保持在尾部），最后一个词会填满末音符时值；单个音符、带弯音 / 调制 / CC 控制器的音符或乐句合成失败时自动回退逐音 WORLD 调音（无 pyworld 时再退回按估计基频重采样变调）。
  - `runtime`：运行库名称，对应 `~/Library/Application Support/FarisMC/runtimes/<runtime>/`（或包内 `runtime/<runtime>/`），其中需要 `kokoro_helper.py`（以及默认的 `model.onnx`、`voices.bin`）。
  - `voice`（默认 `af_heart`）、`lang`（默认 `en-us`）、`sample_rate`（默认 `24000`）；`speed`（逐音回退时的语速，默认 `1.0`）、`phrase_speed`（乐句合成语速，默认 `0.78`，越慢越清晰、连读越自然），取值范围均为 `0.5–2.0`，非法值在 `pack.json` 校验时报错；可选 `model` / `voices` 为包内相对路径。
  - 整句与各前缀的原始合成结果按文本缓存，最终乐句结果按音符序列缓存；运行库进程首次启动需要几秒，之后每个新词 / 前缀直接复用；卸载 / 重载扩展或清空合成缓存时会自动关闭子进程。
  - 说明：Kokoro 是通用神经语音模型而非专用歌声模型，乐句级适配显著改善连贯度，但仍是「整句自然语音 + WORLD 重新配音高」；需要真正歌声模型时可在扩展里实现 `phrase_render`（见下）。

### 自己制作扩展包

- **应用内打包向导（推荐）**：「文件 → 制作扩展包…」：选择引擎（采样音色 / ONNX 语音模型）→ 填名称、标识、版本 → 添加 WAV 采样或选择包含 `kokoro_helper.py / model.onnx / voices.bin` 的文件夹 → 点击「打包…」导出 `.fmcpkg` / `.zip`，默认勾选「打包后立即导入」。生成的文件可以直接发给别人，对方用「文件 → 导入扩展包…」安装。
- **完整示例**：`examples/extension-packs/` 提供两个可直接导入的示例包——单采样非人声乐器 `example-kalimba`（`kalimba/`）和按元音 `a/e/i/o/u` 选采样的 `example-sample-voice`（`sample-voice/`），都带原创合成的 WAV 采样、示例工程 `.fmc`、可编辑的 `pack.json` 以及打包好的 `packs/*.fmcpkg`，详见其中的 `README.md`；修改后可用 `uv run python packaging/build_extension_examples.py` 重新生成采样、示例工程和扩展包。
- **手动 / 模板**：照着 `packaging/templates/samples-voice/pack.json` 或 `packaging/templates/onnx-tts/pack.json` 修改后，把 `pack.json` 和素材一起压缩成 zip（`pack.json` 在 zip 根目录）。`onnx-tts` 包可以把已有的 `runtimes/neural` 放进 `runtime/<runtime>/`，或先让用户安装运行库再只发配置。
- 代码里构建：`farismc.voice_packs.create_samples_pack_zip(...)` / `create_onnx_tts_pack_zip(...)`。

### 安装与安全规则

- 声明式包安装到 `~/Library/Application Support/FarisMC/packs/<id>/`（`FARISMC_PACKS_DIR` 可覆盖）；旧版包 / 混合包里的 `extensions/**` 复制到 `~/Library/Application Support/FarisMC/extensions/`，
  `examples/**`（`.fmc` / `.lrc` / `.md` / `.txt`）复制到 `~/Library/Application Support/FarisMC/examples/`，
  `runtime/<名称>/**` 复制到运行库目录 `~/Library/Application Support/FarisMC/runtimes/<名称>/`（保留可执行权限，同名运行库整体替换；每次安装都会跳过 `__pycache__` / `*.pyc` 与隐藏文件）。
  单个顶层目录会自动剥离（`extensions` / `examples` / `runtime` 本身不会被剥离），直接放在根目录的 `*.py` / `*.fmc` 也支持。
- 安装后立即重新加载扩展（热生效）：音色下拉框、「示例工程」菜单马上刷新，无需重启。
- 与内置扩展同名（相同扩展 id）时，用户目录 / 用户包里的版本优先，可用于升级内置扩展。
- 扩展已安装但当前环境缺少运行依赖（如神经人声既没有 `kokoro` 也没有安装运行库）时会提示「以下扩展在当前环境不可用」，文件保留在用户目录，装好依赖或运行库后重启即可生效。
- 不安全条目（绝对路径、`..`、符号链接）会被跳过并提示；`pack.json` 里引用 `..` 或绝对路径的素材会被拒绝（该扩展显示为不可用并记录原因）；解压上限 20000 个文件 / 1 GB（含运行库的增强包需要）。
- `extensions/*.py` 会在本进程内执行，导入含脚本的包时结果里会额外提示「此扩展包包含可执行脚本（extensions/*.py），请确认来源可信」；只导入 `pack.json` + 素材的声明式包不会执行任何包内代码（`onnx-tts` 仅运行从运行库目录启动的子进程）。
- 旧版包内可选 `manifest.json`：`{"id": "…", "name": "显示名", "version": "0.1.0", "description": "…", "requires": ["kokoro", "torch"]}`；
  `name` 用于导入结果提示，`requires` 在扩展不可用时提示需要哪些运行环境。

本仓库提供构建脚本（在仓库根目录运行）：

```bash
uv run python packaging/build_voice_pack.py            # 生成 dist/FarisMC-voice-pack-neural-<版本>.zip 与 dist/FarisMC-voice-pack-bundle-<版本>.zip
uv run python packaging/build_voice_pack.py neural     # 只生成神经人声增强包（neural_voice.py + 神经人声示例）
uv run python packaging/build_voice_pack.py bundle     # 只生成人声扩展合集包（三个扩展 + 四个示例）
uv run python packaging/build_neural_runtime.py        # 生成带轻量运行库的 dist/FarisMC-voice-pack-neural-runtime.zip（约 121 MB）
```

- `FarisMC-voice-pack-neural-<版本>.zip`：神经人声增强包（`neural_voice.py` + `柠檬风味_原创钢琴曲_神经人声.fmc`），
  需要 `kokoro` / PyTorch 运行环境（DMG 内置环境不含，导入后会提示不可用；源码环境 `uv sync` 后可直接用）。
- `FarisMC-voice-pack-bundle-<版本>.zip`：系统人声 + 真人语音 + 神经人声合集（三个扩展 + 系统人声 / 真人语音 / 组合人声 / 神经人声四个示例），
  可用来给内置扩展做整包升级或一次性装齐。
- `FarisMC-voice-pack-neural-runtime.zip`：**神经人声增强包（含运行库）**，文件名固定，供应用内「文件 → 下载神经人声运行库…」从 GitHub 最新 Release 下载，也可以手动用「文件 → 导入扩展包…」导入。包内除 `extensions/neural_voice.py` 和神经人声示例外，还带 `runtime/neural/`：可搬迁的 Python 3.12、`onnxruntime` + `kokoro-onnx` + `phonemizer` + `espeakng`、Kokoro-82M ONNX 量化模型（92 MB）与 `af_heart` / `am_michael` 运行库音色，装好后神经人声无需 PyTorch / 源码即可使用。
  构建脚本会下载并校验模型与音色（hf-mirror.com 优先，huggingface.co 回退），需要本机有 `uv` 与 Python 3.12（`FARISMC_RUNTIME_PYTHON` 可指定解释器）；中间产物在 `build/neural_runtime/`。
  上传时把该 zip 作为 GitHub Release 的附件即可让应用内下载按钮生效（应用默认地址 `https://github.com/Kboushi/farismc/releases/latest/download/FarisMC-voice-pack-neural-runtime.zip`，环境变量 `FARISMC_NEURAL_PACK_URL` 可临时覆盖）。

## 发现规则

启动时（`import farismc`）自动扫描：

1. 扩展目录（见上）与随应用打包的 `assets/extensions/` 下的 `*.py` 文件、含 `__init__.py` 的子目录，以及声明式包目录 `~/Library/Application Support/FarisMC/packs/<id>/pack.json`（`FARISMC_PACKS_DIR` 可覆盖）；
   用户目录优先（同名扩展 id 只注册先加载的那个）；以 `.` 或 `_` 开头的条目忽略；
   单个模块报错只记录日志，不影响其它扩展与主程序。
2. 已安装 Python 包声明的 entry point，组名 `farismc.extensions`，指向一个 `Extension`、工厂函数或它们的列表。

模块必须导出模块级变量 `extension`（或 `extensions` 列表）。

## 扩展 API（`farismc.extensions`）

```python
from farismc.extensions import Extension, ExtensionInstrument

def render_male(pitch: int, duration_s: float, velocity: int, lyric: str):
    # 返回单声道波形（float / numpy 数组）或 None（回退到内置音色）
    ...

extension = Extension(
    id="my-pack",                      # 唯一 id
    name="我的音色包",
    version="0.1.0",
    description="说明文字",
    instruments=[
        ExtensionInstrument(
            key="my_voice_m",          # 工程里保存的音色 key，不能与内置或其它扩展冲突
            label="我的男声",           # 下拉框显示名
            vocal=True,                # True：按歌词逐个音符调用 render(..., lyric)；False：合成器音色，lyric 为空
            render=render_male,
        ),
    ],
    available=lambda: True,            # 可选：返回 False 时整个扩展不加载
    clear_cache=lambda: None,          # 可选：清空自定义缓存（清空合成缓存时调用）
)
```

- `pitch` 为 MIDI 音高，`duration_s` 为音符时值（含延音），`velocity` 为 1–127 的力度，`lyric` 为音节/假名/单词文本。
- 返回的波形由核心统一校验（一维、长度 ≥ 16、非有限值置零、峰值限制在 0.95）。
- 已注册的 `vocal=True` 音色会自动进入歌词面板、歌词对话框、试听与 `VOCAL_INSTRUMENTS` 集合。

### 乐句级渲染 `phrase_render`（v1.2）

人声扩展还可选传入 `phrase_render`，一次拿到整条乐句的音符列表并返回整句波形（例如把整句文本交给专用歌声模型，而不是逐音拼接）：

```python
from farismc.extensions import Extension, ExtensionInstrument, PhraseNote

def render_phrase(notes: list[PhraseNote]):
    # notes 按时间排序，start_s 为相对乐句起点的秒数，duration_s 为时值，lyric 为每个音的歌词
    # 返回从乐句起点开始、覆盖到最后一个音结束（可含释放尾音）的单声道波形；失败返回 None
    ...

ExtensionInstrument(key="my_singer", label="我的歌声模型", vocal=True,
                    render=render_one_note, phrase_render=render_phrase)
```

- 渲染器把同一轨上**连续演唱**的音符自动分组交给 `phrase_render`：同组音符首尾间隔 ≤ 20 ms、不跨小节线、最多 8 个音符且总跨度 ≤ 6 秒；括号背景和声与前景人声分开成组，背景组结果再乘 0.5 倍音量；单音组仍走逐音 `render`。
- 轨道 / 音符带弯音、调制、触后或 CC 控制器时禁用乐句路径，回退逐音渲染；`phrase_render` 抛异常、返回 `None` 或未实现时也会自动回退逐音 `render`。
- 乐句结果经过与逐音相同的波形校验（非有限值置零、峰值钳到 0.95），并按音色参数做统一后处理；`synth.render_vocal_phrase` 缓存整句结果，`vocal=False` 的乐器不会调用 `phrase_render`。
- `onnx-tts` 引擎与内置 `neural_voice.py`、`sing_voice.py` 都已实现该接口：`PhraseNote` 字段为 `pitch` / `start_s` / `duration_s` / `velocity` / `lyric`。
- 卸载扩展后，工程中引用扩展音色的轨道读取时会回退为内置电钢琴（和未知音色一致）。

## 内置示例：`macos_voice.py`

用 macOS 自带的 `say` 合成歌词：对每个音符调用 `say -v <语音> --file-format=WAVE --data-format=LEI16@44100`
并内嵌 `[[pbas N]]` 把音高设到音符音高；含假名的歌词自动选日语语音（男：Eddy/Reed/Rocko/Grandpa 日语等；
女：Kyoko 等），其余选英语语音（男：Daniel 等；女：Samantha 等），按本机已安装的语音自动回退。
合成结果裁掉静音后用 WSOLA 对齐到音符时值（保持音高，过长音符最多拉长 2.4 倍，超出的部分留白），
再做「唱」重合成（v0.2）：逐帧用倒谱求谱包络并判断清浊音，清辅音保留 `say` 原声，
浊音/元音用谱包络 + 以音符频率为基频的谐波源重新合成（长音带轻微 5.2Hz 颤音），
因此每个音节的音高都锁定在音符上，而不是念白的语气起伏。

- 提供两个音色：`macos_voice_f`（系统女声 Vocal）、`macos_voice_m`（系统男声 Vocal）。
- 磁盘缓存原始 `say` 输出到 `~/Library/Caches/FarisMC/macos_voice/`（可用 `FARISMC_VOICE_CACHE_DIR` 覆盖），
  首次渲染一首 100+ 音符的说唱约需 20–40 秒，之后同音符/同音高直接命中缓存。
- 适用：日文假名说唱、英文歌词演唱（如 `examples/柠檬风味_原创钢琴曲_系统人声.fmc`：前 16 小节英文主歌用系统女声、17–24 小节日语说唱用系统男声）。
  系统语音音域有限（高音会饱和），高音长音的旋律唱段仍建议用内置「人声 Vocal」合唱采样；
  未安装对应语言语音（或非 macOS）时该扩展自动跳过/回退内置人声。

## 真人语音调音演唱：`sing_voice.py`

真正的「按音高演唱」：v1.2.3 起默认走**乐句级 `phrase_render`**——把同一轨上连续的音符连成整句，用 `say`（语速 130）一次合成整句，
同时合成前 1..n-1 个词的前缀，交给与神经人声共用的 `voice_packs.phrase_sing`（前缀 DTW 定位词边界 → 按帧显著度重定时 →
约 60 ms 对称高斯滑音 + 乐句首音轻微下滑起音 + 长音颤音渐入渐出 + 逐音 RMS 在音符中心间插值并 70 ms 平滑 + 浊音高频非周期整形 +
0.16 s 自然释放尾音）用 **WORLD 声码器**（`pyworld`，已列入 `pyproject.toml` 依赖）重新合成，保留真人音色、共振峰与咬字，
词间连读与过渡不再被逐音硬切；duet 合唱铺底同样按逐音 legato 渲染后叠 0.55 倍并限峰 0.93。单个音符、乐句合成失败或 `say` 不可用时
自动回退逐音 WORLD 调音（每个带歌词音符单独 `say` → 裁静音 → 替换 F0 为音符音高 → WORLD 重合成，响度按力度归一化）。

- 音色：`sing_voice_f`（真人女声 Vocal）、`sing_voice_m`（真人男声 Vocal）、`sing_voice_duet`（真人女声 + 合唱：真人主唱叠 0.55 倍内置女声合唱铺底）。
- 语音选择：英文女声 Samantha / Ava (Premium) / Zoe (Premium) / Allison / Kathy / Flo / Sandy / Shelley / Karen / Moira / Tessa，
  英文男声 Daniel / Alex / Tom / Evan / Nathan / Fred / Reed / Eddy / Rocko / Ralph；含假名的歌词自动改用日语语音
  （女：Kyoko / O-ren / Flo / Sandy / Shelley / Grandma，男：Otoya / Hattori / Eddy / Reed / Rocko / Grandpa），
  按本机已安装的语音顺序回退，找不到时返回 `None` 由核心回退内置人声。
- 缓存：`say` 原始输出（逐词 / 整句 / 各前缀）与最终渲染结果都做磁盘 + 内存缓存，目录 `~/Library/Caches/FarisMC/sing_voice/`（`FARISMC_VOICE_CACHE_DIR` 可覆盖）；
  首次渲染每个新词约 0.4–0.6 秒、每条新乐句（整句 + 各前缀）约 1.5–3 秒，之后直接命中缓存。
- 依赖：macOS `say` + `pyworld`（已安装）；示例工程 `examples/柠檬风味_原创钢琴曲_真人语音.fmc`。

## 神经人声：`neural_voice.py`

用开源神经语音模型 **Kokoro-82M**（`hexgrad/Kokoro-82M`，Apache-2.0，经 `kokoro` 包）做**乐句级自然歌声合成**：
连续歌词以 `PHRASE_SPEED = 0.78` 的较慢语速整句合成；进程内 Kokoro 直接提供逐词精确时间戳（缓存在 `.timing.json`），外置 ONNX 运行库没有时间戳时用前缀 DTW 对齐；
WORLD 整句按帧显著度重定时（浊音元音获得更多时值，低能量闭塞与词间空洞被压缩），配合连续音高（约 60 ms 对称高斯滑音 + 起音轻微下滑 + 长音 5.2 Hz ±0.24 半音颤音渐入渐出 + 清辅音保留）、
浊音高频非周期整形、逐音力度 / RMS 平衡（在音符中心间线性插值并 70 ms 平滑）与 0.16 s 自然释放尾音，并按原声自然音高自动按八度选择舒适声区（`auto_register`，避免把 TTS 人声强行拉高 1–2 个八度）；
保留词间连读与平滑过渡；整句与逐音结果分别缓存，带控制器的轨道或乐句失败时回退逐音 WORLD 调音。

- 音色：`neural_voice_f`（神经女声 Vocal，`af_heart`）、`neural_voice_m`（神经男声 Vocal，`am_michael`）、
  `neural_voice_duet`（神经女声 + 合唱：神经主唱叠 0.55 倍内置合唱铺底）。
- 两种运行方式（扩展自动选择）：
  - **进程内 `kokoro`**：源码环境装有 `kokoro`（+ PyTorch）、`en-core-web-sm`、`pyworld` 时直接使用（`uv sync` 即安装）。
  - **外置运行库（推荐给普通用户）**：DMG 版没有 PyTorch，扩展会调用 `~/Library/Application Support/FarisMC/runtimes/neural/` 里的轻量 ONNX 运行库子进程（`python/bin/python3.12 -I kokoro_helper.py --server`，JSON 行协议）。安装方式：
    1. 应用内一键下载：**文件 → 下载神经人声运行库…**（约 121 MB，从 GitHub 最新 Release 下载 `FarisMC-voice-pack-neural-runtime.zip` 后自动导入，带进度与取消；已安装时会提示无需重复下载）；
    2. 手动导入：**文件 → 导入扩展包…** 选择同一个 zip 或别人发来的运行库增强包；
    3. 或手动把包内 `runtime/neural/` 目录复制到 `~/Library/Application Support/FarisMC/runtimes/neural/`。
    运行库子进程首次启动约 3.5 秒，之后每个词约 0.15–0.3 秒，进程常驻复用，应用退出时自动关闭，超时/崩溃会自动重启；以 `python -I` 隔离运行，只加载随包的 `site-packages`。
- 模型（进程内模式）：代码在未设置时默认 `HF_ENDPOINT=https://hf-mirror.com`（huggingface.co 在部分网络不可达），
  模型与词表缓存到 `~/.cache/huggingface`；合成出的每个词缓存为 24 kHz WAV 于 `~/Library/Caches/FarisMC/neural_voice/`（两种模式共用缓存）。
- 性能：首次调用需加载模型（约 5 秒），之后每个新词 / 前缀约 0.2–0.4 秒；乐句级渲染首次合成整句 + 各前缀，第二次命中缓存；整首示例首次渲染约 20–40 秒，之后命中缓存。
- 说明：Kokoro 是神经网络语音模型而非 DiffSinger 那类专用歌声模型（DiffSinger 推理依赖的 `onnxruntime` 目前没有
  Python 3.15 / macOS arm64 轮子，且无现成英文歌声模型权重，故未采用）；v1.2 通过乐句级 `phrase_render` 适配让整句自然语音连贯演唱，并保留 `phrase_render` 作为接入专用歌声模型的扩展点（未捆绑重型歌声模型权重）；日文假名歌词需要额外安装 `misaki[ja]`，未安装时合成失败并回退内置人声。
- 未安装 `pyworld`、也没有 `kokoro` 或运行库时扩展自动跳过（DMG 安装包含 `pyworld` 和本扩展、但不含 PyTorch/`kokoro`，示例菜单也会隐藏神经人声工程）；装好运行库（见上）或使用源码环境 `uv run farismc` 后即可使用。PyTorch + transformers + spaCy 等依赖解压后约 1.2 GB，打进安装包会让 DMG 增大到 500 MB 以上，因此主安装包不包含，改为约 121 MB 的 ONNX 运行库增强包按需下载。
- 示例工程 `examples/柠檬风味_原创钢琴曲_神经人声.fmc`；`examples/柠檬风味_原创钢琴曲_组合人声.fmc` 用 `sing_voice_duet`。
