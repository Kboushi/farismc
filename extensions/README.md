# FarisMC 外接扩展

扩展包独立于 FarisMC 核心。构建 DMG 时 `macos_voice.py`、`sing_voice.py`、`neural_voice.py` 会内置进应用的 `assets/extensions/`，
安装后系统人声 / 真人语音音色开箱即用；用户目录里的扩展优先于内置副本。

## 安装 / 卸载

DMG 版已内置全部三个扩展，无需手动安装（`neural_voice.py` 优先用已安装的「神经人声运行库」，源码环境有 `kokoro`/PyTorch 时用进程内模型，两者都没有时自动跳过；可以在应用里点「文件 → 下载神经人声运行库…」一键装好）。
想覆盖内置扩展、开发自己的扩展或源码运行时升级扩展，可以手动复制文件（见下），也可以用「文件 → 导入人声扩展包…」导入 zip 扩展包（见下一节）：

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

把扩展打包成 `.zip`（或 `.fmcpkg`）发给别人，对方在 FarisMC 里点「文件 → 导入人声扩展包…」即可安装：

- 扩展包里的 `extensions/**` 复制到用户扩展目录 `~/Library/Application Support/FarisMC/extensions/`，
  `examples/**`（`.fmc` / `.lrc` / `.md` / `.txt`）复制到 `~/Library/Application Support/FarisMC/examples/`，
  `runtime/<名称>/**` 复制到运行库目录 `~/Library/Application Support/FarisMC/runtimes/<名称>/`（保留可执行权限，同名运行库整体替换；每次安装都会跳过 `__pycache__` / `*.pyc` 与隐藏文件）；
  单个顶层目录会自动剥离（`extensions` / `examples` / `runtime` 本身不会被剥离），直接放在根目录的 `*.py` / `*.fmc` 也支持。
- 安装后立即重新加载扩展（热生效）：音色下拉框、「示例工程」菜单马上刷新，无需重启。
- 与内置扩展同名（相同扩展 id）时，用户目录里的版本优先，可用于升级内置扩展。
- 扩展已安装但当前环境缺少运行依赖（如神经人声既没有 `kokoro` 也没有安装运行库）时会提示「以下扩展在当前环境不可用」，文件保留在用户目录，装好依赖或运行库后重启即可生效。
- 不安全条目（绝对路径、`..`、符号链接）会被跳过并提示；解压上限 20000 个文件 / 1 GB（含运行库的增强包需要）。
- 包内可选 `manifest.json`：`{"id": "…", "name": "显示名", "version": "0.1.0", "description": "…", "requires": ["kokoro", "torch"]}`；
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
- `FarisMC-voice-pack-neural-runtime.zip`：**神经人声增强包（含运行库）**，文件名固定，供应用内「文件 → 下载神经人声运行库…」从 GitHub 最新 Release 下载，也可以手动用「文件 → 导入人声扩展包…」导入。包内除 `extensions/neural_voice.py` 和神经人声示例外，还带 `runtime/neural/`：可搬迁的 Python 3.12、`onnxruntime` + `kokoro-onnx` + `phonemizer` + `espeakng`、Kokoro-82M ONNX 量化模型（92 MB）与 `af_heart` / `am_michael` 运行库音色，装好后神经人声无需 PyTorch / 源码即可使用。
  构建脚本会下载并校验模型与音色（hf-mirror.com 优先，huggingface.co 回退），需要本机有 `uv` 与 Python 3.12（`FARISMC_RUNTIME_PYTHON` 可指定解释器）；中间产物在 `build/neural_runtime/`。
  上传时把该 zip 作为 GitHub Release 的附件即可让应用内下载按钮生效（应用默认地址 `https://github.com/Kboushi/farismc/releases/latest/download/FarisMC-voice-pack-neural-runtime.zip`，环境变量 `FARISMC_NEURAL_PACK_URL` 可临时覆盖）。

## 发现规则

启动时（`import farismc`）自动扫描：

1. 扩展目录（见上）与随应用打包的 `assets/extensions/` 下的 `*.py` 文件，以及含 `__init__.py` 的子目录；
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

真正的「按音高演唱」：对每个带歌词音符调用 `say`（语速 130）合成该音节并裁掉静音，再用 **WORLD 声码器**
（`pyworld`，已列入 `pyproject.toml` 依赖）分析出基频 F0、谱包络与非周期成分；把 F0 整条替换成音符音高
（长音 > 0.32 秒带 5.2 Hz ±0.22 半音轻颤音），谱包络 / 非周期成分按帧线性重采样到音符时值，清辅音帧保持清音
（F0 = 0），再用 WORLD 重新合成——保留真人音色、共振峰与咬字，不走调、不是念白。整体响度按力度归一化。

- 音色：`sing_voice_f`（真人女声 Vocal）、`sing_voice_m`（真人男声 Vocal）、`sing_voice_duet`（真人女声 + 合唱：真人主唱叠 0.55 倍内置女声合唱铺底）。
- 语音选择：英文女声 Samantha / Ava (Premium) / Zoe (Premium) / Allison / Kathy / Flo / Sandy / Shelley / Karen / Moira / Tessa，
  英文男声 Daniel / Alex / Tom / Evan / Nathan / Fred / Reed / Eddy / Rocko / Ralph；含假名的歌词自动改用日语语音
  （女：Kyoko / O-ren / Flo / Sandy / Shelley / Grandma，男：Otoya / Hattori / Eddy / Reed / Rocko / Grandpa），
  按本机已安装的语音顺序回退，找不到时返回 `None` 由核心回退内置人声。
- 缓存：`say` 原始输出与最终渲染结果都做磁盘 + 内存缓存，目录 `~/Library/Caches/FarisMC/sing_voice/`（`FARISMC_VOICE_CACHE_DIR` 可覆盖）；
  首次渲染每个新词约 0.4–0.6 秒，之后直接命中缓存。
- 依赖：macOS `say` + `pyworld`（已安装）；示例工程 `examples/柠檬风味_原创钢琴曲_真人语音.fmc`。

## 神经人声：`neural_voice.py`

用开源神经语音模型 **Kokoro-82M**（`hexgrad/Kokoro-82M`，Apache-2.0，经 `kokoro` 包）合成自然音节，
再走与 `sing_voice.py` 相同的 WORLD 逐音高调音流程（保留音色 / 共振峰，长音带轻颤音）。

- 音色：`neural_voice_f`（神经女声 Vocal，`af_heart`）、`neural_voice_m`（神经男声 Vocal，`am_michael`）、
  `neural_voice_duet`（神经女声 + 合唱：神经主唱叠 0.55 倍内置合唱铺底）。
- 两种运行方式（扩展自动选择）：
  - **进程内 `kokoro`**：源码环境装有 `kokoro`（+ PyTorch）、`en-core-web-sm`、`pyworld` 时直接使用（`uv sync` 即安装）。
  - **外置运行库（推荐给普通用户）**：DMG 版没有 PyTorch，扩展会调用 `~/Library/Application Support/FarisMC/runtimes/neural/` 里的轻量 ONNX 运行库子进程（`python/bin/python3.12 -I kokoro_helper.py --server`，JSON 行协议）。安装方式：
    1. 应用内一键下载：**文件 → 下载神经人声运行库…**（约 121 MB，从 GitHub 最新 Release 下载 `FarisMC-voice-pack-neural-runtime.zip` 后自动导入，带进度与取消；已安装时会提示无需重复下载）；
    2. 手动导入：**文件 → 导入人声扩展包…** 选择同一个 zip 或别人发来的运行库增强包；
    3. 或手动把包内 `runtime/neural/` 目录复制到 `~/Library/Application Support/FarisMC/runtimes/neural/`。
    运行库子进程首次启动约 3.5 秒，之后每个词约 0.15–0.3 秒，进程常驻复用，应用退出时自动关闭，超时/崩溃会自动重启；以 `python -I` 隔离运行，只加载随包的 `site-packages`。
- 模型（进程内模式）：代码在未设置时默认 `HF_ENDPOINT=https://hf-mirror.com`（huggingface.co 在部分网络不可达），
  模型与词表缓存到 `~/.cache/huggingface`；合成出的每个词缓存为 24 kHz WAV 于 `~/Library/Caches/FarisMC/neural_voice/`（两种模式共用缓存）。
- 性能：首次调用需加载模型（约 5 秒），之后每个新词约 0.2–0.3 秒；整首示例首次渲染约 20–30 秒，之后命中缓存。
- 说明：Kokoro 是神经网络语音模型而非 DiffSinger 那类专用歌声模型（DiffSinger 推理依赖的 `onnxruntime` 目前没有
  Python 3.15 / macOS arm64 轮子，且无现成英文歌声模型权重，故未采用）；日文假名歌词需要额外安装 `misaki[ja]`，
  未安装时合成失败并回退内置人声。
- 未安装 `pyworld`、也没有 `kokoro` 或运行库时扩展自动跳过（DMG 安装包含 `pyworld` 和本扩展、但不含 PyTorch/`kokoro`，示例菜单也会隐藏神经人声工程）；装好运行库（见上）或使用源码环境 `uv run farismc` 后即可使用。PyTorch + transformers + spaCy 等依赖解压后约 1.2 GB，打进安装包会让 DMG 增大到 500 MB 以上，因此主安装包不包含，改为约 121 MB 的 ONNX 运行库增强包按需下载。
- 示例工程 `examples/柠檬风味_原创钢琴曲_神经人声.fmc`；`examples/柠檬风味_原创钢琴曲_组合人声.fmc` 用 `sing_voice_duet`。
