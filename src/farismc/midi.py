"""Standard MIDI File（SMF type 1）导出与导入，仅依赖标准库。

导出：每条轨道一个通道（鼓组轨固定在 GM 第 10 通道，其余轨道依次使用其他通道），
480 PPQ，包含速度 / 拍号 / 轨道名 / 音色（GM Program）事件。
导入：支持 format 0 / 1，兼容 running status、velocity 0 表示音符结束等常见写法。
"""
from __future__ import annotations

import math
import os
import struct
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .i18n import t
from .model import (
    DRUM_INSTRUMENT,
    DRUM_PITCH_TO_NAME,
    MAX_BARS,
    MAX_BPM,
    MAX_TRACKS,
    MIDI_MAX,
    MIDI_MIN,
    MIN_BARS,
    MIN_BPM,
    Note,
    is_valid_time_signature,
    Project,
    Track,
    effective_notes,
    instrument_display_name,
    new_id,
)

TICKS_PER_BEAT = 480
DRUM_CHANNEL = 9  # GM 第 10 通道（0 起为 9）
MELODY_CHANNELS = tuple(ch for ch in range(16) if ch != DRUM_CHANNEL)

INSTRUMENT_GM_PROGRAM: dict[str, int] = {
    "piano": 0,
    "epiano": 4,
    "harpsichord": 6,
    "glockenspiel": 9,
    "bell": 11,
    "marimba": 12,
    "xylophone": 13,
    "tubular_bells": 14,
    "organ": 16,
    "pluck": 24,
    "distlead": 30,
    "bass": 32,
    "violin": 40,
    "viola": 41,
    "cello": 42,
    "contrabass": 43,
    "pizzicato": 45,
    "harp": 46,
    "guitar": 25,
    "timpani": 47,
    "strings": 48,
    "vocal": 53,
    "vocal_male": 54,
    "trumpet": 56,
    "trombone": 57,
    "tuba": 58,
    "horn": 60,
    "sax": 65,
    "oboe": 68,
    "bassoon": 70,
    "clarinet": 71,
    "piccolo": 72,
    "flute": 73,
    "lead": 80,
    "pad": 88,
    "clavinet": 7,
    "pipe_organ": 19,
    "accordion": 21,
    "celesta": 8,
    "supersaw": 81,
    "synth_brass": 62,
    "arp": 87,
    "choir_pad": 91,
    "bass_808": 38,
    "tremolo_strings": 44,
    "fiddle": 110,
    "recorder": 74,
    "ocarina": 79,
    "pan_flute": 75,
    "english_horn": 69,
    "flugelhorn": 59,
    "brass_section": 61,
    "vibraphone": 112,
    "steel_drum": 114,
    "music_box": 10,
    "kalimba": 108,
    "guzheng": 107,
    "erhu": 111,
    "pipa": 105,
    "dizi": 78,
    "sitar": 104,
    "duduk": 76,
}

_PROGRAM_TO_INSTRUMENT = {program: name for name, program in INSTRUMENT_GM_PROGRAM.items()}
_GM_RANGES: list[tuple[int, int, str]] = [
    (0, 3, "piano"),
    (4, 5, "epiano"),
    (6, 7, "harpsichord"),
    (8, 10, "bell"),
    (11, 11, "bell"),
    (12, 12, "marimba"),
    (13, 13, "xylophone"),
    (14, 15, "tubular_bells"),
    (16, 23, "organ"),
    (25, 25, "guitar"),
    (24, 31, "pluck"),
    (32, 39, "bass"),
    (40, 40, "violin"),
    (41, 41, "viola"),
    (42, 42, "cello"),
    (43, 43, "contrabass"),
    (44, 44, "strings"),
    (45, 45, "pizzicato"),
    (46, 46, "harp"),
    (47, 47, "timpani"),
    (48, 55, "strings"),
    (56, 56, "trumpet"),
    (57, 57, "trombone"),
    (58, 59, "tuba"),
    (60, 63, "horn"),
    (64, 67, "sax"),
    (68, 68, "oboe"),
    (69, 69, "sax"),
    (70, 70, "bassoon"),
    (71, 71, "clarinet"),
    (72, 72, "piccolo"),
    (73, 79, "flute"),
    (80, 87, "lead"),
    (88, 95, "pad"),
    (96, 103, "pad"),
    (104, 111, "pluck"),
    (112, 119, "marimba"),
    (120, 127, "pluck"),
]


def instrument_for_program(program: int) -> str:
    program = max(0, min(127, int(program)))
    if program in _PROGRAM_TO_INSTRUMENT:
        return _PROGRAM_TO_INSTRUMENT[program]
    for lo, hi, name in _GM_RANGES:
        if lo <= program <= hi:
            return name
    return "epiano"


@dataclass
class ParsedTrack:
    name: str
    kind: str  # "melody" | "drum"
    instrument: str
    channel: int
    notes: list[Note] = field(default_factory=list)


@dataclass
class MidiData:
    format: int
    ppq: int
    bpm: int
    time_signature: list[int]
    tracks: list[ParsedTrack] = field(default_factory=list)
    ignored_notes: int = 0


# ====================================================================== 写入
def _vlq(value: int) -> bytes:
    value = max(0, int(value))
    out = [value & 0x7F]
    value >>= 7
    while value:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    return bytes(reversed(out))


def _meta(kind: int, payload: bytes) -> bytes:
    return bytes((0xFF, kind)) + _vlq(len(payload)) + payload


def _channel_for_tracks(tracks: list[Track]) -> list[int]:
    channels: list[int] = []
    melody_index = 0
    for track in tracks:
        if track.kind == "drum":
            channels.append(DRUM_CHANNEL)
        else:
            channels.append(MELODY_CHANNELS[melody_index % len(MELODY_CHANNELS)])
            melody_index += 1
    return channels


def _tempo_track(project: Project, *, include_markers: bool = True) -> bytes:
    events: list[tuple[int, int, bytes]] = []
    for node in project.time_sig_nodes():
        tick = max(0, int(round(project.bar_start_beat(node.bar) * TICKS_PER_BEAT)))
        den_power = int(round(math.log2(max(1, int(node.denominator)))))
        events.append((tick, 0, _meta(0x58, bytes((int(node.numerator) & 0xFF, den_power & 0xFF, 24, 8)))))
    def _tempo_event(beat: float, bpm: float) -> None:
        tick = max(0, int(round(float(beat) * TICKS_PER_BEAT)))
        us_per_beat = int(round(60_000_000 / max(1.0, float(bpm))))
        us = max(1, min(0xFFFFFF, us_per_beat))
        payload = bytes(((us >> 16) & 0xFF, (us >> 8) & 0xFF, us & 0xFF))
        events.append((tick, 1, _meta(0x51, payload)))

    tempo_nodes = project.tempo_nodes()
    for i, node in enumerate(tempo_nodes):
        _tempo_event(node.beat, node.bpm)
        if i + 1 >= len(tempo_nodes):
            continue
        nxt = tempo_nodes[i + 1]
        ramp = node.normalized_ramp()
        seg_beats = float(nxt.beat - node.beat)
        if ramp == "hold" or seg_beats <= 1e-6 or abs(float(nxt.bpm) - float(node.bpm)) < 1e-9:
            continue
        # 渐变段写入密集速度事件，让其他 DAW 也能还原渐快 / 渐慢
        steps = max(2, min(512, int(math.ceil(seg_beats * 8.0))))
        for k in range(1, steps):
            x = k / steps
            beat = float(node.beat) + seg_beats * x
            bpm = Project._ramp_bpm(node.bpm, nxt.bpm, ramp, x)
            _tempo_event(beat, bpm)
    if include_markers:
        for sec in sorted(project.sections, key=lambda s: s.bar):
            tick = max(0, int(round(project.bar_start_beat(sec.bar) * TICKS_PER_BEAT)))
            events.append((tick, 2, _meta(0x06, sec.display_name().encode("utf-8")[:127])))
    events.sort(key=lambda item: (item[0], item[1]))
    body = b""
    last_tick = 0
    for tick, _order, data in events:
        body += _vlq(tick - last_tick) + data
        last_tick = tick
    body += _vlq(0) + _meta(0x2F, b"")
    return body


def _track_chunk(track: Track, channel: int) -> bytes:
    events: list[tuple[int, int, bytes]] = []
    name_bytes = track.name.encode("utf-8")[:127]
    events.append((0, 0, _meta(0x03, name_bytes)))
    if track.kind != "drum":
        program = INSTRUMENT_GM_PROGRAM.get(track.instrument, 0)
        events.append((0, 1, bytes((0xC0 | channel, program & 0x7F))))
    for note in effective_notes(track):
        start = max(0, int(round(float(note.start) * TICKS_PER_BEAT)))
        end = max(start + 1, int(round((float(note.start) + float(note.length)) * TICKS_PER_BEAT)))
        pitch = max(0, min(127, int(note.pitch)))
        vel = max(1, min(127, int(note.velocity)))
        events.append((start, 3, bytes((0x90 | channel, pitch, vel))))
        events.append((end, 2, bytes((0x80 | channel, pitch, 0))))
    events.sort(key=lambda item: (item[0], item[1]))
    body = b""
    last_tick = 0
    for tick, _order, data in events:
        body += _vlq(tick - last_tick) + data
        last_tick = tick
    body += _vlq(0) + _meta(0x2F, b"")
    return body


def _encode_smf(chunks: list[bytes]) -> bytes:
    header = b"MThd" + struct.pack(">IHHH", 6, 1, len(chunks), TICKS_PER_BEAT)
    out = bytearray(header)
    for chunk in chunks:
        out += b"MTrk" + struct.pack(">I", len(chunk)) + chunk
    return bytes(out)


def project_to_midi(project: Project, *, include_markers: bool = True) -> bytes:
    tracks = list(project.tracks)
    if not tracks:
        raise ValueError(t("工程中没有轨道，无法导出 MIDI"))
    channels = _channel_for_tracks(tracks)
    chunks = [_tempo_track(project, include_markers=include_markers)]
    for track, channel in zip(tracks, channels):
        chunks.append(_track_chunk(track, channel))
    return _encode_smf(chunks)


def track_to_midi(project: Project, track: Track, *, include_markers: bool = False) -> bytes:
    """单条轨道编码为独立的 SMF type 1 文件（含速度 / 拍号轨，鼓组轨使用 GM 第 10 通道）。"""
    channel = DRUM_CHANNEL if track.kind == "drum" else MELODY_CHANNELS[0]
    return _encode_smf([_tempo_track(project, include_markers=include_markers), _track_chunk(track, channel)])


def sanitize_filename(name: str, fallback: str = "Track") -> str:
    text = "".join("_" if ch in '/\\:*?"<>|' or ord(ch) < 32 else ch for ch in str(name or ""))
    text = " ".join(text.split()).strip(" .")
    return text[:60] or fallback


def _atomic_write_bytes(path: str | os.PathLike, data: bytes) -> None:
    path = os.fspath(path)
    directory = os.path.dirname(os.path.abspath(path)) or "."
    fd, tmp = tempfile.mkstemp(prefix=".farismc-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_midi(project: Project, path: str | os.PathLike, *, include_markers: bool = True) -> int:
    """导出工程为 SMF type 1 文件（含速度 / 拍号映射与段落标记），返回写入的轨道数。"""
    data = project_to_midi(project, include_markers=include_markers)
    _atomic_write_bytes(path, data)
    return len(project.tracks)


def write_midi_batch(project: Project, directory: str | os.PathLike) -> list[str]:
    """批量导出：完整工程 MIDI（<工程名>.mid）+ 每条轨道一个 MIDI 文件（<工程名> - 01 轨道名.mid）。

    返回写入的全部文件路径，第一个为完整工程文件。
    """
    tracks = list(project.tracks)
    if not tracks:
        raise ValueError(t("工程中没有轨道，无法导出 MIDI"))
    directory = os.fspath(directory)
    os.makedirs(directory, exist_ok=True)
    base = sanitize_filename(project.title or t("未命名工程"), "project")
    main_path = os.path.join(directory, f"{base}.mid")
    _atomic_write_bytes(main_path, project_to_midi(project))
    written = [main_path]
    for index, track in enumerate(tracks, start=1):
        # 序号前缀保证文件名唯一（重名轨道或大小写不敏感文件系统都不会互相覆盖）
        tname = sanitize_filename(track.name, f"Track {index}")
        path = os.path.join(directory, f"{base} - {index:02d} {tname}.mid")
        _atomic_write_bytes(path, track_to_midi(project, track))
        written.append(path)
    return written


# ====================================================================== 读取
def _read_vlq(data: bytes, idx: int, end: int) -> tuple[int, int]:
    value = 0
    for _ in range(4):
        if idx >= end:
            raise ValueError(t("MIDI 数据不完整（VLQ 超出范围）"))
        byte = data[idx]
        idx += 1
        value = (value << 7) | (byte & 0x7F)
        if not (byte & 0x80):
            return value, idx
    raise ValueError(t("MIDI 数据无效（VLQ 过长）"))


def parse_midi(data: bytes) -> MidiData:
    if not isinstance(data, (bytes, bytearray)):
        raise ValueError(t("MIDI 数据无效（类型错误）"))
    data = bytes(data)
    if len(data) < 14 or data[:4] != b"MThd":
        raise ValueError(t("不是有效的 MIDI 文件（缺少 MThd 文件头）"))
    header_len = struct.unpack(">I", data[4:8])[0]
    if header_len < 6 or len(data) < 8 + header_len:
        raise ValueError(t("MIDI 文件头不完整"))
    fmt, ntrks, division = struct.unpack(">HHH", data[8:14])
    if fmt not in (0, 1, 2):
        raise ValueError(t("不支持的 MIDI 格式（format {fmt}）", fmt=fmt))
    if division & 0x8000:
        raise ValueError(t("不支持 SMPTE 时间码格式的 MIDI 文件"))
    ppq = int(division)
    if ppq <= 0:
        raise ValueError(t("MIDI 分辨率无效"))

    pos = 8 + header_len
    bpm = 120
    time_signature = [4, 4]
    tempo_seen = False
    pending: dict[tuple[int, int], tuple[int, int]] = {}  # (channel, pitch) -> (start_tick, velocity)
    raw_notes: dict[int, list[tuple[int, int, int, int]]] = {}  # channel -> [(start, end, pitch, vel)]
    channel_order: list[int] = []
    channel_names: dict[int, str] = {}
    programs: dict[int, int] = {}
    last_tick = 0
    chunk_count = 0

    while chunk_count < ntrks and pos + 8 <= len(data):
        if data[pos:pos + 4] != b"MTrk":
            break
        chunk_len = struct.unpack(">I", data[pos + 4:pos + 8])[0]
        start = pos + 8
        end = start + chunk_len
        if end > len(data):
            raise ValueError(t("MIDI 轨道数据不完整"))
        pos = end
        chunk_count += 1
        idx = start
        tick = 0
        running = 0
        chunk_name = ""
        chunk_program: tuple[int, int] | None = None
        chunk_channels: dict[int, bool] = {}

        while idx < end:
            delta, idx = _read_vlq(data, idx, end)
            tick += delta
            if idx >= end:
                break
            byte = data[idx]
            if byte & 0x80:
                status = byte
                idx += 1
            else:
                if running == 0:
                    raise ValueError(t("MIDI 数据无效（缺少状态字节）"))
                status = running

            if status == 0xFF:
                if idx >= end:
                    break
                kind = data[idx]
                idx += 1
                length, idx = _read_vlq(data, idx, end)
                if idx + length > end:
                    raise ValueError(t("MIDI 数据不完整（Meta 事件被截断）"))
                payload = data[idx:idx + length]
                idx += length
                if kind == 0x03 and not chunk_name:
                    chunk_name = payload.decode("utf-8", errors="replace").strip()
                elif kind == 0x51 and len(payload) >= 3:
                    micros = (payload[0] << 16) | (payload[1] << 8) | payload[2]
                    if micros > 0 and not tempo_seen:
                        bpm = max(MIN_BPM, min(MAX_BPM, int(round(60_000_000 / micros))))
                        tempo_seen = True
                elif kind == 0x58 and len(payload) >= 2:
                    num = payload[0]
                    den = 2 ** payload[1]
                    candidate = [int(num), int(den)]
                    if is_valid_time_signature(candidate[0], candidate[1]) and time_signature == [4, 4]:
                        time_signature = candidate
                elif kind == 0x2F:
                    break
                continue

            if status in (0xF0, 0xF7):
                length, idx = _read_vlq(data, idx, end)
                idx += length
                running = 0
                if idx > end:
                    raise ValueError(t("MIDI 数据不完整（SysEx 事件被截断）"))
                continue

            if status >= 0xF0:
                # 系统实时消息（0xF8–0xFE）：单字节，不改变 running status
                continue

            running = status
            kind = status & 0xF0
            channel = status & 0x0F
            if kind in (0xC0, 0xD0):
                if idx >= end:
                    raise ValueError(t("MIDI 数据不完整（通道消息被截断）"))
                d1 = data[idx] & 0x7F
                idx += 1
                if kind == 0xC0 and channel not in programs:
                    programs[channel] = d1
                    if chunk_program is None:
                        chunk_program = (channel, d1)
                continue
            if idx + 1 >= end:
                raise ValueError(t("MIDI 数据不完整（通道消息被截断）"))
            d1 = data[idx] & 0x7F
            d2 = data[idx + 1] & 0x7F
            idx += 2

            if kind == 0x90 and d2 > 0:
                if channel not in chunk_channels:
                    chunk_channels[channel] = True
                    if channel not in channel_order:
                        channel_order.append(channel)
                key = (channel, d1)
                if key in pending:
                    old_start, old_vel = pending[key]
                    raw_notes.setdefault(channel, []).append((old_start, tick, d1, old_vel))
                pending[key] = (tick, d2)
            elif kind == 0x80 or (kind == 0x90 and d2 == 0):
                key = (channel, d1)
                if key in pending:
                    old_start, old_vel = pending.pop(key)
                    raw_notes.setdefault(channel, []).append((old_start, tick, d1, old_vel))
                    if channel not in chunk_channels:
                        chunk_channels[channel] = True
                        if channel not in channel_order:
                            channel_order.append(channel)
            # 其他通道消息（控制变化、弯音等）忽略
        # 孤立音符在轨道末尾结束
        track_end = max(tick, last_tick)
        last_tick = track_end
        for (channel, pitch), (old_start, old_vel) in list(pending.items()):
            if channel in chunk_channels:
                raw_notes.setdefault(channel, []).append((old_start, max(old_start + 1, track_end), pitch, old_vel))
        pending.clear()
        if chunk_name:
            if chunk_program is not None:
                channel_names.setdefault(chunk_program[0], chunk_name)
            elif len(chunk_channels) == 1:
                channel_names.setdefault(next(iter(chunk_channels)), chunk_name)

    if chunk_count == 0:
        raise ValueError(t("MIDI 文件中没有轨道"))

    parsed_tracks: list[ParsedTrack] = []
    ignored = 0
    for channel in channel_order:
        notes_raw = raw_notes.get(channel, [])
        if not notes_raw:
            continue
        name = channel_names.get(channel, "")
        if channel == DRUM_CHANNEL:
            notes: list[Note] = []
            for start_t, end_t, pitch, vel in notes_raw:
                if pitch not in DRUM_PITCH_TO_NAME:
                    ignored += 1
                    continue
                notes.append(_make_note(start_t, end_t, pitch, vel, ppq))
            if not notes:
                continue
            parsed_tracks.append(ParsedTrack(
                name=name,
                kind="drum",
                instrument=DRUM_INSTRUMENT,
                channel=channel,
                notes=notes,
            ))
        else:
            instrument = instrument_for_program(programs.get(channel, 0))
            notes = []
            for start_t, end_t, pitch, vel in notes_raw:
                if pitch < MIDI_MIN or pitch > MIDI_MAX:
                    ignored += 1
                    continue
                notes.append(_make_note(start_t, end_t, pitch, vel, ppq))
            if not notes:
                continue
            parsed_tracks.append(ParsedTrack(
                name=name,
                kind="melody",
                instrument=instrument,
                channel=channel,
                notes=notes,
            ))
    if not parsed_tracks:
        raise ValueError(t("MIDI 文件中没有可导入的音符"))

    return MidiData(
        format=int(fmt),
        ppq=ppq,
        bpm=int(bpm),
        time_signature=list(time_signature),
        tracks=parsed_tracks,
        ignored_notes=ignored,
    )


def _make_note(start_tick: int, end_tick: int, pitch: int, velocity: int, ppq: int) -> Note:
    start = max(0.0, start_tick / ppq)
    end = max(start, end_tick / ppq)
    length = max(0.05, end - start)
    return Note(
        pitch=int(pitch),
        start=round(start, 6),
        length=round(length, 6),
        velocity=max(1, min(127, int(velocity))),
    )


def midi_to_project(data: MidiData | bytes, title: str | None = None) -> tuple[Project, int]:
    """把解析后的 MIDI 数据转换为 FarisMC 工程（最多 MAX_TRACKS 条轨道）。"""
    if isinstance(data, (bytes, bytearray)):
        data = parse_midi(bytes(data))
    tracks: list[Track] = []
    for i, parsed in enumerate(data.tracks[:MAX_TRACKS]):
        default_name = (
            t("鼓组") if parsed.kind == "drum"
            else t(instrument_display_name(parsed.instrument))
        )
        name = (parsed.name or "").strip() or f"{default_name} {i + 1}"
        tracks.append(Track(
            id=new_id(),
            name=name[:60],
            kind=parsed.kind,
            instrument=parsed.instrument,
            volume=0.9 if parsed.kind == "drum" else 0.8,
            notes=[Note(pitch=n.pitch, start=n.start, length=n.length, velocity=n.velocity) for n in parsed.notes],
        ))
    if not tracks:
        raise ValueError(t("MIDI 文件中没有可导入的音符"))
    ts = list(data.time_signature)
    bpb = max(0.25, float(ts[0]) * 4.0 / float(ts[1]))
    max_end = max((n.start + n.length for tr in tracks for n in tr.notes), default=0.0)
    needed = int(math.ceil(max_end / bpb - 1e-9)) if max_end > 0 else MIN_BARS
    bars = max(MIN_BARS, min(MAX_BARS, needed))
    project = Project(
        title=title or t("未命名工程"),
        bpm=int(data.bpm),
        time_signature=ts,
        bars=bars,
        tracks=tracks,
    )
    project.trim_notes()
    project.clamp_loop()
    project.loop.enabled = False
    project.loop.start_bar = 0
    project.loop.end_bar = project.bars
    return project, data.ignored_notes


def load_midi_project(path: str | os.PathLike) -> tuple[Project, int]:
    """读取 .mid 文件并转换为工程，返回 (工程, 被忽略的音符数)。"""
    path = os.fspath(path)
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except FileNotFoundError:
        raise ValueError(t("找不到文件：{path}", path=path)) from None
    except OSError as exc:
        raise ValueError(t("读取文件失败：{error}", error=exc)) from None
    stem = Path(path).stem.strip() or None
    try:
        return midi_to_project(raw, title=stem)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(t("MIDI 文件无效：{error}", error=exc)) from None


def load_midi_files(paths: list[str | os.PathLike]) -> tuple[Project, int]:
    """批量导入多个 MIDI 文件：按顺序合并轨道（上限 MAX_TRACKS），速度 / 拍号 / 标题取第一个文件。"""
    files = [os.fspath(p) for p in paths]
    if not files:
        raise ValueError(t("MIDI 文件中没有可导入的音符"))
    base: Project | None = None
    merged: list[Track] = []
    ignored_total = 0
    for path in files:
        incoming, ignored = load_midi_project(path)
        ignored_total += ignored
        tracks = list(incoming.tracks)
        if base is None:
            base = incoming
        for track in tracks:
            if len(merged) >= MAX_TRACKS:
                break
            track.id = new_id()
            merged.append(track)
    if base is None or not merged:
        raise ValueError(t("MIDI 文件中没有可导入的音符"))
    base.tracks = merged
    max_end = max((n.start + n.length for tr in merged for n in tr.notes), default=0.0)
    needed = base.bars_for_beat(max_end) if max_end > 0 else MIN_BARS
    base.bars = max(MIN_BARS, min(MAX_BARS, int(needed)))
    base.trim_notes()
    base.clamp_loop()
    base.loop.enabled = False
    base.loop.start_bar = 0
    base.loop.end_bar = base.bars
    return base, ignored_total
