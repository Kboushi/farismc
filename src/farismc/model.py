"""FarisMC 数据模型与工程文件读写（.fmc，JSON 文本格式）。"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import tempfile
import uuid
from dataclasses import dataclass, field
from typing import Any

from . import performance
from .i18n import t

PROJECT_FORMAT = "farismc-project"
PROJECT_VERSION = 6
PROJECT_EXT = ".fmc"

MIDI_MIN = 24  # C1
MIDI_MAX = 96  # C7
LYRIC_MAX_LEN = 24
MAX_TRACKS = 16
MAX_PLUGIN_EFFECTS = 4
PLUGIN_FORMATS = ("au", "vst3")
PLUGIN_KINDS = ("effect", "instrument")
MIN_BARS = 1
MAX_BARS = 256
DEFAULT_BARS = 8
MIN_BPM = 40
MAX_BPM = 240
DEFAULT_VELOCITY = 100

MELODIC_INSTRUMENTS: list[tuple[str, str]] = [
    # 键盘
    ("epiano", "电钢琴"),
    ("piano", "原声钢琴"),
    ("harpsichord", "羽管键琴"),
    ("clavinet", "击弦古钢琴"),
    ("organ", "风琴"),
    ("pipe_organ", "管风琴"),
    ("accordion", "手风琴"),
    ("celesta", "钢片琴"),
    # 合成器
    ("lead", "合成主音"),
    ("supersaw", "超级锯齿"),
    ("distlead", "失真主音"),
    ("synth_brass", "合成铜管"),
    ("arp", "电子琶音"),
    ("pluck", "拨弦 Pluck"),
    ("bell", "钟声 Bell"),
    ("pad", "铺底 Pad"),
    ("choir_pad", "合唱铺底"),
    ("bass", "贝斯"),
    ("bass_808", "808 低音"),
    # 管弦乐 · 弦乐
    ("violin", "小提琴"),
    ("viola", "中提琴"),
    ("cello", "大提琴"),
    ("contrabass", "低音提琴"),
    ("fiddle", "民谣提琴"),
    ("tremolo_strings", "震音弦乐"),
    ("strings", "弦乐合奏"),
    ("pizzicato", "弦乐拨奏"),
    ("harp", "竖琴"),
    ("guitar", "木吉他"),
    # 管弦乐 · 木管
    ("flute", "长笛"),
    ("piccolo", "短笛"),
    ("recorder", "竖笛"),
    ("ocarina", "陶笛"),
    ("pan_flute", "排箫"),
    ("oboe", "双簧管"),
    ("english_horn", "英国管"),
    ("clarinet", "单簧管"),
    ("bassoon", "大管"),
    ("sax", "萨克斯"),
    # 管弦乐 · 铜管
    ("trumpet", "小号"),
    ("flugelhorn", "富鲁格号"),
    ("horn", "圆号"),
    ("trombone", "长号"),
    ("tuba", "大号"),
    ("brass_section", "铜管合奏"),
    # 有音高的打击乐
    ("timpani", "定音鼓"),
    ("marimba", "马林巴"),
    ("xylophone", "木琴"),
    ("glockenspiel", "钟琴"),
    ("vibraphone", "颤音琴"),
    ("tubular_bells", "管钟"),
    ("steel_drum", "钢鼓"),
    ("music_box", "八音盒"),
    ("kalimba", "卡林巴"),
    # 民族乐器
    ("guzheng", "古筝"),
    ("erhu", "二胡"),
    ("pipa", "琵琶"),
    ("dizi", "笛子"),
    ("sitar", "西塔琴"),
    ("duduk", "杜读克"),
    # 人声
    ("vocal", "人声 Vocal"),
    ("vocal_male", "男声 Vocal"),
]
SAMPLER_INSTRUMENT = "sampler"
# 可供轨道选择的乐器（内置合成器 + 用户采样器）
INSTRUMENT_CHOICES: list[tuple[str, str]] = MELODIC_INSTRUMENTS + [(SAMPLER_INSTRUMENT, "采样器")]

# 乐器分类：(键, 中文名)。扩展音色与采样器在分组时自动落到最后两类的空分类里。
INSTRUMENT_CATEGORIES: list[tuple[str, str]] = [
    ("keys", "键盘"),
    ("synth", "合成器"),
    ("strings", "弦乐"),
    ("winds", "木管"),
    ("brass", "铜管"),
    ("percussion", "打击乐"),
    ("world", "民族乐器"),
    ("voice", "人声"),
    ("extension", "扩展音色"),
    ("other", "其他"),
]
_INSTRUMENT_CATEGORY_BY_KEY: dict[str, str] = {
    **{key: "keys" for key in ("piano", "epiano", "harpsichord", "clavinet", "organ", "pipe_organ", "accordion", "celesta")},
    **{key: "synth" for key in ("lead", "supersaw", "distlead", "synth_brass", "arp", "pluck", "bell", "pad", "choir_pad", "bass", "bass_808")},
    **{key: "strings" for key in ("violin", "viola", "cello", "contrabass", "fiddle", "tremolo_strings", "strings", "pizzicato", "harp", "guitar")},
    **{key: "winds" for key in ("flute", "piccolo", "recorder", "ocarina", "pan_flute", "oboe", "english_horn", "clarinet", "bassoon", "sax")},
    **{key: "brass" for key in ("trumpet", "flugelhorn", "horn", "trombone", "tuba", "brass_section")},
    **{key: "percussion" for key in ("timpani", "marimba", "xylophone", "glockenspiel", "vibraphone", "tubular_bells", "steel_drum", "music_box", "kalimba")},
    **{key: "world" for key in ("guzheng", "erhu", "pipa", "dizi", "sitar", "duduk")},
    **{key: "voice" for key in ("vocal", "vocal_male")},
    SAMPLER_INSTRUMENT: "other",
}
_CATEGORY_LABELS: dict[str, str] = dict(INSTRUMENT_CATEGORIES)


def instrument_choices() -> list[tuple[str, str]]:
    """当前可选乐器（包含动态加载的扩展音色与采样器）。"""
    return [(key, label) for key, label in MELODIC_INSTRUMENTS if key != SAMPLER_INSTRUMENT] + [
        (SAMPLER_INSTRUMENT, "采样器")
    ]


def instrument_category(key: str) -> str:
    """乐器所属分类键；内置扩展音色归入 extension，未知键也归入 extension。"""
    return _INSTRUMENT_CATEGORY_BY_KEY.get(str(key), "extension")


def instrument_categories(choices: list[tuple[str, str]] | None = None) -> list[tuple[str, str, list[tuple[str, str]]]]:
    """把可选乐器按分类分组：[(分类键, 分类中文名, [(乐器键, 乐器中文名), ...]), ...]，空分类省略。"""
    items = list(instrument_choices() if choices is None else choices)
    buckets: dict[str, list[tuple[str, str]]] = {}
    for key, label in items:
        buckets.setdefault(instrument_category(key), []).append((key, label))
    groups: list[tuple[str, str, list[tuple[str, str]]]] = []
    for cat_key, cat_label in INSTRUMENT_CATEGORIES:
        bucket = buckets.pop(cat_key, None)
        if bucket:
            groups.append((cat_key, cat_label, bucket))
    for cat_key, bucket in buckets.items():
        groups.append((cat_key, _CATEGORY_LABELS.get(cat_key, cat_key), bucket))
    return groups


# 每轨内置效果：(键, 中文名)，"none" 表示关闭
TRACK_EFFECTS: list[tuple[str, str]] = [
    ("none", "无"),
    ("delay", "延迟"),
    ("reverb", "混响"),
]
DRUM_INSTRUMENT = "drumkit"
# (MIDI 鼓位, 中文名)，顺序即鼓机界面从上到下的行顺序
DRUM_LANES: list[tuple[int, str]] = [
    (36, "底鼓"),
    (38, "军鼓"),
    (42, "闭镲"),
    (46, "开镲"),
    (39, "拍手"),
    (45, "桶鼓"),
    (41, "大落地鼓"),
    (47, "中桶鼓"),
    (50, "高桶鼓"),
    (37, "鼓边"),
    (40, "电子军鼓"),
    (44, "踩镲踏板"),
    (49, "吊镲"),
    (55, "水镲"),
    (52, "中国镲"),
    (51, "叮叮镲"),
    (53, "叮叮镲铃"),
    (54, "铃鼓"),
    (56, "牛铃"),
    (75, "响棒"),
    (76, "木鱼"),
    (70, "沙锤"),
    (82, "沙筒"),
    (81, "三角铁"),
]
DRUM_PITCH_TO_NAME = dict(DRUM_LANES)
TIME_SIGNATURES: list[list[int]] = [
    [4, 4], [3, 4], [2, 4], [5, 4], [6, 4],
    [6, 8], [7, 8], [9, 8], [12, 8], [2, 2],
]
SIG_MIN_NUMERATOR = 1
SIG_MAX_NUMERATOR = 32
SIG_DENOMINATORS: tuple[int, ...] = (1, 2, 4, 8, 16)
_MIN_BAR_BEATS = 0.25


def is_valid_time_signature(numerator: Any, denominator: Any) -> bool:
    """判断拍号是否受支持：分子 1–32，分母 1 / 2 / 4 / 8 / 16。"""
    if isinstance(numerator, bool) or isinstance(denominator, bool):
        return False
    try:
        num = int(numerator)
        den = int(denominator)
        if float(numerator) != num or float(denominator) != den:
            return False
    except (TypeError, ValueError):
        return False
    return SIG_MIN_NUMERATOR <= num <= SIG_MAX_NUMERATOR and den in SIG_DENOMINATORS


def parse_time_signature(value: Any) -> list[int] | None:
    """把 "7/8"、(7, 8)、[7, 8] 等解析为受支持的拍号，失败返回 None。"""
    if isinstance(value, str):
        text = value.strip().replace("／", "/").replace(" ", "")
        parts = text.split("/")
        if len(parts) != 2:
            return None
        try:
            num, den = int(parts[0]), int(parts[1])
        except ValueError:
            return None
    elif isinstance(value, (list, tuple)) and len(value) >= 2:
        num, den = value[0], value[1]
    else:
        return None
    if not is_valid_time_signature(num, den):
        return None
    return [int(num), int(den)]


def time_signature_beats(numerator: Any, denominator: Any) -> float:
    """一小节对应的四分音符拍数（内部统一以四分音符为 1 拍）。"""
    if not is_valid_time_signature(numerator, denominator):
        return 4.0
    return max(_MIN_BAR_BEATS, float(int(numerator)) * 4.0 / float(int(denominator)))


def time_signature_beat_unit(numerator: Any, denominator: Any) -> float:
    """拍号中一拍的时值（四分音符拍数）。"""
    if not is_valid_time_signature(numerator, denominator):
        return 1.0
    return 4.0 / float(int(denominator))


def time_signature_accent_every(numerator: Any, denominator: Any) -> int:
    """节拍器重音间隔（按拍号分母拍数）：复拍子每 3 拍一个重音，其余每小节一个重音。"""
    if not is_valid_time_signature(numerator, denominator):
        return 4
    num, den = int(numerator), int(denominator)
    if den in (8, 16) and num >= 6 and num % 3 == 0:
        return 3
    return max(1, num)


MAX_TEMPO_NODES = 8
TEMPO_RAMPS = ("hold", "linear", "ease")
_GAUSS8_NODES = (
    (-0.9602898564975363, 0.1012285362903763),
    (-0.7966664774136267, 0.2223810344533745),
    (-0.5255324099163290, 0.3137066458778873),
    (-0.1834346424956498, 0.3626837833783620),
    (0.1834346424956498, 0.3626837833783620),
    (0.5255324099163290, 0.3137066458778873),
    (0.7966664774136267, 0.2223810344533745),
    (0.9602898564975363, 0.1012285362903763),
)
MAX_SIG_NODES = 8
MIN_CLIP_BEATS = 0.25
SECTION_KINDS: list[tuple[str, str]] = [
    ("verse", "主歌"),
    ("chorus", "副歌"),
    ("bridge", "桥段"),
    ("interlude", "间奏"),
    ("outro", "尾奏"),
    ("custom", "自定义"),
]
_SECTION_KEYS = {key for key, _ in SECTION_KINDS}
_HEX_COLOR_RE = re.compile(r"^#[0-9a-f]{6}$")
_MELODIC_KEYS = {key for key, _ in INSTRUMENT_CHOICES}
_EFFECT_KEYS = {key for key, _ in TRACK_EFFECTS}


def new_id() -> str:
    return uuid.uuid4().hex


VOCAL_INSTRUMENTS = {"vocal", "vocal_male"}  # 会按歌词音节演唱的人声音色（女声合唱 / 男声）


def is_vocal_instrument(name: str) -> bool:
    return name in VOCAL_INSTRUMENTS


_BACKING_PAIRS = {"(": ")", "（": "）", "[": "]", "【": "】"}


def lyric_is_background(lyric: str) -> bool:
    """括号包起来的歌词（如 (ooh)、（啊））表示背景和声，唱得更轻。"""
    text = (lyric or "").strip()
    return len(text) >= 2 and _BACKING_PAIRS.get(text[0]) == text[-1]


def lyric_text(lyric: str) -> str:
    """去掉背景和声括号后的实际演唱音节。"""
    text = (lyric or "").strip()
    if lyric_is_background(text):
        return text[1:-1].strip()
    return text


def instrument_display_name(name: str) -> str:
    if name == SAMPLER_INSTRUMENT:
        return "采样器"
    for key, label in MELODIC_INSTRUMENTS:
        if key == name:
            return label
    return "鼓组" if name == DRUM_INSTRUMENT else name


def _as_float(value: Any, default: float) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    if result != result or result in (float("inf"), float("-inf")):
        return default
    return result


def _as_int(value: Any, default: int) -> int:
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return default


def _clamp(value: float, lo: float, hi: float) -> float:
    return lo if value < lo else hi if value > hi else value


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off", ""):
        return False
    return default


EQ_GAIN_RANGE = (-18.0, 18.0)
EQ_LOW_FREQ_RANGE = (40.0, 500.0)
EQ_MID_FREQ_RANGE = (200.0, 8000.0)
EQ_MID_Q_RANGE = (0.3, 4.0)
EQ_HIGH_FREQ_RANGE = (2000.0, 12000.0)
COMP_THRESHOLD_RANGE = (-48.0, 0.0)
COMP_RATIO_RANGE = (1.0, 20.0)
COMP_ATTACK_RANGE = (0.001, 0.2)
COMP_RELEASE_RANGE = (0.02, 1.0)
COMP_MAKEUP_RANGE = (0.0, 24.0)
SIDECHAIN_HP_RANGE = (0.0, 300.0)  # 0 = 关闭，否则 80–300 Hz
SIDECHAIN_HP_MIN = 80.0
MAX_BUSES = 8
RETURN_IDS = ("reverb", "delay")  # 两条固定返回轨：混响 / 延迟
DEFAULT_RETURN_LEVEL = 0.8
AUTOMATION_MODES = ("linear", "hold", "ease", "bezier")
DEFAULT_BEZIER = (0.0, 1.0)  # 每段三次贝塞尔控制点高度（0/1 = 标准平滑 S 曲线）
BEZIER_HANDLE_RANGE = (-0.5, 1.5)
# 可自动化的参数：(参数键, 中文名, 最小值, 最大值, 默认值)
AUTOMATION_PARAMS: list[tuple[str, str, float, float, float]] = [
    ("volume", "音量", 0.0, 1.0, 0.8),
    ("pan", "声像", -1.0, 1.0, 0.0),
    ("eq.low_gain", "低架增益", *EQ_GAIN_RANGE, 0.0),
    ("eq.mid_gain", "中频增益", *EQ_GAIN_RANGE, 0.0),
    ("eq.high_gain", "高架增益", *EQ_GAIN_RANGE, 0.0),
    ("comp.threshold", "压缩阈值", *COMP_THRESHOLD_RANGE, -18.0),
    ("effect_mix", "效果干湿", 0.0, 1.0, 1.0),
]
MASTER_AUTOMATION_PARAMS: list[tuple[str, str, float, float, float]] = [
    ("master_volume", "主音量", 0.0, 1.0, 0.8),
]
AUTOMATION_SPECS: dict[str, tuple[str, str, float, float, float]] = {
    spec[0]: spec for spec in AUTOMATION_PARAMS + MASTER_AUTOMATION_PARAMS
}
# ---------- 音频轨 / 母带常量 ----------
AUDIO_KIND = "audio"
AUDIO_PITCH_RANGE = (-12.0, 12.0)
AUDIO_STRETCH_RANGE = (0.5, 2.0)
AUDIO_STRETCH_EFFECTIVE_RANGE = (0.25, 4.0)
AUDIO_GAIN_RANGE = (-36.0, 24.0)
AUDIO_SOURCE_BPM_RANGE = (20.0, 400.0)
AUDIO_MAX_CLIPS_PER_TRACK = 32
AUDIO_MAX_LENGTH_BEATS = 4096.0
MASTER_CEILING_RANGE = (-6.0, -0.1)
MASTER_RELEASE_RANGE = (10.0, 1000.0)
MASTER_LOUDNESS_RANGE = (-30.0, 0.0)  # 0 = 关闭响度目标


@dataclass(eq=False)
class EQSettings:
    """每轨三段均衡：低架 + 中频峰值 + 高架。"""

    enabled: bool = False
    low_gain: float = 0.0  # dB
    low_freq: float = 120.0  # Hz
    mid_gain: float = 0.0  # dB
    mid_freq: float = 1000.0  # Hz
    mid_q: float = 1.0
    high_gain: float = 0.0  # dB
    high_freq: float = 6000.0  # Hz

    def to_dict(self) -> dict:
        return {
            "enabled": bool(self.enabled),
            "low_gain": round(float(self.low_gain), 3),
            "low_freq": round(float(self.low_freq), 2),
            "mid_gain": round(float(self.mid_gain), 3),
            "mid_freq": round(float(self.mid_freq), 2),
            "mid_q": round(float(self.mid_q), 3),
            "high_gain": round(float(self.high_gain), 3),
            "high_freq": round(float(self.high_freq), 2),
        }

    def is_default(self) -> bool:
        return self.to_dict() == EQSettings().to_dict()

    def copy(self) -> "EQSettings":
        return EQSettings(**self.to_dict())

    @classmethod
    def from_dict(cls, data: Any) -> "EQSettings":
        if not isinstance(data, dict):
            return cls()

        def read(key: str, default: float, lo: float, hi: float, digits: int) -> float:
            return round(_clamp(_as_float(data.get(key), default), lo, hi), digits)

        return cls(
            enabled=_as_bool(data.get("enabled"), False),
            low_gain=read("low_gain", 0.0, *EQ_GAIN_RANGE, 3),
            low_freq=read("low_freq", 120.0, *EQ_LOW_FREQ_RANGE, 2),
            mid_gain=read("mid_gain", 0.0, *EQ_GAIN_RANGE, 3),
            mid_freq=read("mid_freq", 1000.0, *EQ_MID_FREQ_RANGE, 2),
            mid_q=read("mid_q", 1.0, *EQ_MID_Q_RANGE, 3),
            high_gain=read("high_gain", 0.0, *EQ_GAIN_RANGE, 3),
            high_freq=read("high_freq", 6000.0, *EQ_HIGH_FREQ_RANGE, 2),
        )


@dataclass(eq=False)
class CompSettings:
    """每轨压缩器：阈值 / 压缩比 / 启动 / 释放 / 补偿增益（6 dB 软拐点）。"""

    enabled: bool = False
    threshold: float = -18.0  # dB
    ratio: float = 4.0  # 1–20
    attack: float = 0.01  # 秒
    release: float = 0.15  # 秒
    makeup: float = 0.0  # dB
    sidechain: str = ""  # 侧链源轨道 id（空 = 用自身信号检测）
    sidechain_hp: float = 0.0  # 侧链高通滤波（Hz，0 = 关闭，否则 80–300）

    def to_dict(self) -> dict:
        return {
            "enabled": bool(self.enabled),
            "threshold": round(float(self.threshold), 2),
            "ratio": round(float(self.ratio), 3),
            "attack": round(float(self.attack), 4),
            "release": round(float(self.release), 4),
            "makeup": round(float(self.makeup), 2),
            "sidechain": self.sidechain,
            "sidechain_hp": round(float(self.sidechain_hp), 1),
        }

    def is_default(self) -> bool:
        return self.to_dict() == CompSettings().to_dict()

    def copy(self) -> "CompSettings":
        return CompSettings(**self.to_dict())

    @classmethod
    def from_dict(cls, data: Any) -> "CompSettings":
        if not isinstance(data, dict):
            return cls()

        def read(key: str, default: float, lo: float, hi: float, digits: int) -> float:
            return round(_clamp(_as_float(data.get(key), default), lo, hi), digits)

        sidechain = data.get("sidechain")
        sidechain = sidechain.strip()[:64] if isinstance(sidechain, str) else ""
        hp = read("sidechain_hp", 0.0, *SIDECHAIN_HP_RANGE, 1)
        if 0.0 < hp < SIDECHAIN_HP_MIN:
            hp = SIDECHAIN_HP_MIN
        return cls(
            enabled=_as_bool(data.get("enabled"), False),
            threshold=read("threshold", -18.0, *COMP_THRESHOLD_RANGE, 2),
            ratio=read("ratio", 4.0, *COMP_RATIO_RANGE, 3),
            attack=read("attack", 0.01, *COMP_ATTACK_RANGE, 4),
            release=read("release", 0.15, *COMP_RELEASE_RANGE, 4),
            makeup=read("makeup", 0.0, *COMP_MAKEUP_RANGE, 2),
            sidechain=sidechain,
            sidechain_hp=hp,
        )


@dataclass(eq=False)
class MasterSettings:
    """母带处理链：主均衡、总线压缩、砖墙限幅器（上限 / 释放）与响度目标（LUFS 自动增益）。"""

    eq: EQSettings = field(default_factory=EQSettings)
    comp: CompSettings = field(default_factory=CompSettings)
    ceiling_db: float = -1.0  # 限幅上限 dBFS（-6.0 ~ -0.1）
    release_ms: float = 80.0  # 限幅器释放（ms）
    loudness_target: float = 0.0  # LUFS（-30 ~ 0，0 = 关闭自动增益；常用 -14 / -16 / -23）

    def to_dict(self) -> dict:
        return {
            "eq": self.eq.to_dict(),
            "comp": self.comp.to_dict(),
            "ceiling_db": round(float(self.ceiling_db), 2),
            "release_ms": round(float(self.release_ms), 1),
            "loudness_target": round(float(self.loudness_target), 2),
        }

    def is_default(self) -> bool:
        return self.to_dict() == MasterSettings().to_dict()

    def copy(self) -> "MasterSettings":
        return MasterSettings(
            eq=self.eq.copy(),
            comp=self.comp.copy(),
            ceiling_db=self.ceiling_db,
            release_ms=self.release_ms,
            loudness_target=self.loudness_target,
        )

    @classmethod
    def from_dict(cls, data: Any) -> "MasterSettings":
        if not isinstance(data, dict):
            return cls()
        return cls(
            eq=EQSettings.from_dict(data.get("eq")),
            comp=CompSettings.from_dict(data.get("comp")),
            ceiling_db=round(_clamp(_as_float(data.get("ceiling_db"), -1.0), *MASTER_CEILING_RANGE), 2),
            release_ms=round(_clamp(_as_float(data.get("release_ms"), 80.0), *MASTER_RELEASE_RANGE), 1),
            loudness_target=round(_clamp(_as_float(data.get("loudness_target"), 0.0), *MASTER_LOUDNESS_RANGE), 2),
        )


def bezier_curve_y(x: float, h1: float = 0.0, h2: float = 1.0) -> float:
    """三次贝塞尔缓动曲线（控制点横坐标固定 1/3、2/3，故参数即归一化时间）。"""
    x = _clamp(float(x), 0.0, 1.0)
    c1 = _clamp(float(h1), *BEZIER_HANDLE_RANGE)
    c2 = _clamp(float(h2), *BEZIER_HANDLE_RANGE)
    u = 1.0 - x
    return 3.0 * u * u * x * c1 + 3.0 * u * x * x * c2 + x * x * x


def _clamp_beziers(raw: Any, count: int) -> list[list[float]]:
    """把贝塞尔控制点列表整理成与曲线段数（节点数 - 1）等长的 [[h1, h2], ...]。"""
    count = max(0, int(count))
    result: list[list[float]] = []
    items = raw if isinstance(raw, (list, tuple)) else []
    for i in range(count):
        pair = items[i] if i < len(items) else None
        if isinstance(pair, (list, tuple)) and len(pair) >= 2:
            try:
                h1 = float(pair[0])
                h2 = float(pair[1])
            except (TypeError, ValueError):
                h1, h2 = DEFAULT_BEZIER
        else:
            h1, h2 = DEFAULT_BEZIER
        if not math.isfinite(h1):
            h1 = DEFAULT_BEZIER[0]
        if not math.isfinite(h2):
            h2 = DEFAULT_BEZIER[1]
        result.append([
            round(_clamp(h1, *BEZIER_HANDLE_RANGE), 4),
            round(_clamp(h2, *BEZIER_HANDLE_RANGE), 4),
        ])
    return result


def _clamp_automation_points(param: str, raw: Any) -> list[list[float]]:
    """把任意传入的自动化节点整理成按拍排序、数值钳位后的 [[beat, value], ...]。"""
    spec = AUTOMATION_SPECS.get(param)
    if spec is None or not isinstance(raw, (list, tuple)):
        return []
    _key, _label, lo, hi, _default = spec
    by_beat: dict[float, float] = {}
    for item in raw:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            beat, value = item[0], item[1]
        elif isinstance(item, dict):
            beat, value = item.get("beat"), item.get("value")
        else:
            continue
        if isinstance(beat, bool) or isinstance(value, bool):
            continue
        try:
            b = float(beat)
            v = float(value)
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(b) and math.isfinite(v)):
            continue
        by_beat[round(max(0.0, b), 4)] = round(_clamp(v, lo, hi), 4)
    return [[b, by_beat[b]] for b in sorted(by_beat)]


@dataclass(eq=False)
class AutomationLane:
    """单个参数的自动化曲线：points 为 [拍, 数值] 列表；mode 决定线性 / 保持 / 缓入缓出 / 贝塞尔插值。"""

    param: str
    points: list[list[float]] = field(default_factory=list)
    mode: str = "linear"  # "linear" | "hold" | "ease" | "bezier"
    beziers: list[list[float]] = field(default_factory=list)  # 每段 [h1, h2] 控制点高度

    def to_dict(self) -> dict:
        mode = self.mode if self.mode in AUTOMATION_MODES else "linear"
        data = {
            "param": self.param,
            "mode": mode,
            "points": [[round(float(b), 4), round(float(v), 4)] for b, v in self.points],
        }
        beziers = _clamp_beziers(self.beziers, max(0, len(self.points) - 1))
        if beziers and (mode == "bezier" or any(pair != list(DEFAULT_BEZIER) for pair in beziers)):
            data["beziers"] = [[round(h1, 4), round(h2, 4)] for h1, h2 in beziers]
        return data

    def copy(self) -> "AutomationLane":
        return AutomationLane(
            self.param,
            [[float(b), float(v)] for b, v in self.points],
            self.mode,
            [[float(h1), float(h2)] for h1, h2 in _clamp_beziers(self.beziers, max(0, len(self.points) - 1))],
        )

    def default_value(self) -> float:
        spec = AUTOMATION_SPECS.get(self.param)
        return spec[4] if spec is not None else 0.0

    def value_at(self, beat: float) -> float:
        default = self.default_value()
        if not self.points:
            return default
        if beat <= self.points[0][0]:
            return float(self.points[0][1])
        if beat >= self.points[-1][0]:
            return float(self.points[-1][1])
        for i in range(1, len(self.points)):
            b1, v1 = self.points[i]
            if beat <= b1:
                b0, v0 = self.points[i - 1]
                if self.mode == "hold" or b1 <= b0:
                    return float(v0)
                x = _clamp((beat - b0) / (b1 - b0), 0.0, 1.0)
                if self.mode == "ease":
                    x = x * x * (3.0 - 2.0 * x)
                elif self.mode == "bezier":
                    pair = self.beziers[i - 1] if i - 1 < len(self.beziers) else DEFAULT_BEZIER
                    x = bezier_curve_y(x, pair[0], pair[1])
                return float(v0 + (v1 - v0) * x)
        return float(self.points[-1][1])

    @classmethod
    def from_dict(cls, data: Any) -> "AutomationLane | None":
        if not isinstance(data, dict):
            return None
        param = data.get("param")
        if not isinstance(param, str) or param not in AUTOMATION_SPECS:
            return None
        points = _clamp_automation_points(param, data.get("points"))
        if not points:
            return None
        mode = data.get("mode")
        if mode not in AUTOMATION_MODES:
            mode = "linear"
        beziers = _clamp_beziers(data.get("beziers"), max(0, len(points) - 1))
        return cls(param=param, points=points, mode=mode, beziers=beziers)


def get_lane(holder: Any, param: str) -> AutomationLane | None:
    for lane in getattr(holder, "automation", None) or []:
        if lane.param == param and lane.points:
            return lane
    return None


def set_lane(
    holder: Any,
    param: str,
    points: Any,
    mode: str | None = None,
    beziers: Any = None,
) -> AutomationLane | None:
    """设置 holder（Track / Project）上某参数的自动化曲线；points 为空表示删除。"""
    if param not in AUTOMATION_SPECS:
        return None
    lanes: list[AutomationLane] = holder.automation
    existing = next((lane for lane in lanes if lane.param == param), None)
    clean = _clamp_automation_points(param, points)
    if not clean:
        if existing is not None:
            lanes.remove(existing)
        return None
    chosen = mode if mode in AUTOMATION_MODES else (existing.mode if existing is not None else "linear")
    count = max(0, len(clean) - 1)
    if beziers is None:
        source = existing.beziers if existing is not None else []
        curves = _clamp_beziers(source, count)
    else:
        curves = _clamp_beziers(beziers, count)
    lane = AutomationLane(param=param, points=clean, mode=chosen, beziers=curves)
    if existing is not None:
        lanes[lanes.index(existing)] = lane
    else:
        lanes.append(lane)
    return lane


@dataclass(eq=False)
class Send:
    """轨道到返回轨的发送：level 0..1（0 = −∞ dB，1 = 0 dB），pre = 推子前。"""

    to: str  # "reverb" | "delay"
    level: float = 0.0
    pre: bool = False

    def to_dict(self) -> dict:
        return {"to": self.to, "level": round(float(self.level), 4), "pre": bool(self.pre)}

    def copy(self) -> "Send":
        return Send(to=self.to, level=self.level, pre=self.pre)

    @classmethod
    def from_dict(cls, data: Any) -> "Send | None":
        if not isinstance(data, dict):
            return None
        to = data.get("to")
        if to not in RETURN_IDS:
            return None
        level = _clamp(_as_float(data.get("level"), 0.0), 0.0, 1.0)
        if level <= 1e-6:
            return None
        return cls(to=to, level=round(level, 4), pre=_as_bool(data.get("pre"), False))


def get_send(track: "Track", to: str) -> Send | None:
    for send in track.sends:
        if send.to == to:
            return send
    return None


def set_send(track: "Track", to: str, level: float, pre: bool | None = None) -> None:
    """设置轨道到返回轨的发送电平（0 表示移除该发送）。"""
    if to not in RETURN_IDS:
        return
    level = _clamp(_as_float(level, 0.0), 0.0, 1.0)
    if level <= 1e-6:
        track.sends = [s for s in track.sends if s.to != to]
        return
    send = get_send(track, to)
    if send is None:
        track.sends.append(Send(to=to, level=round(level, 4), pre=bool(pre)))
        track.sends.sort(key=lambda s: RETURN_IDS.index(s.to))
    else:
        send.level = round(level, 4)
        if pre is not None:
            send.pre = bool(pre)


@dataclass
class ScaleSettings:
    """音阶锁定设置（仅影响钢琴卷帘显示 / 吸附提示，不强制限制输入与导出）。"""

    enabled: bool = False
    root: int = 0  # 0=C .. 11=B
    mode: str = "major"

    def is_default(self) -> bool:
        return not self.enabled and int(self.root) == 0 and self.mode == "major"

    def copy(self) -> "ScaleSettings":
        return ScaleSettings(enabled=bool(self.enabled), root=int(self.root), mode=self.mode)

    def to_dict(self) -> dict:
        return {"enabled": bool(self.enabled), "root": int(self.root), "mode": self.mode}

    @classmethod
    def from_dict(cls, data: Any) -> "ScaleSettings":
        if not isinstance(data, dict):
            return cls()
        mode = str(data.get("mode") or "major")
        if mode not in performance.SCALE_KEYS:
            mode = "major"
        root = int(_clamp(_as_int(data.get("root"), 0), 0, 11))
        return cls(enabled=_as_bool(data.get("enabled"), False), root=root, mode=mode)


@dataclass
class ArpeggiatorSettings:
    """轨道级琶音器：把长音和弦展开为连续单音。"""

    enabled: bool = False
    mode: str = "up"  # up | down | updown | random | as_played
    rate: float = 0.25  # 每步拍数
    gate: float = 0.8  # 门限（步长比例）
    octaves: int = 1

    def is_default(self) -> bool:
        return (
            not self.enabled
            and self.mode == "up"
            and abs(float(self.rate) - 0.25) < 1e-9
            and abs(float(self.gate) - 0.8) < 1e-9
            and int(self.octaves) == 1
        )

    def copy(self) -> "ArpeggiatorSettings":
        return ArpeggiatorSettings(
            enabled=bool(self.enabled),
            mode=self.mode,
            rate=float(self.rate),
            gate=float(self.gate),
            octaves=int(self.octaves),
        )

    def to_dict(self) -> dict:
        return {
            "enabled": bool(self.enabled),
            "mode": self.mode,
            "rate": round(float(self.rate), 4),
            "gate": round(float(self.gate), 4),
            "octaves": int(self.octaves),
        }

    @classmethod
    def from_dict(cls, data: Any) -> "ArpeggiatorSettings":
        if not isinstance(data, dict):
            return cls()
        mode = str(data.get("mode") or "up")
        if mode not in performance.ARP_MODE_KEYS:
            mode = "up"
        return cls(
            enabled=_as_bool(data.get("enabled"), False),
            mode=mode,
            rate=round(_clamp(_as_float(data.get("rate"), 0.25), 0.0625, 4.0), 4),
            gate=round(_clamp(_as_float(data.get("gate"), 0.8), 0.05, 1.0), 4),
            octaves=int(_clamp(_as_int(data.get("octaves"), 1), 1, 4)),
        )


@dataclass
class SamplerSettings:
    """用户采样器设置：采样路径（可相对工程目录）、音高映射范围与最简循环点。"""

    path: str = ""
    root_note: int = 60
    low_note: int = MIDI_MIN
    high_note: int = MIDI_MAX
    loop_start: float = 0.0  # 秒
    loop_end: float = 0.0  # 秒（0 = 不循环 / 播放到结尾）
    loop_enabled: bool = False

    def is_default(self) -> bool:
        return (
            not self.path
            and int(self.root_note) == 60
            and int(self.low_note) == MIDI_MIN
            and int(self.high_note) == MIDI_MAX
            and float(self.loop_start) <= 1e-9
            and float(self.loop_end) <= 1e-9
            and not self.loop_enabled
        )

    def copy(self) -> "SamplerSettings":
        return SamplerSettings(
            path=self.path,
            root_note=int(self.root_note),
            low_note=int(self.low_note),
            high_note=int(self.high_note),
            loop_start=float(self.loop_start),
            loop_end=float(self.loop_end),
            loop_enabled=bool(self.loop_enabled),
        )

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "root_note": int(self.root_note),
            "low_note": int(self.low_note),
            "high_note": int(self.high_note),
            "loop_start": round(float(self.loop_start), 4),
            "loop_end": round(float(self.loop_end), 4),
            "loop_enabled": bool(self.loop_enabled),
        }

    @classmethod
    def from_dict(cls, data: Any) -> "SamplerSettings":
        if not isinstance(data, dict):
            return cls()
        root = int(_clamp(_as_int(data.get("root_note"), 60), 0, 127))
        low = int(_clamp(_as_int(data.get("low_note"), MIDI_MIN), 0, 127))
        high = int(_clamp(_as_int(data.get("high_note"), MIDI_MAX), 0, 127))
        if low > high:
            low, high = high, low
        raw_path = data.get("path")
        path = raw_path.strip()[:1024] if isinstance(raw_path, str) and raw_path.strip() else ""
        loop_start = max(0.0, _as_float(data.get("loop_start"), 0.0))
        loop_end = max(0.0, _as_float(data.get("loop_end"), 0.0))
        if loop_end > 0 and loop_end <= loop_start + 0.005:
            loop_start, loop_end = 0.0, 0.0
        return cls(
            path=path,
            root_note=root,
            low_note=low,
            high_note=high,
            loop_start=round(loop_start, 4),
            loop_end=round(loop_end, 4),
            loop_enabled=_as_bool(data.get("loop_enabled"), False),
        )


def _parse_curve(data: Any, y_lo: float, y_hi: float) -> list[list[float]]:
    return performance.normalize_curve(data, y_lo, y_hi)


def _parse_synth_params(data: Any) -> dict[str, float]:
    if not isinstance(data, dict):
        return {}
    out: dict[str, float] = {}
    for key, value in list(data.items())[:32]:
        name = str(key).strip()[:32]
        if not name:
            continue
        try:
            num = float(value)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(num):
            continue
        num = _clamp(num, -1e5, 1e5)
        out[name] = round(num, 4)
    return out


@dataclass(eq=False)
class Note:
    pitch: int
    start: float  # 拍（四分音符 = 1）
    length: float  # 拍
    velocity: int = DEFAULT_VELOCITY
    lyric: str = ""  # 音节歌词（人声轨按音节演唱，空字符串表示不唱词）
    bend_points: list[list[float]] = field(default_factory=list)  # [[相对起点拍, 半音 -2..2], ...]
    mod_points: list[list[float]] = field(default_factory=list)  # [[相对起点拍, CC1 0..127], ...]

    def copy(self) -> "Note":
        return Note(
            pitch=int(self.pitch),
            start=float(self.start),
            length=float(self.length),
            velocity=int(self.velocity),
            lyric=self.lyric,
            bend_points=[[float(p[0]), float(p[1])] for p in self.bend_points],
            mod_points=[[float(p[0]), float(p[1])] for p in self.mod_points],
        )

    def to_dict(self) -> dict:
        data = {
            "pitch": int(self.pitch),
            "start": round(float(self.start), 6),
            "length": round(float(self.length), 6),
            "velocity": int(self.velocity),
        }
        if self.lyric:
            data["lyric"] = self.lyric
        if self.bend_points:
            data["bend"] = [[round(float(p[0]), 4), round(float(p[1]), 4)] for p in self.bend_points]
        if self.mod_points:
            data["mod"] = [[round(float(p[0]), 4), round(float(p[1]), 4)] for p in self.mod_points]
        return data

    @classmethod
    def from_dict(cls, data: Any, *, drum: bool = False) -> "Note | None":
        if not isinstance(data, dict):
            return None
        pitch = _as_int(data.get("pitch"), -1)
        if drum:
            if pitch not in DRUM_PITCH_TO_NAME:
                return None
        else:
            pitch = int(_clamp(pitch, MIDI_MIN, MIDI_MAX))
        start = max(0.0, _as_float(data.get("start"), 0.0))
        length = max(0.05, _as_float(data.get("length"), 0.25))
        velocity = int(_clamp(_as_int(data.get("velocity"), DEFAULT_VELOCITY), 1, 127))
        lyric = ""
        bend_points: list[list[float]] = []
        mod_points: list[list[float]] = []
        if not drum:
            raw_lyric = data.get("lyric")
            if isinstance(raw_lyric, str):
                lyric = " ".join(raw_lyric.split())[:LYRIC_MAX_LEN]
            bend_points = _parse_curve(data.get("bend"), -performance.BEND_MAX_SEMITONES, performance.BEND_MAX_SEMITONES)
            mod_points = _parse_curve(data.get("mod"), 0.0, performance.MOD_MAX)
        return cls(
            pitch=pitch,
            start=start,
            length=length,
            velocity=velocity,
            lyric=lyric,
            bend_points=bend_points,
            mod_points=mod_points,
        )



@dataclass
class PluginSlot:
    """轨道上的插件槽：乐器插件（替代内置合成器）或插入效果插件。"""
    plugin_id: str  # AU: "au:<type>:<subtype>:<manufacturer>"；VST3: 文件路径标识
    name: str = ""
    format: str = "au"  # "au" | "vst3"
    kind: str = "effect"  # "effect" | "instrument"
    path: str = ""  # VST3: 插件文件或 bundle 路径
    enabled: bool = True
    params: dict[str, float] = field(default_factory=dict)  # 参数 id -> 值
    id: str = field(default_factory=new_id)

    def copy(self) -> "PluginSlot":
        return PluginSlot(
            plugin_id=self.plugin_id,
            name=self.name,
            format=self.format,
            kind=self.kind,
            path=self.path,
            enabled=self.enabled,
            params=dict(self.params),
            id=self.id,
        )

    def to_dict(self) -> dict:
        data: dict[str, Any] = {
            "id": self.id,
            "plugin_id": self.plugin_id,
            "format": self.format,
            "name": self.name,
            "kind": self.kind,
        }
        if self.path:
            data["path"] = self.path
        if not self.enabled:
            data["enabled"] = False
        if self.params:
            clean: dict[str, float] = {}
            for key, value in sorted(self.params.items(), key=lambda kv: _as_int(kv[0], 9999)):
                try:
                    val = float(value)
                except (TypeError, ValueError):
                    continue
                if math.isfinite(val):
                    clean[str(key)] = round(val, 6)
            if clean:
                data["params"] = clean
        return data

    @classmethod
    def from_dict(cls, data: Any, *, expected_kind: str | None = None) -> "PluginSlot | None":
        if not isinstance(data, dict):
            return None
        plugin_id = data.get("plugin_id")
        if not isinstance(plugin_id, str):
            return None
        plugin_id = plugin_id.strip()
        if not plugin_id or len(plugin_id) > 1024:
            return None
        fmt = data.get("format")
        fmt = fmt.strip().lower() if isinstance(fmt, str) else "au"
        if fmt not in PLUGIN_FORMATS:
            fmt = "au"
        kind = data.get("kind")
        kind = kind.strip().lower() if isinstance(kind, str) else ""
        if expected_kind is not None:
            kind = expected_kind
        elif kind not in PLUGIN_KINDS:
            kind = "effect"
        name = data.get("name")
        name = " ".join(name.split())[:80] if isinstance(name, str) else ""
        path = data.get("path")
        path = path.strip()[:1024] if isinstance(path, str) else ""
        enabled = data.get("enabled", True)
        enabled = bool(enabled) if isinstance(enabled, bool) else True
        params: dict[str, float] = {}
        raw_params = data.get("params")
        if isinstance(raw_params, dict):
            for key, value in list(raw_params.items())[:512]:
                if not isinstance(key, str) or not key.strip() or len(key) > 64:
                    continue
                if isinstance(value, bool):
                    continue
                try:
                    val = float(value)
                except (TypeError, ValueError):
                    continue
                if math.isfinite(val):
                    params[key.strip()] = round(val, 6)
        slot_id = data.get("id")
        slot_id = str(slot_id) if isinstance(slot_id, str) and 0 < len(slot_id) <= 64 else new_id()
        return cls(
            plugin_id=plugin_id,
            name=name,
            format=fmt,
            kind=kind,
            path=path,
            enabled=enabled,
            params=params,
            id=slot_id,
        )

@dataclass(eq=False)
class Track:
    id: str
    name: str
    kind: str = "melody"  # "melody" | "drum" | "audio"
    instrument: str = "epiano"
    volume: float = 0.8
    pan: float = 0.0
    mute: bool = False
    solo: bool = False
    notes: list[Note] = field(default_factory=list)
    effect: str = "none"  # "none" | "delay" | "reverb"
    translation: dict[str, str] = field(default_factory=dict)  # 小节序号 -> 该句翻译
    eq: EQSettings = field(default_factory=EQSettings)
    comp: CompSettings = field(default_factory=CompSettings)
    bus: str = ""  # 路由到的总线 id（空 = 主输出）
    effect_mix: float = 1.0  # 轨道效果干湿（0 = 纯干声，1 = 默认湿度）
    sends: list[Send] = field(default_factory=list)  # 发送到返回轨（混响 / 延迟）
    automation: list[AutomationLane] = field(default_factory=list)
    clips: list["Clip"] = field(default_factory=list)  # 片段（区域）；空 = 按小节自动推断
    audio_clips: list["AudioClip"] = field(default_factory=list)  # 音频轨上的音频片段
    synth_params: dict[str, float] = field(default_factory=dict)  # 合成器宏参数覆盖
    arp: ArpeggiatorSettings = field(default_factory=ArpeggiatorSettings)
    scale: ScaleSettings = field(default_factory=ScaleSettings)
    sampler: SamplerSettings = field(default_factory=SamplerSettings)
    bend_curve: list[list[float]] = field(default_factory=list)  # [[绝对拍, 半音 -2..2], ...]
    mod_curve: list[list[float]] = field(default_factory=list)  # [[绝对拍, CC1 0..127], ...]
    aftertouch_curve: list[list[float]] = field(default_factory=list)  # [[绝对拍, 触后 0..127], ...]
    cc_curves: dict[str, list[list[float]]] = field(default_factory=dict)  # CC 号 -> [[拍, 0..127], ...]
    plugin_instrument: PluginSlot | None = None  # 乐器插件（替代内置合成器）
    plugin_effects: list[PluginSlot] = field(default_factory=list)  # 插入效果插件链

    def to_dict(self) -> dict:
        data = {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "instrument": self.instrument,
            "volume": round(float(self.volume), 4),
            "pan": round(float(self.pan), 4),
            "mute": bool(self.mute),
            "solo": bool(self.solo),
            "effect": self.effect,
            "notes": [note.to_dict() for note in self.notes],
        }
        if self.clips:
            data["clips"] = [clip.to_dict() for clip in sorted(self.clips, key=lambda c: c.start)]
        if self.kind == AUDIO_KIND:
            data["audio_clips"] = [clip.to_dict() for clip in sorted(self.audio_clips, key=lambda c: c.start)]
        if self.translation:
            data["translation"] = {str(k): v for k, v in sorted(self.translation.items(), key=lambda kv: int(kv[0]))}
        if not self.eq.is_default():
            data["eq"] = self.eq.to_dict()
        if not self.comp.is_default():
            data["comp"] = self.comp.to_dict()
        if self.bus:
            data["bus"] = self.bus
        if abs(float(self.effect_mix) - 1.0) > 1e-9:
            data["effect_mix"] = round(float(self.effect_mix), 4)
        if self.sends:
            data["sends"] = [
                send.to_dict()
                for send in sorted(self.sends, key=lambda x: RETURN_IDS.index(x.to) if x.to in RETURN_IDS else 99)
                if send.level > 0
            ]
        if self.automation:
            lanes = [lane.to_dict() for lane in sorted(self.automation, key=lambda x: x.param) if lane.points]
            if lanes:
                data["automation"] = lanes
        if self.synth_params:
            data["synth_params"] = {str(k): round(float(v), 4) for k, v in sorted(self.synth_params.items())}
        if not self.arp.is_default():
            data["arp"] = self.arp.to_dict()
        if not self.scale.is_default():
            data["scale"] = self.scale.to_dict()
        if not self.sampler.is_default():
            data["sampler"] = self.sampler.to_dict()
        if self.bend_curve:
            data["bend_curve"] = [[round(float(p[0]), 4), round(float(p[1]), 4)] for p in self.bend_curve]
        if self.mod_curve:
            data["mod_curve"] = [[round(float(p[0]), 4), round(float(p[1]), 4)] for p in self.mod_curve]
        if self.aftertouch_curve:
            data["aftertouch_curve"] = [[round(float(p[0]), 4), round(float(p[1]), 4)] for p in self.aftertouch_curve]
        if self.cc_curves:
            cc_data: dict[str, list[list[float]]] = {}
            for key in sorted(self.cc_curves, key=lambda k: _as_int(k, 999)):
                pts = self.cc_curves[key]
                if pts:
                    cc_data[str(_as_int(key, 0))] = [[round(float(p[0]), 4), round(float(p[1]), 4)] for p in pts]
            if cc_data:
                data["cc_curves"] = cc_data
        if self.plugin_instrument is not None:
            data["plugin_instrument"] = self.plugin_instrument.to_dict()
        if self.plugin_effects:
            slots = [slot.to_dict() for slot in self.plugin_effects[:MAX_PLUGIN_EFFECTS] if isinstance(slot, PluginSlot)]
            if slots:
                data["plugin_effects"] = slots
        return data

    @classmethod
    def from_dict(cls, data: dict, index: int = 0, version: int = PROJECT_VERSION) -> "Track":
        kind = data.get("kind")
        allowed_kinds = ("melody", "drum", AUDIO_KIND) if version >= 4 else ("melody", "drum")
        if kind not in allowed_kinds:
            kind = "melody"
        if kind == "melody":
            default_name = t("旋律")
        elif kind == "drum":
            default_name = t("鼓组")
        else:
            default_name = t("音频")
        name = str(data.get("name") or f"{default_name} {index + 1}").strip() or f"{default_name} {index + 1}"
        if kind == "drum":
            instrument = DRUM_INSTRUMENT
        elif kind == AUDIO_KIND:
            instrument = AUDIO_KIND
        else:
            instrument = data.get("instrument")
            if instrument not in _MELODIC_KEYS:
                instrument = "epiano"
        volume = _clamp(_as_float(data.get("volume"), 0.8), 0.0, 1.0)
        pan = _clamp(_as_float(data.get("pan"), 0.0), -1.0, 1.0)
        effect = data.get("effect")
        if effect not in _EFFECT_KEYS:
            effect = "none"
        notes: list[Note] = []
        raw_notes = data.get("notes")
        if isinstance(raw_notes, list) and kind != AUDIO_KIND:
            for raw in raw_notes:
                note = Note.from_dict(raw, drum=kind == "drum")
                if note is not None:
                    notes.append(note)
        translation: dict[str, str] = {}
        raw_translation = data.get("translation")
        if isinstance(raw_translation, dict):
            for key, value in raw_translation.items():
                bar = _as_int(key, -1)
                line = " ".join(str(value or "").split())[:120]
                if bar >= 0 and line:
                    translation[str(bar)] = line
        sends: list[Send] = []
        raw_sends = data.get("sends")
        if isinstance(raw_sends, list):
            seen_to: set[str] = set()
            for item in raw_sends:
                send = Send.from_dict(item)
                if send is not None and send.to not in seen_to:
                    seen_to.add(send.to)
                    sends.append(send)
            sends.sort(key=lambda x: RETURN_IDS.index(x.to))
        automation: list[AutomationLane] = []
        raw_auto = data.get("automation")
        if isinstance(raw_auto, list):
            seen_params: set[str] = set()
            for item in raw_auto:
                lane = AutomationLane.from_dict(item)
                if lane is not None and lane.param != "master_volume" and lane.param not in seen_params:
                    seen_params.add(lane.param)
                    automation.append(lane)
        bus = data.get("bus")
        bus = bus.strip()[:64] if isinstance(bus, str) else ""
        effect_mix = round(_clamp(_as_float(data.get("effect_mix"), 1.0), 0.0, 1.0), 4)
        clips: list["Clip"] = []
        raw_clips = data.get("clips")
        if isinstance(raw_clips, list) and version >= 3:
            seen_clip: set[str] = set()
            for raw in raw_clips[:64]:
                clip = Clip.from_dict(raw)
                if clip is None:
                    continue
                if clip.id in seen_clip:
                    clip.id = new_id()
                seen_clip.add(clip.id)
                clips.append(clip)
            clips.sort(key=lambda c: c.start)
        audio_clips: list[AudioClip] = []
        raw_audio = data.get("audio_clips")
        if isinstance(raw_audio, list) and version >= 4 and kind == AUDIO_KIND:
            seen_audio: set[str] = set()
            for raw in raw_audio[:AUDIO_MAX_CLIPS_PER_TRACK]:
                aclip = AudioClip.from_dict(raw)
                if aclip is None:
                    continue
                if aclip.id in seen_audio:
                    aclip.id = new_id()
                seen_audio.add(aclip.id)
                audio_clips.append(aclip)
            audio_clips.sort(key=lambda c: c.start)
        synth_params: dict[str, float] = {}
        arp = ArpeggiatorSettings()
        scale = ScaleSettings()
        sampler = SamplerSettings()
        bend_curve: list[list[float]] = []
        mod_curve: list[list[float]] = []
        aftertouch_curve: list[list[float]] = []
        cc_curves: dict[str, list[list[float]]] = {}
        if version >= 5:
            synth_params = _parse_synth_params(data.get("synth_params"))
            arp = ArpeggiatorSettings.from_dict(data.get("arp"))
            scale = ScaleSettings.from_dict(data.get("scale"))
            sampler = SamplerSettings.from_dict(data.get("sampler"))
            if kind != "drum":
                bend_curve = _parse_curve(data.get("bend_curve"), -performance.BEND_MAX_SEMITONES, performance.BEND_MAX_SEMITONES)
                mod_curve = _parse_curve(data.get("mod_curve"), 0.0, performance.MOD_MAX)
                aftertouch_curve = _parse_curve(data.get("aftertouch_curve"), 0.0, performance.AFTERTOUCH_MAX)
                raw_cc = data.get("cc_curves")
                if isinstance(raw_cc, dict):
                    for key, value in list(raw_cc.items())[:16]:
                        cc_num = _as_int(key, -1)
                        if 0 <= cc_num <= 127:
                            pts = _parse_curve(value, 0.0, performance.MOD_MAX)
                            if pts:
                                cc_curves[str(cc_num)] = pts
        plugin_instrument: PluginSlot | None = None
        plugin_effects: list[PluginSlot] = []
        if version >= 6:
            if kind != AUDIO_KIND:
                plugin_instrument = PluginSlot.from_dict(data.get("plugin_instrument"), expected_kind="instrument")
                if plugin_instrument is not None and not plugin_instrument.plugin_id:
                    plugin_instrument = None
            raw_effects = data.get("plugin_effects")
            if isinstance(raw_effects, list):
                for item in raw_effects[:MAX_PLUGIN_EFFECTS]:
                    slot = PluginSlot.from_dict(item, expected_kind="effect")
                    if slot is not None:
                        plugin_effects.append(slot)
        return cls(
            id=str(data.get("id") or new_id()),
            name=name,
            kind=kind,
            instrument=instrument,
            volume=volume,
            pan=pan,
            mute=bool(data.get("mute", False)),
            solo=bool(data.get("solo", False)),
            notes=notes,
            effect=effect,
            translation=translation,
            eq=EQSettings.from_dict(data.get("eq")),
            comp=CompSettings.from_dict(data.get("comp")),
            bus=bus,
            effect_mix=effect_mix,
            sends=sends,
            automation=automation,
            clips=clips,
            audio_clips=audio_clips,
            synth_params=synth_params,
            arp=arp,
            scale=scale,
            sampler=sampler,
            bend_curve=bend_curve,
            mod_curve=mod_curve,
            aftertouch_curve=aftertouch_curve,
            cc_curves=cc_curves,
            plugin_instrument=plugin_instrument,
            plugin_effects=plugin_effects,
        )


@dataclass(eq=False)
class Bus:
    """总线（Bus）轨：把多条轨道编组到同一条总线上统一处理（音量 / 声像 / EQ / 压缩 / 效果）。"""

    id: str = field(default_factory=new_id)
    name: str = ""
    volume: float = 0.8
    pan: float = 0.0
    effect: str = "none"
    eq: EQSettings = field(default_factory=EQSettings)
    comp: CompSettings = field(default_factory=CompSettings)

    def to_dict(self) -> dict:
        data = {
            "id": self.id,
            "name": self.name,
            "volume": round(float(self.volume), 4),
            "pan": round(float(self.pan), 4),
            "effect": self.effect,
        }
        if not self.eq.is_default():
            data["eq"] = self.eq.to_dict()
        if not self.comp.is_default():
            data["comp"] = self.comp.to_dict()
        return data

    def copy(self) -> "Bus":
        return Bus(
            id=self.id,
            name=self.name,
            volume=self.volume,
            pan=self.pan,
            effect=self.effect,
            eq=self.eq.copy(),
            comp=self.comp.copy(),
        )

    @classmethod
    def from_dict(cls, data: Any, index: int = 0) -> "Bus | None":
        if not isinstance(data, dict):
            return None
        effect = data.get("effect")
        if effect not in _EFFECT_KEYS:
            effect = "none"
        default_name = t("总线 {n}", n=index + 1)
        name = str(data.get("name") or default_name).strip()[:40] or default_name
        return cls(
            id=str(data.get("id") or new_id()),
            name=name,
            volume=round(_clamp(_as_float(data.get("volume"), 0.8), 0.0, 1.0), 4),
            pan=round(_clamp(_as_float(data.get("pan"), 0.0), -1.0, 1.0), 4),
            effect=effect,
            eq=EQSettings.from_dict(data.get("eq")),
            comp=CompSettings.from_dict(data.get("comp")),
        )


@dataclass(eq=False)
class ReturnTrack:
    """发送返回轨：只接受发送信号，输出经混响 / 延迟处理后的湿声（level 控制返回电平）。"""

    id: str = "reverb"  # "reverb" | "delay"
    effect: str = "reverb"
    level: float = DEFAULT_RETURN_LEVEL

    def to_dict(self) -> dict:
        return {"id": self.id, "effect": self.effect, "level": round(float(self.level), 4)}

    def copy(self) -> "ReturnTrack":
        return ReturnTrack(id=self.id, effect=self.effect, level=self.level)

    @classmethod
    def from_dict(cls, data: Any, default_id: str = "reverb") -> "ReturnTrack":
        rid = default_id if default_id in RETURN_IDS else "reverb"
        level = DEFAULT_RETURN_LEVEL
        if isinstance(data, dict):
            level = round(_clamp(_as_float(data.get("level"), DEFAULT_RETURN_LEVEL), 0.0, 1.0), 3)
        return cls(id=rid, effect=rid, level=level)


def default_returns() -> list[ReturnTrack]:
    return [ReturnTrack(id=rid, effect=rid) for rid in RETURN_IDS]


@dataclass(eq=False)
class Loop:
    enabled: bool = False
    start_bar: int = 0  # 含
    end_bar: int = DEFAULT_BARS  # 不含

    def to_dict(self) -> dict:
        return {
            "enabled": bool(self.enabled),
            "start_bar": int(self.start_bar),
            "end_bar": int(self.end_bar),
        }

    @classmethod
    def from_dict(cls, data: Any, bars: int) -> "Loop":
        if not isinstance(data, dict):
            return cls(enabled=False, start_bar=0, end_bar=bars)
        start = int(_clamp(_as_int(data.get("start_bar"), 0), 0, bars - 1))
        end = int(_clamp(_as_int(data.get("end_bar"), bars), start + 1, bars))
        return cls(enabled=bool(data.get("enabled", False)), start_bar=start, end_bar=end)


def _valid_hex_color(color: str) -> bool:
    return bool(_HEX_COLOR_RE.match(color or ""))


@dataclass(eq=False)
class Clip:
    """轨道上的片段（区域）。start / length 为拍；loop=True 时把开头 loop_len 拍的内容重复填满整个片段。"""

    id: str = field(default_factory=new_id)
    name: str = ""
    start: float = 0.0
    length: float = 4.0
    color: str = ""
    loop: bool = False
    loop_len: float = 4.0

    def end(self) -> float:
        return self.start + self.length

    def pattern_length(self) -> float:
        length = max(MIN_CLIP_BEATS, float(self.length))
        if self.loop:
            return max(MIN_CLIP_BEATS, min(float(self.loop_len), length))
        return length

    def to_dict(self) -> dict:
        data = {
            "id": self.id,
            "start": round(float(self.start), 4),
            "length": round(float(self.length), 4),
        }
        if self.name:
            data["name"] = self.name
        if self.color:
            data["color"] = self.color
        if self.loop:
            data["loop"] = True
            data["loop_len"] = round(float(self.loop_len), 4)
        return data

    def copy(self) -> "Clip":
        return Clip(
            id=self.id,
            name=self.name,
            start=self.start,
            length=self.length,
            color=self.color,
            loop=self.loop,
            loop_len=self.loop_len,
        )

    @classmethod
    def from_dict(cls, data: Any) -> "Clip | None":
        if not isinstance(data, dict):
            return None
        start = max(0.0, _as_float(data.get("start"), 0.0))
        length = max(MIN_CLIP_BEATS, _as_float(data.get("length"), 4.0))
        name = " ".join(str(data.get("name") or "").split())[:40]
        color = str(data.get("color") or "").strip().lower()
        if not _valid_hex_color(color):
            color = ""
        loop = _as_bool(data.get("loop"), False)
        loop_len = _as_float(data.get("loop_len"), length)
        if loop:
            loop_len = max(MIN_CLIP_BEATS, min(length, loop_len))
        else:
            loop_len = length
        return cls(
            id=str(data.get("id") or new_id()),
            name=name,
            start=round(start, 4),
            length=round(length, 4),
            color=color,
            loop=loop,
            loop_len=round(loop_len, 4),
        )


@dataclass(eq=False)
class Section:
    """段落标记（按小节，bar 从 0 起）。"""

    id: str = field(default_factory=new_id)
    bar: int = 0
    kind: str = "verse"
    name: str = ""

    def display_name(self) -> str:
        return self.name or section_kind_label(self.kind)

    def copy(self) -> "Section":
        return Section(id=self.id, bar=self.bar, kind=self.kind, name=self.name)

    def to_dict(self) -> dict:
        data = {"id": self.id, "bar": int(self.bar), "kind": self.kind}
        if self.name:
            data["name"] = self.name
        return data

    @classmethod
    def from_dict(cls, data: Any) -> "Section | None":
        if not isinstance(data, dict):
            return None
        kind = data.get("kind")
        if kind not in _SECTION_KEYS:
            kind = "custom"
        raw_bar = data.get("bar")
        if isinstance(raw_bar, bool):
            return None
        bar = _as_int(raw_bar, -1)
        if bar < 0:
            return None
        name = " ".join(str(data.get("name") or "").split())[:40]
        return cls(id=str(data.get("id") or new_id()), bar=min(bar, MAX_BARS - 1), kind=kind, name=name)


def section_kind_label(kind: str) -> str:
    for key, label in SECTION_KINDS:
        if key == kind:
            return t(label)
    return t("自定义")


@dataclass(eq=False)
class TempoNode:
    """速度节点：从 beat（拍）开始使用 bpm；ramp 控制到下一节点之间的速度过渡。"""

    beat: float = 0.0
    bpm: float = 120.0
    ramp: str = "hold"

    def normalized_ramp(self) -> str:
        return self.ramp if self.ramp in TEMPO_RAMPS else "hold"

    def to_dict(self) -> dict:
        out = {"beat": round(float(self.beat), 4), "bpm": round(float(self.bpm), 2)}
        ramp = self.normalized_ramp()
        if ramp != "hold":
            out["ramp"] = ramp
        return out

    def copy(self) -> "TempoNode":
        return TempoNode(beat=self.beat, bpm=self.bpm, ramp=self.normalized_ramp())

    @classmethod
    def from_dict(cls, data: Any) -> "TempoNode | None":
        ramp = "hold"
        if isinstance(data, dict):
            beat, bpm = data.get("beat"), data.get("bpm")
            ramp = data.get("ramp", "hold")
        elif isinstance(data, (list, tuple)) and len(data) >= 2:
            beat, bpm = data[0], data[1]
            if len(data) >= 3:
                ramp = data[2]
        else:
            return None
        if isinstance(beat, bool) or isinstance(bpm, bool):
            return None
        try:
            b = float(beat)
            v = float(bpm)
        except (TypeError, ValueError):
            return None
        if not (math.isfinite(b) and math.isfinite(v)):
            return None
        if ramp not in TEMPO_RAMPS:
            ramp = "hold"
        return cls(beat=round(max(0.0, b), 4), bpm=round(_clamp(v, MIN_BPM, MAX_BPM), 2), ramp=ramp)


@dataclass(eq=False)
class TimeSigNode:
    """拍号变化节点：从 bar（小节，从 0 起）开始使用指定拍号。"""

    bar: int = 1
    numerator: int = 4
    denominator: int = 4

    def signature(self) -> list[int]:
        return [int(self.numerator), int(self.denominator)]

    def to_dict(self) -> dict:
        return {"bar": int(self.bar), "numerator": int(self.numerator), "denominator": int(self.denominator)}

    def copy(self) -> "TimeSigNode":
        return TimeSigNode(bar=self.bar, numerator=self.numerator, denominator=self.denominator)

    @classmethod
    def from_dict(cls, data: Any) -> "TimeSigNode | None":
        if not isinstance(data, dict):
            return None
        bar = _as_int(data.get("bar"), -1)
        if bar < 0:
            return None
        num = _as_int(data.get("numerator"), 4)
        den = _as_int(data.get("denominator"), 4)
        if not is_valid_time_signature(num, den):
            return None
        return cls(bar=min(bar, MAX_BARS - 1), numerator=num, denominator=den)


# ---------- 片段（Clip）操作 ----------


def find_clip(track: Track, clip_id: str) -> Clip | None:
    for clip in track.clips:
        if clip.id == clip_id:
            return clip
    return None


def clip_source_notes(track: Track, clip: Clip) -> list[Note]:
    """片段的源音符：普通片段为整段范围内的音符；循环片段为开头 loop_len 拍内的音符。"""
    end = clip.start + clip.pattern_length()
    return [n for n in track.notes if clip.start - 1e-9 <= n.start < end - 1e-9]


def clip_region_notes(track: Track, clip: Clip) -> list[Note]:
    end = clip.start + clip.length
    return [n for n in track.notes if clip.start - 1e-9 <= n.start < end - 1e-9]


def expand_clip(track: Track, clip: Clip) -> list[Note]:
    """片段实际发声的音符（副本）：循环片段把模式重复填满整个片段，末尾不足一轮的部分截断。"""
    if clip.length <= 0:
        return []
    src = clip_source_notes(track, clip)
    clip_end = clip.start + clip.length
    out: list[Note] = []
    if not clip.loop:
        for n in src:
            out.append(n.copy())
        return out
    pattern = clip.pattern_length()
    repeat_start = clip.start
    guard = 0
    while repeat_start < clip_end - 1e-9 and guard < 512:
        guard += 1
        offset = repeat_start - clip.start
        for n in src:
            start = n.start + offset
            if start >= clip_end - 1e-9:
                continue
            length = min(n.length, clip_end - start)
            if length < 0.05:
                continue
            copy_note = n.copy()
            copy_note.start = round(start, 6)
            copy_note.length = round(length, 6)
            out.append(copy_note)
        repeat_start += pattern
    return out


def effective_notes(track: Track) -> list[Note]:
    """轨道实际发声的音符：各片段展开（含循环重复）+ 片段外的自由音符；无片段时直接返回 track.notes。"""
    if not track.clips:
        return list(track.notes)
    result: list[Note] = []
    for clip in track.clips:
        result.extend(expand_clip(track, clip))
    for n in track.notes:
        if any(c.length > 0 and c.start - 1e-9 <= n.start < c.start + c.length - 1e-9 for c in track.clips):
            continue
        result.append(n)
    result.sort(key=lambda n: (n.start, n.pitch))
    return result


def _bar_runs(project: "Project", notes: list[Note]) -> list[tuple[float, float]]:
    occupied: set[int] = set()
    for n in notes:
        bar = project.bar_at_beat(n.start)
        if 0 <= bar < project.bars:
            occupied.add(bar)
    total = project.total_beats
    runs: list[tuple[float, float]] = []
    bar = 0
    while bar < project.bars:
        if bar not in occupied:
            bar += 1
            continue
        run_start = bar
        while bar < project.bars and bar in occupied:
            bar += 1
        start_beat = project.bar_start_beat(run_start)
        end_beat = project.bar_start_beat(bar) if bar < project.bars else total
        if end_beat - start_beat >= MIN_CLIP_BEATS:
            runs.append((round(start_beat, 4), round(end_beat - start_beat, 4)))
    return runs


def visible_clips(project: "Project", track: Track) -> list[Clip]:
    """编排视图显示的片段：已有片段直接返回；否则按“连续有音符的小节”生成临时片段（不修改轨道）。"""
    if track.clips:
        return list(track.clips)
    if not track.notes:
        return []
    return [
        Clip(id="", start=start, length=length, loop_len=length)
        for start, length in _bar_runs(project, track.notes)
    ]


def materialize_clips(project: "Project", track: Track) -> list[Clip]:
    """把隐式片段具体化：轨道没有片段但有音符时，按连续有音符的小节生成普通片段（音符位置不变）。"""
    if track.clips or not track.notes:
        return list(track.clips)
    track.clips = [
        Clip(id=new_id(), start=start, length=length, loop_len=length)
        for start, length in _bar_runs(project, track.notes)
    ]
    return list(track.clips)


def add_clip(
    project: "Project",
    track: Track,
    start: float,
    length: float,
    *,
    name: str = "",
    color: str = "",
    loop: bool = False,
    loop_len: float | None = None,
) -> Clip | None:
    total = project.total_beats
    start = round(max(0.0, min(float(start), total - MIN_CLIP_BEATS)), 4)
    length = round(max(MIN_CLIP_BEATS, min(float(length), total - start)), 4)
    if length < MIN_CLIP_BEATS:
        return None
    color = str(color or "").strip().lower()
    if not _valid_hex_color(color):
        color = ""
    clip = Clip(
        id=new_id(),
        name=" ".join(str(name or "").split())[:40],
        start=start,
        length=length,
        color=color,
        loop=False,
        loop_len=length,
    )
    if loop:
        set_clip_loop(clip, loop_len if loop_len is not None else length)
    track.clips.append(clip)
    track.clips.sort(key=lambda c: c.start)
    return clip


def move_clip(project: "Project", track: Track, clip: Clip, new_start: float) -> bool:
    """移动片段（连同片段范围内的音符）到新的起始拍；超出曲长时钳制。"""
    total = project.total_beats
    new_start = round(max(0.0, min(float(new_start), total - float(clip.length))), 4)
    delta = new_start - clip.start
    if abs(delta) < 1e-9:
        return False
    for n in clip_region_notes(track, clip):
        n.start = round(max(0.0, n.start + delta), 6)
    clip.start = new_start
    track.clips.sort(key=lambda c: c.start)
    return True


def duplicate_clip(project: "Project", track: Track, clip: Clip, new_start: float | None = None) -> Clip | None:
    """复制片段到 new_start（默认紧接在原片段之后）；循环片段会展开为普通片段。"""
    total = project.total_beats
    start = clip.start + clip.length if new_start is None else float(new_start)
    start = round(max(0.0, min(start, total - clip.length)), 4)
    if abs(start - clip.start) < 1e-9:
        return None
    delta = start - clip.start
    new_clip = Clip(
        id=new_id(),
        name=clip.name,
        start=start,
        length=clip.length,
        color=clip.color,
        loop=False,
        loop_len=clip.length,
    )
    new_end = start + new_clip.length
    for n in expand_clip(track, clip):
        if n.start + delta >= new_end - 1e-9:
            continue
        length = min(n.length, max(0.05, new_end - (n.start + delta)))
        pasted = n.copy()
        pasted.start = round(n.start + delta, 6)
        pasted.length = round(length, 6)
        track.notes.append(pasted)
    track.clips.append(new_clip)
    track.clips.sort(key=lambda c: c.start)
    return new_clip


def trim_clip_right(project: "Project", track: Track, clip: Clip, new_end: float) -> bool:
    """裁剪片段右边缘到 new_end（拍）。普通片段会删除超出部分的音符并截断跨边界的音符。"""
    total = project.total_beats
    new_end = round(max(clip.start + MIN_CLIP_BEATS, min(float(new_end), total)), 4)
    new_len = round(new_end - clip.start, 4)
    if abs(new_len - clip.length) < 1e-9:
        return False
    old_end = clip.start + clip.length
    if not clip.loop:
        kept: list[Note] = []
        for n in track.notes:
            if new_end - 1e-9 <= n.start < old_end - 1e-9:
                continue
            if clip.start - 1e-9 <= n.start < new_end - 1e-9 and n.start + n.length > new_end + 1e-9:
                n.length = max(0.05, round(new_end - n.start, 6))
            kept.append(n)
        track.notes = kept
        clip.loop_len = new_len
    else:
        clip.loop_len = min(clip.loop_len, new_len)
    clip.length = new_len
    return True


def trim_clip_left(project: "Project", track: Track, clip: Clip, new_start: float) -> bool:
    """裁剪片段左边缘到 new_start（拍）。普通片段会删除被裁去范围内的音符。"""
    total = project.total_beats
    new_start = round(max(clip.start, min(float(new_start), clip.start + clip.length - MIN_CLIP_BEATS)), 4)
    delta = new_start - clip.start
    if delta < 1e-9:
        return False
    if clip.loop:
        return move_clip(project, track, clip, new_start)
    old_start = clip.start
    track.notes = [n for n in track.notes if not (old_start - 1e-9 <= n.start < new_start - 1e-9)]
    clip.start = new_start
    clip.length = round(clip.length - delta, 4)
    clip.loop_len = clip.length
    return True


def set_clip_loop(clip: Clip, loop_len: float | None) -> bool:
    """开启 / 调整循环重复；loop_len 为 None 或 ≤ 0 表示取消循环。"""
    if loop_len is None or float(loop_len) <= 0:
        if not clip.loop:
            return False
        clip.loop = False
        clip.loop_len = clip.length
        return True
    length = max(MIN_CLIP_BEATS, float(clip.length))
    loop_len = round(max(MIN_CLIP_BEATS, min(length, float(loop_len))), 4)
    if clip.loop and abs(clip.loop_len - loop_len) < 1e-9:
        return False
    clip.loop = True
    clip.loop_len = loop_len
    return True


def rename_clip(clip: Clip, name: str) -> bool:
    clean = " ".join(str(name or "").split())[:40]
    if clean == clip.name:
        return False
    clip.name = clean
    return True


def set_clip_color(clip: Clip, color: str) -> bool:
    color = str(color or "").strip().lower()
    if color and not _valid_hex_color(color):
        return False
    if color == clip.color:
        return False
    clip.color = color
    return True


def delete_clip(track: Track, clip: Clip) -> int:
    """删除片段及片段范围内的全部音符；返回删除的音符数。"""
    end = clip.start + clip.length
    before = len(track.notes)
    track.notes = [n for n in track.notes if not (clip.start - 1e-9 <= n.start < end - 1e-9)]
    track.clips = [c for c in track.clips if c.id != clip.id]
    return before - len(track.notes)


# ---------- 音频片段（AudioClip）与路径 ----------


@dataclass(eq=False)
class AudioTake:
    """同一音频片段的备选录音（take），与片段起点对齐；offset 为时间线起点对应的 take 原音频秒数。"""

    id: str = field(default_factory=new_id)
    name: str = ""
    path: str = ""
    duration: float = 0.0
    offset: float = 0.0

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "path": self.path,
            "duration": round(float(self.duration), 4),
            "offset": round(float(self.offset), 4),
        }

    def copy(self) -> "AudioTake":
        return AudioTake(id=self.id, name=self.name, path=self.path, duration=self.duration, offset=self.offset)

    @classmethod
    def from_dict(cls, data: Any) -> "AudioTake | None":
        if not isinstance(data, dict):
            return None
        raw_path = data.get("path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            return None
        path = raw_path.strip()[:1024]
        name = " ".join(str(data.get("name") or "").split())[:60]
        if not name:
            name = os.path.splitext(os.path.basename(path.replace("\\", "/")))[0][:60] or t("录音")
        return cls(
            id=str(data.get("id") or new_id()),
            name=name,
            path=path,
            duration=round(max(0.0, _as_float(data.get("duration"), 0.0)), 4),
            offset=round(max(0.0, _as_float(data.get("offset"), 0.0)), 4),
        )


def _comp_slice(comp: list, offset_beats: float, new_len: float) -> list[list]:
    """把相对片段起点的拼接分段映射到新片段：原相对拍 r 变为 r - offset_beats，并裁剪到 [0, new_len]。"""
    valid = offset_beats is not None
    if not valid or new_len <= 0:
        return []
    result: list[list] = []
    for seg in comp or []:
        try:
            a = float(seg[0]) - float(offset_beats)
            b = float(seg[1]) - float(offset_beats)
            tid = str(seg[2] or "")
        except (TypeError, ValueError, IndexError):
            continue
        if not tid or tid == "base":
            continue
        a = max(0.0, a)
        b = min(float(new_len), b)
        if b - a > 1e-4:
            result.append([round(a, 4), round(b, 4), tid])
    result.sort(key=lambda x: x[0])
    merged: list[list] = []
    for a, b, tid in result:
        if merged and merged[-1][2] == tid and abs(merged[-1][1] - a) < 1e-4:
            merged[-1][1] = b
        else:
            merged.append([a, b, tid])
    return merged


def _merge_comp_range(comp: list, s: float, e: float, take_id: str) -> list[list]:
    """把 [s, e] 区间设为 take_id（空 = 原始），覆盖已有分段并合并相邻同 take 分段。"""
    s = round(float(s), 4)
    e = round(float(e), 4)
    base_id = "" if take_id in ("base", None) else str(take_id)
    result: list[list] = []
    for seg in comp or []:
        try:
            a, b, tid = float(seg[0]), float(seg[1]), str(seg[2] or "")
        except (TypeError, ValueError, IndexError):
            continue
        if b <= s + 1e-6 or a >= e - 1e-6:
            result.append([round(a, 4), round(b, 4), tid])
            continue
        if a < s - 1e-6:
            result.append([round(a, 4), s, tid])
        if b > e + 1e-6:
            result.append([e, round(b, 4), tid])
    if base_id:
        result.append([s, e, base_id])
    result.sort(key=lambda seg: seg[0])
    merged: list[list] = []
    for seg in result:
        if seg[1] - seg[0] <= 1e-6:
            continue
        if merged and merged[-1][2] == seg[2] and abs(merged[-1][1] - seg[0]) < 1e-4:
            merged[-1][1] = seg[1]
        else:
            merged.append([seg[0], seg[1], seg[2]])
    return merged


def _normalize_comp(raw: Any, length: float, valid_ids: set[str]) -> list[list]:
    """解析并整理拼接分段：裁剪到片段范围、丢弃未知 take、重叠按后者覆盖。"""
    if not isinstance(raw, list):
        return []
    comp: list[list] = []
    length = max(0.0, float(length))
    for item in raw:
        if isinstance(item, dict):
            item = [item.get("start"), item.get("end"), item.get("take")]
        if not isinstance(item, (list, tuple)) or len(item) < 3:
            continue
        try:
            s = float(item[0])
            e = float(item[1])
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(s) and math.isfinite(e)):
            continue
        tid = str(item[2] or "")
        if not tid or tid == "base" or tid not in valid_ids:
            continue
        s = max(0.0, min(s, length))
        e = max(0.0, min(e, length))
        if e - s <= 1e-4:
            continue
        comp = _merge_comp_range(comp, s, e, tid)
    return comp


@dataclass(eq=False)
class AudioClip:
    """音频轨上的音频片段。

    path：音频文件路径（保存时相对工程目录，未保存工程为绝对路径）；
    start / length：在时间线上的起始拍与占用的拍数（按工程 BPM 换算为播放秒数）；
    offset：从原音频的第几秒开始（原音频时间，不受拉伸影响）；
    duration：原音频总时长（秒）；
    stretch：手动时间拉伸（0.5–2.0）；follow_bpm 时还会按 source_bpm / 当前 BPM 自动伸缩；
    fade_in / fade_out：淡入 / 淡出长度（拍）；muted：片段静音；
    reverse / invert：非破坏性片段处理（倒放 / 极性反相），渲染时生效，可随时撤销。
    """

    id: str = field(default_factory=new_id)
    name: str = ""
    path: str = ""
    start: float = 0.0
    length: float = 4.0
    offset: float = 0.0
    duration: float = 0.0
    gain_db: float = 0.0
    fade_in: float = 0.0
    fade_out: float = 0.0
    muted: bool = False
    pitch: float = 0.0
    stretch: float = 1.0
    follow_bpm: bool = False
    source_bpm: float = 0.0
    reverse: bool = False
    invert: bool = False
    takes: list[AudioTake] = field(default_factory=list)  # 同一片段的备选录音（take）
    comp: list[list] = field(default_factory=list)  # [[相对起始拍, 相对结束拍, take_id], ...]；未覆盖区域用原始音频

    def end(self) -> float:
        return self.start + self.length

    def to_dict(self) -> dict:
        data = {
            "id": self.id,
            "start": round(float(self.start), 4),
            "length": round(float(self.length), 4),
            "path": self.path,
            "offset": round(float(self.offset), 4),
            "duration": round(float(self.duration), 4),
        }
        if self.name:
            data["name"] = self.name
        if abs(float(self.gain_db)) > 1e-9:
            data["gain_db"] = round(float(self.gain_db), 2)
        if self.fade_in > 1e-9:
            data["fade_in"] = round(float(self.fade_in), 4)
        if self.fade_out > 1e-9:
            data["fade_out"] = round(float(self.fade_out), 4)
        if self.muted:
            data["muted"] = True
        if abs(float(self.pitch)) > 1e-9:
            data["pitch"] = round(float(self.pitch), 2)
        if abs(float(self.stretch) - 1.0) > 1e-9:
            data["stretch"] = round(float(self.stretch), 4)
        if self.follow_bpm:
            data["follow_bpm"] = True
            data["source_bpm"] = round(float(self.source_bpm), 2)
        if self.reverse:
            data["reverse"] = True
        if self.invert:
            data["invert"] = True
        if self.takes:
            data["takes"] = [take.to_dict() for take in self.takes]
        if self.comp:
            data["comp"] = [list(seg) for seg in self.comp]
        return data

    def copy(self) -> "AudioClip":
        data = self.to_dict()
        data.pop("takes", None)
        data.pop("comp", None)
        cp = AudioClip(**{**data, "id": self.id})
        cp.takes = [take.copy() for take in self.takes]
        cp.comp = [list(seg) for seg in self.comp]
        return cp

    @classmethod
    def from_dict(cls, data: Any) -> "AudioClip | None":
        if not isinstance(data, dict):
            return None
        raw_path = data.get("path")
        if not isinstance(raw_path, str):
            return None
        path = raw_path.strip()
        if not path:
            return None
        start = round(max(0.0, _as_float(data.get("start"), 0.0)), 4)
        length = round(_clamp(_as_float(data.get("length"), 4.0), MIN_CLIP_BEATS, AUDIO_MAX_LENGTH_BEATS), 4)
        offset = round(max(0.0, _as_float(data.get("offset"), 0.0)), 4)
        duration = round(max(0.0, _as_float(data.get("duration"), 0.0)), 4)
        name = " ".join(str(data.get("name") or "").split())[:60]
        if not name:
            name = os.path.splitext(os.path.basename(path.replace("\\", "/")))[0][:60] or t("音频")
        gain_db = round(_clamp(_as_float(data.get("gain_db"), 0.0), *AUDIO_GAIN_RANGE), 2)
        fade_in = round(_clamp(_as_float(data.get("fade_in"), 0.0), 0.0, length), 4)
        fade_out = round(_clamp(_as_float(data.get("fade_out"), 0.0), 0.0, length), 4)
        pitch = round(_clamp(_as_float(data.get("pitch"), 0.0), *AUDIO_PITCH_RANGE), 2)
        stretch = round(_clamp(_as_float(data.get("stretch"), 1.0), *AUDIO_STRETCH_RANGE), 4)
        follow_bpm = _as_bool(data.get("follow_bpm"), False)
        source_bpm = round(_as_float(data.get("source_bpm"), 0.0), 2)
        if source_bpm > 0:
            source_bpm = round(_clamp(source_bpm, *AUDIO_SOURCE_BPM_RANGE), 2)
        else:
            source_bpm = 0.0
        if follow_bpm and source_bpm <= 0:
            follow_bpm = False
        takes: list[AudioTake] = []
        seen_take_ids: set[str] = set()
        raw_takes = data.get("takes")
        if isinstance(raw_takes, list):
            for item in raw_takes:
                take = AudioTake.from_dict(item)
                if take is None:
                    continue
                if take.id in seen_take_ids:
                    take.id = new_id()
                seen_take_ids.add(take.id)
                takes.append(take)
        comp = _normalize_comp(data.get("comp"), length, seen_take_ids)
        return cls(
            id=str(data.get("id") or new_id()),
            name=name,
            path=path[:1024],
            start=start,
            length=length,
            offset=offset,
            duration=duration,
            gain_db=gain_db,
            fade_in=fade_in,
            fade_out=fade_out,
            muted=_as_bool(data.get("muted"), False),
            pitch=pitch,
            stretch=stretch,
            follow_bpm=follow_bpm,
            source_bpm=source_bpm,
            reverse=_as_bool(data.get("reverse"), False),
            invert=_as_bool(data.get("invert"), False),
            takes=takes,
            comp=comp,
        )


def _relative_audio_path(abs_path: str, base_dir: str) -> str:
    """把音频绝对路径转为相对 base_dir 的路径；无法相对化或过长时保留绝对路径。"""
    if not abs_path or not base_dir:
        return abs_path
    try:
        rel = os.path.relpath(abs_path, base_dir)
    except ValueError:
        return abs_path
    rel_posix = rel.replace(os.sep, "/")
    if len(rel) <= 240:
        return rel_posix
    return abs_path


def _same_file(a: str, b: str) -> bool:
    try:
        if os.path.samefile(a, b):
            return True
    except OSError:
        pass
    try:
        sa, sb = os.stat(a), os.stat(b)
        return sa.st_size == sb.st_size and int(sa.st_mtime_ns) == int(sb.st_mtime_ns)
    except OSError:
        return False


def resolve_audio_path(base_dir: str, path: str) -> str:
    """把 .fmc 中存储的音频路径解析为绝对路径（相对路径基于工程目录）。"""
    if not path:
        return ""
    if os.path.isabs(path):
        return os.path.normpath(path)
    return os.path.normpath(os.path.join(base_dir or "", path.replace("/", os.sep)))


def find_audio_clip(track: Track, clip_id: str) -> AudioClip | None:
    for clip in track.audio_clips:
        if clip.id == clip_id:
            return clip
    return None


def audio_clip_take_by_id(clip: AudioClip, take_id: str) -> AudioTake | None:
    if not take_id or take_id == "base":
        return None
    for take in getattr(clip, "takes", []) or []:
        if take.id == take_id:
            return take
    return None


def audio_clip_source_path(clip: AudioClip, take_id: str = "") -> str:
    """拼接分段对应的源音频存储路径；空 / base / 未找到时返回片段原始路径。"""
    take = audio_clip_take_by_id(clip, take_id)
    return take.path if take is not None else clip.path


def audio_clip_source_offset(clip: AudioClip, take_id: str = "") -> float:
    """拼接分段源音频在时间线片段起点处对应的秒数偏移。"""
    take = audio_clip_take_by_id(clip, take_id)
    return float(take.offset) if take is not None else float(clip.offset)


def audio_clip_take_name(clip: AudioClip, take_id: str = "") -> str:
    take = audio_clip_take_by_id(clip, take_id)
    return take.name if take is not None else t("原始")


def audio_clip_comp_ranges(clip: AudioClip) -> list[tuple[float, float, str]]:
    """有效拼接分段（已裁剪到片段范围、跳过原始与未知 take）。"""
    valid = {take.id for take in getattr(clip, "takes", []) or []}
    length = max(0.0, float(clip.length))
    out: list[tuple[float, float, str]] = []
    for seg in getattr(clip, "comp", []) or []:
        try:
            a = max(0.0, min(float(seg[0]), length))
            b = max(0.0, min(float(seg[1]), length))
            tid = str(seg[2] or "")
        except (TypeError, ValueError, IndexError):
            continue
        if tid and tid in valid and b - a > 1e-4:
            out.append((a, b, tid))
    out.sort(key=lambda x: x[0])
    return out


def audio_clip_comp_segments(clip: AudioClip) -> list[tuple[float, float, str]]:
    """把拼接结果展开成覆盖整个片段的连续分段（未覆盖区域 take_id 为空 = 原始音频）。"""
    length = max(0.0, float(clip.length))
    segments: list[tuple[float, float, str]] = []
    pos = 0.0
    for a, b, tid in audio_clip_comp_ranges(clip):
        if a > pos + 1e-4:
            segments.append((pos, a, ""))
        start = max(a, pos)
        if b > start + 1e-4:
            segments.append((start, b, tid))
            pos = b
    if pos < length - 1e-4:
        segments.append((pos, length, ""))
    return segments


def set_audio_comp_segment(clip: AudioClip, rel_start: float, rel_end: float, take_id: str = "") -> bool:
    """在片段相对拍区间 [rel_start, rel_end] 使用指定 take（空 = 原始音频）；返回是否变化。"""
    length = max(0.0, float(clip.length))
    s = round(max(0.0, min(float(rel_start), length)), 4)
    e = round(max(0.0, min(float(rel_end), length)), 4)
    if e - s <= 1e-4:
        return False
    tid = str(take_id or "")
    if tid == "base":
        tid = ""
    if tid and audio_clip_take_by_id(clip, tid) is None:
        return False
    old = [list(seg) for seg in (clip.comp or [])]
    new = _merge_comp_range(old, s, e, tid)
    if new == old:
        return False
    clip.comp = new
    return True


def clear_audio_comp(clip: AudioClip) -> bool:
    if not getattr(clip, "comp", None):
        return False
    clip.comp = []
    return True


def normalize_audio_comp(clip: AudioClip) -> None:
    valid = {take.id for take in getattr(clip, "takes", []) or []}
    clip.comp = _normalize_comp(clip.comp, float(clip.length), valid)


def add_audio_take(
    project: "Project",
    clip: AudioClip,
    source_path: str,
    *,
    name: str = "",
    duration: float | None = None,
) -> AudioTake:
    """给片段添加一条备选录音（take），路径按工程目录相对化。"""
    from . import audio_io

    abs_src = os.path.abspath(source_path)
    if duration is None:
        duration = audio_io.audio_duration(abs_src)
    take_name = " ".join(str(name or "").split())[:60]
    if not take_name:
        take_name = os.path.splitext(os.path.basename(abs_src))[0][:60] or t("录音")
    existing = {take.name for take in clip.takes}
    if take_name in existing:
        n = 2
        while f"{take_name} ({n})" in existing:
            n += 1
        take_name = f"{take_name} ({n})"[:60]
    take = AudioTake(
        id=new_id(),
        name=take_name,
        path=_relative_audio_path(abs_src, project.base_dir),
        duration=round(max(0.0, float(duration)), 4),
        offset=0.0,
    )
    clip.takes.append(take)
    return take


def remove_audio_take(clip: AudioClip, take_id: str) -> bool:
    """删除一条 take，并把使用它的拼接分段恢复为原始音频。"""
    before = len(clip.takes)
    clip.takes = [take for take in clip.takes if take.id != take_id]
    if len(clip.takes) == before:
        return False
    clip.comp = [list(seg) for seg in (clip.comp or []) if str(seg[2]) != take_id]
    normalize_audio_comp(clip)
    return True


def audio_clip_effective_stretch(clip: AudioClip, bpm: float) -> float:
    """片段的有效时间拉伸系数：手动拉伸 ×（跟随 BPM 时 source_bpm / 当前 BPM），限制在 0.25–4.0。"""
    stretch = _clamp(float(clip.stretch), *AUDIO_STRETCH_RANGE)
    if clip.follow_bpm and clip.source_bpm > 0 and bpm > 0:
        stretch *= float(clip.source_bpm) / float(bpm)
    return _clamp(stretch, *AUDIO_STRETCH_EFFECTIVE_RANGE)


def audio_clip_source_bounds(clip: AudioClip, bpm: float) -> tuple[float, float]:
    """片段在原音频（秒）中占用的区间 [offset, offset + 需消耗的源秒数]。"""
    stretch = audio_clip_effective_stretch(clip, bpm)
    out_seconds = float(clip.length) * 60.0 / max(1.0, float(bpm))
    src = out_seconds / stretch
    end = float(clip.offset) + src
    if clip.duration > 0:
        end = min(end, float(clip.duration))
    return max(0.0, float(clip.offset)), max(float(clip.offset), end)


def add_audio_clip(
    project: "Project",
    track: Track,
    source_path: str,
    start_beat: float = 0.0,
    *,
    name: str = "",
    duration: float | None = None,
) -> AudioClip:
    """把音频文件加入音频轨（读取时长，按当前 BPM 计算默认拍数，路径相对工程目录）。"""
    from . import audio_io

    abs_src = os.path.abspath(source_path)
    if duration is None:
        duration = audio_io.audio_duration(abs_src)
    duration = max(0.0, float(duration))
    bpm = project.bpm_at_beat(max(0.0, float(start_beat)))
    length_beats = max(MIN_CLIP_BEATS, duration * bpm / 60.0) if duration > 0 else MIN_CLIP_BEATS
    total = project.total_beats
    start = round(_clamp(float(start_beat), 0.0, max(0.0, total - MIN_CLIP_BEATS)), 4)
    length = round(min(length_beats, max(MIN_CLIP_BEATS, total - start)), 4)
    stored_path = _relative_audio_path(abs_src, project.base_dir)
    clip = AudioClip(
        id=new_id(),
        name=" ".join(str(name or "").split())[:60] or os.path.splitext(os.path.basename(abs_src))[0][:60] or t("音频"),
        path=stored_path,
        start=start,
        length=length,
        offset=0.0,
        duration=round(duration, 4),
    )
    track.audio_clips.append(clip)
    track.audio_clips.sort(key=lambda c: c.start)
    return clip


def move_audio_clip(project: "Project", clip: AudioClip, new_start: float) -> bool:
    total = project.total_beats
    new_start = round(_clamp(float(new_start), 0.0, max(0.0, total - float(clip.length))), 4)
    if abs(new_start - clip.start) < 1e-9:
        return False
    clip.start = new_start
    return True


def _audio_length_limit(clip: AudioClip, offset: float, bpm: float) -> float:
    """从 offset（原音频秒）起最多可播放的拍数；duration 未知（≤0）时返回无限大。"""
    if clip.duration <= 0:
        return float("inf")
    remain = max(0.0, float(clip.duration) - max(0.0, offset))
    stretch = audio_clip_effective_stretch(clip, bpm)
    return remain * stretch * bpm / 60.0


def trim_audio_clip_right(project: "Project", clip: AudioClip, new_end: float) -> bool:
    """裁剪片段右边缘到 new_end（拍），不超过原音频可用长度（倒放片段向源起点方向扩展）。"""
    total = project.total_beats
    bpm = project.bpm_at_beat(clip.start)
    if clip.reverse:
        if clip.duration <= 0:
            max_end = total
        else:
            stretch = audio_clip_effective_stretch(clip, bpm)
            max_len = clip.length + max(0.0, clip.offset) * stretch * bpm / 60.0
            max_end = min(total, clip.start + max_len)
    else:
        max_len = _audio_length_limit(clip, clip.offset, bpm)
        max_end = min(total, clip.start + max_len)
    new_end = round(_clamp(float(new_end), clip.start + MIN_CLIP_BEATS, max(clip.start + MIN_CLIP_BEATS, max_end)), 4)
    new_len = round(new_end - clip.start, 4)
    if new_len < MIN_CLIP_BEATS or abs(new_len - clip.length) < 1e-9:
        return False
    if clip.reverse:
        stretch = audio_clip_effective_stretch(clip, bpm)
        new_offset = clip.offset - (new_len - clip.length) * 60.0 / bpm * stretch
        clip.offset = round(max(0.0, new_offset), 4)
    clip.length = new_len
    clip.fade_in = min(clip.fade_in, new_len)
    clip.fade_out = min(clip.fade_out, new_len)
    if getattr(clip, "comp", None):
        clip.comp = _comp_slice(clip.comp, 0.0, new_len)
    return True


def audio_clip_left_room(clip: AudioClip, bpm: float) -> float:
    """片段左边缘还能向左扩展/裁剪的拍数（受原音频可用长度限制）。"""
    if clip.duration <= 0:
        return float("inf")
    stretch = audio_clip_effective_stretch(clip, bpm)
    if clip.reverse:
        _start_s, end_s = audio_clip_source_bounds(clip, bpm)
        room_s = max(0.0, float(clip.duration) - end_s)
    else:
        room_s = max(0.0, float(clip.offset))
    return room_s * stretch * bpm / 60.0


def trim_audio_clip_left(project: "Project", clip: AudioClip, new_start: float) -> bool:
    """裁剪片段左边缘到 new_start（拍）：普通片段向右裁剪会前移原音频起点（向左最多到 offset=0）；
    倒放片段左边缘对应源末尾，裁剪只改变源窗口长度（向左最多到原音频结尾）。"""
    total = project.total_beats
    bpm = project.bpm_at_beat(min(clip.start, max(0.0, float(new_start))))
    stretch = audio_clip_effective_stretch(clip, bpm)
    old_end = clip.start + clip.length
    max_left = clip.start - audio_clip_left_room(clip, bpm)
    lo = max(0.0, max_left)
    hi = old_end - MIN_CLIP_BEATS
    if hi < lo:
        return False
    new_start = round(_clamp(float(new_start), lo, hi), 4)
    delta = new_start - clip.start
    if abs(delta) < 1e-9:
        return False
    new_len = round(old_end - new_start, 4)
    if new_len < MIN_CLIP_BEATS:
        return False
    if not clip.reverse:
        new_offset = clip.offset + delta * 60.0 / bpm * stretch
        clip.offset = round(max(0.0, new_offset), 4)
        src_delta = delta * 60.0 / bpm * stretch
        for take in getattr(clip, "takes", []) or []:
            take.offset = round(max(0.0, float(take.offset) + src_delta), 4)
    clip.start = new_start
    clip.length = new_len
    clip.fade_in = min(clip.fade_in, new_len)
    clip.fade_out = min(clip.fade_out, new_len)
    if getattr(clip, "comp", None):
        clip.comp = _comp_slice(clip.comp, delta, new_len)
    return True


def split_audio_clip(project: "Project", track: Track, clip: AudioClip, at_beat: float) -> AudioClip | None:
    """在 at_beat 处把音频片段一分为二；返回右侧新片段，不在片段内部时返回 None。"""
    lo = clip.start + MIN_CLIP_BEATS
    hi = clip.start + clip.length - MIN_CLIP_BEATS
    at = round(float(at_beat), 4)
    if at < lo - 1e-9 or at > hi + 1e-9:
        return None
    bpm = project.bpm_at_beat(clip.start)
    stretch = audio_clip_effective_stretch(clip, bpm)
    left_len = round(at - clip.start, 4)
    right_len = round(clip.start + clip.length - at, 4)
    if left_len < MIN_CLIP_BEATS or right_len < MIN_CLIP_BEATS:
        return None
    consumed_left = left_len * 60.0 / bpm * stretch
    right = AudioClip(
        id=new_id(),
        name=clip.name,
        path=clip.path,
        start=at,
        length=right_len,
        offset=round(clip.offset + consumed_left, 4),
        duration=clip.duration,
        gain_db=clip.gain_db,
        fade_in=0.0,
        fade_out=min(clip.fade_out, right_len),
        muted=clip.muted,
        pitch=clip.pitch,
        stretch=clip.stretch,
        follow_bpm=clip.follow_bpm,
        source_bpm=clip.source_bpm,
        reverse=clip.reverse,
        invert=clip.invert,
        takes=[take.copy() for take in getattr(clip, "takes", []) or []],
    )
    old_comp = [list(seg) for seg in getattr(clip, "comp", []) or []]
    consumed_left_s = left_len * 60.0 / bpm * stretch
    if not clip.reverse:
        for take in right.takes:
            take.offset = round(max(0.0, float(take.offset) + consumed_left_s), 4)
    right.comp = _comp_slice(old_comp, left_len, right_len)
    if clip.reverse:
        # 倒放时时间线左半对应源窗口后段：交换两个片段的源偏移以保持听感连续
        consumed_right = right_len * 60.0 / bpm * stretch
        right.offset = round(clip.offset, 4)
        clip.offset = round(min(clip.duration, clip.offset + consumed_right) if clip.duration > 0
                            else clip.offset + consumed_right, 4)
        for take in clip.takes:
            take.offset = round(max(0.0, float(take.offset) + consumed_right), 4)
    clip.length = left_len
    clip.fade_in = min(clip.fade_in, left_len)
    clip.fade_out = 0.0 if clip.fade_out > left_len else clip.fade_out
    clip.comp = _comp_slice(old_comp, 0.0, left_len)
    track.audio_clips.append(right)
    track.audio_clips.sort(key=lambda c: c.start)
    return right


def duplicate_audio_clip(project: "Project", track: Track, clip: AudioClip, new_start: float | None = None) -> AudioClip | None:
    total = project.total_beats
    start = clip.start + clip.length if new_start is None else float(new_start)
    start = round(_clamp(start, 0.0, max(0.0, total - MIN_CLIP_BEATS)), 4)
    if abs(start - clip.start) < 1e-9:
        return None
    length = min(clip.length, max(MIN_CLIP_BEATS, total - start))
    new_clip = clip.copy()
    new_clip.id = new_id()
    new_clip.start = start
    new_clip.length = round(length, 4)
    new_clip.fade_in = min(new_clip.fade_in, new_clip.length)
    new_clip.fade_out = min(new_clip.fade_out, new_clip.length)
    track.audio_clips.append(new_clip)
    track.audio_clips.sort(key=lambda c: c.start)
    return new_clip


def delete_audio_clip(track: Track, clip: AudioClip) -> bool:
    before = len(track.audio_clips)
    track.audio_clips = [c for c in track.audio_clips if c.id != clip.id]
    return len(track.audio_clips) != before


@dataclass(eq=False)
class BarRange:
    """复制出的一段小节内容（拍 / 小节索引均相对于区间起点）。"""

    start_bar: int = 0
    bars: int = 0
    beats: float = 0.0
    notes: dict[str, list[Note]] = field(default_factory=dict)
    clips: dict[str, list[Clip]] = field(default_factory=dict)
    audio_clips: dict[str, list[AudioClip]] = field(default_factory=dict)
    track_auto: dict[str, list[AutomationLane]] = field(default_factory=dict)
    master_auto: list[AutomationLane] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)
    tempo: list[TempoNode] = field(default_factory=list)
    sigs: list[TimeSigNode] = field(default_factory=list)
    chords: dict[str, str] = field(default_factory=dict)


@dataclass(eq=False)
class Project:
    title: str = "未命名工程"
    bpm: float = 120.0
    time_signature: list[int] = field(default_factory=lambda: [4, 4])
    bars: int = DEFAULT_BARS
    loop: Loop = field(default_factory=Loop)
    master_volume: float = 0.8
    metronome: bool = False
    tracks: list[Track] = field(default_factory=list)
    master_limiter: bool = True
    buses: list[Bus] = field(default_factory=list)
    returns: list[ReturnTrack] = field(default_factory=default_returns)
    automation: list[AutomationLane] = field(default_factory=list)  # 工程级（主音量）自动化
    sections: list[Section] = field(default_factory=list)  # 段落标记
    tempo_map: list[TempoNode] = field(default_factory=list)  # 多点速度变化（空 = 固定 bpm）
    time_signature_map: list[TimeSigNode] = field(default_factory=list)  # 按小节的拍号变化
    master: MasterSettings = field(default_factory=MasterSettings)  # 母带处理链（EQ / 压缩 / 限幅 / 响度）
    chords: dict[str, str] = field(default_factory=dict)  # 小节序号 -> 和弦标记（如 "C" / "Am7"）
    base_dir: str = field(default="", repr=False, compare=False)  # 工程文件所在目录（瞬态，不序列化）

    @property
    def beats_per_bar(self) -> float:
        num, den = self.time_signature
        return time_signature_beats(num, den)

    @property
    def total_beats(self) -> float:
        if not self.time_signature_map:
            return float(self.bars * self.beats_per_bar)
        return self.bar_start_beat(self.bars)

    # ---------- 拍号 / 小节换算 ----------

    def _sig_beats(self, sig: list[int] | tuple[int, int] | TimeSigNode) -> float:
        if isinstance(sig, TimeSigNode):
            num, den = sig.numerator, sig.denominator
        else:
            num, den = sig[0], sig[1]
        return time_signature_beats(num, den)

    def time_sig_nodes(self) -> list[TimeSigNode]:
        """生效的拍号节点（按小节升序，包含 0 号基准节点，去掉连续重复）。"""
        result = [TimeSigNode(bar=0, numerator=int(self.time_signature[0]), denominator=int(self.time_signature[1]))]
        for node in sorted(self.time_signature_map, key=lambda n: n.bar):
            if not (0 < node.bar < self.bars):
                continue
            if node.numerator == result[-1].numerator and node.denominator == result[-1].denominator:
                continue
            result.append(node)
        return result

    def signature_at_bar(self, bar: int) -> list[int]:
        bar = int(bar)
        active = [int(self.time_signature[0]), int(self.time_signature[1])]
        if not self.time_signature_map:
            return active
        for node in sorted(self.time_signature_map, key=lambda n: n.bar):
            if node.bar <= bar:
                active = [node.numerator, node.denominator]
            else:
                break
        return active

    def signature_at_beat(self, beat: float) -> list[int]:
        return self.signature_at_bar(self.bar_at_beat(beat))

    def bar_beats(self, bar: int) -> float:
        return self._sig_beats(self.signature_at_bar(bar))

    def bar_start_beat(self, bar: int) -> float:
        bar = int(_clamp(bar, 0, max(self.bars, 0)))
        if bar <= 0:
            return 0.0
        if not self.time_signature_map:
            return float(bar) * self.beats_per_bar
        nodes = self.time_sig_nodes()
        total = 0
        for i, node in enumerate(nodes):
            lo = node.bar
            hi = nodes[i + 1].bar if i + 1 < len(nodes) else self.bars
            upto = min(hi, bar)
            if upto > lo:
                total += (upto - lo) * self._sig_beats(node)
            if bar <= hi:
                break
        return float(total)

    def bar_at_beat(self, beat: float) -> int:
        beat = max(0.0, float(beat))
        if not self.time_signature_map:
            bpb = max(_MIN_BAR_BEATS, self.beats_per_bar)
            return int(_clamp(math.floor(beat / bpb + 1e-9), 0, self.bars - 1))
        lo, hi = 0, self.bars - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.bar_start_beat(mid) <= beat + 1e-9:
                lo = mid
            else:
                hi = mid - 1
        return lo

    def bars_for_beat(self, beat: float) -> int:
        """覆盖到给定拍（拍结束于小节边界时计入该小节）所需的小节数，不受当前小节数限制。"""
        beat = max(0.0, float(beat))
        span = 0.0
        for bar in range(MAX_BARS):
            span += self.bar_beats(bar)
            if span > beat - 1e-9:
                return bar + 1
        return MAX_BARS

    def bar_range_beats(self, start_bar: int, end_bar: int) -> tuple[float, float]:
        start_bar = int(_clamp(start_bar, 0, self.bars))
        end_bar = int(_clamp(end_bar, 0, self.bars))
        start_beat = self.bar_start_beat(start_bar)
        end_beat = self.total_beats if end_bar >= self.bars else self.bar_start_beat(end_bar)
        return start_beat, end_beat

    # ---------- 速度映射与时间换算 ----------

    def tempo_nodes(self) -> list[TempoNode]:
        """生效的速度节点（按拍升序，首个节点在 0 拍）。"""
        base = float(self.bpm)
        nodes = sorted((n for n in self.tempo_map if n.beat >= -1e-9), key=lambda n: n.beat)
        result: list[TempoNode] = []
        for node in nodes:
            beat = max(0.0, float(node.beat))
            ramp = node.ramp if node.ramp in TEMPO_RAMPS else "hold"
            if result and abs(beat - result[-1].beat) < 1e-9:
                result[-1] = TempoNode(beat=result[-1].beat, bpm=float(node.bpm), ramp=ramp)
                continue
            result.append(TempoNode(beat=round(beat, 4), bpm=float(node.bpm), ramp=ramp))
        if not result:
            return [TempoNode(beat=0.0, bpm=base)]
        if result[0].beat > 1e-9:
            result.insert(0, TempoNode(beat=0.0, bpm=base))
        return result

    @staticmethod
    def _ramp_bpm(v0: float, v1: float, ramp: str, x: float) -> float:
        x = _clamp(float(x), 0.0, 1.0)
        if ramp == "hold":
            return float(v0)
        if ramp == "linear":
            return float(v0) + (float(v1) - float(v0)) * x
        s = x * x * (3.0 - 2.0 * x)
        return float(v0) + (float(v1) - float(v0)) * s

    @classmethod
    def _ramp_seconds(cls, beats: float, v0: float, v1: float, ramp: str, x: float = 1.0) -> float:
        """求从段首到拍比例 x 的秒数；hold 为常量，linear/ease 为平滑速度曲线。"""
        beats = float(beats)
        if beats <= 0.0 or x <= 0.0:
            return 0.0
        x = min(1.0, float(x))
        v0 = float(v0)
        v1 = float(v1)
        if ramp == "hold" or abs(v1 - v0) < 1e-9:
            return beats * x * 60.0 / v0
        if ramp == "linear":
            vt = v0 + (v1 - v0) * x
            return beats * 60.0 / (v1 - v0) * math.log(vt / v0)
        # ease：对 smoothstep 速度曲线做 8 点高斯求积，精度足以支持秒级反算
        total = 0.0
        half = x * 0.5
        for xi, wi in _GAUSS8_NODES:
            pos = half * (xi + 1.0)
            total += wi * (1.0 / cls._ramp_bpm(v0, v1, "ease", pos))
        return beats * 60.0 * half * total

    @classmethod
    def _ramp_beat_fraction(cls, beats: float, v0: float, v1: float, ramp: str, seconds: float) -> float:
        """已知段内秒数，反求拍比例（用于播放头/定位）。"""
        beats = float(beats)
        seconds = float(seconds)
        if beats <= 0.0 or seconds <= 0.0:
            return 0.0
        v0 = float(v0)
        v1 = float(v1)
        total_sec = cls._ramp_seconds(beats, v0, v1, ramp, 1.0)
        if total_sec <= 0.0:
            return 0.0
        if seconds >= total_sec:
            return 1.0
        if ramp == "hold" or abs(v1 - v0) < 1e-9:
            return _clamp(seconds * v0 / (60.0 * beats), 0.0, 1.0)
        if ramp == "linear":
            vt = v0 * math.exp(seconds * (v1 - v0) / (60.0 * beats))
            return _clamp((vt - v0) / (v1 - v0), 0.0, 1.0)
        lo, hi = 0.0, 1.0
        for _ in range(32):
            mid = 0.5 * (lo + hi)
            if cls._ramp_seconds(beats, v0, v1, "ease", mid) < seconds:
                lo = mid
            else:
                hi = mid
        return 0.5 * (lo + hi)

    def bpm_at_beat(self, beat: float) -> float:
        beat = float(beat)
        nodes = self.tempo_nodes()
        if len(nodes) == 1 or beat <= nodes[0].beat:
            return float(nodes[0].bpm)
        for i, node in enumerate(nodes):
            nxt = nodes[i + 1] if i + 1 < len(nodes) else None
            if nxt is None or beat <= nxt.beat + 1e-9:
                if nxt is None or beat < nxt.beat - 1e-9:
                    if nxt is not None and node.normalized_ramp() != "hold" and nxt.beat > node.beat + 1e-9:
                        x = (beat - node.beat) / (nxt.beat - node.beat)
                        return self._ramp_bpm(node.bpm, nxt.bpm, node.normalized_ramp(), x)
                    if node.beat <= beat + 1e-9:
                        return float(node.bpm)
                return float(nxt.bpm)
        return float(nodes[-1].bpm)

    def beat_to_seconds(self, beat: float) -> float:
        beat = float(beat)
        if beat <= 0.0:
            return 0.0
        nodes = self.tempo_nodes()
        seconds = 0.0
        for i, node in enumerate(nodes):
            if i + 1 >= len(nodes):
                return seconds + (beat - node.beat) * 60.0 / float(node.bpm)
            nxt = nodes[i + 1]
            seg_beats = float(nxt.beat - node.beat)
            if beat <= nxt.beat + 1e-9:
                x = _clamp((beat - node.beat) / seg_beats, 0.0, 1.0) if seg_beats > 1e-9 else 1.0
                return seconds + self._ramp_seconds(seg_beats, node.bpm, nxt.bpm, node.normalized_ramp(), x)
            seconds += self._ramp_seconds(seg_beats, node.bpm, nxt.bpm, node.normalized_ramp(), 1.0)
        return seconds

    def seconds_to_beat(self, seconds: float) -> float:
        seconds = float(seconds)
        if seconds <= 0.0:
            return 0.0
        nodes = self.tempo_nodes()
        elapsed = 0.0
        for i, node in enumerate(nodes):
            if i + 1 >= len(nodes):
                return float(node.beat) + (seconds - elapsed) * float(node.bpm) / 60.0
            nxt = nodes[i + 1]
            seg_beats = float(nxt.beat - node.beat)
            ramp = node.normalized_ramp()
            seg = self._ramp_seconds(seg_beats, node.bpm, nxt.bpm, ramp, 1.0)
            if seconds < elapsed + seg - 1e-12:
                x = self._ramp_beat_fraction(seg_beats, node.bpm, nxt.bpm, ramp, seconds - elapsed)
                return float(node.beat) + seg_beats * x
            elapsed += seg
        return float(nodes[-1].beat) + (seconds - elapsed) * float(nodes[-1].bpm) / 60.0

    def song_seconds(self) -> float:
        return self.beat_to_seconds(self.total_beats)

    def set_tempo_map(self, nodes: Any) -> bool:
        """设置速度映射（节点为 (拍, BPM[, 过渡]) / TempoNode / dict）；空或仅 0 拍一个节点等价于固定 BPM。"""
        cleaned: dict[float, tuple[float, str]] = {}
        for item in nodes or []:
            ramp = "hold"
            if isinstance(item, TempoNode):
                beat, bpm = item.beat, item.bpm
                ramp = item.ramp
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                beat, bpm = item[0], item[1]
                if len(item) >= 3:
                    ramp = item[2]
            elif isinstance(item, dict):
                beat, bpm = item.get("beat"), item.get("bpm")
                ramp = item.get("ramp", "hold")
            else:
                continue
            if isinstance(beat, bool) or isinstance(bpm, bool):
                continue
            try:
                b = round(max(0.0, float(beat)), 4)
                v = round(_clamp(float(bpm), MIN_BPM, MAX_BPM), 2)
            except (TypeError, ValueError):
                continue
            if math.isfinite(b) and math.isfinite(v):
                cleaned[b] = (v, ramp if ramp in TEMPO_RAMPS else "hold")
        if not cleaned:
            changed = bool(self.tempo_map)
            self.tempo_map = []
            return changed
        if 0.0 not in cleaned:
            cleaned[0.0] = (float(self.bpm), "hold")
        ordered = [TempoNode(beat=b, bpm=cleaned[b][0], ramp=cleaned[b][1]) for b in sorted(cleaned)][:MAX_TEMPO_NODES]
        if ordered:
            ordered[-1].ramp = "hold"
        new_bpm = round(float(ordered[0].bpm), 2)
        if len(ordered) == 1:
            changed = bool(self.tempo_map) or abs(float(self.bpm) - new_bpm) > 1e-9
            self.tempo_map = []
            self.bpm = new_bpm
            return changed
        new_map = [TempoNode(beat=n.beat, bpm=n.bpm, ramp=n.ramp) for n in ordered]
        if [n.to_dict() for n in new_map] == [n.to_dict() for n in self.tempo_map] and abs(float(self.bpm) - new_bpm) <= 1e-9:
            return False
        self.tempo_map = new_map
        self.bpm = new_bpm
        return True

    def set_base_bpm(self, bpm: float) -> bool:
        """修改基准 BPM（同时也是速度映射 0 拍节点的速度）；保留两位小数以支持 Link 等浮点速度。"""
        try:
            value = round(float(_clamp(float(bpm), MIN_BPM, MAX_BPM)), 2)
        except (TypeError, ValueError):
            return False
        if not math.isfinite(value):
            return False
        if self.tempo_map:
            nodes = self.tempo_nodes()
            if abs(nodes[0].bpm - value) < 1e-9:
                return False
            nodes[0].bpm = value
            self.tempo_map = nodes
            self.bpm = value
            return True
        if abs(float(self.bpm) - value) < 1e-9:
            return False
        self.bpm = value
        return True

    def set_time_signature_map(self, nodes: Any) -> bool:
        """设置拍号变化（节点为 (小节, 分子, 分母) / TimeSigNode / dict）；0 小节节点修改基准拍号。"""
        base = [int(self.time_signature[0]), int(self.time_signature[1])]
        base_candidate: list[int] | None = None
        cleaned: dict[int, list[int]] = {}
        for item in nodes or []:
            if isinstance(item, TimeSigNode):
                bar, num, den = item.bar, item.numerator, item.denominator
            elif isinstance(item, (list, tuple)) and len(item) >= 3:
                bar, num, den = item[0], item[1], item[2]
            elif isinstance(item, dict):
                bar, num, den = item.get("bar"), item.get("numerator"), item.get("denominator")
            else:
                continue
            if isinstance(bar, bool):
                continue
            try:
                b = int(round(float(bar)))
                sig = [int(round(float(num))), int(round(float(den)))]
            except (TypeError, ValueError):
                continue
            if not is_valid_time_signature(sig[0], sig[1]) or b < 0 or b >= self.bars:
                continue
            if b == 0:
                base_candidate = sig
            else:
                cleaned[b] = sig
        new_base = list(base_candidate or base)
        new_map: list[TimeSigNode] = []
        prev = new_base
        for bar in sorted(cleaned)[:MAX_SIG_NODES]:
            sig = cleaned[bar]
            if sig == prev:
                continue
            new_map.append(TimeSigNode(bar=bar, numerator=sig[0], denominator=sig[1]))
            prev = sig
        changed = new_base != base or [n.to_dict() for n in new_map] != [n.to_dict() for n in self.time_signature_map]
        if not changed:
            return False
        self.time_signature = new_base
        self.time_signature_map = new_map
        self.trim_notes()
        self.clamp_loop()
        return True

    @classmethod
    def new_default(cls) -> "Project":
        project = cls(title=t("未命名工程"))
        project.tracks = [
            Track(id=new_id(), name=t("钢琴"), kind="melody", instrument="epiano"),
            Track(id=new_id(), name=t("鼓组"), kind="drum", instrument=DRUM_INSTRUMENT, volume=0.9),
        ]
        project.loop = Loop(enabled=False, start_bar=0, end_bar=project.bars)
        return project

    def next_track_name(self, kind: str) -> str:
        if kind == "melody":
            base = t("旋律")
        elif kind == "drum":
            base = t("鼓组")
        else:
            base = t("音频")
        existing = {t.name for t in self.tracks}
        number = 1
        while f"{base} {number}" in existing:
            number += 1
        return f"{base} {number}"

    def next_bus_name(self) -> str:
        existing = {b.name for b in self.buses}
        number = 1
        while t("总线 {n}", n=number) in existing:
            number += 1
        return t("总线 {n}", n=number)

    def bus_by_id(self, bus_id: str) -> "Bus | None":
        for bus in self.buses:
            if bus.id == bus_id:
                return bus
        return None

    def bus_tracks(self, bus_id: str) -> list[Track]:
        return [track for track in self.tracks if track.bus == bus_id]

    def add_bus(self) -> "Bus | None":
        if len(self.buses) >= MAX_BUSES:
            return None
        bus = Bus(id=new_id(), name=self.next_bus_name())
        self.buses.append(bus)
        return bus

    def route_track(self, track: Track, bus_id: str) -> bool:
        """把轨道路由到总线（bus_id 为空表示回到主输出）；未知总线或循环路由返回 False。"""
        bus_id = str(bus_id or "")
        if not bus_id:
            track.bus = ""
            return True
        if bus_id == track.id or self.bus_by_id(bus_id) is None:
            return False
        track.bus = bus_id
        return True

    def remove_bus(self, bus_id: str) -> list[Track]:
        """删除总线，其下轨道回到主输出；返回受影响的轨道。"""
        self.buses = [b for b in self.buses if b.id != bus_id]
        affected = [track for track in self.tracks if track.bus == bus_id]
        for track in affected:
            track.bus = ""
        return affected

    # ---------- 音频文件管理（外部引用 / 收集 / 重定位） ----------

    def audio_clips(self) -> list[tuple[Track, AudioClip]]:
        result: list[tuple[Track, AudioClip]] = []
        for track in self.tracks:
            if track.kind == AUDIO_KIND:
                for clip in track.audio_clips:
                    result.append((track, clip))
        return result

    def audio_clip_abs_path(self, clip: AudioClip) -> str:
        return resolve_audio_path(self.base_dir, clip.path)

    def missing_audio_clips(self) -> list[tuple[Track, AudioClip]]:
        return [
            (track, clip)
            for track, clip in self.audio_clips()
            if not clip.path or not os.path.isfile(self.audio_clip_abs_path(clip))
        ]

    def audio_take_abs_path(self, clip: AudioClip, take: AudioTake) -> str:
        return resolve_audio_path(self.base_dir, take.path)

    def missing_audio_takes(self) -> list[tuple[Track, AudioClip, AudioTake]]:
        result: list[tuple[Track, AudioClip, AudioTake]] = []
        for track, clip in self.audio_clips():
            for take in getattr(clip, "takes", []) or []:
                if not take.path or not os.path.isfile(self.audio_take_abs_path(clip, take)):
                    result.append((track, clip, take))
        return result

    def relocate_audio_take(self, clip: AudioClip, take: AudioTake, new_abs_path: str) -> bool:
        abs_new = os.path.abspath(new_abs_path)
        if not os.path.isfile(abs_new):
            return False
        take.path = _relative_audio_path(abs_new, self.base_dir)
        return True

    def sampler_abs_path(self, track: Track) -> str:
        return resolve_audio_path(self.base_dir, track.sampler.path)

    def missing_sampler_tracks(self) -> list[Track]:
        """乐器为采样器但采样文件缺失 / 未设置的轨道（渲染时该轨静音，不阻塞保存）。"""
        result: list[Track] = []
        for track in self.tracks:
            if track.instrument != SAMPLER_INSTRUMENT:
                continue
            path = self.sampler_abs_path(track)
            if not path or not os.path.isfile(path):
                result.append(track)
        return result

    def relocate_sampler(self, track: Track, new_abs_path: str) -> bool:
        abs_new = os.path.abspath(new_abs_path)
        if not os.path.isfile(abs_new):
            return False
        track.sampler.path = _relative_audio_path(abs_new, self.base_dir)
        return True

    def chord_at_bar(self, bar: int) -> str:
        return self.chords.get(str(int(bar)), "")

    def set_chord(self, bar: int, symbol: str) -> bool:
        bar = int(bar)
        if bar < 0 or bar >= self.bars:
            return False
        text = " ".join(str(symbol or "").split())[:24]
        key = str(bar)
        if not text:
            if key in self.chords:
                del self.chords[key]
                return True
            return False
        if self.chords.get(key) == text:
            return False
        self.chords[key] = text
        return True

    def relocate_audio(self, clip: AudioClip, new_abs_path: str) -> bool:
        """把缺失的音频片段重新指向新的文件（路径按工程目录相对化）。"""
        abs_new = os.path.abspath(new_abs_path)
        if not os.path.isfile(abs_new):
            return False
        clip.path = _relative_audio_path(abs_new, self.base_dir)
        return True

    def rebase_audio(self, old_dir: str, new_dir: str) -> None:
        """工程目录变化（另存为）后，把音频 / 采样相对路径从旧目录基准换算到新目录基准。"""
        new_abs = os.path.abspath(new_dir)
        for _track, clip in self.audio_clips():
            if clip.path:
                abs_path = resolve_audio_path(old_dir, clip.path)
                clip.path = _relative_audio_path(abs_path, new_abs)
            for take in getattr(clip, "takes", []) or []:
                if take.path:
                    abs_path = resolve_audio_path(old_dir, take.path)
                    take.path = _relative_audio_path(abs_path, new_abs)
        for track in self.tracks:
            if track.sampler.path:
                abs_path = resolve_audio_path(old_dir, track.sampler.path)
                track.sampler.path = _relative_audio_path(abs_path, new_abs)

    def collect_files(self, dest_dir: str) -> list[str]:
        """收集文件：把工程引用的音频复制到 dest_dir/audio/ 并改写引用；返回新复制的文件列表。"""
        dest_dir = os.path.abspath(dest_dir)
        audio_dir = os.path.join(dest_dir, "audio")
        os.makedirs(audio_dir, exist_ok=True)
        mapping: dict[str, str] = {}
        copied: list[str] = []
        for _track, clip in self.audio_clips():
            src = self.audio_clip_abs_path(clip)
            if not src or not os.path.isfile(src):
                raise ValueError(t("找不到音频文件：{path}", path=clip.path))
            if src in mapping:
                clip.path = mapping[src]
                continue
            base = os.path.basename(src)
            stem, ext = os.path.splitext(base)
            target = os.path.join(audio_dir, base)
            n = 2
            while os.path.exists(target) and not _same_file(src, target):
                target = os.path.join(audio_dir, f"{stem}-{n}{ext}")
                n += 1
            if not os.path.exists(target):
                shutil.copy2(src, target)
                copied.append(target)
            rel = _relative_audio_path(target, dest_dir)
            mapping[src] = rel
            clip.path = rel
        for _track, clip in self.audio_clips():
            for take in getattr(clip, "takes", []) or []:
                src = self.audio_take_abs_path(clip, take)
                if not src or not os.path.isfile(src):
                    raise ValueError(t("找不到音频文件：{path}", path=take.path))
                if src in mapping:
                    take.path = mapping[src]
                    continue
                base = os.path.basename(src)
                stem, ext = os.path.splitext(base)
                target = os.path.join(audio_dir, base)
                n = 2
                while os.path.exists(target) and not _same_file(src, target):
                    target = os.path.join(audio_dir, f"{stem}-{n}{ext}")
                    n += 1
                if not os.path.exists(target):
                    shutil.copy2(src, target)
                    copied.append(target)
                rel = _relative_audio_path(target, dest_dir)
                mapping[src] = rel
                take.path = rel
        sampler_mapping: dict[str, str] = {}
        sampler_tracks = [tr for tr in self.tracks if tr.instrument == SAMPLER_INSTRUMENT and tr.sampler.path]
        if sampler_tracks:
            samples_dir = os.path.join(dest_dir, "samples")
            os.makedirs(samples_dir, exist_ok=True)
            for track in sampler_tracks:
                src = self.sampler_abs_path(track)
                if not src or not os.path.isfile(src):
                    raise ValueError(t("找不到采样文件：{path}", path=track.sampler.path))
                if src in sampler_mapping:
                    track.sampler.path = sampler_mapping[src]
                    continue
                base = os.path.basename(src)
                stem, ext = os.path.splitext(base)
                target = os.path.join(samples_dir, base)
                n = 2
                while os.path.exists(target) and not _same_file(src, target):
                    target = os.path.join(samples_dir, f"{stem}-{n}{ext}")
                    n += 1
                if not os.path.exists(target):
                    shutil.copy2(src, target)
                    copied.append(target)
                rel = _relative_audio_path(target, dest_dir)
                sampler_mapping[src] = rel
                track.sampler.path = rel
        self.base_dir = dest_dir
        return copied

    def trim_notes(self) -> None:
        """裁剪超出曲长的音符 / 片段 / 段落 / 映射节点。"""
        total = self.total_beats
        for track in self.tracks:
            kept: list[Note] = []
            for note in track.notes:
                if note.start >= total - 1e-9:
                    continue
                if note.length > total - note.start:
                    note.length = max(0.05, total - note.start)
                kept.append(note)
            track.notes = kept
            clips: list[Clip] = []
            for clip in track.clips:
                clip.start = round(max(0.0, float(clip.start)), 4)
                if clip.start >= total - 1e-9:
                    continue
                clip.length = round(min(float(clip.length), total - clip.start), 4)
                if clip.length < MIN_CLIP_BEATS:
                    continue
                if clip.loop:
                    clip.loop_len = round(max(MIN_CLIP_BEATS, min(float(clip.loop_len), clip.length)), 4)
                else:
                    clip.loop_len = clip.length
                clips.append(clip)
            clips.sort(key=lambda c: c.start)
            track.clips = clips
            audio_kept: list[AudioClip] = []
            for aclip in track.audio_clips:
                aclip.start = round(max(0.0, float(aclip.start)), 4)
                if aclip.start >= total - 1e-9:
                    continue
                aclip.length = round(min(float(aclip.length), total - aclip.start), 4)
                if aclip.length < MIN_CLIP_BEATS:
                    continue
                aclip.fade_in = round(max(0.0, min(float(aclip.fade_in), aclip.length)), 4)
                aclip.fade_out = round(max(0.0, min(float(aclip.fade_out), aclip.length)), 4)
                if getattr(aclip, "comp", None):
                    normalize_audio_comp(aclip)
                audio_kept.append(aclip)
            audio_kept.sort(key=lambda c: c.start)
            track.audio_clips = audio_kept
        sections: list[Section] = []
        seen_bar: set[int] = set()
        for sec in sorted(self.sections, key=lambda s: s.bar):
            sec.bar = int(_clamp(sec.bar, 0, self.bars - 1))
            if sec.bar in seen_bar:
                continue
            seen_bar.add(sec.bar)
            sections.append(sec)
        self.sections = sections
        tempo: list[TempoNode] = []
        for node in sorted(self.tempo_map, key=lambda n: n.beat):
            beat = round(float(node.beat), 4)
            if beat < 0 or beat >= total - 1e-9:
                continue
            node.beat = beat
            node.bpm = round(_clamp(float(node.bpm), MIN_BPM, MAX_BPM), 2)
            if tempo and abs(tempo[-1].beat - beat) < 1e-9:
                tempo[-1] = node
            else:
                tempo.append(node)
        if len(tempo) == 1 and tempo[0].beat <= 1e-9:
            self.bpm = round(float(tempo[0].bpm), 2)
            tempo = []
        self.tempo_map = tempo
        sigs: list[TimeSigNode] = []
        base = [int(self.time_signature[0]), int(self.time_signature[1])]
        prev = base
        for node in sorted(self.time_signature_map, key=lambda n: n.bar):
            if not (0 < node.bar < self.bars):
                continue
            sig = [node.numerator, node.denominator]
            if not is_valid_time_signature(sig[0], sig[1]) or sig == prev:
                continue
            prev = sig
            sigs.append(node)
            if len(sigs) >= MAX_SIG_NODES:
                break
        self.time_signature_map = sigs
        if self.chords:
            self.chords = {
                str(bar): symbol
                for bar, symbol in self.chords.items()
                if 0 <= _as_int(bar, -1) < self.bars and isinstance(symbol, str) and symbol.strip()
            }

    def clamp_loop(self) -> None:
        loop = self.loop
        loop.start_bar = int(_clamp(loop.start_bar, 0, self.bars - 1))
        loop.end_bar = int(_clamp(loop.end_bar, loop.start_bar + 1, self.bars))

    # ---------- 段落标记 ----------

    def section_by_id(self, section_id: str) -> Section | None:
        for sec in self.sections:
            if sec.id == section_id:
                return sec
        return None

    def section_at_bar(self, bar: int) -> Section | None:
        for sec in self.sections:
            if sec.bar == int(bar):
                return sec
        return None

    def add_section(self, bar: int, kind: str = "verse", name: str = "") -> Section:
        """在 bar（从 0 起）添加段落标记；该小节已有标记时更新其类型与名称。"""
        bar = int(_clamp(int(bar), 0, self.bars - 1))
        if kind not in _SECTION_KEYS:
            kind = "custom"
        clean = " ".join(str(name or "").split())[:40]
        existing = self.section_at_bar(bar)
        if existing is not None:
            existing.kind = kind
            existing.name = clean
            return existing
        sec = Section(id=new_id(), bar=bar, kind=kind, name=clean)
        self.sections.append(sec)
        self.sections.sort(key=lambda s: s.bar)
        return sec

    def update_section(self, section_id: str, *, name: str | None = None, kind: str | None = None, bar: int | None = None) -> bool:
        sec = self.section_by_id(section_id)
        if sec is None:
            return False
        changed = False
        if kind is not None and kind in _SECTION_KEYS and kind != sec.kind:
            sec.kind = kind
            changed = True
        if name is not None:
            clean = " ".join(str(name).split())[:40]
            if clean != sec.name:
                sec.name = clean
                changed = True
        if bar is not None:
            changed = self._place_section(sec, int(bar)) or changed
        return changed

    def _place_section(self, sec: Section, new_bar: int) -> bool:
        new_bar = int(_clamp(int(new_bar), 0, self.bars - 1))
        if new_bar == sec.bar:
            return False
        other = self.section_at_bar(new_bar)
        if other is not None and other is not sec:
            other.bar, sec.bar = sec.bar, new_bar
        else:
            sec.bar = new_bar
        self.sections.sort(key=lambda s: s.bar)
        return True

    def move_section(self, section_id: str, new_bar: int) -> bool:
        """把段落移动到 new_bar（0 起）；若目标小节已有段落则两者互换。"""
        sec = self.section_by_id(section_id)
        if sec is None:
            return False
        return self._place_section(sec, int(new_bar))

    def remove_section(self, section_id: str) -> bool:
        before = len(self.sections)
        self.sections = [s for s in self.sections if s.id != section_id]
        return len(self.sections) != before

    def section_span(self, section: Section) -> tuple[int, int]:
        """段落覆盖的小节范围 [start_bar, end_bar)：到下一个段落（或曲尾）为止。"""
        end_bar = self.bars
        for sec in sorted(self.sections, key=lambda s: s.bar):
            if sec.bar > section.bar:
                end_bar = sec.bar
                break
        return section.bar, end_bar

    def set_loop_to_section(self, section_id: str) -> bool:
        """把循环区设为该段落的小节范围并开启循环。"""
        sec = self.section_by_id(section_id)
        if sec is None:
            return False
        start_bar, end_bar = self.section_span(sec)
        self.loop.start_bar = int(_clamp(start_bar, 0, self.bars - 1))
        self.loop.end_bar = int(_clamp(max(end_bar, self.loop.start_bar + 1), self.loop.start_bar + 1, self.bars))
        self.loop.enabled = True
        return True

    # ---------- 结构操作（复制 / 粘贴 / 插入 / 删除 / 移动 / 加倍 / 减半） ----------

    def _shift_beats(self, at_beat: float, delta: float) -> None:
        for track in self.tracks:
            for note in track.notes:
                if note.start >= at_beat - 1e-9:
                    note.start = round(note.start + delta, 6)
            for clip in track.clips:
                if clip.start >= at_beat - 1e-9:
                    clip.start = round(clip.start + delta, 4)
            for aclip in track.audio_clips:
                if aclip.start >= at_beat - 1e-9:
                    aclip.start = round(aclip.start + delta, 4)
            for lane in track.automation:
                lane.points = [
                    [round(b + delta, 4) if b >= at_beat - 1e-9 else b, v] for b, v in lane.points
                ]
        for lane in self.automation:
            lane.points = [
                [round(b + delta, 4) if b >= at_beat - 1e-9 else b, v] for b, v in lane.points
            ]
        for node in self.tempo_map:
            if node.beat >= at_beat - 1e-9:
                node.beat = round(node.beat + delta, 4)

    def _shift_bars(self, at_bar: int, delta: int) -> None:
        for sec in self.sections:
            if sec.bar >= at_bar:
                sec.bar += delta
        for node in self.time_signature_map:
            if node.bar >= at_bar:
                node.bar += delta
        if self.chords:
            shifted: dict[str, str] = {}
            for key, symbol in self.chords.items():
                bar = _as_int(key, -1)
                if bar < 0:
                    continue
                if bar >= at_bar:
                    bar += delta
                shifted[str(bar)] = symbol
            self.chords = shifted

    @staticmethod
    def _delete_auto_points(lanes: list[AutomationLane], start: float, end: float, span: float) -> None:
        for lane in lanes:
            points: list[list[float]] = []
            for b, v in lane.points:
                if start - 1e-9 <= b < end - 1e-9:
                    continue
                if b >= end - 1e-9:
                    points.append([round(b - span, 4), float(v)])
                else:
                    points.append([float(b), float(v)])
            points.sort(key=lambda p: p[0])
            lane.points = points
            lane.beziers = _clamp_beziers(lane.beziers, max(0, len(points) - 1))

    @staticmethod
    def _merge_lanes(target: Any, incoming: list[AutomationLane]) -> None:
        for lane in incoming:
            if not lane.points:
                continue
            existing = get_lane(target, lane.param)
            by_beat: dict[float, float] = {}
            if existing is not None:
                for b, v in existing.points:
                    by_beat[round(float(b), 4)] = float(v)
            for b, v in lane.points:
                by_beat[round(float(b), 4)] = float(v)
            mode = existing.mode if existing is not None else lane.mode
            curves = None if existing is not None else [list(p) for p in lane.beziers]
            set_lane(target, lane.param, [[b, v] for b, v in sorted(by_beat.items())], mode, curves)

    def _apply_tempo_plan(self, nodes: list[TempoNode]) -> None:
        merged: list[TempoNode] = []
        for node in sorted(nodes, key=lambda n: n.beat):
            beat = round(max(0.0, float(node.beat)), 4)
            bpm = round(_clamp(float(node.bpm), MIN_BPM, MAX_BPM), 2)
            ramp = node.ramp if node.ramp in TEMPO_RAMPS else "hold"
            if merged and abs(merged[-1].beat - beat) < 1e-9:
                merged[-1] = TempoNode(beat=beat, bpm=bpm, ramp=ramp)
            else:
                merged.append(TempoNode(beat=beat, bpm=bpm, ramp=ramp))
        if not merged:
            return
        if merged[0].beat > 1e-9:
            merged.insert(0, TempoNode(beat=0.0, bpm=float(self.bpm)))
        self.bpm = round(float(merged[0].bpm), 2)
        if len(merged) == 1:
            self.tempo_map = []
        else:
            self.tempo_map = merged

    def _apply_sig_plan(self, base: list[int], nodes: list[TimeSigNode]) -> None:
        self.time_signature = [int(base[0]), int(base[1])]
        prev = self.time_signature
        result: list[TimeSigNode] = []
        for node in sorted(nodes, key=lambda n: n.bar):
            if not (0 < node.bar < self.bars):
                continue
            sig = [node.numerator, node.denominator]
            if not is_valid_time_signature(sig[0], sig[1]) or sig == prev:
                continue
            prev = sig
            result.append(TimeSigNode(bar=node.bar, numerator=sig[0], denominator=sig[1]))
        self.time_signature_map = result

    def copy_bars(self, start_bar: int, end_bar: int) -> BarRange | None:
        """复制 [start_bar, end_bar) 小节的全部内容（所有轨道 / 片段 / 自动化 / 段落 / 速度与拍号）。"""
        start_bar = int(start_bar)
        end_bar = int(end_bar)
        if start_bar < 0 or end_bar > self.bars or end_bar <= start_bar:
            return None
        start_beat, end_beat = self.bar_range_beats(start_bar, end_bar)
        span = end_beat - start_beat
        snap = BarRange(start_bar=start_bar, bars=end_bar - start_bar, beats=round(span, 4))
        for track in self.tracks:
            notes: list[Note] = []
            for n in track.notes:
                if start_beat - 1e-9 <= n.start < end_beat - 1e-9:
                    cut_note = n.copy()
                    cut_note.start = round(n.start - start_beat, 6)
                    cut_note.length = round(min(n.length, end_beat - n.start), 6)
                    notes.append(cut_note)
            if notes:
                snap.notes[track.id] = notes
            clips: list[Clip] = []
            for c in track.clips:
                cs, ce = c.start, c.start + c.length
                if ce <= start_beat + 1e-9 or cs >= end_beat - 1e-9:
                    continue
                rel_start = round(max(cs, start_beat) - start_beat, 4)
                rel_end = round(min(ce, end_beat) - start_beat, 4)
                if rel_end - rel_start < MIN_CLIP_BEATS:
                    continue
                full = cs >= start_beat - 1e-9 and ce <= end_beat + 1e-9
                copy_c = Clip(
                    id=new_id(),
                    name=c.name,
                    start=rel_start,
                    length=round(rel_end - rel_start, 4),
                    color=c.color,
                    loop=bool(c.loop and full),
                    loop_len=round(rel_end - rel_start, 4),
                )
                if copy_c.loop:
                    copy_c.loop_len = round(min(float(c.loop_len), copy_c.length), 4)
                clips.append(copy_c)
            if clips:
                snap.clips[track.id] = clips
            audio_copies: list[AudioClip] = []
            for ac in track.audio_clips:
                cs, ce = ac.start, ac.start + ac.length
                if ce <= start_beat + 1e-9 or cs >= end_beat - 1e-9:
                    continue
                rel_start = round(max(cs, start_beat) - start_beat, 4)
                rel_end = round(min(ce, end_beat) - start_beat, 4)
                if rel_end - rel_start < MIN_CLIP_BEATS:
                    continue
                skip_beats = max(cs, start_beat) - cs
                bpm = self.bpm_at_beat(max(0.0, cs))
                stretch = audio_clip_effective_stretch(ac, bpm)
                copy_a = ac.copy()
                copy_a.id = new_id()
                copy_a.start = rel_start
                copy_a.length = round(rel_end - rel_start, 4)
                skip_s = skip_beats * 60.0 / max(1.0, bpm) * stretch
                copy_a.offset = round(ac.offset + skip_s, 4)
                copy_a.takes = [take.copy() for take in getattr(ac, "takes", []) or []]
                for take in copy_a.takes:
                    take.offset = round(max(0.0, float(take.offset) + skip_s), 4)
                copy_a.comp = _comp_slice(getattr(ac, "comp", []) or [], skip_beats, copy_a.length)
                if skip_beats > 1e-9:
                    copy_a.fade_in = 0.0
                if rel_end < round(ce - start_beat, 4) - 1e-9:
                    copy_a.fade_out = 0.0
                copy_a.fade_in = min(copy_a.fade_in, copy_a.length)
                copy_a.fade_out = min(copy_a.fade_out, copy_a.length)
                audio_copies.append(copy_a)
            if audio_copies:
                snap.audio_clips[track.id] = audio_copies
            lanes: list[AutomationLane] = []
            for lane in track.automation:
                pts = [
                    [round(b - start_beat, 4), float(v)]
                    for b, v in lane.points
                    if start_beat - 1e-9 <= b < end_beat - 1e-9
                ]
                if pts:
                    lanes.append(AutomationLane(
                        param=lane.param, points=pts, mode=lane.mode,
                        beziers=[list(p) for p in _clamp_beziers(lane.beziers, max(0, len(pts) - 1))],
                    ))
            if lanes:
                snap.track_auto[track.id] = lanes
        master: list[AutomationLane] = []
        for lane in self.automation:
            pts = [
                [round(b - start_beat, 4), float(v)]
                for b, v in lane.points
                if start_beat - 1e-9 <= b < end_beat - 1e-9
            ]
            if pts:
                master.append(AutomationLane(
                    param=lane.param, points=pts, mode=lane.mode,
                    beziers=[list(p) for p in _clamp_beziers(lane.beziers, max(0, len(pts) - 1))],
                ))
        snap.master_auto = master
        snap.sections = [
            Section(id=new_id(), bar=s.bar - start_bar, kind=s.kind, name=s.name)
            for s in self.sections
            if start_bar <= s.bar < end_bar
        ]
        tempo: list[TempoNode] = []
        for node in self.tempo_nodes():
            if start_beat - 1e-9 <= node.beat < end_beat - 1e-9:
                beat = round(node.beat - start_beat, 4)
                if tempo and abs(tempo[-1].beat - beat) < 1e-9:
                    tempo[-1] = TempoNode(beat=beat, bpm=node.bpm, ramp=node.ramp)
                else:
                    tempo.append(TempoNode(beat=beat, bpm=node.bpm, ramp=node.ramp))
        if not tempo or tempo[0].beat > 1e-9:
            tempo.insert(0, TempoNode(beat=0.0, bpm=self.bpm_at_beat(start_beat)))
        snap.tempo = tempo
        sigs: list[TimeSigNode] = []
        for node in self.time_sig_nodes():
            if start_bar <= node.bar < end_bar:
                sigs.append(TimeSigNode(bar=node.bar - start_bar, numerator=node.numerator, denominator=node.denominator))
        if not sigs or sigs[0].bar > 0:
            s0 = self.signature_at_bar(start_bar)
            sigs.insert(0, TimeSigNode(bar=0, numerator=s0[0], denominator=s0[1]))
        snap.sigs = sigs
        for key, symbol in self.chords.items():
            bar = _as_int(key, -1)
            if start_bar <= bar < end_bar:
                snap.chords[str(bar - start_bar)] = symbol
        return snap

    def paste_bars(self, snapshot: BarRange | None, at_bar: int) -> bool:
        """在 at_bar 前插入复制的小节内容（原位置及之后的内容整体后移）。"""
        if snapshot is None or snapshot.bars <= 0:
            return False
        at_bar = int(_clamp(int(at_bar), 0, self.bars))
        if self.bars + snapshot.bars > MAX_BARS:
            return False
        original_bars = self.bars
        original_total = self.total_beats
        at_beat = self.bar_start_beat(at_bar)
        delta_beats = float(snapshot.beats)
        delta_bars = int(snapshot.bars)
        if at_beat > original_total + 1e-9:
            return False
        tempo_after = self.bpm_at_beat(at_beat)
        sig_after = self.signature_at_bar(at_bar) if at_bar < original_bars else None
        old_base = [int(self.time_signature[0]), int(self.time_signature[1])]

        # 速度映射计划
        tempo_plan: list[TempoNode] = []
        for node in self.tempo_nodes():
            if node.beat >= at_beat - 1e-9:
                tempo_plan.append(TempoNode(beat=round(node.beat + delta_beats, 4), bpm=node.bpm, ramp=node.ramp))
            else:
                tempo_plan.append(node.copy())
        snap_base_bpm = snapshot.tempo[0].bpm if snapshot.tempo else tempo_after
        tempo_plan.append(TempoNode(beat=round(at_beat, 4), bpm=snap_base_bpm, ramp=snapshot.tempo[0].ramp if snapshot.tempo else "hold"))
        for node in snapshot.tempo:
            if node.beat > 1e-9:
                tempo_plan.append(TempoNode(beat=round(at_beat + node.beat, 4), bpm=node.bpm, ramp=node.ramp))
        if at_bar < original_bars:
            tempo_plan.append(TempoNode(beat=round(at_beat + delta_beats, 4), bpm=tempo_after))
        tempo_clean: list[TempoNode] = []
        for node in sorted(tempo_plan, key=lambda n: n.beat):
            if tempo_clean and abs(tempo_clean[-1].beat - node.beat) < 1e-9:
                tempo_clean[-1] = node
            elif not tempo_clean and node.beat > 1e-9:
                tempo_clean.append(TempoNode(beat=0.0, bpm=float(self.bpm)))
                tempo_clean.append(node)
            else:
                tempo_clean.append(node)
        if len(tempo_clean) > MAX_TEMPO_NODES:
            return False

        # 拍号计划
        new_base = list(old_base)
        sig_plan: list[TimeSigNode] = []
        snap0 = snapshot.sigs[0] if snapshot.sigs else TimeSigNode(bar=0, numerator=old_base[0], denominator=old_base[1])
        if at_bar == 0 and [snap0.numerator, snap0.denominator] != old_base:
            new_base = [snap0.numerator, snap0.denominator]
        for node in self.time_sig_nodes():
            if node.bar == 0:
                continue
            if node.bar >= at_bar:
                sig_plan.append(TimeSigNode(bar=node.bar + delta_bars, numerator=node.numerator, denominator=node.denominator))
            else:
                sig_plan.append(node.copy())
        prev_sig = new_base
        for node in snapshot.sigs:
            bar = at_bar + node.bar
            sig = [node.numerator, node.denominator]
            if bar == 0:
                continue
            if bar > 0 and sig != prev_sig:
                sig_plan.append(TimeSigNode(bar=bar, numerator=sig[0], denominator=sig[1]))
                prev_sig = sig
        if at_bar < original_bars and sig_after is not None and sig_after != prev_sig:
            sig_plan.append(TimeSigNode(bar=at_bar + delta_bars, numerator=sig_after[0], denominator=sig_after[1]))
        new_bars = original_bars + delta_bars
        sig_clean: list[TimeSigNode] = []
        for node in sorted(sig_plan, key=lambda n: n.bar):
            if not (0 < node.bar < new_bars):
                continue
            if sig_clean and sig_clean[-1].bar == node.bar:
                sig_clean[-1] = node
            else:
                sig_clean.append(node)
        if len(sig_clean) > MAX_SIG_NODES:
            return False

        # 应用
        self._shift_beats(at_beat, delta_beats)
        self._shift_bars(at_bar, delta_bars)
        self.bars = new_bars
        self._apply_tempo_plan(tempo_clean)
        self._apply_sig_plan(new_base, sig_clean)
        for track in self.tracks:
            for n in snapshot.notes.get(track.id, []):
                restored = n.copy()
                restored.start = round(at_beat + n.start, 6)
                track.notes.append(restored)
            for c in snapshot.clips.get(track.id, []):
                copy_c = c.copy()
                copy_c.id = new_id()
                copy_c.start = round(at_beat + c.start, 4)
                track.clips.append(copy_c)
            track.clips.sort(key=lambda c: c.start)
            for ac in snapshot.audio_clips.get(track.id, []):
                copy_a = ac.copy()
                copy_a.id = new_id()
                copy_a.start = round(at_beat + ac.start, 4)
                track.audio_clips.append(copy_a)
            track.audio_clips.sort(key=lambda c: c.start)
            incoming = snapshot.track_auto.get(track.id, [])
            if incoming:
                shifted = [
                    AutomationLane(
                        param=lane.param,
                        points=[[round(at_beat + b, 4), v] for b, v in lane.points],
                        mode=lane.mode,
                        beziers=[list(p) for p in lane.beziers],
                    )
                    for lane in incoming
                ]
                self._merge_lanes(track, shifted)
        if snapshot.master_auto:
            shifted = [
                AutomationLane(
                    param=lane.param,
                    points=[[round(at_beat + b, 4), v] for b, v in lane.points],
                    mode=lane.mode,
                    beziers=[list(p) for p in lane.beziers],
                )
                for lane in snapshot.master_auto
            ]
            self._merge_lanes(self, shifted)
        for sec in snapshot.sections:
            bar = int(_clamp(at_bar + sec.bar, 0, new_bars - 1))
            if self.section_at_bar(bar) is None:
                self.sections.append(Section(id=new_id(), bar=bar, kind=sec.kind, name=sec.name))
        self.sections.sort(key=lambda s: s.bar)
        for key, symbol in snapshot.chords.items():
            rel_bar = _as_int(key, -1)
            bar = at_bar + rel_bar
            if 0 <= bar < new_bars:
                self.chords[str(bar)] = symbol
        if self.loop.enabled:
            if self.loop.start_bar >= at_bar:
                self.loop.start_bar += delta_bars
            if self.loop.end_bar > at_bar:
                self.loop.end_bar += delta_bars
        self.trim_notes()
        self.clamp_loop()
        return True

    def insert_bars(self, at_bar: int, count: int = 1) -> bool:
        """在 at_bar 前插入 count 个空白小节（基准拍号，其余轨道内容整体后移）。"""
        at_bar = int(_clamp(int(at_bar), 0, self.bars))
        count = int(count)
        if count < 1 or self.bars + count > MAX_BARS:
            return False
        original_bars = self.bars
        at_beat = self.bar_start_beat(at_bar)
        delta_beats = float(count) * self.beats_per_bar
        tempo_at = self.bpm_at_beat(at_beat)
        sig_after = self.signature_at_bar(at_bar) if at_bar < original_bars else None
        base = [int(self.time_signature[0]), int(self.time_signature[1])]

        tempo_plan: list[TempoNode] = []
        for node in self.tempo_nodes():
            if node.beat >= at_beat - 1e-9:
                tempo_plan.append(TempoNode(beat=round(node.beat + delta_beats, 4), bpm=node.bpm, ramp=node.ramp))
            else:
                tempo_plan.append(node.copy())
        if at_beat > 1e-9 and not any(abs(n.beat - at_beat) < 1e-9 for n in tempo_plan):
            prev_bpm = self.bpm_at_beat(at_beat - 1e-6)
            if abs(prev_bpm - tempo_at) > 1e-9:
                tempo_plan.append(TempoNode(beat=round(at_beat, 4), bpm=tempo_at))
        tempo_clean: list[TempoNode] = []
        for node in sorted(tempo_plan, key=lambda n: n.beat):
            if tempo_clean and abs(tempo_clean[-1].beat - node.beat) < 1e-9:
                tempo_clean[-1] = node
            elif not tempo_clean and node.beat > 1e-9:
                tempo_clean.append(TempoNode(beat=0.0, bpm=float(self.bpm)))
                tempo_clean.append(node)
            else:
                tempo_clean.append(node)
        if len(tempo_clean) > MAX_TEMPO_NODES:
            return False

        sig_plan: list[TimeSigNode] = []
        for node in self.time_sig_nodes():
            if node.bar == 0:
                continue
            if node.bar >= at_bar:
                sig_plan.append(TimeSigNode(bar=node.bar + count, numerator=node.numerator, denominator=node.denominator))
            else:
                sig_plan.append(node.copy())
        prev_sig = self.signature_at_bar(max(0, at_bar - 1)) if at_bar > 0 else base
        if at_bar > 0 and base != prev_sig:
            sig_plan.append(TimeSigNode(bar=at_bar, numerator=base[0], denominator=base[1]))
        if sig_after is not None and sig_after != base:
            sig_plan.append(TimeSigNode(bar=at_bar + count, numerator=sig_after[0], denominator=sig_after[1]))
        new_bars = original_bars + count
        sig_clean: list[TimeSigNode] = []
        for node in sorted(sig_plan, key=lambda n: n.bar):
            if not (0 < node.bar < new_bars):
                continue
            if sig_clean and sig_clean[-1].bar == node.bar:
                sig_clean[-1] = node
            else:
                sig_clean.append(node)
        if len(sig_clean) > MAX_SIG_NODES:
            return False

        self._shift_beats(at_beat, delta_beats)
        self._shift_bars(at_bar, count)
        self.bars = new_bars
        self._apply_tempo_plan(tempo_clean)
        self._apply_sig_plan(base, sig_clean)
        if self.loop.enabled:
            if self.loop.start_bar >= at_bar:
                self.loop.start_bar += count
            if self.loop.end_bar > at_bar:
                self.loop.end_bar += count
        self.trim_notes()
        self.clamp_loop()
        return True

    def delete_bars(self, start_bar: int, end_bar: int) -> bool:
        """删除 [start_bar, end_bar) 小节（所有轨道联动），后面的内容前移。"""
        start_bar = int(_clamp(start_bar, 0, self.bars))
        end_bar = int(_clamp(end_bar, 0, self.bars))
        count = end_bar - start_bar
        if count <= 0 or self.bars - count < MIN_BARS:
            return False
        start_beat, end_beat = self.bar_range_beats(start_bar, end_bar)
        span = end_beat - start_beat
        tempo_after = self.bpm_at_beat(end_beat)
        sig_after = self.signature_at_bar(end_bar) if end_bar < self.bars else None
        old_base = [int(self.time_signature[0]), int(self.time_signature[1])]
        for track in self.tracks:
            kept: list[Note] = []
            for note in track.notes:
                s, e = note.start, note.start + note.length
                if start_beat - 1e-9 <= s < end_beat - 1e-9:
                    continue
                if s < start_beat - 1e-9:
                    if e > end_beat + 1e-9:
                        note.length = round(e - span - s, 6)
                    elif e > start_beat + 1e-9:
                        note.length = round(start_beat - s, 6)
                        if note.length < 0.05:
                            continue
                else:
                    note.start = round(s - span, 6)
                kept.append(note)
            track.notes = kept
            kept_clips: list[Clip] = []
            for clip in track.clips:
                cs, ce = clip.start, clip.start + clip.length
                if ce <= start_beat + 1e-9:
                    kept_clips.append(clip)
                elif cs >= end_beat - 1e-9:
                    clip.start = round(cs - span, 4)
                    kept_clips.append(clip)
                elif cs < start_beat - 1e-9 and ce > end_beat + 1e-9:
                    tail = Clip(
                        id=new_id(),
                        name=clip.name,
                        start=round(start_beat, 4),
                        length=round(ce - end_beat, 4),
                        color=clip.color,
                        loop_len=round(ce - end_beat, 4),
                    )
                    clip.length = round(start_beat - cs, 4)
                    clip.loop = False
                    clip.loop_len = clip.length
                    kept_clips.append(clip)
                    kept_clips.append(tail)
                elif cs < start_beat - 1e-9:
                    clip.length = round(start_beat - cs, 4)
                    clip.loop = False
                    clip.loop_len = clip.length
                    if clip.length >= MIN_CLIP_BEATS:
                        kept_clips.append(clip)
                else:
                    new_len = round(ce - end_beat, 4)
                    if new_len >= MIN_CLIP_BEATS:
                        clip.start = round(start_beat, 4)
                        clip.length = new_len
                        clip.loop = False
                        clip.loop_len = new_len
                        kept_clips.append(clip)
            track.clips = kept_clips
            kept_audio: list[AudioClip] = []
            for ac in track.audio_clips:
                cs, ce = ac.start, ac.start + ac.length
                if ce <= start_beat + 1e-9:
                    kept_audio.append(ac)
                elif cs >= end_beat - 1e-9:
                    ac.start = round(cs - span, 4)
                    kept_audio.append(ac)
                elif cs < start_beat - 1e-9 and ce > end_beat + 1e-9:
                    bpm = self.bpm_at_beat(max(0.0, cs))
                    stretch = audio_clip_effective_stretch(ac, bpm)
                    tail = ac.copy()
                    tail.id = new_id()
                    tail.start = round(start_beat, 4)
                    tail.length = round(ce - end_beat, 4)
                    skip_s = (end_beat - cs) * 60.0 / max(1.0, bpm) * stretch
                    tail.offset = round(ac.offset + skip_s, 4)
                    for take in tail.takes:
                        take.offset = round(max(0.0, float(take.offset) + skip_s), 4)
                    old_comp = [list(seg) for seg in getattr(ac, "comp", []) or []]
                    tail.comp = _comp_slice(old_comp, end_beat - cs, tail.length)
                    ac.comp = _comp_slice(old_comp, 0.0, round(start_beat - cs, 4))
                    tail.fade_in = 0.0
                    tail.fade_out = min(ac.fade_out, tail.length)
                    ac.length = round(start_beat - cs, 4)
                    ac.fade_in = min(ac.fade_in, ac.length)
                    ac.fade_out = 0.0
                    if ac.length >= MIN_CLIP_BEATS:
                        kept_audio.append(ac)
                    if tail.length >= MIN_CLIP_BEATS:
                        kept_audio.append(tail)
                elif cs < start_beat - 1e-9:
                    ac.length = round(start_beat - cs, 4)
                    ac.fade_in = min(ac.fade_in, ac.length)
                    ac.fade_out = min(ac.fade_out, ac.length)
                    if getattr(ac, "comp", None):
                        ac.comp = _comp_slice(ac.comp, 0.0, ac.length)
                    if ac.length >= MIN_CLIP_BEATS:
                        kept_audio.append(ac)
                else:
                    bpm = self.bpm_at_beat(max(0.0, cs))
                    stretch = audio_clip_effective_stretch(ac, bpm)
                    new_len = round(ce - end_beat, 4)
                    skip_beats = end_beat - cs
                    skip_s = skip_beats * 60.0 / max(1.0, bpm) * stretch
                    ac.offset = round(ac.offset + skip_s, 4)
                    for take in getattr(ac, "takes", []) or []:
                        take.offset = round(max(0.0, float(take.offset) + skip_s), 4)
                    if getattr(ac, "comp", None):
                        ac.comp = _comp_slice(ac.comp, skip_beats, new_len)
                    ac.start = round(start_beat, 4)
                    ac.length = new_len
                    ac.fade_in = 0.0
                    ac.fade_out = min(ac.fade_out, new_len)
                    if new_len >= MIN_CLIP_BEATS:
                        kept_audio.append(ac)
            track.audio_clips = kept_audio
            self._delete_auto_points(track.automation, start_beat, end_beat, span)
        self._delete_auto_points(self.automation, start_beat, end_beat, span)
        self.sections = [s for s in self.sections if not (start_bar <= s.bar < end_bar)]
        for sec in self.sections:
            if sec.bar >= end_bar:
                sec.bar -= count
        new_bars = self.bars - count

        # 速度计划：区间前的节点保留；区间后的节点前移；删除点处用区间结束时的速度续接
        tempo_plan: list[TempoNode] = []
        for node in self.tempo_nodes():
            if node.beat < start_beat - 1e-9:
                tempo_plan.append(node.copy())
            elif node.beat >= end_beat - 1e-9:
                tempo_plan.append(TempoNode(beat=round(node.beat - span, 4), bpm=node.bpm, ramp=node.ramp))
        if start_beat <= 1e-9:
            ramp0 = "hold"
            for node in tempo_plan:
                if abs(node.beat) <= 1e-9:
                    ramp0 = node.ramp
                    break
            tempo_plan = [n for n in tempo_plan if n.beat > 1e-9]
            tempo_plan.insert(0, TempoNode(beat=0.0, bpm=tempo_after, ramp=ramp0))
        elif end_bar < self.bars and not any(abs(n.beat - start_beat) < 1e-9 for n in tempo_plan):
            tempo_plan.append(TempoNode(beat=round(start_beat, 4), bpm=tempo_after))
        tempo_clean: list[TempoNode] = []
        for node in sorted(tempo_plan, key=lambda n: n.beat):
            if tempo_clean and abs(tempo_clean[-1].beat - node.beat) < 1e-9:
                tempo_clean[-1] = node
            elif tempo_clean and abs(tempo_clean[-1].bpm - node.bpm) < 1e-9 and node.ramp == "hold":
                continue
            else:
                tempo_clean.append(node)

        # 拍号计划
        new_base = list(old_base)
        if start_bar == 0 and sig_after is not None:
            new_base = list(sig_after)
        sig_plan: list[TimeSigNode] = []
        for node in self.time_sig_nodes():
            if node.bar == 0:
                continue
            if start_bar <= node.bar < end_bar:
                continue
            if node.bar >= end_bar:
                sig_plan.append(TimeSigNode(bar=node.bar - count, numerator=node.numerator, denominator=node.denominator))
            else:
                sig_plan.append(node.copy())
        if start_bar > 0 and sig_after is not None:
            sig_plan.append(TimeSigNode(bar=start_bar, numerator=sig_after[0], denominator=sig_after[1]))

        self.bars = new_bars
        self._apply_tempo_plan(tempo_clean)
        self._apply_sig_plan(new_base, sig_plan)
        if self.loop.enabled:
            if self.loop.start_bar >= end_bar:
                self.loop.start_bar -= count
            elif self.loop.start_bar > start_bar:
                self.loop.start_bar = start_bar
            if self.loop.end_bar > end_bar:
                self.loop.end_bar -= count
            elif self.loop.end_bar > start_bar:
                self.loop.end_bar = start_bar
        if self.chords:
            remaining: dict[str, str] = {}
            for key, symbol in self.chords.items():
                bar = _as_int(key, -1)
                if bar < 0 or start_bar <= bar < end_bar:
                    continue
                if bar >= end_bar:
                    bar -= count
                remaining[str(bar)] = symbol
            self.chords = remaining
        self.trim_notes()
        self.clamp_loop()
        return True

    def move_bars(self, start_bar: int, end_bar: int, to_bar: int) -> bool:
        """把 [start_bar, end_bar) 小节整体移动到 to_bar（插入到 to_bar 之前）。"""
        start_bar = int(start_bar)
        end_bar = int(end_bar)
        to_bar = int(_clamp(int(to_bar), 0, self.bars))
        if start_bar < 0 or end_bar > self.bars or end_bar <= start_bar:
            return False
        if start_bar <= to_bar <= end_bar:
            return False
        snapshot = self.copy_bars(start_bar, end_bar)
        if snapshot is None:
            return False
        count = end_bar - start_bar
        target = to_bar - count if to_bar > end_bar else to_bar
        if target == start_bar:
            return False
        backup = self.to_dict()
        if not self.delete_bars(start_bar, end_bar):
            return False
        if not self.paste_bars(snapshot, target):
            self._restore_from(backup)
            return False
        return True

    def _restore_from(self, data: dict) -> None:
        other = Project.from_dict(data)
        for key in (
            "title",
            "bpm",
            "time_signature",
            "bars",
            "loop",
            "master_volume",
            "metronome",
            "tracks",
            "master_limiter",
            "buses",
            "returns",
            "automation",
            "sections",
            "tempo_map",
            "time_signature_map",
            "master",
        ):
            setattr(self, key, getattr(other, key))

    def double_structure(self) -> bool:
        """结构加倍：把整首内容复制一份接在后面。"""
        if self.bars * 2 > MAX_BARS:
            return False
        snapshot = self.copy_bars(0, self.bars)
        if snapshot is None:
            return False
        backup = self.to_dict()
        if not self.paste_bars(snapshot, self.bars):
            self._restore_from(backup)
            return False
        return True

    def halve_structure(self) -> bool:
        """结构缩短一半：保留前半部分（奇数小节向上取整）。"""
        keep = max(MIN_BARS, int(math.ceil(self.bars / 2)))
        if keep >= self.bars:
            return False
        return self.delete_bars(keep, self.bars)

    def to_dict(self) -> dict:
        data = {
            "format": PROJECT_FORMAT,
            "version": PROJECT_VERSION,
            "title": self.title,
            "bpm": round(float(self.bpm), 2),
            "time_signature": [int(self.time_signature[0]), int(self.time_signature[1])],
            "bars": int(self.bars),
            "loop": self.loop.to_dict(),
            "master_volume": round(float(self.master_volume), 4),
            "metronome": bool(self.metronome),
            "tracks": [track.to_dict() for track in self.tracks],
        }
        if not self.master_limiter:
            data["master_limiter"] = False
        if self.buses:
            data["buses"] = [bus.to_dict() for bus in self.buses[:MAX_BUSES]]
        if any(abs(float(r.level) - DEFAULT_RETURN_LEVEL) > 1e-9 for r in self.returns):
            data["returns"] = [r.to_dict() for r in self.returns]
        if self.automation:
            lanes = [lane.to_dict() for lane in sorted(self.automation, key=lambda x: x.param) if lane.points]
            if lanes:
                data["automation"] = lanes
        if self.sections:
            data["sections"] = [sec.to_dict() for sec in sorted(self.sections, key=lambda s: s.bar)]
        if self.tempo_map:
            data["tempo_map"] = [node.to_dict() for node in sorted(self.tempo_map, key=lambda n: n.beat)]
        if self.time_signature_map:
            data["time_signature_map"] = [node.to_dict() for node in sorted(self.time_signature_map, key=lambda n: n.bar)]
        if not self.master.is_default():
            data["master"] = self.master.to_dict()
        if self.chords:
            data["chords"] = {
                str(key): value
                for key, value in sorted(self.chords.items(), key=lambda kv: _as_int(kv[0], 0))
                if str(value).strip()
            }
        return data

    @classmethod
    def from_dict(cls, data: Any) -> "Project":
        if not isinstance(data, dict) or data.get("format") != PROJECT_FORMAT:
            raise ValueError(t("不是有效的 FarisMC 工程文件（缺少 format 标记）"))
        version = data.get("version", PROJECT_VERSION)
        if isinstance(version, bool) or not isinstance(version, int) or version < 1 or version > PROJECT_VERSION:
            raise ValueError(t("工程文件版本号无效"))
        raw_tracks = data.get("tracks")
        if not isinstance(raw_tracks, list) or not raw_tracks:
            raise ValueError(t("工程文件中没有轨道数据"))
        ts_raw = data.get("time_signature")
        ts = [4, 4]
        if isinstance(ts_raw, (list, tuple)) and len(ts_raw) == 2:
            candidate = [_as_int(ts_raw[0], 4), _as_int(ts_raw[1], 4)]
            if is_valid_time_signature(candidate[0], candidate[1]):
                ts = candidate
        bars = int(_clamp(_as_int(data.get("bars"), DEFAULT_BARS), MIN_BARS, MAX_BARS))
        bpm = round(_clamp(_as_float(data.get("bpm"), 120.0), MIN_BPM, MAX_BPM), 2)
        title = str(data.get("title") or t("未命名工程")).strip() or t("未命名工程")
        master_volume = _clamp(_as_float(data.get("master_volume"), 0.8), 0.0, 1.0)
        metronome = bool(data.get("metronome", False))
        loop = Loop.from_dict(data.get("loop"), bars)
        tracks: list[Track] = []
        seen_ids: set[str] = set()
        for i, raw in enumerate(raw_tracks[:MAX_TRACKS]):
            if not isinstance(raw, dict):
                continue
            track = Track.from_dict(raw, i, version=version)
            if track.id in seen_ids:
                track.id = new_id()
            seen_ids.add(track.id)
            tracks.append(track)
        if not tracks:
            raise ValueError(t("工程文件中没有有效的轨道数据"))
        buses: list[Bus] = []
        raw_buses = data.get("buses")
        if isinstance(raw_buses, list) and version >= 2:
            seen_bus: set[str] = set()
            for i, raw in enumerate(raw_buses[:MAX_BUSES]):
                bus = Bus.from_dict(raw, i)
                if bus is None:
                    continue
                if not bus.id or bus.id in seen_bus:
                    bus.id = new_id()
                seen_bus.add(bus.id)
                buses.append(bus)
        defaults = default_returns()
        returns = [r.copy() for r in defaults]
        raw_returns = data.get("returns")
        if isinstance(raw_returns, list) and version >= 2:
            by_id: dict[str, dict] = {}
            for raw in raw_returns:
                if isinstance(raw, dict) and raw.get("id") in RETURN_IDS:
                    by_id[str(raw["id"])] = raw
            returns = [ReturnTrack.from_dict(by_id.get(r.id), r.id) for r in defaults]
        automation: list[AutomationLane] = []
        raw_auto = data.get("automation")
        if isinstance(raw_auto, list) and version >= 2:
            for item in raw_auto:
                lane = AutomationLane.from_dict(item)
                if lane is not None and lane.param == "master_volume":
                    automation = [lane]
                    break
        sections: list[Section] = []
        raw_sections = data.get("sections")
        if isinstance(raw_sections, list) and version >= 3:
            seen_section: set[int] = set()
            for raw in raw_sections[:MAX_BARS]:
                sec = Section.from_dict(raw)
                if sec is None or sec.bar >= bars or sec.bar in seen_section:
                    continue
                seen_section.add(sec.bar)
                sections.append(sec)
            sections.sort(key=lambda s: s.bar)
        tempo_map: list[TempoNode] = []
        raw_tempo = data.get("tempo_map")
        if isinstance(raw_tempo, list) and version >= 3:
            by_beat: dict[float, TempoNode] = {}
            for raw in raw_tempo[:MAX_TEMPO_NODES * 2]:
                node = TempoNode.from_dict(raw)
                if node is not None:
                    by_beat[round(node.beat, 4)] = node
            tempo_map = [by_beat[b] for b in sorted(by_beat)][:MAX_TEMPO_NODES]
            if tempo_map:
                if tempo_map[0].beat <= 1e-9:
                    bpm = round(float(tempo_map[0].bpm), 2)
                else:
                    tempo_map.insert(0, TempoNode(beat=0.0, bpm=float(bpm)))
            if len(tempo_map) == 1 and tempo_map[0].beat <= 1e-9:
                tempo_map = []
        chords: dict[str, str] = {}
        raw_chords = data.get("chords")
        if isinstance(raw_chords, dict) and version >= 5:
            for key, value in list(raw_chords.items())[:MAX_BARS]:
                bar = _as_int(key, -1)
                if 0 <= bar < bars and isinstance(value, str):
                    symbol = " ".join(value.split())[:24]
                    if symbol:
                        chords[str(bar)] = symbol
        time_signature_map: list[TimeSigNode] = []
        raw_sig = data.get("time_signature_map")
        if isinstance(raw_sig, list) and version >= 3:
            by_bar: dict[int, TimeSigNode] = {}
            for raw in raw_sig[:MAX_SIG_NODES * 2]:
                node = TimeSigNode.from_dict(raw)
                if node is not None and 0 < node.bar < bars:
                    by_bar[node.bar] = node
            time_signature_map = [by_bar[b] for b in sorted(by_bar)][:MAX_SIG_NODES]
        project = cls(
            title=title,
            bpm=bpm,
            time_signature=ts,
            bars=bars,
            loop=loop,
            master_volume=master_volume,
            metronome=metronome,
            tracks=tracks,
            master_limiter=_as_bool(data.get("master_limiter"), True),
            buses=buses,
            returns=returns,
            automation=automation,
            sections=sections,
            tempo_map=tempo_map,
            time_signature_map=time_signature_map,
            master=MasterSettings.from_dict(data.get("master")) if version >= 4 else MasterSettings(),
            chords=chords,
        )
        bus_ids = {bus.id for bus in buses}
        track_ids = {track.id for track in tracks}
        for track in project.tracks:
            if track.bus and track.bus not in bus_ids:
                track.bus = ""
            if track.comp.sidechain and (track.comp.sidechain == track.id or track.comp.sidechain not in track_ids):
                track.comp.sidechain = ""
        project.trim_notes()
        project.clamp_loop()
        return project

    def save(self, path: str | os.PathLike, *, relocate: bool = True) -> None:
        path = os.fspath(path)
        directory = os.path.dirname(os.path.abspath(path)) or "."
        # 音频路径相对保存目录写入；relocate=False 时用于自动保存等，不改动内存中的路径与 base_dir
        new_paths: dict[str, str] = {}
        new_take_paths: dict[tuple[str, str], str] = {}
        new_sampler: dict[str, str] = {}
        for track in self.tracks:
            if track.kind == AUDIO_KIND:
                for clip in track.audio_clips:
                    abs_p = self.audio_clip_abs_path(clip)
                    new_paths[clip.id] = _relative_audio_path(abs_p, directory) if abs_p else clip.path
                    for take in getattr(clip, "takes", []) or []:
                        take_abs = self.audio_take_abs_path(clip, take)
                        new_take_paths[(clip.id, take.id)] = (
                            _relative_audio_path(take_abs, directory) if take_abs else take.path
                        )
            if track.sampler.path:
                abs_p = self.sampler_abs_path(track)
                new_sampler[track.id] = _relative_audio_path(abs_p, directory) if abs_p else track.sampler.path
        data = self.to_dict()
        if new_paths:
            for tr_data in data.get("tracks", []):
                for item in tr_data.get("audio_clips", []) or []:
                    cid = item.get("id")
                    if cid in new_paths:
                        item["path"] = new_paths[cid]
                    if new_take_paths:
                        for take_item in item.get("takes", []) or []:
                            tkey = (cid, take_item.get("id"))
                            if tkey in new_take_paths:
                                take_item["path"] = new_take_paths[tkey]
        if new_sampler:
            for tr_data in data.get("tracks", []):
                tid = tr_data.get("id")
                if tid in new_sampler and isinstance(tr_data.get("sampler"), dict):
                    tr_data["sampler"]["path"] = new_sampler[tid]
        fd, tmp = tempfile.mkstemp(prefix=".farismc-", suffix=".tmp", dir=directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False, indent=2)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        if relocate:
            if new_paths:
                for track in self.tracks:
                    for clip in track.audio_clips:
                        if clip.id in new_paths:
                            clip.path = new_paths[clip.id]
                        for take in getattr(clip, "takes", []) or []:
                            tkey = (clip.id, take.id)
                            if tkey in new_take_paths:
                                take.path = new_take_paths[tkey]
            if new_sampler:
                for track in self.tracks:
                    if track.id in new_sampler:
                        track.sampler.path = new_sampler[track.id]
            self.base_dir = directory

    @classmethod
    def load(cls, path: str | os.PathLike) -> "Project":
        path = os.fspath(path)
        try:
            with open(path, "r", encoding="utf-8") as fh:
                text = fh.read()
        except FileNotFoundError:
            raise ValueError(t("找不到文件：{path}", path=path)) from None
        except UnicodeDecodeError:
            raise ValueError(t("文件内容不是 UTF-8 文本，无法作为工程打开")) from None
        except OSError as exc:
            raise ValueError(t("读取文件失败：{error}", error=exc)) from None
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(t("文件内容不是有效的 JSON：{error}", error=exc)) from None
        project = cls.from_dict(data)
        project.base_dir = os.path.dirname(os.path.abspath(path))
        return project
