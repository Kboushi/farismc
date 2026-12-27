"""表现力与声音设计：弯音 / 调制曲线、节奏与量化工具、琶音器、音阶与和弦辅助。

纯函数模块（只依赖标准库与 numpy），供数据模型、渲染器与界面共用。
"""
from __future__ import annotations

import math
import random
from typing import Any, Iterable

import numpy as np

BEND_MAX_SEMITONES = 2.0
MOD_MAX = 127.0
AFTERTOUCH_MAX = 127.0
VIBRATO_DEPTH_SEMITONES = 0.35  # CC1 = 127 时的颤音深度（半音）
VIBRATO_DEPTH_AFTERTOUCH = 0.18
VIBRATO_RATE_HZ = 5.5
MAX_CURVE_POINTS = 512
NOTE_NAMES: list[str] = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

# 音阶：(键, 中文名, 半音音程)
SCALE_MODES: list[tuple[str, str, tuple[int, ...]]] = [
    ("major", "大调", (0, 2, 4, 5, 7, 9, 11)),
    ("minor", "小调", (0, 2, 3, 5, 7, 8, 10)),
    ("pentatonic", "五声", (0, 2, 4, 7, 9)),
    ("harmonic_minor", "和声小调", (0, 2, 3, 5, 7, 8, 11)),
    ("dorian", "多利亚", (0, 2, 3, 5, 7, 9, 10)),
    ("mixolydian", "混合利底亚", (0, 2, 4, 5, 7, 9, 10)),
    ("blues", "布鲁斯", (0, 3, 5, 6, 7, 10)),
]
SCALE_INTERVALS: dict[str, tuple[int, ...]] = {key: iv for key, _label, iv in SCALE_MODES}
SCALE_KEYS = frozenset(SCALE_INTERVALS)

# 常用和弦：(键, 中文名, 半音音程, 符号后缀)
CHORD_PRESETS: list[tuple[str, str, tuple[int, ...], str]] = [
    ("major", "大三和弦", (0, 4, 7), ""),
    ("minor", "小三和弦", (0, 3, 7), "m"),
    ("dim", "减三和弦", (0, 3, 6), "dim"),
    ("aug", "增三和弦", (0, 4, 8), "aug"),
    ("sus2", "挂二和弦", (0, 2, 7), "sus2"),
    ("sus4", "挂四和弦", (0, 5, 7), "sus4"),
    ("six", "大六和弦", (0, 4, 7, 9), "6"),
    ("minor6", "小六和弦", (0, 3, 7, 9), "m6"),
    ("seven", "属七和弦", (0, 4, 7, 10), "7"),
    ("maj7", "大七和弦", (0, 4, 7, 11), "maj7"),
    ("minor7", "小七和弦", (0, 3, 7, 10), "m7"),
    ("m7b5", "半减七和弦", (0, 3, 6, 10), "m7b5"),
    ("dim7", "减七和弦", (0, 3, 6, 9), "dim7"),
    ("add9", "加九和弦", (0, 4, 7, 14), "add9"),
    ("minor9", "小九和弦", (0, 3, 7, 10, 14), "m9"),
    ("nine", "属九和弦", (0, 4, 7, 10, 14), "9"),
    ("seven_sus4", "属七挂四", (0, 5, 7, 10), "7sus4"),
]
CHORD_INTERVALS: dict[str, tuple[int, ...]] = {k: iv for k, _l, iv, _s in CHORD_PRESETS}
CHORD_SUFFIX: dict[str, str] = {k: s for k, _l, _iv, s in CHORD_PRESETS}
CHORD_KEYS = frozenset(CHORD_INTERVALS)

# 琶音器：(键, 中文名)
ARP_MODES: list[tuple[str, str]] = [
    ("up", "上行"),
    ("down", "下行"),
    ("updown", "上下行"),
    ("random", "随机"),
    ("as_played", "弹奏顺序"),
]
ARP_MODE_KEYS = frozenset(k for k, _ in ARP_MODES)
# (标签, 拍数)
ARP_RATES: list[tuple[str, float]] = [("1/8", 0.5), ("1/16", 0.25), ("1/32", 0.125)]


def clamp(value: float, lo: float, hi: float) -> float:
    return lo if value < lo else hi if value > hi else value


# ---------------------------------------------------------------------- 控制器曲线
def normalize_curve(
    points: Any,
    y_lo: float,
    y_hi: float,
    *,
    x_min: float = 0.0,
    max_points: int = MAX_CURVE_POINTS,
) -> list[list[float]]:
    """规范化曲线点 [[x, y], ...]：钳位、按 x 排序、同一 x 保留最后一个点。"""
    if not isinstance(points, (list, tuple)):
        return []
    parsed: dict[float, float] = {}
    for item in points:
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            continue
        try:
            x = float(item[0])
            y = float(item[1])
        except (TypeError, ValueError):
            continue
        if not math.isfinite(x) or not math.isfinite(y):
            continue
        x = round(max(float(x_min), x), 6)
        y = round(clamp(y, y_lo, y_hi), 4)
        parsed[x] = y
    keys = sorted(parsed)[:max_points]
    return [[x, parsed[x]] for x in keys]


def curve_value(points: list[list[float]] | list[tuple[float, float]], x: float, default: float = 0.0) -> float:
    """折线插值；曲线范围外保持首 / 尾值（没有点时返回 default）。"""
    if not points:
        return float(default)
    if x <= points[0][0]:
        return float(points[0][1])
    if x >= points[-1][0]:
        return float(points[-1][1])
    lo, hi = 0, len(points) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if points[mid][0] <= x:
            lo = mid
        else:
            hi = mid
    x0, y0 = float(points[lo][0]), float(points[lo][1])
    x1, y1 = float(points[hi][0]), float(points[hi][1])
    if x1 <= x0:
        return y1
    ratio = (x - x0) / (x1 - x0)
    return y0 + (y1 - y0) * ratio


def curve_array(
    points: list[list[float]] | list[tuple[float, float]],
    xs: np.ndarray,
    default: float = 0.0,
) -> np.ndarray:
    """向量化折线插值：范围外保持首 / 尾值（没有点时为 default）。"""
    if not points:
        return np.full(len(xs), float(default), dtype=np.float64)
    px = np.array([float(p[0]) for p in points], dtype=np.float64)
    py = np.array([float(p[1]) for p in points], dtype=np.float64)
    if len(px) == 1:
        return np.full(len(xs), float(py[0]), dtype=np.float64)
    return np.interp(xs, px, py, left=float(py[0]), right=float(py[-1]))


def set_curve_point(points: list[list[float]], x: float, y: float, *, y_lo: float, y_hi: float, eps: float = 1e-4) -> list[list[float]]:
    """在曲线中添加或更新一个点（就地修改并返回）。x 相同（容差 eps）时覆盖 y。"""
    x = round(max(0.0, float(x)), 6)
    y = round(clamp(float(y), float(y_lo), float(y_hi)), 4)
    for pt in points:
        if abs(float(pt[0]) - x) <= eps:
            pt[1] = y
            return points
    points.append([x, y])
    points.sort(key=lambda p: float(p[0]))
    if len(points) > MAX_CURVE_POINTS:
        del points[: len(points) - MAX_CURVE_POINTS]
    return points


def remove_curve_point(points: list[list[float]], x: float, eps: float = 1e-3) -> bool:
    for i, pt in enumerate(points):
        if abs(float(pt[0]) - float(x)) <= eps:
            del points[i]
            return True
    return False


# ---------------------------------------------------------------------- 音阶 / 和弦
def scale_contains(pitch: int, root: int, mode: str) -> bool:
    intervals = SCALE_INTERVALS.get(mode, SCALE_INTERVALS["major"])
    return (int(pitch) - int(root)) % 12 in intervals


def chord_pitches(root: int, quality: str, *, octave: int = 4) -> list[int]:
    """按根音音级（0=C .. 11=B）与和弦类型生成 MIDI 音高列表（默认从 C4 所在八度开始）。"""
    intervals = CHORD_INTERVALS.get(quality, CHORD_INTERVALS["major"])
    base = 12 * (int(octave) + 1) + (int(root) % 12)
    return [base + iv for iv in intervals]


def chord_symbol(root: int, quality: str) -> str:
    return NOTE_NAMES[int(root) % 12] + CHORD_SUFFIX.get(quality, "")


def chord_from_symbol(symbol: str) -> tuple[int, str] | None:
    """解析简单和弦标记（如 Cmaj7 / F#m / Bb7sus4）→ (根音音级, 和弦类型键)。"""
    text = (symbol or "").strip()
    if not text:
        return None
    flats = {"DB": 1, "EB": 3, "GB": 6, "AB": 8, "BB": 10}
    head = text[:2].upper()
    if head in flats:
        root = flats[head]
        rest = text[2:]
    else:
        match = None
        for i, name in enumerate(NOTE_NAMES):
            if text.upper().startswith(name.upper()):
                if match is None or len(name) > len(NOTE_NAMES[match]):
                    match = i
        if match is None:
            return None
        root = match
        rest = text[len(NOTE_NAMES[match]):]
    for key, suffix in CHORD_SUFFIX.items():
        if rest == suffix:
            return root, key
    return None


# ---------------------------------------------------------------------- 节奏与量化
def _in_range(note, start_beat: float | None, end_beat: float | None) -> bool:
    if start_beat is not None and note.start < start_beat - 1e-9:
        return False
    if end_beat is not None and note.start >= end_beat - 1e-9:
        return False
    return True


def quantize_notes(
    notes: Iterable[Any],
    grid: float = 0.25,
    strength: float = 1.0,
    *,
    start_beat: float | None = None,
    end_beat: float | None = None,
) -> int:
    """量化音符起点到 grid 网格（strength 0–100% 控制偏移比例），返回改动音符数。"""
    grid = max(0.03125, float(grid))
    strength = clamp(float(strength), 0.0, 1.0)
    if strength <= 0.0:
        return 0
    changed = 0
    for note in notes:
        if not _in_range(note, start_beat, end_beat):
            continue
        target = round(float(note.start) / grid) * grid
        new_start = float(note.start) + (target - float(note.start)) * strength
        new_start = round(max(0.0, new_start), 6)
        if abs(new_start - float(note.start)) > 1e-5:
            note.start = new_start
            changed += 1
    return changed


def swing_notes(
    notes: Iterable[Any],
    grid: float = 0.5,
    percent: float = 50.0,
    strength: float = 1.0,
    *,
    start_beat: float | None = None,
    end_beat: float | None = None,
) -> int:
    """Swing：percent 50–75%，grid 为 8 分（0.5 拍）或 16 分（0.25 拍）网格。"""
    grid = max(0.0625, float(grid))
    percent = clamp(float(percent), 50.0, 75.0)
    strength = clamp(float(strength), 0.0, 1.0)
    if percent <= 50.0 + 1e-9 or strength <= 0.0:
        return 0
    pair = grid * 2.0
    changed = 0
    for note in notes:
        if not _in_range(note, start_beat, end_beat):
            continue
        slot = int(round(float(note.start) / grid))
        if slot % 2 == 0:
            continue
        pair_idx = slot // 2
        target = pair_idx * pair + pair * (percent / 100.0)
        new_start = float(note.start) + (target - float(note.start)) * strength
        new_start = round(max(0.0, new_start), 6)
        if abs(new_start - float(note.start)) > 1e-5:
            note.start = new_start
            changed += 1
    return changed


def humanize_notes(
    notes: Iterable[Any],
    *,
    time_beats: float = 0.02,
    velocity: int = 10,
    length_pct: float = 8.0,
    seed: int | None = None,
    start_beat: float | None = None,
    end_beat: float | None = None,
) -> int:
    """人性化：对起音时间 / 力度 / 音长施加有界随机偏移（同一 seed 可复现）。"""
    time_beats = max(0.0, float(time_beats))
    velocity = max(0, int(velocity))
    length_pct = clamp(float(length_pct), 0.0, 100.0)
    if time_beats <= 0.0 and velocity <= 0 and length_pct <= 0.0:
        return 0
    rng = random.Random(seed)
    changed = 0
    for note in notes:
        if not _in_range(note, start_beat, end_beat):
            continue
        old = (float(note.start), int(note.velocity), float(note.length))
        if time_beats > 0:
            note.start = round(max(0.0, float(note.start) + rng.uniform(-time_beats, time_beats)), 6)
        if velocity > 0:
            note.velocity = int(clamp(int(note.velocity) + rng.randint(-velocity, velocity), 1, 127))
        if length_pct > 0:
            factor = 1.0 + rng.uniform(-length_pct, length_pct) / 100.0
            note.length = round(max(0.05, float(note.length) * factor), 6)
        if (float(note.start), int(note.velocity), float(note.length)) != old:
            changed += 1
    return changed


# ---------------------------------------------------------------------- Groove 模板
def _make_groove(name: str, grid: float, timing: list[float], velocity: list[float]) -> dict:
    return {
        "name": name,
        "grid": float(grid),
        "timing": [round(float(v), 4) for v in timing],
        "velocity": [int(v) for v in velocity],
    }


GROOVE_BUILTINS: dict[str, dict] = {
    "straight8": _make_groove("Straight 8th", 0.5, [0.0, 0.0], [0, 0]),
    "swing8_60": _make_groove("8th Swing 60%", 0.5, [0.0, 0.2], [0, -6]),
    "swing8_66": _make_groove("8th Shuffle 66%", 0.5, [0.0, 0.3333], [0, -10]),
    "shuffle16": _make_groove("16th Shuffle", 0.25, [0.0, 0.11, 0.0, 0.16], [0, -5, 0, -8]),
    "laidback": _make_groove("Laid Back 16th", 0.25, [0.0, 0.06, 0.03, 0.08], [0, -4, -2, -6]),
    "push16": _make_groove("Push 16th", 0.25, [0.0, -0.05, -0.02, -0.06], [4, 0, 2, 0]),
}


def groove_by_name(name: str) -> dict:
    base = GROOVE_BUILTINS.get(name) or GROOVE_BUILTINS["swing8_60"]
    return {
        "name": base["name"],
        "grid": float(base["grid"]),
        "timing": [float(v) for v in base["timing"]],
        "velocity": [int(v) for v in base["velocity"]],
    }


def extract_groove(
    notes: Iterable[Any],
    grid: float = 0.25,
    steps: int = 8,
    *,
    name: str = "Extracted",
    start_beat: float | None = None,
    end_beat: float | None = None,
) -> dict:
    """从音符提取 Groove 模板：统计每个网格槽位相对直拍的时间偏移（格数）与力度偏差。"""
    grid = max(0.0625, float(grid))
    steps = max(1, min(32, int(steps)))
    buckets: list[list[float]] = [[] for _ in range(steps)]
    vel_buckets: list[list[float]] = [[] for _ in range(steps)]
    all_vel: list[float] = []
    selected = [n for n in notes if _in_range(n, start_beat, end_beat)]
    for note in selected:
        all_vel.append(float(note.velocity))
    mean_vel = sum(all_vel) / len(all_vel) if all_vel else 100.0
    for note in selected:
        slot = int(round(float(note.start) / grid))
        dev = (float(note.start) - slot * grid) / grid
        idx = slot % steps
        buckets[idx].append(dev)
        vel_buckets[idx].append(float(note.velocity) - mean_vel)
    timing: list[float] = []
    velocity: list[float] = []
    for idx in range(steps):
        if buckets[idx]:
            timing.append(round(clamp(sum(buckets[idx]) / len(buckets[idx]), -0.5, 0.5), 4))
            velocity.append(int(round(clamp(sum(vel_buckets[idx]) / len(vel_buckets[idx]), -40.0, 40.0))))
        else:
            timing.append(0.0)
            velocity.append(0)
    return {"name": str(name or "Extracted"), "grid": grid, "timing": timing, "velocity": velocity}


def apply_groove(
    notes: Iterable[Any],
    template: dict,
    *,
    strength: float = 1.0,
    start_beat: float | None = None,
    end_beat: float | None = None,
) -> int:
    """把 Groove 模板的时间 / 力度偏移应用到音符（strength 0–100%），返回改动音符数。"""
    if not isinstance(template, dict):
        return 0
    grid = max(0.0625, float(template.get("grid", 0.25) or 0.25))
    timing = template.get("timing") or []
    velocity = template.get("velocity") or []
    if not timing:
        return 0
    strength = clamp(float(strength), 0.0, 1.0)
    if strength <= 0.0:
        return 0
    n_steps = len(timing)
    changed = 0
    for note in notes:
        if not _in_range(note, start_beat, end_beat):
            continue
        slot = int(round(float(note.start) / grid))
        idx = slot % n_steps
        offset = float(timing[idx] or 0.0) * grid
        target = slot * grid + offset
        old_start = float(note.start)
        old_vel = int(note.velocity)
        new_start = round(max(0.0, old_start + (target - old_start) * strength), 6)
        note.start = new_start
        if idx < len(velocity) and velocity[idx]:
            note.velocity = int(clamp(old_vel + int(round(float(velocity[idx]) * strength)), 1, 127))
        if abs(note.start - old_start) > 1e-5 or note.velocity != old_vel:
            changed += 1
    return changed


# ---------------------------------------------------------------------- 琶音器
def _arp_pattern(pitches: list[int], mode: str, octaves: int, rng: random.Random) -> list[int]:
    octaves = max(1, min(4, int(octaves)))
    if mode == "as_played":
        seq = [p + 12 * o for o in range(octaves) for p in pitches]
    else:
        if mode == "down":
            base = sorted({p + 12 * o for o in range(octaves) for p in pitches}, reverse=True)
        else:
            base = sorted({p + 12 * o for o in range(octaves) for p in pitches})
        if mode == "updown":
            if len(base) > 2:
                seq = base + base[-2:0:-1]
            elif len(base) == 2:
                seq = [base[0], base[1]]
            else:
                seq = list(base)
        elif mode == "random":
            seq = base
        else:
            seq = base
    return [int(clamp(p, 0, 127)) for p in seq]


def expand_arpeggio(
    notes: list[Any],
    project: Any,
    start_beat: float,
    end_beat: float,
    arp: Any,
) -> list[Any]:
    """把轨道中的长音和弦按琶音器设置展开为连续单音（不修改原音符）。

    notes 按起点排序；同一时刻开始（±0.05 拍）的音符视为和弦一起展开。
    非和弦的短单音保持原样。Random 模式使用确定性种子，保证播放 / 导出可复现。
    """
    from .model import Note  # 延迟导入，避免与 model 循环依赖

    if arp is None or not getattr(arp, "enabled", False):
        return list(notes)
    rate = max(0.03125, float(getattr(arp, "rate", 0.25)))
    gate = clamp(float(getattr(arp, "gate", 0.8)), 0.05, 1.0)
    octaves = max(1, min(4, int(getattr(arp, "octaves", 1))))
    mode = str(getattr(arp, "mode", "up"))
    if mode not in ARP_MODE_KEYS:
        mode = "up"
    ordered = sorted(notes, key=lambda n: (float(n.start), int(n.pitch)))
    groups: list[list[Any]] = []
    for note in ordered:
        if groups and abs(float(note.start) - float(groups[-1][0].start)) <= 0.05:
            groups[-1].append(note)
        else:
            groups.append([note])
    result: list[Any] = []
    total_beats = float(getattr(project, "total_beats", 0.0) or 0.0)
    for gi, group in enumerate(groups):
        g_start = min(float(n.start) for n in group)
        g_end = max(float(n.start) + float(n.length) for n in group)
        duration = g_end - g_start
        is_chord = len({int(n.pitch) for n in group}) >= 2
        if (not is_chord and octaves <= 1) or duration < rate - 1e-9:
            result.extend(group)
            continue
        pitches = [int(n.pitch) for n in group]
        if mode != "as_played":
            pitches = sorted(set(pitches))
        rng = random.Random((gi + 1) * 7919 + sum(pitches) * 31)
        pattern = _arp_pattern(pitches, mode, octaves, rng)
        if not pattern:
            result.extend(group)
            continue
        vel = int(round(sum(int(n.velocity) for n in group) / len(group)))
        steps = max(1, int(math.ceil(duration / rate - 1e-9)))
        for step in range(steps):
            step_start = g_start + step * rate
            if step_start >= end_beat - 1e-9 or step_start >= total_beats - 1e-9 and total_beats > 0:
                break
            if step_start + 0.03 < start_beat - 1e-9:
                continue
            if mode == "random":
                pitch = pattern[rng.randrange(len(pattern))]
            else:
                pitch = pattern[step % len(pattern)]
            length = min(rate * gate, g_end - step_start, total_beats - step_start if total_beats > 0 else rate * gate)
            if length < 0.03:
                length = 0.03
            result.append(Note(
                pitch=int(pitch),
                start=round(max(0.0, step_start), 6),
                length=round(float(length), 6),
                velocity=vel,
            ))
    result.sort(key=lambda n: (float(n.start), int(n.pitch)))
    return result
