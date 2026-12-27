"""素材库（v1.0 FR-X2）：内置分类素材（鼓循环、和弦进行、MIDI 片段、模板工程）+ 用户素材目录。

内置素材全部为程序生成的原创片段；用户素材目录默认位于
~/Library/Application Support/FarisMC/library（可用 FARISMC_LIBRARY_DIR / FARISMC_DATA_DIR 覆盖）。
"""
from __future__ import annotations

import math
import os
import re
import shutil
import threading
from collections import OrderedDict
from pathlib import Path

import numpy as np

from . import audio_io, renderer
from .i18n import t
from .model import (
    AUDIO_KIND,
    DRUM_INSTRUMENT,
    MAX_BARS,
    MIN_CLIP_BEATS,
    Project,
    Track,
    Note,
    Section,
    add_audio_clip,
    new_id,
)

CATEGORIES = ("drums", "chords", "midi", "templates", "user")
AUDIO_EXTS = (".wav", ".wave", ".aif", ".aiff", ".flac", ".mp3", ".ogg", ".m4a")
MIDI_EXTS = (".mid", ".midi")
PROJECT_EXTS = (".fmc",)
PREVIEW_MAX_SECONDS = 24.0
LIBRARY_MIME = "application/x-farismc-library-item"
_PREVIEW_CACHE: "OrderedDict[str, np.ndarray]" = OrderedDict()
_PREVIEW_CACHE_MAX = 20
_PREVIEW_CACHE_LOCK = threading.RLock()


def category_label(key: str) -> str:
    if key == "drums":
        return t("鼓循环")
    if key == "chords":
        return t("和弦进行")
    if key == "midi":
        return t("MIDI 片段")
    if key == "templates":
        return t("模板工程")
    if key == "user":
        return t("我的素材")
    return key


def category_labels() -> list[tuple[str, str]]:
    return [(key, category_label(key)) for key in CATEGORIES]


def kind_label(key: str) -> str:
    if key == "drum":
        return t("鼓组")
    if key == "audio":
        return t("音频")
    if key == "project":
        return t("工程")
    return t("旋律")


# ---------------------------------------------------------------------- 内置内容定义
def _steps(spec: str, velocity: int = 100) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for i, ch in enumerate(spec.replace(" ", "")):
        if ch == "x":
            out.append((i, velocity))
        elif ch == "X":
            out.append((i, 120))
        elif ch == "o":
            out.append((i, int(velocity * 0.72)))
        elif ch == "g":
            out.append((i, int(velocity * 0.45)))
    return out


def _drum_notes(bars: list[dict[int, str]]) -> list[tuple[int, float, float, int]]:
    notes: list[tuple[int, float, float, int]] = []
    for bar_index, lanes in enumerate(bars):
        for pitch, spec in lanes.items():
            for step, vel in _steps(spec):
                notes.append((pitch, bar_index * 4.0 + step * 0.25, 0.2, max(1, min(127, vel))))
    notes.sort(key=lambda n: (n[1], n[0]))
    return notes


def _chord_notes(progression: list[list[int]], *, length: float = 3.75, velocity: int = 78) -> list[tuple[int, float, float, int]]:
    notes: list[tuple[int, float, float, int]] = []
    for bar, chord in enumerate(progression):
        for pitch in chord:
            notes.append((pitch, bar * 4.0, length, velocity))
    return notes


def _melody_notes(seq: list[tuple[float, int, float, int]]) -> list[tuple[int, float, float, int]]:
    return [(pitch, start, length, vel) for start, pitch, length, vel in seq]


_DRUM_DEFS: list[tuple[str, str, int, list[dict[int, str]]]] = [
    ("drums.four_on_floor", "Four on the Floor", 124, [
        {36: "x...x...x...x...", 39: "....x.......x...", 42: "o.o.o.o.o.o.o.o.", 46: "..o...o...o...o."},
    ]),
    ("drums.backbeat_8ths", "Backbeat 8ths", 120, [
        {36: "x.......x.x.....", 38: "....x.......x...", 42: "o.o.o.o.o.o.o.o."},
    ]),
    ("drums.pop_rock_2bar", "Pop Rock Beat", 128, [
        {36: "x.......x.x.....", 38: "....x.......x...", 42: "o.o.o.o.o.o.o.o."},
        {36: "x.....x.x.......", 38: "....x.......x...", 42: "o.o.o.o.o.o.o.o.", 49: "x..............."},
    ]),
    ("drums.half_time", "Half-Time Groove", 92, [
        {36: "x.........x.....", 38: "........x.......", 42: "o.o.o.o.o.o.o.o.", 46: "..............o."},
    ]),
    ("drums.funk_16ths", "Funk 16ths", 106, [
        {36: "x.....x...x.....", 38: "....x.......x...", 40: ".......g.......g", 42: "xoooxoxoooxoxoxo"},
    ]),
    ("drums.lofi_boom_bap", "Lo-Fi Boom Bap", 86, [
        {36: "x......x..x.....", 38: "....x.......x..o", 42: "x.o.x.o.x.o.x.o."},
    ]),
    ("drums.trap_hats", "Trap Hats", 140, [
        {36: "x.........x.....", 38: "........x.......", 42: "xoxoxoxoxoxoxoxo"},
    ]),
    ("drums.disco", "Disco Hats", 122, [
        {36: "x...x...x...x...", 39: "....x.......x...", 42: "..o...o...o...o."},
    ]),
    ("drums.bossa", "Bossa Nova", 104, [
        {36: "x......x..x.....", 37: "x..x..x...x..x..", 70: "xoxoxoxoxoxoxoxo", 38: "....x.......x..."},
    ]),
]

_CHORD_DEFS: list[tuple[str, str, int, str, list[list[int]]]] = [
    ("chords.pop_1_5_6_4", "Pop I–V–vi–IV", 110, "epiano",
     [[48, 60, 64, 67], [43, 59, 62, 67], [45, 60, 64, 69], [41, 57, 60, 65]]),
    ("chords.sad_6_4_1_5", "Sad vi–IV–I–V", 80, "epiano",
     [[45, 57, 60, 64], [41, 57, 60, 65], [48, 55, 60, 64], [43, 59, 62, 67]]),
    ("chords.jazz_2_5_1", "Jazz ii–V–I", 96, "epiano",
     [[50, 53, 57, 60], [43, 53, 59, 62], [48, 55, 59, 64], [48, 55, 59, 64]]),
    ("chords.lofi_maj7", "Lo-Fi maj7 Loop", 82, "epiano",
     [[53, 57, 60, 64], [52, 55, 59, 62], [50, 53, 57, 60], [48, 52, 55, 59]]),
    ("chords.rock_power", "Rock Power Chords", 140, "distlead",
     [[48, 55, 60], [43, 50, 55], [45, 52, 57], [41, 48, 53]]),
    ("chords.ambient_sus4", "Ambient sus4", 70, "pad",
     [[48, 53, 55, 60], [41, 46, 48, 53], [43, 48, 50, 55], [48, 53, 55, 60]]),
]

_MIDI_DEFS: list[tuple[str, str, int, str, list[tuple[int, float, float, int]]]] = [
    ("midi.lead_hook", "Lead Hook", 120, "lead", _melody_notes([
        (0.0, 72, 0.75, 100), (1.0, 76, 0.5, 92), (1.5, 79, 0.5, 96), (2.0, 76, 0.75, 88),
        (3.0, 74, 0.5, 90), (3.5, 72, 0.5, 86),
        (4.0, 74, 0.75, 100), (5.0, 79, 0.5, 94), (5.5, 81, 0.5, 98), (6.0, 79, 0.5, 92),
        (6.5, 76, 0.75, 90), (7.5, 74, 0.5, 86),
    ])),
    ("midi.arp_up", "Arp Up", 120, "pluck", _melody_notes([
        (i * 0.25, pitch, 0.2, 90 if i % 4 == 0 else 76)
        for i, pitch in enumerate([60, 64, 67, 71, 72, 71, 67, 64] * 4)
    ])),
    ("midi.bassline_walk", "Bassline Walk", 110, "bass", _melody_notes([
        (0.0, 36, 1.5, 100), (1.75, 36, 0.25, 86), (2.0, 43, 1.0, 96), (3.25, 43, 0.5, 86),
        (4.0, 45, 1.5, 100), (5.75, 45, 0.25, 86), (6.0, 41, 1.0, 96), (7.0, 43, 1.0, 90),
    ])),
    ("midi.piano_melody", "Piano Melody", 96, "piano", _melody_notes([
        (0.0, 67, 1.0, 80), (1.0, 69, 0.5, 76), (1.5, 72, 1.5, 84), (3.0, 71, 1.0, 78),
        (4.0, 69, 1.0, 82), (5.0, 67, 0.5, 76), (5.5, 64, 1.5, 80), (7.0, 62, 1.0, 74),
    ])),
    ("midi.chord_stabs", "Chord Stabs", 116, "epiano", _melody_notes([
        (start, pitch, length, vel)
        for start, length, vel in [(0.0, 0.5, 92), (0.75, 0.5, 80), (1.5, 0.5, 88), (2.5, 0.5, 84), (3.25, 0.5, 80)]
        for pitch in (60, 64, 67)
    ])),
    ("midi.pad_swell", "Pad Swell", 80, "pad", _melody_notes(
        [(0.0, pitch, 8.0, vel) for pitch, vel in [(53, 70), (57, 68), (60, 72), (64, 70)]]
        + [(2.0, 72, 6.0, 64)]
    )),
    ("midi.bell_motif", "Bell Motif", 100, "bell", _melody_notes([
        (0.0, 76, 1.0, 82), (1.0, 79, 1.0, 78), (2.0, 84, 2.0, 84),
        (4.0, 83, 1.0, 80), (5.0, 79, 1.0, 76), (6.0, 76, 2.0, 82),
    ])),
]

_TEMPLATE_DEFS: list[tuple[str, str, int, int]] = [
    ("templates.pop_starter", "Pop Starter", 120, 8),
    ("templates.lofi_sketch", "Lo-Fi Sketch", 84, 8),
    ("templates.ambient_pad", "Ambient Pad", 70, 8),
    ("templates.rock_groove", "Rock Groove", 140, 8),
]


def _def_notes_to_notes(items: list[tuple[int, float, float, int]]) -> list[Note]:
    return [Note(pitch=int(p), start=float(s), length=float(l), velocity=int(v)) for p, s, l, v in items]


def _repeat_notes(notes: list[tuple[int, float, float, int]], every: float, total: float) -> list[tuple[int, float, float, int]]:
    out: list[tuple[int, float, float, int]] = []
    offset = 0.0
    while offset < total - 1e-9:
        for p, s, l, v in notes:
            if s + offset < total - 1e-9:
                out.append((p, s + offset, min(l, total - (s + offset)), v))
        offset += every
    return out


def _builtin_item(item_id: str, name: str, category: str, kind: str, instrument: str, bpm: int, beats: float) -> dict:
    return {
        "id": item_id,
        "name": name,
        "category": category,
        "kind": kind,
        "instrument": instrument,
        "bpm": float(bpm),
        "beats": float(beats),
        "path": "",
        "builtin": True,
    }


# ---------------------------------------------------------------------- 内置素材列表
def _builtin_items(category: str | None = None) -> list[dict]:
    out: list[dict] = []
    if category in (None, "drums"):
        for item_id, name, bpm, bars in _DRUM_DEFS:
            out.append(_builtin_item(item_id, name, "drums", "drum", DRUM_INSTRUMENT, bpm, 4.0 * len(bars)))
    if category in (None, "chords"):
        for item_id, name, bpm, instrument, prog in _CHORD_DEFS:
            out.append(_builtin_item(item_id, name, "chords", "melody", instrument, bpm, 4.0 * len(prog)))
    if category in (None, "midi"):
        for item_id, name, bpm, instrument, seq in _MIDI_DEFS:
            beats = max((s + l for _p, s, l, _v in seq), default=4.0)
            out.append(_builtin_item(item_id, name, "midi", "melody", instrument, bpm, float(math.ceil(beats))))
    if category in (None, "templates"):
        for item_id, name, bpm, bars in _TEMPLATE_DEFS:
            out.append(_builtin_item(item_id, name, "templates", "project", "", bpm, 4.0 * bars))
    return out


def _drum_pattern(def_id: str) -> list[dict[int, str]]:
    return next(bars for i, _n, _b, bars in _DRUM_DEFS if i == def_id)


def _chord_prog(def_id: str) -> list[list[int]]:
    return next(prog for i, _n, _b, _ins, prog in _CHORD_DEFS if i == def_id)


def _builtin_notes(item_id: str) -> tuple[list[tuple[int, float, float, int]], str] | None:
    for def_id, _name, _bpm, bars in _DRUM_DEFS:
        if def_id == item_id:
            return _drum_notes(bars), DRUM_INSTRUMENT
    for def_id, _name, _bpm, instrument, prog in _CHORD_DEFS:
        if def_id == item_id:
            return _chord_notes(prog), instrument
    for def_id, _name, _bpm, instrument, seq in _MIDI_DEFS:
        if def_id == item_id:
            return seq, instrument
    return None


def _builtin_bpm(item_id: str) -> int:
    for def_id, _name, bpm, _bars in _DRUM_DEFS:
        if def_id == item_id:
            return bpm
    for def_id, _name, bpm, _instrument, _prog in _CHORD_DEFS:
        if def_id == item_id:
            return bpm
    for def_id, _name, bpm, _instrument, _seq in _MIDI_DEFS:
        if def_id == item_id:
            return bpm
    for def_id, _name, bpm, _bars in _TEMPLATE_DEFS:
        if def_id == item_id:
            return bpm
    return 120


# ---------------------------------------------------------------------- 用户素材
def library_dir() -> Path:
    """用户素材目录（不存在时创建）。"""
    env = os.environ.get("FARISMC_LIBRARY_DIR")
    if env:
        path = Path(env).expanduser()
    else:
        data_dir = os.environ.get("FARISMC_DATA_DIR")
        base = Path(data_dir).expanduser() if data_dir else Path.home() / "Library" / "Application Support" / "FarisMC"
        path = base / "library"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _user_kind_for_suffix(suffix: str) -> str | None:
    suffix = suffix.lower()
    if suffix in AUDIO_EXTS:
        return "audio"
    if suffix in MIDI_EXTS:
        return "midi"
    if suffix in PROJECT_EXTS:
        return "project"
    return None


def _user_item_from_path(path: Path, root: Path) -> dict | None:
    kind = _user_kind_for_suffix(path.suffix)
    if kind is None:
        return None
    try:
        rel = path.resolve().relative_to(root.resolve())
    except ValueError:
        return None
    name = path.stem.strip() or path.name
    item = {
        "id": "user:" + rel.as_posix(),
        "name": name[:80],
        "category": "user",
        "kind": kind,
        "instrument": DRUM_INSTRUMENT if kind == "drum" else ("epiano" if kind == "melody" else ""),
        "bpm": 0.0,
        "beats": 0.0,
        "path": str(path),
        "builtin": False,
    }
    if kind == "audio":
        try:
            item["duration"] = round(float(audio_io.audio_duration(str(path))), 3)
        except Exception:
            item["duration"] = 0.0
    return item


def user_items() -> list[dict]:
    root = library_dir()
    out: list[dict] = []
    try:
        walker = sorted(root.rglob("*"))
    except OSError:
        return out
    for path in walker:
        if not path.is_file() or path.name.startswith("."):
            continue
        item = _user_item_from_path(path, root)
        if item is not None:
            out.append(item)
    out.sort(key=lambda it: (it["kind"], it["name"].lower(), it["id"]))
    return out


def _sanitize_stem(name: str) -> str:
    cleaned = re.sub(r"[^\w\u4e00-\u9fff .\-()（）]+", "_", name, flags=re.UNICODE).strip(" .")
    return (cleaned or "asset")[:60]


def _unique_destination(directory: Path, stem: str, suffix: str) -> Path:
    candidate = directory / f"{stem}{suffix}"
    number = 2
    while candidate.exists():
        candidate = directory / f"{stem} ({number}){suffix}"
        number += 1
    return candidate


def add_user_file(path: str | os.PathLike, *, name: str | None = None) -> dict:
    """把外部文件复制进用户素材目录并返回素材条目；格式不支持时抛 ValueError。"""
    src = Path(path).expanduser()
    if not src.is_file():
        raise ValueError(t("找不到文件：{path}", path=str(path)))
    suffix = src.suffix.lower()
    if _user_kind_for_suffix(suffix) is None:
        raise ValueError(t("不支持的素材格式：{ext}", ext=suffix or "?"))
    root = library_dir()
    try:
        inside = src.resolve().is_relative_to(root.resolve())
    except OSError:
        inside = False
    if inside:
        item = _user_item_from_path(src, root)
        if item is None:
            raise ValueError(t("不支持的素材格式：{ext}", ext=suffix or "?"))
        if name:
            stem = _sanitize_stem(name)
            if stem and stem != src.stem:
                dest = _unique_destination(root, stem, suffix)
                shutil.copy2(src, dest)
                item2 = _user_item_from_path(dest, root)
                if item2 is not None:
                    return item2
        return item
    stem = _sanitize_stem(name or src.stem)
    dest = _unique_destination(root, stem, suffix)
    shutil.copy2(src, dest)
    item = _user_item_from_path(dest, root)
    if item is None:
        raise ValueError(t("不支持的素材格式：{ext}", ext=suffix or "?"))
    return item


# ---------------------------------------------------------------------- 列表 / 查找
def list_items(category: str | None = None, query: str = "") -> list[dict]:
    if category is not None and category not in CATEGORIES:
        category = None
    items = _builtin_items(category) + (user_items() if category in (None, "user") else [])
    q = (query or "").strip().lower()
    if q:
        items = [it for it in items if q in it["name"].lower() or q in it["id"].lower() or q in it["kind"].lower()]
    return items


def find_item(item_id: str) -> dict | None:
    if not item_id:
        return None
    for item in _builtin_items():
        if item["id"] == item_id:
            return item
    for item in user_items():
        if item["id"] == item_id:
            return item
    return None


def item_summary(item: dict) -> str:
    """素材的简短说明（用于列表显示）。"""
    kind = kind_label(item.get("kind", "melody"))
    bpm = item.get("bpm") or 0
    beats = item.get("beats") or 0
    if item.get("kind") == "audio":
        parts = [kind]
        ext = Path(item.get("path", "")).suffix.lstrip(".").upper()
        if ext:
            parts.append(ext)
        seconds = float(item.get("duration") or item.get("beats") or 0.0)
        if seconds > 0:
            parts.append(t("{seconds} 秒", seconds=int(round(seconds))))
        return " · ".join(parts)
    if item.get("kind") == "project" and not item.get("builtin"):
        return f"{kind} · {Path(item.get('path', '')).suffix.lstrip('.').upper()}"
    if item.get("kind") == "midi" and not item.get("builtin"):
        return f"{kind} · MIDI"
    parts = [kind]
    if bpm:
        parts.append(f"{int(round(bpm))} BPM")
    if beats:
        parts.append(t("{beats} 拍", beats=int(round(beats))))
    return " · ".join(parts)


# ---------------------------------------------------------------------- 构建 / 插入
def _project_from_builtin(item: dict) -> Project:
    content = _builtin_notes(item["id"])
    if content is None:
        raise ValueError(t("找不到素材：{name}", name=item.get("name", item.get("id", ""))))
    tuples, instrument = content
    bpm = int(_builtin_bpm(item["id"]))
    beats = max((s + l for _p, s, l, _v in tuples), default=4.0)
    bpb = 4
    bars = max(1, min(MAX_BARS, int(math.ceil(beats / bpb - 1e-9))))
    if item["kind"] == "drum":
        track = Track(id=new_id(), name=t("鼓组"), kind="drum", instrument=DRUM_INSTRUMENT, volume=0.9,
                      notes=_def_notes_to_notes(tuples))
    else:
        track = Track(id=new_id(), name=item.get("name", "")[:40] or t("旋律"), kind="melody",
                      instrument=instrument or "epiano", volume=0.8, notes=_def_notes_to_notes(tuples))
    project = Project(title=item.get("name", "") or t("未命名工程"), bpm=bpm, bars=bars, tracks=[track])
    project.trim_notes()
    return project


def _build_template(item_id: str) -> Project:
    if item_id == "templates.pop_starter":
        bpm, bars = 120, 8
        total = 4.0 * bars
        drums = _repeat_notes(_drum_notes(_drum_pattern("drums.backbeat_8ths")), 4.0, total)
        chords_seq = _chord_notes(_chord_prog("chords.pop_1_5_6_4"))
        chords = _repeat_notes(chords_seq, 16.0, total)
        roots = [36, 43, 45, 41]
        bass: list[tuple[int, float, float, int]] = []
        for bar in range(bars):
            root = roots[bar % 4]
            base = bar * 4.0
            bass += [(root, base, 1.5, 100), (root, base + 1.75, 0.25, 86),
                     (root + 7 if root + 7 <= 50 else root, base + 2.0, 1.0, 96), (root, base + 3.0, 1.0, 92)]
        hook_seq = _MIDI_DEFS[0][4]
        hook = _repeat_notes(hook_seq, 8.0, 8.0)
        hook = [(p, s + 16.0, l, v) for p, s, l, v in hook if s + 16.0 < total]
        tracks = [
            Track(id=new_id(), name=t("鼓组"), kind="drum", instrument=DRUM_INSTRUMENT, volume=0.9, notes=_def_notes_to_notes(drums)),
            Track(id=new_id(), name=t("贝斯"), kind="melody", instrument="bass", volume=0.78, notes=_def_notes_to_notes(bass)),
            Track(id=new_id(), name=t("和弦"), kind="melody", instrument="epiano", volume=0.72, notes=_def_notes_to_notes(chords)),
            Track(id=new_id(), name=t("旋律"), kind="melody", instrument="lead", volume=0.75, notes=_def_notes_to_notes(hook)),
        ]
        project = Project(title=t("流行入门模板"), bpm=bpm, bars=bars, tracks=tracks,
                          chords={str(i): ["C", "G", "Am", "F"][i % 4] for i in range(bars)})
        project.sections = [Section(bar=0, kind="verse"), Section(bar=4, kind="chorus")]
    elif item_id == "templates.lofi_sketch":
        bpm, bars = 84, 8
        total = 4.0 * bars
        drums = _repeat_notes(_drum_notes(_drum_pattern("drums.lofi_boom_bap")), 4.0, total)
        chords_seq = _chord_notes(_chord_prog("chords.lofi_maj7"))
        chords = _repeat_notes(chords_seq, 16.0, total)
        roots = [41, 40, 38, 36]
        bass = []
        for bar in range(bars):
            root = roots[bar % 4]
            base = bar * 4.0
            bass += [(root, base, 2.5, 96), (root + 7, base + 2.5, 1.25, 84)]
        tracks = [
            Track(id=new_id(), name=t("鼓组"), kind="drum", instrument=DRUM_INSTRUMENT, volume=0.88, notes=_def_notes_to_notes(drums)),
            Track(id=new_id(), name=t("电钢琴"), kind="melody", instrument="epiano", volume=0.74,
                  effect="reverb", notes=_def_notes_to_notes(chords)),
            Track(id=new_id(), name=t("贝斯"), kind="melody", instrument="bass", volume=0.76, notes=_def_notes_to_notes(bass)),
        ]
        project = Project(title=t("Lo-Fi 小品模板"), bpm=bpm, bars=bars, tracks=tracks,
                          chords={str(i): ["Fmaj7", "Em7", "Dm7", "Cmaj7"][i % 4] for i in range(bars)})
    elif item_id == "templates.ambient_pad":
        bpm, bars = 70, 8
        total = 4.0 * bars
        chords_seq = _chord_notes(_chord_prog("chords.ambient_sus4"), length=3.9, velocity=70)
        chords = _repeat_notes(chords_seq, 16.0, total)
        arp_seq = [(72, 0.0, 1.5, 62), (76, 1.5, 1.5, 58), (79, 3.0, 1.0, 60)]
        arp = _repeat_notes(arp_seq, 4.0, total)
        roots = [36, 41, 43, 36]
        bass = []
        for bar in range(bars):
            bass.append((roots[bar % 4], bar * 4.0, 3.75, 72))
        tracks = [
            Track(id=new_id(), name=t("铺底"), kind="melody", instrument="pad", volume=0.72,
                  effect="reverb", notes=_def_notes_to_notes(chords)),
            Track(id=new_id(), name=t("钟声"), kind="melody", instrument="bell", volume=0.55,
                  effect="delay", notes=_def_notes_to_notes(arp)),
            Track(id=new_id(), name=t("低音"), kind="melody", instrument="bass", volume=0.68, notes=_def_notes_to_notes(bass)),
        ]
        project = Project(title=t("氛围铺底模板"), bpm=bpm, bars=bars, tracks=tracks)
    elif item_id == "templates.rock_groove":
        bpm, bars = 140, 8
        total = 4.0 * bars
        drums = _repeat_notes(_drum_notes(_drum_pattern("drums.pop_rock_2bar")), 8.0, total)
        chords_seq = _chord_notes(_chord_prog("chords.rock_power"), length=3.6, velocity=92)
        chords = _repeat_notes(chords_seq, 16.0, total)
        roots = [36, 43, 45, 41]
        bass = []
        for bar in range(bars):
            root = roots[bar % 4]
            for i in range(8):
                bass.append((root, bar * 4.0 + i * 0.5, 0.3, 98 if i % 2 == 0 else 88))
        tracks = [
            Track(id=new_id(), name=t("鼓组"), kind="drum", instrument=DRUM_INSTRUMENT, volume=0.9, notes=_def_notes_to_notes(drums)),
            Track(id=new_id(), name=t("节奏吉他"), kind="melody", instrument="distlead", volume=0.72,
                  notes=_def_notes_to_notes(chords)),
            Track(id=new_id(), name=t("贝斯"), kind="melody", instrument="bass", volume=0.8, notes=_def_notes_to_notes(bass)),
        ]
        project = Project(title=t("摇滚律动模板"), bpm=bpm, bars=bars, tracks=tracks,
                          chords={str(i): ["C5", "G5", "A5", "F5"][i % 4] for i in range(bars)})
    else:
        raise ValueError(t("找不到素材：{name}", name=item_id))
    project.loop.enabled = True
    project.loop.start_bar = 0
    project.loop.end_bar = bars
    project.trim_notes()
    project.clamp_loop()
    return project


def project_for_item(item: dict) -> Project:
    """把素材（含模板 / 用户文件）转换为可用于试听或插入的工程。"""
    if item.get("builtin"):
        if item.get("category") == "templates":
            return _build_template(item["id"])
        return _project_from_builtin(item)
    path = item.get("path", "")
    if item.get("kind") == "project":
        return Project.load(path)
    if item.get("kind") == "midi":
        from . import midi as midi_io

        project, _ignored = midi_io.load_midi_project(path)
        return project
    if item.get("kind") == "audio":
        project = Project(title=item.get("name", "") or t("未命名工程"), bpm=120, bars=1)
        track = Track(id=new_id(), name=t("音频"), kind=AUDIO_KIND, instrument=AUDIO_KIND, volume=0.85)
        project.tracks.append(track)
        clip = add_audio_clip(project, track, path, 0.0, name=item.get("name", ""))
        bar_beats = max(0.25, float(project.beats_per_bar))
        bars = max(1, min(MAX_BARS, int(math.ceil(clip.end() / bar_beats - 1e-9))))
        project.bars = bars
        return project
    raise ValueError(t("不支持的素材类型"))


def new_from_template(item_or_id: dict | str) -> Project:
    """用模板素材新建工程（内置模板或用户 .fmc / .mid 文件）。"""
    item = item_or_id if isinstance(item_or_id, dict) else find_item(str(item_or_id))
    if item is None:
        raise ValueError(t("找不到素材：{name}", name=str(item_or_id)))
    if item.get("category") == "templates" and item.get("builtin"):
        return _build_template(item["id"])
    if item.get("kind") == "project":
        return Project.load(item["path"])
    if item.get("kind") == "midi":
        from . import midi as midi_io

        project, _ignored = midi_io.load_midi_project(item["path"])
        return project
    raise ValueError(t("该素材不是模板"))


def track_for_item(project: Project, item: dict) -> Track:
    """为素材创建一条默认轨道（不加入工程）。"""
    if item.get("kind") == "audio":
        return Track(id=new_id(), name=project.next_track_name(AUDIO_KIND), kind=AUDIO_KIND, instrument=AUDIO_KIND, volume=0.85)
    if item.get("kind") == "drum":
        return Track(id=new_id(), name=project.next_track_name("drum"), kind="drum", instrument=DRUM_INSTRUMENT, volume=0.9)
    instrument = item.get("instrument") or "epiano"
    name = project.next_track_name("melody")
    return Track(id=new_id(), name=name, kind="melody", instrument=instrument, volume=0.8)


def _content_for_kind(item: dict, track_kind: str) -> tuple[list[Note], str]:
    project = project_for_item(item)
    if track_kind == "drum":
        for track in project.tracks:
            if track.kind == "drum" and track.notes:
                return list(track.notes), DRUM_INSTRUMENT
        raise ValueError(t("该素材中没有鼓组音符"))
    if track_kind == "melody":
        candidates = [tr for tr in project.tracks if tr.kind == "melody" and tr.notes]
        if not candidates:
            raise ValueError(t("该素材中没有可插入的音符"))
        # 用户 MIDI / 工程可能有多条旋律轨：按素材乐器匹配优先
        prefer = item.get("instrument") or ""
        chosen = next((tr for tr in candidates if tr.instrument == prefer), candidates[0])
        return list(chosen.notes), chosen.instrument or item.get("instrument") or "epiano"
    raise ValueError(t("素材「{name}」不能插入到这种轨道", name=item.get("name", "")))


def insert_into_track(project: Project, track: Track, item: dict, start_beat: float = 0.0) -> dict:
    """把素材插入到工程轨道（音符按 start_beat 偏移；音频素材生成音频片段）。"""
    start = max(0.0, float(start_beat))
    info = {"notes": 0, "clip": False, "extended_bars": 0}
    kind = item.get("kind")
    if kind == "project":
        if item.get("category") == "templates":
            raise ValueError(t("模板请用「从模板新建」打开"))
    if kind == "audio":
        if track.kind != AUDIO_KIND:
            raise ValueError(t("音频素材只能放入音频轨"))
        duration = float(audio_io.audio_duration(item["path"]))
        bpm = max(1.0, float(project.bpm_at_beat(start)))
        length_beats = max(MIN_CLIP_BEATS, duration * bpm / 60.0) if duration > 0 else MIN_CLIP_BEATS
        end = start + length_beats
    else:
        want = "drum" if kind == "drum" else "melody"
        if track.kind != want:
            if want == "drum":
                raise ValueError(t("鼓组素材只能放入鼓组轨"))
            raise ValueError(t("旋律素材只能放入旋律轨"))
        notes, instrument = _content_for_kind(item, want)
        was_empty = not track.notes
        existing_keys = {(round(n.start, 4), int(n.pitch)) for n in track.notes}
        added = 0
        end = start
        for note in notes:
            new_start = round(note.start + start, 4)
            key = (new_start, int(note.pitch))
            if key in existing_keys:
                continue
            existing_keys.add(key)
            track.notes.append(Note(pitch=int(note.pitch), start=new_start, length=float(note.length), velocity=int(note.velocity)))
            added += 1
            end = max(end, new_start + float(note.length))
        info["notes"] = added
        if was_empty and track.kind == "melody" and instrument:
            # 空白轨改用素材自带音色，插入后的听感与试听一致
            track.instrument = instrument
    needed = project.bars_for_beat(max(0.0, end))
    if needed > project.bars and project.bars < MAX_BARS:
        old_bars = project.bars
        new_bars = min(MAX_BARS, max(old_bars, needed))
        project.bars = new_bars
        info["extended_bars"] = new_bars - old_bars
        if project.loop.end_bar == old_bars:
            project.loop.end_bar = new_bars
    if kind == "audio":
        # 先按素材长度扩展小节，再创建片段，避免 add_audio_clip 按原工程末尾截断
        add_audio_clip(project, track, item["path"], start, name=item.get("name", ""), duration=duration)
        info["clip"] = True
        info["notes"] = 1
    project.trim_notes()
    return info


def item_default_instrument(item: dict) -> str:
    return str(item.get("instrument") or "")


# ---------------------------------------------------------------------- 试听
def _stereo_float(audio) -> np.ndarray:
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim == 1:
        arr = arr[:, None]
    if arr.ndim != 2:
        return np.zeros((0, 2), dtype=np.float32)
    if arr.shape[1] == 1:
        arr = np.repeat(arr, 2, axis=1)
    elif arr.shape[1] > 2:
        arr = arr[:, :2]
    arr = np.nan_to_num(np.ascontiguousarray(arr, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)
    return arr


def preview_buffer(item: dict) -> np.ndarray:
    """生成素材的试听缓冲（立体声 float32，renderer.SAMPLE_RATE）。"""
    path = str(item.get("path") or "")
    cache_key = item.get("id", "")
    if path:
        try:
            st = os.stat(path)
            cache_key = f"{cache_key}:{int(st.st_mtime_ns)}:{st.st_size}"
        except OSError:
            pass
    with _PREVIEW_CACHE_LOCK:
        hit = _PREVIEW_CACHE.get(cache_key)
        if hit is not None:
            _PREVIEW_CACHE.move_to_end(cache_key)
            return hit
    sr_out = int(renderer.SAMPLE_RATE)
    max_frames = int(PREVIEW_MAX_SECONDS * sr_out)
    if item.get("kind") == "audio":
        audio, sr = audio_io.load_audio(path)
        arr = _stereo_float(audio)
        if int(sr) != sr_out:
            arr = _stereo_float(audio_io.resample_audio(arr, int(sr), sr_out))
        arr = arr[:max_frames]
        peak = float(np.max(np.abs(arr))) if len(arr) else 0.0
        if peak > 0.98:
            arr = arr * np.float32(0.9 / peak)
    else:
        project = project_for_item(item)
        warnings: list = []
        buf = renderer.render_playback(project, warnings=warnings)
        arr = _stereo_float(buf)[:max_frames]
    with _PREVIEW_CACHE_LOCK:
        _PREVIEW_CACHE[cache_key] = arr
        while len(_PREVIEW_CACHE) > _PREVIEW_CACHE_MAX:
            _PREVIEW_CACHE.popitem(last=False)
    return arr


def clear_preview_cache() -> None:
    with _PREVIEW_CACHE_LOCK:
        _PREVIEW_CACHE.clear()
