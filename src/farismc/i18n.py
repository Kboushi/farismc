"""FarisMC 界面多语言（简体中文 / English）。

机制沿用 FarisPDF：键为中文原文，值为按 LANGUAGE_ORDER 排列的译文元组；
默认语言为简体中文，可通过「视图 → 语言」或环境变量 FARISMC_LANGUAGE 切换。
"""
from __future__ import annotations

from PySide6.QtCore import QLocale

LANGUAGE_ORDER = ("zh", "en")

LANGUAGES: dict[str, str] = {
    "zh": "简体中文",
    "en": "English",
}

DEFAULT_LANGUAGE = "zh"
RTL_LANGUAGES: frozenset[str] = frozenset()

# 快捷键速查与关于文本（作为 t() 的键）
SHORTCUTS_HELP_TEXT = '【全局】\n空格：播放 / 暂停\n回车 Enter：回到起点\nL：循环开关\u3000M：节拍器开关\u3000R：开始 / 结束录音\n⌘Z：撤销\u3000⇧⌘Z：重做\n⌘A：全选音符\u3000⌘C：复制\u3000⌘X：剪切\u3000⌘V：粘贴到播放头\u3000⌘D：创建副本\n⌘=：放大时间轴\u3000⌘-：缩小时间轴\n⌘N / ⌘O / ⌘S / ⇧⌘S：新建 / 打开 / 保存 / 另存为\n⌘E：导出 WAV\n⇧⌘I：导入工程（合并轨道）\n\n【钢琴卷帘（旋律轨）】\n单击空白：新建音符（按住拖动可加长）\nShift+单击音符：加选 / 取消选择\u3000Shift+拖动空白：框选\n拖动音符：移动位置与音高（多选时整体移动）\n拖音符右边缘：改长度\n底部力度条：按住拖动调整力度\u3000右键音符：删除 / 力度预设\nDelete / Backspace：删除选中音符\nEsc：取消当前拖动 / 取消选中\nCtrl + 滚轮：缩放时间轴\n\n【步进鼓机（鼓组轨）】\n单击格子：添加 / 删除鼓点；按住拖动：连续涂抹\nEsc：取消当前涂抹\u3000右键鼓点：删除\n右键任意小节：复制第 N 小节到其他小节\n\n【录音（R）】\n自动开始播放并录入当前旋律轨（选中鼓组轨时会自动新建「录音 N」旋律轨）\n用虚拟钢琴（电脑键盘或鼠标）弹奏；再按 R、空格或停止结束；「量化 1/16」可切换是否对齐网格\n\n【虚拟钢琴（旋律轨选中时）】\nA W S E D F T G Y H U J K：弹奏（从当前八度 C 起）\nZ：降低八度\u3000X：升高八度\n\n【鼓垫（鼓组轨选中时）】\nA S D F G H J K / W E T Y U I O P / 1 2 3 4 5 6 7 8：按鼓垫网格从上到下、从左到右触发\n（前 6 个依次为底鼓 / 军鼓 / 闭镲 / 开镲 / 拍手 / 桶鼓）\n\n【MIDI】\n文件 → 导出 MIDI…：导出为 .mid 文件（每轨一个通道，鼓组轨走第 10 通道）\n文件 → 导入 MIDI…：把 .mid 文件作为轨道导入（也可在打开对话框中直接打开 .mid）\nMIDI 菜单：启用 / 刷新外接 MIDI 键盘；选中旋律轨时弹奏并录入，选中鼓组轨时映射为鼓垫'
_SHORTCUTS_HELP_EN = '[Global]\nSpace: Play / Pause\nEnter: Go to start\nL: Loop on/off   M: Metronome on/off   R: Start / stop recording\n⌘Z: Undo   ⇧⌘Z: Redo\n⌘A: Select all notes   ⌘C: Copy   ⌘X: Cut   ⌘V: Paste at playhead   ⌘D: Duplicate\n⌘=: Zoom in timeline   ⌘-: Zoom out timeline\n⌘N / ⌘O / ⌘S / ⇧⌘S: New / Open / Save / Save As\n⌘E: Export WAV\n⇧⌘I: Import project (merge tracks)\n\n[Piano Roll (melody track)]\nClick empty space: add a note (drag to lengthen)\nShift+click a note: add / remove from selection   Shift+drag empty space: marquee select\nDrag a note: move in time and pitch (all selected notes move together)\nDrag the right edge of a note: resize\nVelocity lane at the bottom: drag to adjust velocity   Right-click a note: delete / velocity presets\nDelete / Backspace: delete selected notes\nEsc: cancel the current drag / clear selection\nCtrl + wheel: zoom timeline\n\n[Step Sequencer (drum track)]\nClick a cell: add / remove a hit; drag: paint continuously\nEsc: cancel painting   Right-click a hit: delete\nRight-click any bar: copy bar N to other bars\n\n[Recording (R)]\nStarts playback and records into the current melody track (a new “Recording N” melody track is created when a drum track is selected)\nPlay with the virtual piano (computer keyboard or mouse); press R, Space or Stop to finish; “Quantize 1/16” toggles grid snapping\n\n[Virtual Piano (melody track selected)]\nA W S E D F T G Y H U J K: play (starting from C of the current octave)\nZ: octave down   X: octave up\n\n[Drum Pads (drum track selected)]\nA S D F G H J K / W E T Y U I O P / 1 2 3 4 5 6 7 8: trigger pads row by row, left to right\n(first 6 are Kick / Snare / Closed Hat / Open Hat / Clap / Tom)\n\n[MIDI]\nFile → Export MIDI…: export a .mid file (one channel per track, drums on channel 10)\nFile → Import MIDI…: import a .mid file as tracks (or open it directly from the Open dialog)\nMIDI menu: enable / refresh an external MIDI keyboard; play and record into the selected melody track, or trigger drum pads on a drum track'
ABOUT_TEXT = '{app} {version}\n\n一款本地运行的桌面音乐制作工具：旋律轨钢琴卷帘 + 内置合成器、步进鼓机、虚拟钢琴与鼓垫，支持导出 WAV 音频与 MIDI 文件、导入与导出 MIDI、外接 MIDI 键盘输入，界面支持简体中文 / English。\n\n技术栈：Python · PySide6 · NumPy · sounddevice\n许可证：Apache-2.0'
_ABOUT_EN = '{app} {version}\n\nA local desktop music-making tool: melody piano roll + built-in synthesizer, step sequencer, virtual piano and drum pads, with WAV export, MIDI export/import, external MIDI keyboard input, and a Simplified Chinese / English interface.\n\nTech stack: Python · PySide6 · NumPy · sounddevice\nLicense: Apache-2.0'

_STRINGS: dict[str, tuple[str, str]] = {
    # ---------- 通用 ----------
    "确定": ("确定", "OK"),
    "取消": ("取消", "Cancel"),
    "好的": ("好的", "OK"),
    "关闭": ("关闭", "Close"),
    "恢复": ("恢复", "Recover"),
    "丢弃": ("丢弃", "Discard"),
    "不保存": ("不保存", "Don't Save"),
    "导出": ("导出", "Export"),
    "未命名工程": ("未命名工程", "Untitled Project"),
    "输出电平": ("输出电平", "Output Level"),
    "未捕获的异常": ("未捕获的异常", "Uncaught exception"),
    "主工具栏": ("主工具栏", "Main Toolbar"),
    # ---------- 乐器 / 效果 / 鼓件 ----------
    "电钢琴": ("电钢琴", "Electric Piano"),
    "合成主音": ("合成主音", "Synth Lead"),
    "贝斯": ("贝斯", "Bass"),
    "铺底 Pad": ("铺底 Pad", "Warm Pad"),
    "拨弦 Pluck": ("拨弦 Pluck", "Pluck"),
    "钟声 Bell": ("钟声 Bell", "Bell"),
    "风琴": ("风琴", "Organ"),
    "失真主音": ("失真主音", "Distortion Lead"),
    "人声 Vocal": ("人声 Vocal", "Vocal"),
    "男声 Vocal": ("男声 Vocal", "Male Vocal"),
    "小提琴": ("小提琴", "Violin"),
    "中提琴": ("中提琴", "Viola"),
    "大提琴": ("大提琴", "Cello"),
    "低音提琴": ("低音提琴", "Double Bass"),
    "弦乐合奏": ("弦乐合奏", "String Ensemble"),
    "弦乐拨奏": ("弦乐拨奏", "Pizzicato Strings"),
    "竖琴": ("竖琴", "Harp"),
    "长笛": ("长笛", "Flute"),
    "短笛": ("短笛", "Piccolo"),
    "双簧管": ("双簧管", "Oboe"),
    "单簧管": ("单簧管", "Clarinet"),
    "大管": ("大管", "Bassoon"),
    "萨克斯": ("萨克斯", "Saxophone"),
    "小号": ("小号", "Trumpet"),
    "圆号": ("圆号", "French Horn"),
    "长号": ("长号", "Trombone"),
    "大号": ("大号", "Tuba"),
    "原声钢琴": ("原声钢琴", "Acoustic Piano"),
    "羽管键琴": ("羽管键琴", "Harpsichord"),
    "定音鼓": ("定音鼓", "Timpani"),
    "马林巴": ("马林巴", "Marimba"),
    "木琴": ("木琴", "Xylophone"),
    "钟琴": ("钟琴", "Glockenspiel"),
    "管钟": ("管钟", "Tubular Bells"),
    "鼓组": ("鼓组", "Drums"),
    "无": ("无", "None"),
    "延迟": ("延迟", "Delay"),
    "混响": ("混响", "Reverb"),
    "底鼓": ("底鼓", "Kick"),
    "军鼓": ("军鼓", "Snare"),
    "闭镲": ("闭镲", "Closed Hat"),
    "开镲": ("开镲", "Open Hat"),
    "拍手": ("拍手", "Clap"),
    "桶鼓": ("桶鼓", "Tom"),
    "大落地鼓": ("大落地鼓", "Floor Tom"),
    "中桶鼓": ("中桶鼓", "Mid Tom"),
    "高桶鼓": ("高桶鼓", "High Tom"),
    "鼓边": ("鼓边", "Rimshot"),
    "电子军鼓": ("电子军鼓", "Electronic Snare"),
    "踩镲踏板": ("踩镲踏板", "Pedal Hat"),
    "吊镲": ("吊镲", "Crash"),
    "水镲": ("水镲", "Splash"),
    "中国镲": ("中国镲", "China"),
    "叮叮镲": ("叮叮镲", "Ride"),
    "叮叮镲铃": ("叮叮镲铃", "Ride Bell"),
    "铃鼓": ("铃鼓", "Tambourine"),
    "牛铃": ("牛铃", "Cowbell"),
    "响棒": ("响棒", "Claves"),
    "木鱼": ("木鱼", "Woodblock"),
    "沙锤": ("沙锤", "Shaker"),
    "沙筒": ("沙筒", "Cabasa"),
    "三角铁": ("三角铁", "Triangle"),
    # ---------- 工程文件 ----------
    "旋律": ("旋律", "Melody"),
    "钢琴": ("钢琴", "Piano"),
    "不是有效的 FarisMC 工程文件（缺少 format 标记）": (
        "不是有效的 FarisMC 工程文件（缺少 format 标记）",
        "Not a valid FarisMC project file (missing format marker)",
    ),
    "工程文件版本号无效": ("工程文件版本号无效", "Invalid project file version"),
    "工程文件中没有轨道数据": ("工程文件中没有轨道数据", "No track data in the project file"),
    "工程文件中没有有效的轨道数据": ("工程文件中没有有效的轨道数据", "No valid tracks in the project file"),
    "找不到文件：{path}": ("找不到文件：{path}", "File not found: {path}"),
    "文件内容不是 UTF-8 文本，无法作为工程打开": (
        "文件内容不是 UTF-8 文本，无法作为工程打开",
        "File is not UTF-8 text and cannot be opened as a project",
    ),
    "读取文件失败：{error}": ("读取文件失败：{error}", "Failed to read file: {error}"),
    "文件内容不是有效的 JSON：{error}": ("文件内容不是有效的 JSON：{error}", "File is not valid JSON: {error}"),
    # ---------- 轨道列表 ----------
    "单击选中 · 双击重命名 · 右键更多操作": (
        "单击选中 · 双击重命名 · 右键更多操作",
        "Click to select · Double-click to rename · Right-click for more",
    ),
    "双击重命名": ("双击重命名", "Double-click to rename"),
    "鼓机": ("鼓机", "Drum Machine"),
    "静音（Mute）": ("静音（Mute）", "Mute"),
    "独奏（Solo）：只听独奏的轨道": ("独奏（Solo）：只听独奏的轨道", "Solo: hear only soloed tracks"),
    "音色": ("音色", "Instrument"),
    "音量": ("音量", "Volume"),
    "声像": ("声像", "Pan"),
    "效果": ("效果", "Effect"),
    "轨道内置效果：无 / 延迟 / 混响": ("轨道内置效果：无 / 延迟 / 混响", "Track effect: None / Delay / Reverb"),
    "轨道音量 0–100%": ("轨道音量 0–100%", "Track volume 0–100%"),
    "声像：左 -100 ～ 居中 0 ～ 右 +100": ("声像：左 -100 ～ 居中 0 ～ 右 +100", "Pan: Left -100 to Center 0 to Right +100"),
    "重命名…": ("重命名…", "Rename…"),
    "复制轨道": ("复制轨道", "Duplicate Track"),
    "上移": ("上移", "Move Up"),
    "下移": ("下移", "Move Down"),
    "删除轨道": ("删除轨道", "Delete Track"),
    "轨道": ("轨道", "Tracks"),
    "＋ 添加轨道": ("＋ 添加轨道", "+ Add Track"),
    "添加轨道": ("添加轨道", "Add Track"),
    "添加旋律轨或鼓组轨（最多 16 条）": ("添加旋律轨或鼓组轨（最多 16 条）", "Add a melody or drum track (up to 16)"),
    "旋律轨（钢琴卷帘）": ("旋律轨（钢琴卷帘）", "Melody Track (Piano Roll)"),
    "鼓组轨（步进鼓机）": ("鼓组轨（步进鼓机）", "Drum Track (Step Sequencer)"),
    # ---------- 钢琴卷帘 / 鼓机 ----------
    "点击或拖动空白处添加音符": ("点击或拖动空白处添加音符", "Click or drag on empty space to add a note"),
    "Shift+拖动 框选 · Shift+点击 加选 · 下方力度条可拖动调整力度": (
        "Shift+拖动 框选 · Shift+点击 加选 · 下方力度条可拖动调整力度",
        "Shift+drag to marquee · Shift+click to add · Drag the velocity lane below",
    ),
    "没有选中的轨道": ("没有选中的轨道", "No track selected"),
    "编辑歌词…": ("编辑歌词…", "Edit Lyrics…"),
    "删除音符": ("删除音符", "Delete Note"),
    "删除所选 ({count})": ("删除所选 ({count})", "Delete Selected ({count})"),
    "力度": ("力度", "Velocity"),
    "点击或拖动格子添加鼓点": ("点击或拖动格子添加鼓点", "Click or drag cells to add drum hits"),
    "右键任意小节可把这一小节的节奏复制到其他小节": (
        "右键任意小节可把这一小节的节奏复制到其他小节",
        "Right-click a bar to copy its pattern to other bars",
    ),
    "第 {bar} 小节": ("第 {bar} 小节", "Bar {bar}"),
    "鼓音色 ＼ 小节": ("鼓音色 ＼ 小节", "Drum ＼ Bar"),
    "删除此击打": ("删除此击打", "Delete This Hit"),
    "复制第 {bar} 小节到": ("复制第 {bar} 小节到", "Copy Bar {bar} To"),
    "（没有其他小节）": ("（没有其他小节）", "(No other bars)"),
    # ---------- 虚拟键盘 / 鼓垫 ----------
    "点击琴键或用电脑键盘弹奏；Z / X 切换八度": (
        "点击琴键或用电脑键盘弹奏；Z / X 切换八度",
        "Click the keys or play with your computer keyboard; Z / X to change octave",
    ),
    "点击鼓垫或用电脑键盘触发（每行依次对应 A–K / W–P / 1–8）": (
        "点击鼓垫或用电脑键盘触发（每行依次对应 A–K / W–P / 1–8）",
        "Click a pad or use the keyboard (rows map to A–K / W–P / 1–8)",
    ),
    "键 {letter}": ("键 {letter}", "Key {letter}"),
    "鼓垫  ·  电脑键盘 A S D F G H J K / W E T Y U I O P / 1–8 触发  ·  鼠标点击也可以": (
        "鼓垫  ·  电脑键盘 A S D F G H J K / W E T Y U I O P / 1–8 触发  ·  鼠标点击也可以",
        "Drum Pads  ·  Keys A S D F G H J K / W E T Y U I O P / 1–8  ·  Or click with the mouse",
    ),
    "虚拟钢琴  ·  音色：{instrument}  ·  {lo} – {hi}  ·  电脑键盘 A W S E D F T G Y H U J K 弹奏  ·  Z / X 切换八度": (
        "虚拟钢琴  ·  音色：{instrument}  ·  {lo} – {hi}  ·  电脑键盘 A W S E D F T G Y H U J K 弹奏  ·  Z / X 切换八度",
        "Virtual Piano  ·  Instrument: {instrument}  ·  {lo} – {hi}  ·  Keys A W S E D F T G Y H U J K  ·  Z / X to change octave",
    ),
    # ---------- 歌词 ----------
    "还没有歌词 — 点上方「编辑歌词…」按音符顺序填词": (
        "还没有歌词 — 点上方「编辑歌词…」按音符顺序填词",
        "No lyrics yet — click “Edit Lyrics…” above to fill them in note order",
    ),
    "歌词": ("歌词", "Lyrics"),
    "按音符顺序填写歌词（空格分隔音节），背景和声用括号括起来，如 (ooh)；也可以在钢琴卷帘里右键音符打开": (
        "按音符顺序填写歌词（空格分隔音节），背景和声用括号括起来，如 (ooh)；也可以在钢琴卷帘里右键音符打开",
        "Fill in lyrics in note order (space-separated syllables); wrap backing vocals in parentheses, e.g. (ooh). You can also right-click a note in the piano roll",
    ),
    "「{name}」的歌词 · ": (
        "「{name}」的歌词 · ",
        "Lyrics from “{name}” · ",
    ),
    " · 和声 {count}": (" · 和声 {count}", " · {count} backing"),
    "叠加「{name}」：{tokens}": ("叠加「{name}」：{tokens}", "Layered “{name}”: {tokens}"),
    "  +{count} 层": ("  +{count} 层", "  +{count} more"),
    "歌词（每个音符一个音节，按时间顺序填写）": (
        "歌词（每个音符一个音节，按时间顺序填写）",
        "Lyrics (one syllable per note, in time order)",
    ),
    "翻译（每个小节一行，与上方歌词逐行对应）": (
        "翻译（每个小节一行，与上方歌词逐行对应）",
        "Translation (one line per bar, aligned with the lyrics above)",
    ),
    "雨水打在你的外套上\n抖落了寒意\n…": (
        "雨水打在你的外套上\n抖落了寒意\n…",
        "Rain on your coat\nshook off the cold\n…",
    ),
    "换成 Vocal 音色才会唱 · ": (
        "换成 Vocal 音色才会唱 · ",
        "Switch to Vocal to hear them · ",
    ),
    "第 {bar} 小节 · {source}{filled}/{total} 字": (
        "第 {bar} 小节 · {source}{filled}/{total} 字",
        "Bar {bar} · {source}{filled}/{total} words",
    ),
    "编辑歌词 — {name}": ("编辑歌词 — {name}", "Edit Lyrics — {name}"),
    "「{name}」共 {count} 个音符，每个音符唱一个音节（英文按音节拆开，如 Sum mer、yes ter day；日文按假名一拍一音填写，如 き み を お も う）。\n按音符先后顺序用空格或换行分隔填写；不足的音符只哼“啊”，多余的词会被忽略。\n只有人声类音色（内置的「人声 Vocal」「男声 Vocal」以及已安装的扩展人声音色）会按歌词演唱，其他音色忽略歌词。\n背景和声用括号括起来，如 (ooh) (ah)，会唱得更轻；同一小节叠放多个音符就是和声 / 复合人声。\n翻译每个小节一行，与上方歌词逐行对应；留空不显示。": (
        "「{name}」共 {count} 个音符，每个音符唱一个音节（英文按音节拆开，如 Sum mer、yes ter day；日文按假名一拍一音填写，如 き み を お も う）。\n按音符先后顺序用空格或换行分隔填写；不足的音符只哼“啊”，多余的词会被忽略。\n只有人声类音色（内置的「人声 Vocal」「男声 Vocal」以及已安装的扩展人声音色）会按歌词演唱，其他音色忽略歌词。\n背景和声用括号括起来，如 (ooh) (ah)，会唱得更轻；同一小节叠放多个音符就是和声 / 复合人声。\n翻译每个小节一行，与上方歌词逐行对应；留空不显示。",
        "“{name}” has {count} notes, and each note sings one syllable (split English words into syllables, e.g. Sum mer, yes ter day; for Japanese put one kana per note, e.g. き み を お も う).\nFill them in note order separated by spaces or newlines; notes without lyrics hum “ah” and extra words are ignored.\nOnly vocal instruments (built-in Vocal and Male Vocal, plus installed vocal extension instruments) sing the lyrics; other instruments ignore them.\nWrap backing vocals in parentheses, e.g. (ooh) (ah), to sing them softer; stack several notes in the same bar for harmony / compound vocals.\nWrite one translation line per bar, aligned line by line with the lyrics above; empty lines are not shown.",
    ),
    '每个小节一行：按音符顺序用空格分隔音节（英文按音节拆开，如 Sum mer、yes ter day；日文按假名一拍一音，如 き み を お も う），右侧填写该小节翻译，留空不显示。\n只有人声类音色（内置的「人声 Vocal」「男声 Vocal」以及已安装的扩展人声音色）会按歌词演唱；背景和声用括号括起来，如 (ooh) (ah)，会唱得更轻；同一小节叠放多个音符就是和声 / 复合人声。\n「音符」列显示已填 / 全部音节：黄色表示不足（未填的音符哼“啊”），红色表示超出（多余的词会被忽略）。点选行或点 ▶ 可从该小节试听；支持导入 / 导出 LRC 同步歌词。': (
        '每个小节一行：按音符顺序用空格分隔音节（英文按音节拆开，如 Sum mer、yes ter day；日文按假名一拍一音，如 き み を お も う），右侧填写该小节翻译，留空不显示。\n只有人声类音色（内置的「人声 Vocal」「男声 Vocal」以及已安装的扩展人声音色）会按歌词演唱；背景和声用括号括起来，如 (ooh) (ah)，会唱得更轻；同一小节叠放多个音符就是和声 / 复合人声。\n「音符」列显示已填 / 全部音节：黄色表示不足（未填的音符哼“啊”），红色表示超出（多余的词会被忽略）。点选行或点 ▶ 可从该小节试听；支持导入 / 导出 LRC 同步歌词。',
        'One row per bar: fill in syllables in note order separated by spaces (split English words into syllables, e.g. Sum mer, yes ter day; for Japanese put one kana per note, e.g. き み を お も う), and enter that bar’s translation on the right; leave it empty to hide.\nOnly vocal instruments (built-in Vocal and Male Vocal, plus installed vocal extension instruments) sing the lyrics; wrap backing vocals in parentheses, e.g. (ooh) (ah), to sing them softer; stack several notes in the same bar for harmony / compound vocals.\nThe Notes column shows filled / total syllables: amber means short (remaining notes hum “ah”), red means too many (extras are ignored when saving). Click a row or ▶ to audition from that bar; LRC synced lyrics can be imported / exported.',
    ),
    '「{name}」': (
        '「{name}」',
        '“{name}”',
    ),
    '{count} 个音符': (
        '{count} 个音符',
        '{count} notes',
    ),
    '{count} 小节': (
        '{count} 小节',
        '{count} bars',
    ),
    '全长 {length}': (
        '全长 {length}',
        'Length {length}',
    ),
    '导入 LRC…': (
        '导入 LRC…',
        'Import LRC…',
    ),
    '导出 LRC…': (
        '导出 LRC…',
        'Export LRC…',
    ),
    '从 LRC 文件导入逐小节歌词与翻译（支持 Enhanced LRC 逐字时间戳）': (
        '从 LRC 文件导入逐小节歌词与翻译（支持 Enhanced LRC 逐字时间戳）',
        'Import per-bar lyrics and translations from an LRC file (supports Enhanced LRC word timestamps)',
    ),
    '导出 Enhanced LRC 同步歌词：逐字时间戳 + 双语翻译行': (
        '导出 Enhanced LRC 同步歌词：逐字时间戳 + 双语翻译行',
        'Export Enhanced LRC synced lyrics: word timestamps + bilingual translation lines',
    ),
    '小节': (
        '小节',
        'Bar',
    ),
    '时间': (
        '时间',
        'Time',
    ),
    '音符': (
        '音符',
        'Notes',
    ),
    '翻译': (
        '翻译',
        'Translation',
    ),
    '试听': (
        '试听',
        'Play',
    ),
    '每音一个音节，用空格分隔': (
        '每音一个音节，用空格分隔',
        'One syllable per note, space-separated',
    ),
    '该小节翻译（可留空）': (
        '该小节翻译（可留空）',
        'Bar translation (optional)',
    ),
    '从本小节起点播放 / 暂停试听': (
        '从本小节起点播放 / 暂停试听',
        'Play from this bar / pause',
    ),
    '多 {extra} 个音节：保存时多余的会被忽略': (
        '多 {extra} 个音节：保存时多余的会被忽略',
        '{extra} extra syllable(s): extras are ignored when saving',
    ),
    '少 {missing} 个音节：缺少的音符只会哼“啊”': (
        '少 {missing} 个音节：缺少的音符只会哼“啊”',
        '{missing} syllable(s) short: unfilled notes hum “ah”',
    ),
    '已填满：{filled} / {total} 个音节': (
        '已填满：{filled} / {total} 个音节',
        'Filled: {filled} / {total} syllables',
    ),
    '第 {bar} 小节多 {extra} 个音节': (
        '第 {bar} 小节多 {extra} 个音节',
        'bar {bar}: {extra} extra syllable(s)',
    ),
    '第 {bar} 小节少 {missing} 个音节': (
        '第 {bar} 小节少 {missing} 个音节',
        'bar {bar}: {missing} syllable(s) short',
    ),
    ' 等 {count} 处': (
        ' 等 {count} 处',
        ' (and {count} more)',
    ),
    '⚠ {issues}（不足的音符哼“啊”，多余的会被忽略）': (
        '⚠ {issues}（不足的音符哼“啊”，多余的会被忽略）',
        '⚠ {issues} (unfilled notes hum “ah”; extras are ignored)',
    ),
    '✓ 全部对齐：{filled} / {total} 个音节已填词': (
        '✓ 全部对齐：{filled} / {total} 个音节已填词',
        '✓ All aligned: {filled} / {total} syllables filled',
    ),
    '有多余的音节': (
        '有多余的音节',
        'Extra syllables',
    ),
    '{bars} 填写的音节多于音符，保存时多余的会被忽略。仍要保存吗？': (
        '{bars} 填写的音节多于音符，保存时多余的会被忽略。仍要保存吗？',
        '{bars} contain more syllables than notes; extras will be ignored when saving. Save anyway?',
    ),
    '已导出 LRC：{name}': (
        '已导出 LRC：{name}',
        'Exported LRC: {name}',
    ),
    '导入 LRC 歌词': (
        '导入 LRC 歌词',
        'Import LRC Lyrics',
    ),
    '导出 LRC 歌词': (
        '导出 LRC 歌词',
        'Export LRC Lyrics',
    ),
    'LRC 歌词 (*.lrc);;所有文件 (*)': (
        'LRC 歌词 (*.lrc);;所有文件 (*)',
        'LRC Lyrics (*.lrc);;All Files (*)',
    ),
    'LRC 歌词 (*.lrc)': (
        'LRC 歌词 (*.lrc)',
        'LRC Lyrics (*.lrc)',
    ),
    '无法读取文件：{error}': (
        '无法读取文件：{error}',
        'Could not read file: {error}',
    ),
    '无法写入文件：{error}': (
        '无法写入文件：{error}',
        'Could not write file: {error}',
    ),
    '没有在文件中找到带时间码的歌词行': (
        '没有在文件中找到带时间码的歌词行',
        'No timed lyric lines were found in the file',
    ),
    '已从 LRC 导入 {count} 行歌词，请检查对齐后点「确定」保存': (
        '已从 LRC 导入 {count} 行歌词，请检查对齐后点「确定」保存',
        'Imported {count} lyric line(s) from LRC; check alignment, then click OK to save',
    ),
    # ---------- 对话框 ----------
    "工程设置": ("工程设置", "Project Settings"),
    " 小节": (" 小节", " bars"),
    "工程名称：": ("工程名称：", "Project name:"),
    "小节总数：": ("小节总数：", "Total bars:"),
    "循环起点（第）：": ("循环起点（第）：", "Loop start (bar):"),
    "循环终点（含）：": ("循环终点（含）：", "Loop end (inclusive):"),
    "导出范围": ("导出范围", "Export Range"),
    "循环已开启，请选择要导出的范围：": ("循环已开启，请选择要导出的范围：", "Loop is enabled. Choose what to export:"),
    "整首乐曲": ("整首乐曲", "Entire Song"),
    "仅循环区域（第 {start} – {end} 小节）": ("仅循环区域（第 {start} – {end} 小节）", "Loop Region Only (bars {start} – {end})"),
    # ---------- 工具栏 ----------
    "播放": ("播放", "Play"),
    "播放 / 暂停（空格）": ("播放 / 暂停（空格）", "Play / Pause (Space)"),
    "停止": ("停止", "Stop"),
    "停止并回到起点": ("停止并回到起点", "Stop and return to start"),
    "录音": ("录音", "Record"),
    "停止录音": ("停止录音", "Stop Recording"),
    "录音：播放并用虚拟键盘录入当前旋律轨（R）": (
        "录音：播放并用虚拟键盘录入当前旋律轨（R）",
        "Record: play and input notes into the current melody track with the virtual keyboard (R)",
    ),
    "结束录音（R）": ("结束录音（R）", "Stop recording (R)"),
    "循环": ("循环", "Loop"),
    "循环播放当前循环区间（L）；区间在「设置」中修改": (
        "循环播放当前循环区间（L）；区间在「设置」中修改",
        "Loop the current loop region (L); edit the region in Settings",
    ),
    "速度：每分钟拍数（40–240）": ("速度：每分钟拍数（40–240）", "Tempo: beats per minute (40–240)"),
    "拍号": ("拍号", "Time Signature"),
    "节拍器": ("节拍器", "Metronome"),
    "节拍器开关（M）：仅在播放时发声，不包含在导出文件中": (
        "节拍器开关（M）：仅在播放时发声，不包含在导出文件中",
        "Metronome (M): audible during playback only, not included in exports",
    ),
    "量化 1/16": ("量化 1/16", "Quantize 1/16"),
    "录音量化：开启时把录入的音符对齐到 1/16 音符网格": (
        "录音量化：开启时把录入的音符对齐到 1/16 音符网格",
        "Record quantize: snap recorded notes to the 1/16-note grid when on",
    ),
    "位置 1:1:1": ("位置 1:1:1", "Position 1:1:1"),
    "位置 {pos}": ("位置 {pos}", "Position {pos}"),
    "小节 : 拍 : 十六分音符": ("小节 : 拍 : 十六分音符", "Bar : Beat : Sixteenth"),
    "总音量": ("总音量", "Master"),
    "总音量 0–100%": ("总音量 0–100%", "Master volume 0–100%"),
    "导出 WAV": ("导出 WAV", "Export WAV"),
    "导出为 WAV 音频（⌘E）": ("导出为 WAV 音频（⌘E）", "Export as WAV audio (⌘E)"),
    "设置…": ("设置…", "Settings…"),
    "工程名称、小节总数、循环区间": ("工程名称、小节总数、循环区间", "Project name, total bars, loop region"),
    "所选音符的力度（1–127）：越大越响": ("所选音符的力度（1–127）：越大越响", "Velocity of selected notes (1–127): higher is louder"),
    "吸附": ("吸附", "Snap"),
    "网格吸附：新建 / 移动 / 调整长度时的最小步长": (
        "网格吸附：新建 / 移动 / 调整长度时的最小步长",
        "Grid snap: minimum step when creating / moving / resizing",
    ),
    "缩小时间轴（⌘-）": ("缩小时间轴（⌘-）", "Zoom out timeline (⌘-)"),
    "放大时间轴（⌘=）": ("放大时间轴（⌘=）", "Zoom in timeline (⌘=)"),
    "没有轨道。\n点击左侧「＋ 添加轨道」，新建旋律轨（钢琴卷帘）或鼓组轨（步进鼓机）。": (
        "没有轨道。\n点击左侧「＋ 添加轨道」，新建旋律轨（钢琴卷帘）或鼓组轨（步进鼓机）。",
        "No tracks.\nClick “+ Add Track” on the left to create a melody track (piano roll) or drum track (step sequencer).",
    ),
    # ---------- 菜单 ----------
    "文件": ("文件", "File"),
    "新建": ("新建", "New"),
    "打开…": ("打开…", "Open…"),
    "导入工程（合并轨道）…": ("导入工程（合并轨道）…", "Import Project (Merge Tracks)…"),
    "把另一个工程文件中的轨道导入到当前工程（当前工程为空时直接采用其全部内容）": (
        "把另一个工程文件中的轨道导入到当前工程（当前工程为空时直接采用其全部内容）",
        "Import tracks from another project file into the current project (adopts it entirely when the current project is empty)",
    ),
    "保存": ("保存", "Save"),
    "另存为…": ("另存为…", "Save As…"),
    "最近打开": ("最近打开", "Recent Files"),
    "退出": ("退出", "Quit"),
    "编辑": ("编辑", "Edit"),
    "撤销": ("撤销", "Undo"),
    "重做": ("重做", "Redo"),
    "删除选中音符": ("删除选中音符", "Delete Selected Notes"),
    "在钢琴卷帘中删除当前选中的音符（Delete / Backspace）": (
        "在钢琴卷帘中删除当前选中的音符（Delete / Backspace）",
        "Delete the selected notes in the piano roll (Delete / Backspace)",
    ),
    "全选音符": ("全选音符", "Select All Notes"),
    "复制": ("复制", "Copy"),
    "剪切": ("剪切", "Cut"),
    "粘贴到播放头": ("粘贴到播放头", "Paste at Playhead"),
    "创建副本": ("创建副本", "Duplicate"),
    "把选中的音符紧接在后面复制一份（⌘D）": (
        "把选中的音符紧接在后面复制一份（⌘D）",
        "Duplicate the selected notes right after themselves (⌘D)",
    ),
    "回到起点": ("回到起点", "Go to Start"),
    "添加旋律轨": ("添加旋律轨", "Add Melody Track"),
    "添加鼓组轨": ("添加鼓组轨", "Add Drum Track"),
    "重命名当前轨道…": ("重命名当前轨道…", "Rename Current Track…"),
    "按音符顺序填写人声音节歌词（人声 Vocal / 男声 Vocal 音色会按音节演唱）": (
        "按音符顺序填写人声音节歌词（人声 Vocal / 男声 Vocal 音色会按音节演唱）",
        "Fill in vocal syllable lyrics in note order (the Vocal and Male Vocal instruments sing them)",
    ),
    "复制当前轨道": ("复制当前轨道", "Duplicate Current Track"),
    "上移当前轨道": ("上移当前轨道", "Move Current Track Up"),
    "下移当前轨道": ("下移当前轨道", "Move Current Track Down"),
    "删除当前轨道": ("删除当前轨道", "Delete Current Track"),
    "视图": ("视图", "View"),
    "放大时间轴": ("放大时间轴", "Zoom In Timeline"),
    "缩小时间轴": ("缩小时间轴", "Zoom Out Timeline"),
    "显示力度条": ("显示力度条", "Show Velocity Lane"),
    "在钢琴卷帘底部显示力度条": ("在钢琴卷帘底部显示力度条", "Show the velocity lane at the bottom of the piano roll"),
    "主题": ("主题", "Theme"),
    "跟随系统": ("跟随系统", "Follow System"),
    "浅色": ("浅色", "Light"),
    "深色": ("深色", "Dark"),
    "语言": ("语言", "Language"),
    "帮助": ("帮助", "Help"),
    "快捷键速查": ("快捷键速查", "Keyboard Shortcuts"),
    "关于 {app}": ("关于 {app}", "About {app}"),
    # ---------- 状态 / 提示 ----------
    "就绪 · 空格播放/暂停 · 点击钢琴卷帘添加音符 · 电脑键盘弹奏虚拟钢琴": (
        "就绪 · 空格播放/暂停 · 点击钢琴卷帘添加音符 · 电脑键盘弹奏虚拟钢琴",
        "Ready · Space to play/pause · Click the piano roll to add notes · Play the virtual piano with your keyboard",
    ),
    "音频输出不可用（静音模式）——仍可编辑、保存与导出 WAV": (
        "音频输出不可用（静音模式）——仍可编辑、保存与导出 WAV",
        "Audio output unavailable (silent mode) — you can still edit, save and export WAV",
    ),
    "主题：{label}（当前{current}）": ("主题：{label}（当前{current}）", "Theme: {label} ({current})"),
    "力度条：显示": ("力度条：显示", "Velocity lane: shown"),
    "力度条：隐藏": ("力度条：隐藏", "Velocity lane: hidden"),
    "（暂无记录）": ("（暂无记录）", "(No recent files)"),
    "清除最近打开记录": ("清除最近打开记录", "Clear Recent Files"),
    "已清除最近打开记录": ("已清除最近打开记录", "Recent files cleared"),
    "打开失败": ("打开失败", "Open Failed"),
    "恢复未保存的工程": ("恢复未保存的工程", "Recover Unsaved Project"),
    "检测到上次未保存的工程「{title}」{when}。\n是否恢复？": (
        "检测到上次未保存的工程「{title}」{when}。\n是否恢复？",
        "We found an unsaved project “{title}”{when}. Recover it?",
    ),
    "（{time} 自动保存）": ("（{time} 自动保存）", " (auto-saved {time})"),
    "已恢复上次未保存的工程「{title}」": (
        "已恢复上次未保存的工程「{title}」",
        "Recovered unsaved project “{title}”",
    ),
    "没有轨道": ("没有轨道", "No Tracks"),
    "鼓组轨 · {name}   单击/拖动添加或删除鼓点，右键小节可复制本小节到其他小节，Esc 取消": (
        "鼓组轨 · {name}   单击/拖动添加或删除鼓点，右键小节可复制本小节到其他小节，Esc 取消",
        "Drum Track · {name}   Click/drag to add or remove hits, right-click a bar to copy it, Esc to cancel",
    ),
    "旋律轨 · {name}   单击空白新建音符，拖动移动，Shift+拖动框选，Delete 删除": (
        "旋律轨 · {name}   单击空白新建音符，拖动移动，Shift+拖动框选，Delete 删除",
        "Melody Track · {name}   Click empty space to add a note, drag to move, Shift+drag to marquee, Delete to remove",
    ),
    "最多只能有 {count} 条轨道": ("最多只能有 {count} 条轨道", "You can have at most {count} tracks"),
    "已添加轨道「{name}」": ("已添加轨道「{name}」", "Added track “{name}”"),
    "重命名轨道": ("重命名轨道", "Rename Track"),
    "轨道名称：": ("轨道名称：", "Track name:"),
    "至少保留一条轨道，无法删除": ("至少保留一条轨道，无法删除", "At least one track must remain"),
    "已删除轨道「{name}」（可撤销）": ("已删除轨道「{name}」（可撤销）", "Deleted track “{name}” (undoable)"),
    " (副本)": (" (副本)", " (Copy)"),
    " (副本 {n})": (" (副本 {n})", " (Copy {n})"),
    "已复制轨道「{src}」→「{copy}」": ("已复制轨道「{src}」→「{copy}」", "Duplicated track “{src}” → “{copy}”"),
    "轨道「{name}」已上移": ("轨道「{name}」已上移", "Track “{name}” moved up"),
    "轨道「{name}」已下移": ("轨道「{name}」已下移", "Track “{name}” moved down"),
    "没有可撤销的操作": ("没有可撤销的操作", "Nothing to undo"),
    "已撤销": ("已撤销", "Undone"),
    "没有可重做的操作": ("没有可重做的操作", "Nothing to redo"),
    "已重做": ("已重做", "Redone"),
    "请先选中一条旋律轨，再编辑歌词": ("请先选中一条旋律轨，再编辑歌词", "Select a melody track before editing lyrics"),
    "当前轨道还没有音符：先在钢琴卷帘里写好旋律，再来填歌词": (
        "当前轨道还没有音符：先在钢琴卷帘里写好旋律，再来填歌词",
        "This track has no notes yet: write a melody in the piano roll first",
    ),
    "歌词已更新：{filled} / {total} 个音符有歌词": (
        "歌词已更新：{filled} / {total} 个音符有歌词",
        "Lyrics updated: {filled} / {total} notes have lyrics",
    ),
    "已全选 {count} 个音符": ("已全选 {count} 个音符", "Selected {count} notes"),
    "已复制 {count} 个音符": ("已复制 {count} 个音符", "Copied {count} notes"),
    "已剪切 {count} 个音符": ("已剪切 {count} 个音符", "Cut {count} notes"),
    "剪贴板为空：先选中音符并复制（⌘C）": (
        "剪贴板为空：先选中音符并复制（⌘C）",
        "Clipboard is empty: select notes and copy first (⌘C)",
    ),
    "已粘贴 {count} 个音符（位置 {pos}）": ("已粘贴 {count} 个音符（位置 {pos}）", "Pasted {count} notes (at {pos})"),
    "粘贴位置超出乐曲长度，无法粘贴": ("粘贴位置超出乐曲长度，无法粘贴", "Paste position is beyond the end of the song"),
    "已创建副本（{count} 个音符）": ("已创建副本（{count} 个音符）", "Duplicated {count} notes"),
    "所选音符之后没有足够空间创建副本": (
        "所选音符之后没有足够空间创建副本",
        "Not enough room after the selected notes to duplicate",
    ),
    "吸附网格：{value}": ("吸附网格：{value}", "Snap grid: {value}"),
    "循环播放：第 {start}–{end} 小节（在「设置」中修改区间）": (
        "循环播放：第 {start}–{end} 小节（在「设置」中修改区间）",
        "Looping bars {start}–{end} (edit the region in Settings)",
    ),
    "循环播放：关": ("循环播放：关", "Loop: off"),
    "节拍器：开（仅播放时发声，不会录入导出文件）": (
        "节拍器：开（仅播放时发声，不会录入导出文件）",
        "Metronome: on (playback only, not in exports)",
    ),
    "节拍器：关": ("节拍器：关", "Metronome: off"),
    "工程设置已更新：{bars} 小节，循环 第 {start}–{end} 小节": (
        "工程设置已更新：{bars} 小节，循环 第 {start}–{end} 小节",
        "Project settings updated: {bars} bars, loop bars {start}–{end}",
    ),
    "暂停": ("暂停", "Pause"),
    "暂停（空格）": ("暂停（空格）", "Pause (Space)"),
    "播放（空格）": ("播放（空格）", "Play (Space)"),
    "录音结束：录入 {count} 个音符，已回到循环起点": (
        "录音结束：录入 {count} 个音符，已回到循环起点",
        "Recording finished: {count} notes captured, back to loop start",
    ),
    "播放结束": ("播放结束", "Playback finished"),
    "录音 {n}": ("录音 {n}", "Recording {n}"),
    "录音量化：开（对齐到 1/16 音符网格）": (
        "录音量化：开（对齐到 1/16 音符网格）",
        "Record quantize: on (snap to 1/16-note grid)",
    ),
    "录音量化：关（保留原始时值）": ("录音量化：关（保留原始时值）", "Record quantize: off (keep raw timing)"),
    "没有轨道，无法录音": ("没有轨道，无法录音", "No tracks — cannot record"),
    "最多只能有 {count} 条轨道，无法新建录音轨": (
        "最多只能有 {count} 条轨道，无法新建录音轨",
        "You can have at most {count} tracks — cannot add a recording track",
    ),
    "录音中（{name}）… 用虚拟钢琴弹奏，再按 R 或空格结束": (
        "录音中（{name}）… 用虚拟钢琴弹奏，再按 R 或空格结束",
        "Recording ({name})… Play the virtual piano, then press R or Space to stop",
    ),
    "（已量化到 1/16）": ("（已量化到 1/16）", " (quantized to 1/16)"),
    "录音结束：录入 {count} 个音符{extra}": (
        "录音结束：录入 {count} 个音符{extra}",
        "Recording finished: {count} notes captured{extra}",
    ),
    "录音结束：未录入音符（新建的录音轨已保留）": (
        "录音结束：未录入音符（新建的录音轨已保留）",
        "Recording finished: no notes captured (the new recording track was kept)",
    ),
    "录音结束": ("录音结束", "Recording finished"),
    "八度已切换：从 {note} 起": ("八度已切换：从 {note} 起", "Octave changed: starting from {note}"),
    "未保存的更改": ("未保存的更改", "Unsaved Changes"),
    "「{title}」有未保存的更改，是否保存？": ("「{title}」有未保存的更改，是否保存？", "“{title}” has unsaved changes. Save them?"),
    "已新建工程": ("已新建工程", "New project created"),
    "打开工程": ("打开工程", "Open Project"),
    "FarisMC 工程 (*.fmc);;所有文件 (*)": ("FarisMC 工程 (*.fmc);;所有文件 (*)", "FarisMC Project (*.fmc);;All Files (*)"),
    "FarisMC 工程 (*.fmc)": ("FarisMC 工程 (*.fmc)", "FarisMC Project (*.fmc)"),
    "打开工程失败": ("打开工程失败", "Failed to Open Project"),
    "无法打开文件：{error}": ("无法打开文件：{error}", "Cannot open file: {error}"),
    "已打开 {name}": ("已打开 {name}", "Opened {name}"),
    "导入工程": ("导入工程", "Import Project"),
    "导入工程失败": ("导入工程失败", "Failed to Import Project"),
    "无法导入文件：{error}": ("无法导入文件：{error}", "Cannot import file: {error}"),
    "已将「{name}」导入当前工程": ("已将「{name}」导入当前工程", "Imported “{name}” into the current project"),
    "导入失败": ("导入失败", "Import Failed"),
    "当前工程已有 {count} 条轨道（上限），无法继续导入。": (
        "当前工程已有 {count} 条轨道（上限），无法继续导入。",
        "The current project already has {count} tracks (the maximum), cannot import more.",
    ),
    "（速度/拍号沿用当前工程）": ("（速度/拍号沿用当前工程）", " (tempo/time signature kept from the current project)"),
    "已导入 {count} 条轨道（上限 {limit} 条，其余 {skipped} 条未导入）{note}": (
        "已导入 {count} 条轨道（上限 {limit} 条，其余 {skipped} 条未导入）{note}",
        "Imported {count} tracks ({limit} is the maximum; {skipped} skipped){note}",
    ),
    "已将「{name}」的 {count} 条轨道导入当前工程{note}": (
        "已将「{name}」的 {count} 条轨道导入当前工程{note}",
        "Imported {count} tracks from “{name}” into the current project{note}",
    ),
    "另存为": ("另存为", "Save As"),
    "保存失败": ("保存失败", "Save Failed"),
    "无法保存工程：{error}": ("无法保存工程：{error}", "Cannot save project: {error}"),
    "已保存到 {name}": ("已保存到 {name}", "Saved to {name}"),
    "WAV 音频 (*.wav)": ("WAV 音频 (*.wav)", "WAV Audio (*.wav)"),
    "导出完成": ("导出完成", "Export Complete"),
    "已导出到：\n{path}\n\n时长 {duration:.2f} 秒（44.1 kHz · 16-bit · 立体声 WAV）": (
        "已导出到：\n{path}\n\n时长 {duration:.2f} 秒（44.1 kHz · 16-bit · 立体声 WAV）",
        "Exported to:\n{path}\n\nDuration {duration:.2f} s (44.1 kHz · 16-bit · stereo WAV)",
    ),
    "导出失败": ("导出失败", "Export Failed"),
    "无法导出 WAV：{error}": ("无法导出 WAV：{error}", "Cannot export WAV: {error}"),
    "已导出 {name}（{duration:.2f} 秒）": ("已导出 {name}（{duration:.2f} 秒）", "Exported {name} ({duration:.2f} s)"),
    "步进鼓机不支持缩放时间轴": ("步进鼓机不支持缩放时间轴", "The step sequencer does not support timeline zooming"),
    # ---------- MIDI ----------
    "导出 MIDI…": ("导出 MIDI…", "Export MIDI…"),
    "导出为 MIDI 文件（每轨一个通道，可在其他音乐软件打开）": (
        "导出为 MIDI 文件（每轨一个通道，可在其他音乐软件打开）",
        "Export as a MIDI file (one channel per track, opens in other music software)",
    ),
    "导入 MIDI…": ("导入 MIDI…", "Import MIDI…"),
    "导入 MIDI 文件（.mid）为轨道": ("导入 MIDI 文件（.mid）为轨道", "Import a MIDI file (.mid) as tracks"),
    "MIDI 文件 (*.mid *.midi)": ("MIDI 文件 (*.mid *.midi)", "MIDI File (*.mid *.midi)"),
    "导出 MIDI": ("导出 MIDI", "Export MIDI"),
    "导入 MIDI": ("导入 MIDI", "Import MIDI"),
    "导出 MIDI 失败": ("导出 MIDI 失败", "MIDI Export Failed"),
    "MIDI 导出完成": ("MIDI 导出完成", "MIDI Export Complete"),
    "已导出 MIDI：{name}（{tracks} 条轨道）": (
        "已导出 MIDI：{name}（{tracks} 条轨道）",
        "Exported MIDI: {name} ({tracks} tracks)",
    ),
    "无法导出 MIDI：{error}": ("无法导出 MIDI：{error}", "Cannot export MIDI: {error}"),
    "已导出到：\n{path}\n\n格式：{fmt} · {tracks} 条轨道 · 每轨一个通道 · 分辨率 {ppq} PPQ": (
        "已导出到：\n{path}\n\n格式：{fmt} · {tracks} 条轨道 · 每轨一个通道 · 分辨率 {ppq} PPQ",
        "Exported to:\n{path}\n\nFormat: {fmt} · {tracks} tracks · one channel per track · {ppq} PPQ",
    ),
    "已导入 MIDI：{name}（{count} 条轨道）": (
        "已导入 MIDI：{name}（{count} 条轨道）",
        "Imported MIDI: {name} ({count} tracks)",
    ),
    "导入 MIDI 失败": ("导入 MIDI 失败", "MIDI Import Failed"),
    "无法读取 MIDI：{error}": ("无法读取 MIDI：{error}", "Cannot read MIDI: {error}"),
    "MIDI 文件无效：{error}": ("MIDI 文件无效：{error}", "Invalid MIDI file: {error}"),
    "（超出音域或未识别的音符已忽略：{count} 个）": (
        "（超出音域或未识别的音符已忽略：{count} 个）",
        " ({count} out-of-range or unknown notes ignored)",
    ),
    "MIDI 输入": ("MIDI 输入", "MIDI Input"),
    "MIDI 输入不可用": ("MIDI 输入不可用", "MIDI input unavailable"),
    "刷新 MIDI 设备": ("刷新 MIDI 设备", "Refresh MIDI Devices"),
    "启用外接 MIDI 输入": ("启用外接 MIDI 输入", "Enable External MIDI Input"),
    "未检测到 MIDI 输入设备": ("未检测到 MIDI 输入设备", "No MIDI input devices detected"),
    "外接 MIDI 设备：{names}": ("外接 MIDI 设备：{names}", "External MIDI devices: {names}"),
    "MIDI 输入：开（外接 MIDI 键盘可弹奏与录音）": (
        "MIDI 输入：开（外接 MIDI 键盘可弹奏与录音）",
        "MIDI input: on (external MIDI keyboards can play and record)",
    ),
    "MIDI 输入：关": ("MIDI 输入：关", "MIDI input: off"),
    "已连接 MIDI 输入：{names}": ("已连接 MIDI 输入：{names}", "MIDI input connected: {names}"),
    "已刷新 MIDI 设备：{names}": ("已刷新 MIDI 设备：{names}", "MIDI devices refreshed: {names}"),
    "界面语言已切换为：{language}": ("界面语言已切换为：{language}", "UI language switched to: {language}"),
    # ---------- MIDI 导出 / 导入错误提示 ----------
    "工程中没有轨道，无法导出 MIDI": ("工程中没有轨道，无法导出 MIDI", "No tracks in the project — cannot export MIDI"),
    "不是有效的 MIDI 文件（缺少 MThd 文件头）": (
        "不是有效的 MIDI 文件（缺少 MThd 文件头）",
        "Not a valid MIDI file (missing MThd header)",
    ),
    "MIDI 文件头不完整": ("MIDI 文件头不完整", "Incomplete MIDI header"),
    "不支持的 MIDI 格式（format {fmt}）": ("不支持的 MIDI 格式（format {fmt}）", "Unsupported MIDI format (format {fmt})"),
    "不支持 SMPTE 时间码格式的 MIDI 文件": (
        "不支持 SMPTE 时间码格式的 MIDI 文件",
        "SMPTE time-code MIDI files are not supported",
    ),
    "MIDI 分辨率无效": ("MIDI 分辨率无效", "Invalid MIDI division"),
    "MIDI 数据无效（类型错误）": ("MIDI 数据无效（类型错误）", "Invalid MIDI data (wrong type)"),
    "MIDI 数据无效（缺少状态字节）": ("MIDI 数据无效（缺少状态字节）", "Invalid MIDI data (missing status byte)"),
    "MIDI 数据无效（VLQ 过长）": ("MIDI 数据无效（VLQ 过长）", "Invalid MIDI data (VLQ too long)"),
    "MIDI 数据不完整（VLQ 超出范围）": ("MIDI 数据不完整（VLQ 超出范围）", "Incomplete MIDI data (VLQ out of range)"),
    "MIDI 数据不完整（Meta 事件被截断）": ("MIDI 数据不完整（Meta 事件被截断）", "Incomplete MIDI data (truncated meta event)"),
    "MIDI 数据不完整（SysEx 事件被截断）": ("MIDI 数据不完整（SysEx 事件被截断）", "Incomplete MIDI data (truncated SysEx event)"),
    "MIDI 数据不完整（通道消息被截断）": ("MIDI 数据不完整（通道消息被截断）", "Incomplete MIDI data (truncated channel message)"),
    "MIDI 轨道数据不完整": ("MIDI 轨道数据不完整", "Incomplete MIDI track data"),
    "MIDI 文件中没有轨道": ("MIDI 文件中没有轨道", "The MIDI file has no tracks"),
    "MIDI 文件中没有可导入的音符": ("MIDI 文件中没有可导入的音符", "The MIDI file has no importable notes"),
    # ---------- 混音台 / 均衡 / 压缩 ----------
    "混音台": ("混音台", "Mixer"),
    "混音台：均衡、压缩、声像与推子": ("混音台：均衡、压缩、声像与推子", "Mixer: EQ, compressor, pan and faders"),
    "混音台 · {count} 条轨道": ("混音台 · {count} 条轨道", "Mixer · {count} tracks"),
    "混音通道（均衡 / 压缩）…": ("混音通道（均衡 / 压缩）…", "Channel (EQ / Compressor)…"),
    "编辑当前轨道的均衡与压缩器参数": (
        "编辑当前轨道的均衡与压缩器参数",
        "Edit EQ and compressor settings for the current track",
    ),
    "混音通道 — {name}": ("混音通道 — {name}", "Channel — {name}"),
    "点击通道条选中轨道 · 双击打开均衡与压缩设置": (
        "点击通道条选中轨道 · 双击打开均衡与压缩设置",
        "Click a strip to select its track · Double-click to edit EQ and compressor",
    ),
    "主输出": ("主输出", "Master"),
    "限幅": ("限幅", "Limit"),
        "主输出限幅器：超出 -1.9 dBFS 的峰值平滑压缩，不超过 0 dBFS": (
        "主输出限幅器：超出 -1.9 dBFS 的峰值平滑压缩，不超过 0 dBFS",
        "Master limiter: smoothly compresses peaks above -1.9 dBFS so output stays below 0 dBFS",
    ),
    "主输出限幅器：开": ("主输出限幅器：开", "Master limiter: on"),
    "主输出限幅器：关": ("主输出限幅器：关", "Master limiter: off"),
    "主音量推子 0–100%（与工具栏总音量同步）": (
        "主音量推子 0–100%（与工具栏总音量同步）",
        "Master fader 0–100% (synced with the toolbar master volume)",
    ),
    "通道声像：左 -100 ～ 居中 0 ～ 右 +100": (
        "通道声像：左 -100 ～ 居中 0 ～ 右 +100",
        "Channel pan: left -100 ~ center 0 ~ right +100",
    ),
    "通道音量推子 0–100%": ("通道音量推子 0–100%", "Channel volume fader 0–100%"),
    "三段均衡：低架 / 中频峰值 / 高架（开关）": (
        "三段均衡：低架 / 中频峰值 / 高架（开关）",
        "Three-band EQ: low shelf / mid peak / high shelf (toggle)",
    ),
    "压缩器开关（阈值 / 压缩比 / 启动 / 释放）": (
        "压缩器开关（阈值 / 压缩比 / 启动 / 释放）",
        "Compressor toggle (threshold / ratio / attack / release)",
    ),
    "双击或点击此处打开均衡与压缩设置": (
        "双击或点击此处打开均衡与压缩设置",
        "Double-click or click here to edit EQ and compressor",
    ),
    "已更新「{name}」的均衡 / 压缩设置": (
        "已更新「{name}」的均衡 / 压缩设置",
        "Updated EQ / compressor settings for “{name}”",
    ),
    "均衡（EQ）": ("均衡（EQ）", "Equalizer (EQ)"),
    "启用均衡（EQ）": ("启用均衡（EQ）", "Enable EQ"),
    "压缩器": ("压缩器", "Compressor"),
    "启用压缩器": ("启用压缩器", "Enable compressor"),
    "重置": ("重置", "Reset"),
    "重置均衡与压缩参数": ("重置均衡与压缩参数", "Reset EQ and compressor settings"),
    "低架增益（dB）": ("低架增益（dB）", "Low shelf gain (dB)"),
    "低架频率（Hz）": ("低架频率（Hz）", "Low shelf frequency (Hz)"),
    "中频增益（dB）": ("中频增益（dB）", "Mid gain (dB)"),
    "中频频率（Hz）": ("中频频率（Hz）", "Mid frequency (Hz)"),
    "中频 Q 值": ("中频 Q 值", "Mid Q"),
    "高架增益（dB）": ("高架增益（dB）", "High shelf gain (dB)"),
    "高架频率（Hz）": ("高架频率（Hz）", "High shelf frequency (Hz)"),
    "阈值（dB）": ("阈值（dB）", "Threshold (dB)"),
    "压缩比": ("压缩比", "Ratio"),
    "启动时间（ms）": ("启动时间（ms）", "Attack (ms)"),
    "释放时间（ms）": ("释放时间（ms）", "Release (ms)"),
    "补偿增益（dB）": ("补偿增益（dB）", "Makeup gain (dB)"),
    # ---------- v0.6 总线 / 发送 / 自动化 / 侧链 / 电平表 / 预设 ----------
    "自动化": ("自动化", "Automation"),
    "自动化曲线：让音量、声像、EQ 增益、压缩阈值、效果干湿与主音量随时间变化": (
        "自动化曲线：让音量、声像、EQ 增益、压缩阈值、效果干湿与主音量随时间变化",
        "Automation curves: let volume, pan, EQ gains, compressor threshold, effect mix and master volume change over time",
    ),
    "自动化 · {name}": ("自动化 · {name}", "Automation · {name}"),
    "自动化曲线": ("自动化曲线", "Automation curve"),
    "参数": ("参数", "Parameter"),
    "插值": ("插值", "Interpolation"),
    "线性": ("线性", "Linear"),
    "保持": ("保持", "Hold"),
    "主音量": ("主音量", "Master volume"),
    "主音量（工程）": ("主音量（工程）", "Master volume (project)"),
    "参数自动化：单击空白添加节点 · 拖动移动 · 右键 / 双击删除 · Delete 删除选中 · 吸附到网格": (
        "参数自动化：单击空白添加节点 · 拖动移动 · 右键 / 双击删除 · Delete 删除选中 · 吸附到网格",
        "Parameter automation: click empty space to add a point · drag to move · right-click / double-click to delete · Delete removes selection · snaps to grid",
    ),
    "低架增益": ("低架增益", "Low shelf gain"),
    "中频增益": ("中频增益", "Mid gain"),
    "高架增益": ("高架增益", "High shelf gain"),
    "压缩阈值": ("压缩阈值", "Compressor threshold"),
    "效果干湿": ("效果干湿", "Effect mix"),
    "效果干湿（0 = 纯干声，100 = 默认湿度）": (
        "效果干湿（0 = 纯干声，100 = 默认湿度）",
        "Effect mix (0 = dry only, 100 = default wet)",
    ),
    "无吸附": ("无吸附", "No snap"),
    "总线": ("总线", "Bus"),
    "总线 {n}": ("总线 {n}", "Bus {n}"),
    "添加总线轨（Bus）": ("添加总线轨（Bus）", "Add Bus Track"),
    "新建一条总线（Bus）轨，最多 8 条；把轨道路由到总线上统一控制音量、声像、EQ、压缩与效果": (
        "新建一条总线（Bus）轨，最多 8 条；把轨道路由到总线上统一控制音量、声像、EQ、压缩与效果",
        "Create a bus track (up to 8); route tracks into it to control volume, pan, EQ, compressor and effect together",
    ),
    "＋ 总线": ("＋ 总线", "＋ Bus"),
    "最多只能有 {count} 条总线": ("最多只能有 {count} 条总线", "At most {count} buses allowed"),
    "已添加总线「{name}」": ("已添加总线「{name}」", "Added bus “{name}”"),
    "已删除总线「{name}」，其下 {count} 条轨道已回到主输出（可撤销）": (
        "已删除总线「{name}」，其下 {count} 条轨道已回到主输出（可撤销）",
        "Deleted bus “{name}”; {count} tracks returned to master (undoable)",
    ),
    "已更新总线「{name}」的均衡 / 压缩设置": (
        "已更新总线「{name}」的均衡 / 压缩设置",
        "Updated EQ / compressor settings for bus “{name}”",
    ),
    "删除总线（其下轨道回到主输出）": ("删除总线（其下轨道回到主输出）", "Delete bus (its tracks return to master)"),
    "路由到总线（Bus）：主输出或某条总线": ("路由到总线（Bus）：主输出或某条总线", "Bus routing: master output or a bus"),
    "返回轨": ("返回轨", "Return"),
    "返回 · 混响": ("返回 · 混响", "Return · Reverb"),
    "返回 · 延迟": ("返回 · 延迟", "Return · Delay"),
    "返回轨电平：只输出发送信号经混响 / 延迟处理后的湿声": (
        "返回轨电平：只输出发送信号经混响 / 延迟处理后的湿声",
        "Return level: outputs only the wet signal of sends through reverb / delay",
    ),
    "发送": ("发送", "Send"),
    "发送到返回轨「{name}」：−∞–0 dB（100 = 0 dB）": (
        "发送到返回轨「{name}」：−∞–0 dB（100 = 0 dB）",
        "Send to return “{name}”: −∞–0 dB (100 = 0 dB)",
    ),
    "推子前": ("推子前", "Pre"),
    "推子后": ("推子后", "Post"),
    "发送取自推子前（Pre）还是推子后（Post）": (
        "发送取自推子前（Pre）还是推子后（Post）",
        "Send taken before (Pre) or after (Post) the fader",
    ),
    "复位该轨道的全部混音参数": ("复位该轨道的全部混音参数", "Reset all mix settings for this track"),
    "复位当前轨道混音参数": ("复位当前轨道混音参数", "Reset Track Mix Settings"),
    "把当前轨道的音量、声像、效果、发送、均衡、压缩与自动化恢复为默认值": (
        "把当前轨道的音量、声像、效果、发送、均衡、压缩与自动化恢复为默认值",
        "Restore the current track's volume, pan, effect, sends, EQ, compressor and automation to defaults",
    ),
    "已复位「{name}」的混音参数（可撤销）": (
        "已复位「{name}」的混音参数（可撤销）",
        "Reset mix settings for “{name}” (undoable)",
    ),
    "通道电平表：峰值 / RMS，削波保持 3 秒": (
        "通道电平表：峰值 / RMS，削波保持 3 秒",
        "Channel meter: peak / RMS, clip held for 3 seconds",
    ),
    "主输出电平表：峰值 / RMS，削波保持 3 秒": (
        "主输出电平表：峰值 / RMS，削波保持 3 秒",
        "Master meter: peak / RMS, clip held for 3 seconds",
    ),
    "预设": ("预设", "Preset"),
    "选择预设…": ("选择预设…", "Choose preset…"),
    "平直": ("平直", "Flat"),
    "人声": ("人声", "Vocal"),
    "均衡预设：平直 / 人声 / 鼓组 / 贝斯 / 钢琴": (
        "均衡预设：平直 / 人声 / 鼓组 / 贝斯 / 钢琴",
        "EQ presets: Flat / Vocal / Drums / Bass / Piano",
    ),
    "压缩预设：平直 / 人声 / 鼓组 / 贝斯 / 钢琴": (
        "压缩预设：平直 / 人声 / 鼓组 / 贝斯 / 钢琴",
        "Compressor presets: Flat / Vocal / Drums / Bass / Piano",
    ),
    "侧链源": ("侧链源", "Sidechain source"),
    "无（自身）": ("无（自身）", "None (self)"),
    "侧链压缩：用所选轨道的信号驱动压缩器，侧链信号本身不进入输出": (
        "侧链压缩：用所选轨道的信号驱动压缩器，侧链信号本身不进入输出",
        "Sidechain compression: the selected track drives the compressor; its signal is not added to the output",
    ),
    "侧链高通（Hz，0 = 关闭）": ("侧链高通（Hz，0 = 关闭）", "Sidechain HPF (Hz, 0 = off)"),
    "侧链高通滤波：0 = 关闭，开启后 80–300 Hz；只影响检测，不改变输出": (
        "侧链高通滤波：0 = 关闭，开启后 80–300 Hz；只影响检测，不改变输出",
        "Sidechain high-pass filter: 0 = off, otherwise 80–300 Hz; affects detection only, not the output",
    ),
    # ---------- 人声后台渲染 ----------
    "正在后台渲染人声：{name}… 可继续编辑，完成后自动更新播放缓冲": (
        "正在后台渲染人声：{name}… 可继续编辑，完成后自动更新播放缓冲",
        "Rendering vocals in the background: {name}… you can keep editing; playback buffer updates when done",
    ),
    "人声渲染完成：{name}": ("人声渲染完成：{name}", "Vocals rendered: {name}"),
    "后台渲染人声：{name}…": ("后台渲染人声：{name}…", "Rendering vocals: {name}…"),
    "正在渲染人声，完成后自动播放…": (
        "正在渲染人声，完成后自动播放…",
        "Rendering vocals… playback starts automatically when ready",
    ),
    "已取消自动播放": ("已取消自动播放", "Auto-play cancelled"),
    "后台渲染失败：{error}": ("后台渲染失败：{error}", "Background render failed: {error}"),
    # ---------- 快捷键 / 关于 ----------
    SHORTCUTS_HELP_TEXT: (SHORTCUTS_HELP_TEXT, _SHORTCUTS_HELP_EN),
    ABOUT_TEXT: (ABOUT_TEXT, _ABOUT_EN),
    "自定义": ("自定义", "Custom"),
    "双击片段跳转编辑 · 拖动片段移动（按住 Option 复制）· 拖动边缘裁剪 · 拖动小节刻度选择范围": ("双击片段跳转编辑 · 拖动片段移动（按住 Option 复制）· 拖动边缘裁剪 · 拖动小节刻度选择范围", "Double-click a clip to edit · drag clips to move (hold Option to copy) · drag edges to trim · drag the bar ruler to select a range"),
    "小节 · {count} 条轨道": ("小节 · {count} 条轨道", "Bars · {count} tracks"),
    "片段 {n}": ("片段 {n}", "Clip {n}"),
    "修改颜色": ("修改颜色", "Change color"),
    "循环重复…": ("循环重复…", "Loop repeat…"),
    "取消循环": ("取消循环", "Remove loop"),
    "复制片段": ("复制片段", "Duplicate clip"),
    "删除片段": ("删除片段", "Delete clip"),
    "跳转到编辑位置": ("跳转到编辑位置", "Jump to edit view"),
    "编排视图": ("编排视图", "Arrangement"),
    "添加段落…": ("添加段落…", "Add section…"),
    "标记窗口…": ("标记窗口…", "Markers…"),
    "速度与拍号…": ("速度与拍号…", "Tempo & meter…"),
    "在指定小节添加段落标记（主歌 / 副歌 / 桥段 / 间奏 / 尾奏 / 自定义）": ("在指定小节添加段落标记（主歌 / 副歌 / 桥段 / 间奏 / 尾奏 / 自定义）", "Add a section marker at a bar (verse / chorus / bridge / interlude / outro / custom)"),
    "打开标记窗口：跳转、重命名、排序、删除段落，或导出带标记的 MIDI": ("打开标记窗口：跳转、重命名、排序、删除段落，或导出带标记的 MIDI", "Open the markers window: jump, rename, reorder, delete sections, or export MIDI with markers"),
    "编辑多点速度变化与拍号变化": ("编辑多点速度变化与拍号变化", "Edit multi-point tempo changes and time-signature changes"),
    "留空则使用段落类型名称": ("留空则使用段落类型名称", "Leave blank to use the section type name"),
    "起始小节": ("起始小节", "Start bar"),
    "段落类型": ("段落类型", "Section type"),
    "名称": ("名称", "Name"),
    "速度与拍号映射": ("速度与拍号映射", "Tempo & time-signature map"),
    "速度映射（40–240 BPM，最多 8 个节点）": ("速度映射（40–240 BPM，最多 8 个节点）", "Tempo map (40–240 BPM, up to 8 nodes)"),
    "添加速度节点": ("添加速度节点", "Add tempo node"),
    "删除速度节点": ("删除速度节点", "Remove tempo node"),
    "拍号映射（按小节，最多 8 个变化节点）": ("拍号映射（按小节，最多 8 个变化节点）", "Time-signature map (by bar, up to 8 change nodes)"),
    "添加拍号节点": ("添加拍号节点", "Add meter node"),
    "删除拍号节点": ("删除拍号节点", "Remove meter node"),
    "时间换算统一按「拍 → 秒」分段积分；所有轨道、WAV 导出与 MIDI 导出都会使用这里的速度与拍号映射。": ("时间换算统一按「拍 → 秒」分段积分；所有轨道、WAV 导出与 MIDI 导出都会使用这里的速度与拍号映射。", "Time conversion is piecewise-integrated from beats to seconds; all tracks, WAV export and MIDI export use this tempo and meter map."),
    "速度变化从该小节开始生效": ("速度变化从该小节开始生效", "Tempo change takes effect at this bar"),
    "拍号变化从该小节开始生效": ("拍号变化从该小节开始生效", "Meter change takes effect at this bar"),
    "标记窗口": ("标记窗口", "Markers"),
    "跳转": ("跳转", "Jump"),
    "设为循环区": ("设为循环区", "Set as loop range"),
    "删除": ("删除", "Delete"),
    "添加…": ("添加…", "Add…"),
    "导出带标记的 MIDI…": ("导出带标记的 MIDI…", "Export MIDI with markers…"),
    "第 {bar} 小节 · {name} · {kind}": ("第 {bar} 小节 · {name} · {kind}", "Bar {bar} · {name} · {kind}"),
    "编辑段落标记": ("编辑段落标记", "Edit section marker"),
    "添加段落标记": ("添加段落标记", "Add section marker"),
    "重命名段落": ("重命名段落", "Rename section"),
    "添加段落标记…": ("添加段落标记…", "Add section marker…"),
    "编辑段落…": ("编辑段落…", "Edit section…"),
    "速度与拍号映射…": ("速度与拍号映射…", "Tempo & meter map…"),
    "主歌": ("主歌", "Verse"),
    "副歌": ("副歌", "Chorus"),
    "桥段": ("桥段", "Bridge"),
    "间奏": ("间奏", "Interlude"),
    "尾奏": ("尾奏", "Outro"),
    "编排": ("编排", "Arrange"),
    "编排视图：全曲时间线总览（轨道 × 小节），管理片段、段落标记、速度映射与结构操作": ("编排视图：全曲时间线总览（轨道 × 小节），管理片段、段落标记、速度映射与结构操作", "Arrangement view: song-wide timeline overview (tracks × bars) to manage clips, section markers, tempo map and structure operations"),
    "在指定小节添加段落标记：主歌 / 副歌 / 桥段 / 间奏 / 尾奏 / 自定义": ("在指定小节添加段落标记：主歌 / 副歌 / 桥段 / 间奏 / 尾奏 / 自定义", "Add a section marker at a bar: verse / chorus / bridge / interlude / outro / custom"),
    "段落 / 标记列表：跳转、重命名、排序、删除，导出带标记的 MIDI": ("段落 / 标记列表：跳转、重命名、排序、删除，导出带标记的 MIDI", "Section / marker list: jump, rename, reorder, delete, export MIDI with markers"),
    "多点速度变化（40–240 BPM，最多 8 个节点）与拍号变化": ("多点速度变化（40–240 BPM，最多 8 个节点）与拍号变化", "Multi-point tempo changes (40–240 BPM, up to 8 nodes) and meter changes"),
    "复制所选小节": ("复制所选小节", "Copy selected bars"),
    "复制编排视图中选中的小节范围（所有轨道联动）": ("复制编排视图中选中的小节范围（所有轨道联动）", "Copy the selected bar range in the arrangement view (all tracks linked)"),
    "粘贴小节": ("粘贴小节", "Paste bars"),
    "把复制的小节粘贴到所选范围之后或播放头位置（所有轨道联动，可撤销）": ("把复制的小节粘贴到所选范围之后或播放头位置（所有轨道联动，可撤销）", "Paste copied bars after the selection or at the playhead (all tracks linked, undoable)"),
    "插入空白小节": ("插入空白小节", "Insert empty bars"),
    "在所选小节前插入空白小节（所有轨道联动，可撤销）": ("在所选小节前插入空白小节（所有轨道联动，可撤销）", "Insert empty bars before the selection (all tracks linked, undoable)"),
    "删除所选小节": ("删除所选小节", "Delete selected bars"),
    "删除选中的小节范围（所有轨道联动，可撤销）": ("删除选中的小节范围（所有轨道联动，可撤销）", "Delete the selected bar range (all tracks linked, undoable)"),
    "移动所选小节到播放头": ("移动所选小节到播放头", "Move selected bars to playhead"),
    "把选中的小节整体移动到播放头所在小节（所有轨道联动，可撤销）": ("把选中的小节整体移动到播放头所在小节（所有轨道联动，可撤销）", "Move the selected bars as a block to the playhead bar (all tracks linked, undoable)"),
    "加倍结构": ("加倍结构", "Double structure"),
    "把整曲结构复制一遍接在后面（小节数 ×2，可撤销）": ("把整曲结构复制一遍接在后面（小节数 ×2，可撤销）", "Duplicate the whole song structure after itself (bars ×2, undoable)"),
    "缩短一半": ("缩短一半", "Halve structure"),
    "把整曲结构缩短为前半部分（小节数 ÷2，可撤销）": ("把整曲结构缩短为前半部分（小节数 ÷2，可撤销）", "Shorten the song structure to its first half (bars ÷2, undoable)"),
    "片段": ("片段", "Clip"),
    " · 循环重复 ×{n}（每 {beats:g} 拍）": (" · 循环重复 ×{n}（每 {beats:g} 拍）", " · looped ×{n} (every {beats:g} beats)"),
    "片段「{name}」：第 {bar} 小节起 · 长度 {beats:g} 拍{extra}": ("片段「{name}」：第 {bar} 小节起 · 长度 {beats:g} 拍{extra}", "Clip “{name}”: starts at bar {bar} · length {beats:g} beats{extra}"),
    "已把「{name}」的音符整理为 {count} 个片段": ("已把「{name}」的音符整理为 {count} 个片段", "Organized the notes of “{name}” into {count} clip(s)"),
    "片段已移动到第 {bar} 小节（可撤销）": ("片段已移动到第 {bar} 小节（可撤销）", "Clip moved to bar {bar} (undoable)"),
    "片段已裁剪到第 {bar} 小节末（可撤销）": ("片段已裁剪到第 {bar} 小节末（可撤销）", "Clip trimmed to the end of bar {bar} (undoable)"),
    "片段起点已裁剪到第 {bar} 小节（可撤销）": ("片段起点已裁剪到第 {bar} 小节（可撤销）", "Clip start trimmed to bar {bar} (undoable)"),
    "重命名片段": ("重命名片段", "Rename clip"),
    "片段名称（留空恢复默认）": ("片段名称（留空恢复默认）", "Clip name (leave blank for default)"),
    "片段已重命名": ("片段已重命名", "Clip renamed"),
    "片段颜色已更新": ("片段颜色已更新", "Clip color updated"),
    "循环重复": ("循环重复", "Loop repeat"),
    "循环长度（拍）：片段内容按此长度重复铺满整个片段": ("循环长度（拍）：片段内容按此长度重复铺满整个片段", "Loop length (beats): clip content repeats at this length across the whole clip"),
    "片段循环重复：每 {beats:g} 拍重复一次（可撤销）": ("片段循环重复：每 {beats:g} 拍重复一次（可撤销）", "Clip loop repeat: once every {beats:g} beats (undoable)"),
    "已取消片段循环（可撤销）": ("已取消片段循环（可撤销）", "Clip loop removed (undoable)"),
    "已复制片段到第 {bar} 小节（可撤销）": ("已复制片段到第 {bar} 小节（可撤销）", "Clip copied to bar {bar} (undoable)"),
    "已删除片段及 {count} 个音符（可撤销）": ("已删除片段及 {count} 个音符（可撤销）", "Deleted clip and {count} note(s) (undoable)"),
    "已跳转到第 {bar} 小节编辑「{name}」": ("已跳转到第 {bar} 小节编辑「{name}」", "Jumped to bar {bar} to edit “{name}”"),
    "已选择第 {start}–{end} 小节（共 {count} 小节）": ("已选择第 {start}–{end} 小节（共 {count} 小节）", "Selected bars {start}–{end} ({count} bars)"),
    "已添加段落「{name}」（第 {bar} 小节）": ("已添加段落「{name}」（第 {bar} 小节）", "Section “{name}” added (bar {bar})"),
    "段落已重命名（可撤销）": ("段落已重命名（可撤销）", "Section renamed (undoable)"),
    "段落已移动到第 {bar} 小节（可撤销）": ("段落已移动到第 {bar} 小节（可撤销）", "Section moved to bar {bar} (undoable)"),
    "段落已删除（可撤销）": ("段落已删除（可撤销）", "Section deleted (undoable)"),
    "已跳转到段落「{name}」（第 {bar} 小节）": ("已跳转到段落「{name}」（第 {bar} 小节）", "Jumped to section “{name}” (bar {bar})"),
    "循环区已设为段落「{name}」：第 {start}–{end} 小节": ("循环区已设为段落「{name}」：第 {start}–{end} 小节", "Loop range set to section “{name}”: bars {start}–{end}"),
    "速度与拍号映射已更新：{bpms} BPM（可撤销）": ("速度与拍号映射已更新：{bpms} BPM（可撤销）", "Tempo & meter map updated: {bpms} BPM (undoable)"),
    "已复制第 {start}–{end} 小节（{count} 小节，所有轨道）": ("已复制第 {start}–{end} 小节（{count} 小节，所有轨道）", "Copied bars {start}–{end} ({count} bars, all tracks)"),
    "已粘贴 {count} 小节到第 {bar} 小节（所有轨道联动，可撤销）": ("已粘贴 {count} 小节到第 {bar} 小节（所有轨道联动，可撤销）", "Pasted {count} bar(s) at bar {bar} (all tracks linked, undoable)"),
    "已在第 {bar} 小节前插入 1 个空白小节（所有轨道联动，可撤销）": ("已在第 {bar} 小节前插入 1 个空白小节（所有轨道联动，可撤销）", "Inserted 1 empty bar before bar {bar} (all tracks linked, undoable)"),
    "已删除第 {start}–{end} 小节（所有轨道联动，可撤销）": ("已删除第 {start}–{end} 小节（所有轨道联动，可撤销）", "Deleted bars {start}–{end} (all tracks linked, undoable)"),
    "已把第 {start}–{end} 小节移动到第 {to} 小节（所有轨道联动，可撤销）": ("已把第 {start}–{end} 小节移动到第 {to} 小节（所有轨道联动，可撤销）", "Moved bars {start}–{end} to bar {to} (all tracks linked, undoable)"),
    "结构已加倍：{old} → {new} 小节（可撤销）": ("结构已加倍：{old} → {new} 小节（可撤销）", "Structure doubled: {old} → {new} bars (undoable)"),
    "结构已缩短：{old} → {new} 小节（可撤销）": ("结构已缩短：{old} → {new} 小节（可撤销）", "Structure shortened: {old} → {new} bars (undoable)"),
    "编排视图 · {count} 条轨道 · {bars} 小节": ("编排视图 · {count} 条轨道 · {bars} 小节", "Arrangement · {count} tracks · {bars} bars"),
    "片段之后没有空间可放置副本": ("片段之后没有空间可放置副本", "No space after the clip to place a copy"),
    "请先在编排视图顶部的小节刻度上拖动选择小节范围": ("请先在编排视图顶部的小节刻度上拖动选择小节范围", "First drag on the bar ruler at the top of the arrangement view to select a bar range"),
    "段落已更新（可撤销）": ("段落已更新（可撤销）", "Section updated (undoable)"),
    "结构剪贴板为空：先在编排视图选中要复制的小节并复制": ("结构剪贴板为空：先在编排视图选中要复制的小节并复制", "Structure clipboard is empty: select the bars to copy in the arrangement view first"),
    "无法粘贴：超出最大小节数或速度 / 拍号节点数量上限": ("无法粘贴：超出最大小节数或速度 / 拍号节点数量上限", "Cannot paste: exceeds the maximum bars or the tempo / meter node limit"),
    "无法插入：已超过最大小节数（{max} 小节）": ("无法插入：已超过最大小节数（{max} 小节）", "Cannot insert: exceeds maximum bars ({max})"),
    "无法删除：至少保留 {min} 个小节": ("无法删除：至少保留 {min} 个小节", "Cannot delete: at least {min} bars must remain"),
    "目标位置在当前选区内：请先把播放头移到目标小节": ("目标位置在当前选区内：请先把播放头移到目标小节", "Target is inside the selection: move the playhead to the target bar first"),
    "无法移动所选小节": ("无法移动所选小节", "Cannot move the selected bars"),
    "无法加倍结构：已超过最大小节数（{max} 小节）": ("无法加倍结构：已超过最大小节数（{max} 小节）", "Cannot double structure: exceeds maximum bars ({max})"),
    "当前小节数已经是最小值，无法缩短": ("当前小节数已经是最小值，无法缩短", "Bar count is already at the minimum; cannot shorten"),
}

TRANSLATIONS: dict[str, dict[str, str]] = {
    code: {
        key: values[index]
        for key, values in _STRINGS.items()
    }
    for index, code in enumerate(LANGUAGE_ORDER)
}

_current_language = DEFAULT_LANGUAGE


def get_language() -> str:
    return _current_language


def set_language(code: str) -> str:
    global _current_language
    value = str(code or "")
    _current_language = value if value in LANGUAGES else DEFAULT_LANGUAGE
    return _current_language


def system_language(locale: QLocale | None = None) -> str:
    locales = [locale] if locale is not None else [QLocale(), QLocale.system()]
    for loc in locales:
        for name in loc.uiLanguages():
            code = str(name).replace("_", "-").split("-")[0].lower()
            if code in LANGUAGES:
                return code
    return DEFAULT_LANGUAGE


def is_rtl(language: str | None = None) -> bool:
    return (language or _current_language) in RTL_LANGUAGES


def t(text: str, **kwargs) -> str:
    table = TRANSLATIONS.get(_current_language)
    if table is not None and text in table:
        result = table[text]
    else:
        result = TRANSLATIONS[DEFAULT_LANGUAGE].get(text, text)
    if kwargs:
        try:
            return result.format(**kwargs)
        except (KeyError, IndexError, ValueError):
            return result
    return result
