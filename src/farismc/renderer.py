"""离线渲染与混音：把工程渲染成立体声 PCM 缓冲，并导出 WAV。"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import zlib
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import audio_io, extensions as _extensions, loudness, mastering, mixer, performance
from . import plugins as plugin_host, synth
from . import stretch as stretch_mod
from .i18n import t
from .model import (
    AUDIO_KIND,
    SAMPLER_INSTRUMENT,
    VOCAL_INSTRUMENTS,
    Project,
    Track,
    audio_clip_effective_stretch,
    effective_notes,
    get_lane,
    is_valid_time_signature,
    lyric_is_background,
    time_signature_accent_every,
    time_signature_beat_unit,
)

SAMPLE_RATE = synth.SAMPLE_RATE
TAIL_SECONDS = 2.0  # 渲染时预留的释放尾音空间
EXPORT_TAIL_SILENCE = 0.05  # 导出时末尾追加的静音（秒）
FADE_IN_SECONDS = 0.003
FADE_OUT_SECONDS = 0.015
LIMIT_THRESHOLD = 0.8
METER_WINDOW_SECONDS = 0.04  # 电平表统计时间窗
MASTER_LANE = "master_volume"

_AUDIO_CACHE_LOCK = threading.RLock()
_AUDIO_PROC_CACHE: "OrderedDict[tuple, np.ndarray]" = OrderedDict()
_AUDIO_CACHE_MAX = 6

_MAX_RENDER_WORKERS = 4
_TRACK_CACHE_RAM_FRACTION = 0.08
_TRACK_CACHE_MIN_BYTES = 384 * 1024 * 1024
_TRACK_CACHE_MAX_BYTES = 1400 * 1024 * 1024


class RenderCancelled(Exception):
    """后台渲染被更新的一次渲染请求取代。"""


def _digest(value) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str).encode("utf-8")
    return hashlib.blake2b(payload, digest_size=20).hexdigest()


def _physical_memory_bytes() -> int:
    try:
        return int(os.sysconf("SC_PAGE_SIZE")) * int(os.sysconf("SC_PHYS_PAGES"))
    except (ValueError, OSError, AttributeError):
        return 0


class TrackRenderCache:
    """按轨道指纹缓存轨道信号链处理后的缓冲：切换独奏 / 静音只需重新混音，无需重渲染轨道。"""

    def __init__(self, max_bytes: int | None = None) -> None:
        if max_bytes is None:
            ram = _physical_memory_bytes()
            if ram > 0:
                max_bytes = int(min(_TRACK_CACHE_MAX_BYTES, max(_TRACK_CACHE_MIN_BYTES, ram * _TRACK_CACHE_RAM_FRACTION)))
            else:
                max_bytes = _TRACK_CACHE_MIN_BYTES
        self.max_bytes = int(max_bytes)
        self._entries: "OrderedDict[str, tuple[np.ndarray, np.ndarray | None, bool, int]]" = OrderedDict()
        self._bytes = 0
        self._lock = threading.RLock()

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    @property
    def nbytes(self) -> int:
        with self._lock:
            return self._bytes

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._bytes = 0

    def get(self, key: str, want_pre: bool = False) -> tuple[np.ndarray, np.ndarray | None] | None:
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            buf, pre, pre_ready, _size = entry
            if want_pre and not pre_ready:
                return None
            self._entries.move_to_end(key)
            return buf, pre

    def put(self, key: str, buf: np.ndarray, pre: np.ndarray | None, pre_ready: bool = False) -> None:
        size = int(buf.nbytes) + (int(pre.nbytes) if pre is not None else 0)
        if size > self.max_bytes:
            return
        with self._lock:
            old = self._entries.pop(key, None)
            if old is not None:
                self._bytes -= old[3]
            self._entries[key] = (buf, pre, bool(pre_ready), size)
            self._bytes += size
            while self._bytes > self.max_bytes and self._entries:
                _key, evicted = self._entries.popitem(last=False)
                self._bytes -= evicted[3]


def _track_uses_plugin(track: Track) -> bool:
    if track.kind != "drum":
        slot = getattr(track, "plugin_instrument", None)
        if slot is not None and getattr(slot, "enabled", True):
            return True
    for slot in getattr(track, "plugin_effects", None) or []:
        if getattr(slot, "enabled", True):
            return True
    return False


def _needs_serial_track(track: Track) -> bool:
    """插件或外接扩展音色的轨道留在调用线程渲染（插件 / 扩展不一定线程安全）。"""
    if _track_uses_plugin(track):
        return True
    if track.kind == "melody" and track.instrument in VOCAL_INSTRUMENTS:
        return _extensions.extension_instrument(track.instrument) is not None
    return False


def _render_context_dict(project: Project) -> dict:
    data = project.to_dict()
    for key in (
        "tracks", "title", "master", "returns", "buses", "sections", "chords",
        "metronome", "loop", "master_volume", "master_limiter",
    ):
        data.pop(key, None)
    return data


def _file_fingerprint(path: str) -> list | None:
    if not path:
        return None
    try:
        st = os.stat(path)
    except OSError:
        return [str(path), None, None]
    return [str(path), int(st.st_mtime_ns), int(st.st_size)]


def _sidechain_scope_digest(project: Project) -> str | None:
    tracks = list(project.tracks)
    has_sidechain = any(
        getattr(getattr(t, "comp", None), "enabled", False) and getattr(getattr(t, "comp", None), "sidechain", "")
        for t in tracks
    )
    if not has_sidechain:
        return None
    payload = []
    for track in sorted(tracks, key=lambda x: x.id):
        data = track.to_dict()
        for key in (
            "volume", "pan", "mute", "solo", "name", "sends", "bus",
            "effect", "effect_mix", "eq", "comp", "automation",
        ):
            data.pop(key, None)
        payload.append(data)
    return _digest(payload)


def _track_render_key(
    project: Project,
    track: Track,
    ctx_digest: str,
    sidechain_digest: str | None,
    start_beat: float,
    end_beat: float,
    start_frame: int,
    total_frames: int,
) -> str:
    data = track.to_dict()
    for key in ("mute", "solo", "name", "sends", "bus"):
        data.pop(key, None)
    files: list = []
    if track.kind == AUDIO_KIND:
        for clip in getattr(track, "audio_clips", []) or []:
            path = project.audio_clip_abs_path(clip) if hasattr(project, "audio_clip_abs_path") else clip.path
            files.append(_file_fingerprint(path))
    elif track.instrument == SAMPLER_INSTRUMENT:
        path = project.sampler_abs_path(track) if hasattr(project, "sampler_abs_path") else track.sampler.path
        files.append(_file_fingerprint(path))
    payload = {
        "ctx": ctx_digest,
        "track": data,
        "files": files,
        "range": [round(float(start_beat), 9), round(float(end_beat), 9), int(start_frame), int(total_frames)],
    }
    if sidechain_digest is not None:
        payload["raw"] = sidechain_digest
    return _digest(payload)


def playback_fingerprint(project: Project) -> str:
    """整首播放缓冲的指纹（含轨道 / 混音 / 速度 / 母带 / 外部音频文件状态）。

    总音量、循环区间、标题不影响播放缓冲（由音频引擎实时施加）。
    """
    data = project.to_dict()
    for key in ("title", "loop", "master_volume"):
        data.pop(key, None)
    files: list = []
    for track in getattr(project, "tracks", []) or []:
        if track.kind == AUDIO_KIND:
            for clip in getattr(track, "audio_clips", []) or []:
                path = project.audio_clip_abs_path(clip) if hasattr(project, "audio_clip_abs_path") else clip.path
                files.append(_file_fingerprint(path))
        elif track.instrument == SAMPLER_INSTRUMENT:
            path = project.sampler_abs_path(track) if hasattr(project, "sampler_abs_path") else track.sampler.path
            files.append(_file_fingerprint(path))
    base = getattr(project, "base_dir", "")
    base_abs = os.path.abspath(str(base)) if base else ""
    return _digest({"project": data, "files": files, "base_dir": base_abs, "sr": int(SAMPLE_RATE)})


def _track_sort_cost(track: Track) -> float:
    """并行渲染的调度优先级：越重的轨道越先提交，减少长任务拖尾。"""
    if track.kind == AUDIO_KIND:
        total_beats = sum(float(c.length) for c in getattr(track, "audio_clips", []) or [])
        return 0.5 + 0.001 * total_beats
    try:
        notes = effective_notes(track)
    except Exception:
        notes = []
    if track.kind == "drum":
        return 0.1 + 0.0006 * len(notes)
    return 1.0 + _SYNTH_NOTE_COST.get(track.instrument, 0.006) * len(notes)


_SYNTH_NOTE_COST = {
    "piano": 0.0095,
    "guitar": 0.011,
    "guzheng": 0.0115,
    "pipa": 0.0055,
    "erhu": 0.021,
    "dizi": 0.0036,
    "bass": 0.002,
    "epiano": 0.002,
    "pad": 0.004,
    "strings": 0.009,
    "brass": 0.006,
    "flute": 0.0036,
    "clarinet": 0.006,
    "harp": 0.008,
}


def estimate_render_seconds(project: Project) -> float:
    """粗估整首播放渲染耗时（秒），用于决定是否转到后台线程渲染。"""
    try:
        duration = max(0.5, float(project.song_seconds()))
    except Exception:
        duration = 60.0
    total = 0.05 + 0.0015 * duration
    for track in audible_tracks(project):
        if track.kind == AUDIO_KIND:
            total += 0.10 + 0.0023 * duration
            continue
        try:
            notes = effective_notes(track)
        except Exception:
            notes = []
        if not notes:
            continue
        if track.kind == "drum":
            total += 0.01 + 0.0006 * len(notes)
            continue
        weight = _SYNTH_NOTE_COST.get(track.instrument, 0.006)
        if track.instrument in VOCAL_INSTRUMENTS and _extensions.extension_instrument(track.instrument) is not None:
            weight = 0.3
        cost = 0.02
        for note in notes:
            try:
                dur_s = max(0.03, project.beat_to_seconds(note.start + note.length) - project.beat_to_seconds(note.start))
            except Exception:
                dur_s = 0.5
            cost += weight * (0.35 + 0.65 * min(1.0, dur_s))
        if getattr(track, "eq", None) is not None and track.eq.enabled:
            cost += 0.05 + 0.0012 * duration
        total += cost
    master = getattr(project, "master", None)
    if master is not None and not master.is_default():
        total += 0.02 + 0.010 * duration
    else:
        total += 0.002 * duration
    return float(total)


def frames_for_beats(beats: float, bpm: float) -> int:
    return int(round(float(beats) * 60.0 / float(bpm) * SAMPLE_RATE))


def frames_for_beat(project: Project, beat: float) -> int:
    """按工程速度映射把拍换算成采样帧（无速度映射时等价于 frames_for_beats）。"""
    return int(round(project.beat_to_seconds(beat) * SAMPLE_RATE))


def song_frames(project: Project) -> int:
    return max(1, frames_for_beat(project, project.total_beats))


def audible_tracks(project: Project) -> list[Track]:
    any_solo = any(t.solo for t in project.tracks)
    result: list[Track] = []
    for track in project.tracks:
        if track.mute:
            continue
        if any_solo and not track.solo:
            continue
        result.append(track)
    return result


def soft_limit(buf: np.ndarray, threshold: float = LIMIT_THRESHOLD) -> np.ndarray:
    """软限幅：阈值以内保持线性，超出部分用 tanh 平滑压到 1.0 以内。"""
    t = np.float32(threshold)
    abs_x = np.abs(buf)
    over = abs_x > t
    if not over.any():
        return buf
    out = buf.copy()
    excess = abs_x[over]
    out[over] = np.sign(buf[over]) * (t + (1.0 - t) * np.tanh((excess - t) / (1.0 - t)))
    return out


def _apply_fades(buf: np.ndarray) -> None:
    n = len(buf)
    if n == 0:
        return
    n_in = min(n, int(FADE_IN_SECONDS * SAMPLE_RATE))
    if n_in > 1:
        buf[:n_in] *= np.linspace(0.0, 1.0, n_in, dtype=np.float32)[:, None]
    n_out = min(n, int(FADE_OUT_SECONDS * SAMPLE_RATE))
    if n_out > 1:
        buf[n - n_out:] *= np.linspace(1.0, 0.0, n_out, dtype=np.float32)[:, None]


def _vocal_legato(notes: list, project: Project) -> dict[int, tuple[bool, bool, float]]:
    """同轨相接（前一个音符结束 == 后一个开始）且同为前景/背景人声的音符串成乐句，
    返回 {id(note): (legato_in, legato_out, 相对乐句起点秒数)}。"""
    groups: dict[bool, list] = {}
    for note in notes:
        if note.lyric:
            groups.setdefault(bool(lyric_is_background(note.lyric)), []).append(note)
    info: dict[int, tuple[bool, bool, float]] = {}
    for group in groups.values():
        group.sort(key=lambda n: (n.start, n.pitch))
        chain_start = 0.0
        prev = None
        prev_end = 0.0
        for note in group:
            joins = prev is not None and abs(note.start - prev_end) <= 0.02
            if not joins:
                chain_start = note.start
            else:
                lin, _, poff = info[id(prev)]
                info[id(prev)] = (lin, True, poff)
            pos_off = max(0.0, project.beat_to_seconds(note.start) - project.beat_to_seconds(chain_start))
            info[id(note)] = (joins, False, pos_off)
            prev = note
            prev_end = note.start + note.length
    return info


def _vocal_phrase_groups(notes: list, project: Project) -> list[list]:
    """把同轨相接、同为前景/背景的人声音符分成乐句，用于乐句级渲染：
    除相接外，在小节线、单句 8 个音符或超过 6 秒处断句。"""
    groups: dict[bool, list] = {}
    for note in notes:
        if note.lyric:
            groups.setdefault(bool(lyric_is_background(note.lyric)), []).append(note)
    ts = getattr(project, "time_signature", None) or [4, 4]
    try:
        bar_beats = float(ts[0]) * 4.0 / float(ts[1])
    except (TypeError, ValueError, IndexError, ZeroDivisionError):
        bar_beats = 4.0
    out: list[list] = []
    for group in groups.values():
        group.sort(key=lambda n: (n.start, n.pitch))
        cur: list = []
        prev = None
        prev_end = 0.0
        for note in group:
            starts_new = (
                not cur
                or prev is None
                or abs(note.start - prev_end) > 0.02
                or (bar_beats > 0 and abs(note.start / bar_beats - round(note.start / bar_beats)) < 1e-6)
                or len(cur) >= 8
                or project.beat_to_seconds(note.start + note.length) - project.beat_to_seconds(cur[0].start) > 6.0
            )
            if starts_new:
                if cur:
                    out.append(cur)
                cur = [note]
            else:
                cur.append(note)
            prev = note
            prev_end = note.start + note.length
        if cur:
            out.append(cur)
    out.sort(key=lambda g: (g[0].start, g[0].pitch))
    return out


_SAMPLER_SOURCE_LOCK = threading.RLock()
_SAMPLER_SOURCES: "OrderedDict[tuple, tuple[np.ndarray, int]]" = OrderedDict()
_SAMPLER_SOURCE_MAX = 8


def _load_sampler_source(project: Project, track: Track) -> tuple[np.ndarray, int] | None:
    """加载采样器轨的用户采样（单声道 float32 + 采样率），缺失或解码失败返回 None（该轨静音）。"""
    if track.instrument != SAMPLER_INSTRUMENT:
        return None
    abs_path = project.sampler_abs_path(track) if hasattr(project, "sampler_abs_path") else track.sampler.path
    if not abs_path:
        return None
    try:
        st = os.stat(abs_path)
    except OSError:
        return None
    key = (abs_path, int(st.st_mtime_ns), int(st.st_size))
    with _SAMPLER_SOURCE_LOCK:
        hit = _SAMPLER_SOURCES.get(key)
        if hit is not None:
            _SAMPLER_SOURCES.move_to_end(key)
            return hit
    try:
        audio, sr = audio_io.load_audio(abs_path)
    except Exception:
        return None
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim == 2:
        mono = arr.mean(axis=1).astype(np.float32) if arr.shape[1] > 1 else arr[:, 0].astype(np.float32)
    else:
        mono = arr.reshape(-1).astype(np.float32)
    if mono.size < 2 or int(sr) <= 0:
        return None
    mono = np.ascontiguousarray(mono)
    result = (mono, int(sr))
    with _SAMPLER_SOURCE_LOCK:
        _SAMPLER_SOURCES[key] = result
        while len(_SAMPLER_SOURCES) > _SAMPLER_SOURCE_MAX:
            _SAMPLER_SOURCES.popitem(last=False)
    return result


def _note_variation_seed(note) -> int:
    """Natural 宏的逐音种子：由音符起点 / 音高 / 力度派生，同一音符每次渲染结果一致。"""
    key = f"{float(note.start):.4f}|{int(note.pitch)}|{int(note.velocity)}"
    return zlib.crc32(key.encode("ascii"))


def _controller_points(note_points, track_points, note, relative: bool) -> list[list[float]]:
    if note_points:
        return [[float(note.start) + float(p[0]), float(p[1])] for p in note_points]
    return track_points or []


def _apply_note_controllers(
    mono: np.ndarray,
    note,
    track: Track,
    project: Project,
    note_frame: int,
) -> np.ndarray:
    """把弯音 / 调制 / 触后 / 通道 CC 曲线作用到单个音符的波形上。

    - 弯音：note.bend_points（相对音符起点拍）优先，其次 track.bend_curve（绝对拍），±2 半音；
    - 调制 CC1：note.mod_points 优先，其次 track.mod_curve，产生颤音 + 轻微音量颤动；
    - 触后：track.aftertouch_curve，产生较浅的颤音；
    - CC7 / CC11：通道音量 / 表情增益；CC74：音色亮度（高频混合比例）。
    没有曲线时直接返回原波形（零开销）。"""
    n = int(mono.size)
    if n == 0:
        return mono
    bend_pts = _controller_points(
        getattr(note, "bend_points", None), getattr(track, "bend_curve", None), note, True
    )
    mod_pts = _controller_points(
        getattr(note, "mod_points", None), getattr(track, "mod_curve", None), note, True
    )
    after_pts = getattr(track, "aftertouch_curve", None) or []
    cc_curves = getattr(track, "cc_curves", None) or {}
    cc7_pts = cc_curves.get("7") or []
    cc11_pts = cc_curves.get("11") or []
    cc74_pts = cc_curves.get("74") or []
    if not (bend_pts or mod_pts or after_pts or cc7_pts or cc11_pts or cc74_pts):
        return np.asarray(mono, dtype=np.float32)
    beats = _beats_at_frames(note_frame, n, project)
    bend = np.clip(performance.curve_array(bend_pts, beats, 0.0), -performance.BEND_MAX_SEMITONES, performance.BEND_MAX_SEMITONES)
    mod = np.clip(performance.curve_array(mod_pts, beats, 0.0), 0.0, performance.MOD_MAX)
    after = np.clip(performance.curve_array(after_pts, beats, 0.0), 0.0, performance.AFTERTOUCH_MAX)
    wave = np.asarray(mono, dtype=np.float64).copy()
    t = np.arange(n, dtype=np.float64) / float(SAMPLE_RATE)
    mod_norm = mod / performance.MOD_MAX
    after_norm = after / performance.AFTERTOUCH_MAX
    vib_depth = mod_norm * performance.VIBRATO_DEPTH_SEMITONES + after_norm * performance.VIBRATO_DEPTH_AFTERTOUCH
    if np.any(vib_depth > 1e-9) or np.any(np.abs(bend) > 1e-9):
        phase = 2.0 * np.pi * performance.VIBRATO_RATE_HZ * t
        semitones = bend + vib_depth * np.sin(phase)
        ratio = np.power(2.0, semitones / 12.0)
        if np.any(np.abs(semitones) > 1e-9):
            u = np.empty(n, dtype=np.float64)
            u[0] = 0.0
            if n > 1:
                u[1:] = np.cumsum(0.5 * (ratio[:-1] + ratio[1:]))
            wave = np.interp(u, np.arange(n, dtype=np.float64), wave, right=0.0)
    if np.any(mod_norm > 1e-9):
        phase = 2.0 * np.pi * performance.VIBRATO_RATE_HZ * t
        wave *= 1.0 - 0.15 * mod_norm * (0.5 - 0.5 * np.cos(phase))
    if cc7_pts or cc11_pts:
        cc7 = np.clip(performance.curve_array(cc7_pts, beats, 127.0), 0.0, 127.0) / 127.0 if cc7_pts else np.ones(n)
        cc11 = np.clip(performance.curve_array(cc11_pts, beats, 127.0), 0.0, 127.0) / 127.0 if cc11_pts else np.ones(n)
        wave *= cc7 * cc11
    if cc74_pts:
        bright = np.clip(performance.curve_array(cc74_pts, beats, 127.0), 0.0, 127.0) / 127.0
        if np.any(bright < 1.0 - 1e-9):
            freqs = np.fft.rfftfreq(n, 1.0 / SAMPLE_RATE)
            low = np.fft.irfft(np.fft.rfft(wave) * (freqs <= 700.0), n=n)
            high = wave - low
            wave = low + high * (bright ** 2)
    return np.asarray(wave, dtype=np.float32)


def _plugin_spec(slot) -> dict:
    return {
        "id": slot.plugin_id,
        "format": getattr(slot, "format", "au"),
        "kind": getattr(slot, "kind", "effect"),
        "path": getattr(slot, "path", ""),
    }


def _plugin_failure(warnings: list | None, track: Track, slot, error: Exception) -> None:
    if warnings is None:
        return
    message = str(error) or type(error).__name__
    entry = {
        "track_id": track.id,
        "track": track.name,
        "plugin_id": slot.plugin_id,
        "plugin": getattr(slot, "name", "") or slot.plugin_id,
        "error": message,
    }
    if entry not in warnings:
        warnings.append(entry)


def _render_plugin_instrument(
    track: Track,
    slot,
    notes: list,
    project: Project,
    start_beat: float,
    end_beat: float,
    start_frame: int,
    total_frames: int,
    warnings: list | None,
) -> np.ndarray | None:
    events: list[tuple[int, int, int, int]] = []
    for note in notes:
        if note.start < start_beat - 1e-9 or note.start >= end_beat:
            continue
        n_start = frames_for_beat(project, note.start) - start_frame
        n_end = frames_for_beat(project, note.start + max(0.01, float(note.length))) - start_frame
        n_start = max(0, min(total_frames - 1, n_start))
        n_end = max(0, min(total_frames, n_end))
        if n_end <= n_start:
            n_end = min(total_frames, n_start + 1)
        pitch = max(0, min(127, int(note.pitch)))
        velocity = max(1, min(127, int(note.velocity)))
        events.append((n_start, 0x90, pitch, velocity))
        events.append((n_end, 0x80, pitch, 0))
    if not events:
        return np.zeros(total_frames, dtype=np.float32)
    events.sort(key=lambda ev: (ev[0], 0 if (ev[1] & 0xF0) == 0x80 else 1, ev[2]))
    try:
        out = plugin_host.get_host().render_instrument(
            _plugin_spec(slot), events, total_frames, params=slot.params, sample_rate=SAMPLE_RATE,
        )
    except Exception as exc:  # noqa: BLE001 - 插件故障只影响当前轨道
        _plugin_failure(warnings, track, slot, exc)
        return None
    arr = np.asarray(out, dtype=np.float32)
    if arr.ndim != 2 or arr.shape[1] < 2:
        return None
    mono = (arr[:, 0] + arr[:, 1]) * np.float32(0.5)
    if mono.size < total_frames:
        mono = np.concatenate([mono, np.zeros(total_frames - mono.size, dtype=np.float32)])
    elif mono.size > total_frames:
        mono = mono[:total_frames]
    mono = np.nan_to_num(mono, nan=0.0, posinf=0.0, neginf=0.0)
    try:
        latency = int(plugin_host.get_host().latency_samples(_plugin_spec(slot), sample_rate=SAMPLE_RATE))
    except Exception:
        latency = 0
    if 0 < latency < total_frames:
        mono = np.concatenate([mono[latency:], np.zeros(latency, dtype=np.float32)])
    return np.ascontiguousarray(mono, dtype=np.float32)


def _apply_plugin_effects(track: Track, track_buf: np.ndarray, warnings: list | None) -> np.ndarray:
    slots = [slot for slot in (getattr(track, "plugin_effects", None) or []) if getattr(slot, "enabled", True)]
    if not slots:
        return track_buf
    host = None
    total_latency = 0
    for slot in slots:
        try:
            if not plugin_host.is_plugin_active(slot.plugin_id):
                continue
            if host is None:
                host = plugin_host.get_host()
            out = host.process_effect(
                _plugin_spec(slot), track_buf, params=slot.params, sample_rate=SAMPLE_RATE,
            )
            arr = np.asarray(out, dtype=np.float32)
            if arr.ndim != 2 or arr.shape[1] != 2:
                continue
            if arr.shape[0] < track_buf.shape[0]:
                arr = np.concatenate(
                    [arr, np.zeros((track_buf.shape[0] - arr.shape[0], 2), dtype=np.float32)], axis=0,
                )
            elif arr.shape[0] > track_buf.shape[0]:
                arr = arr[:track_buf.shape[0]]
            arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
            track_buf = np.ascontiguousarray(arr, dtype=np.float32)
            try:
                total_latency += int(host.latency_samples(_plugin_spec(slot), sample_rate=SAMPLE_RATE))
            except Exception:
                pass
        except Exception as exc:  # noqa: BLE001 - 插件故障只旁通当前插件
            _plugin_failure(warnings, track, slot, exc)
    # 插件延迟补偿（PDC）：整条效果链处理完后按累计延迟左移，使波形与节拍重新对齐
    if total_latency > 0 and 0 < total_latency < track_buf.shape[0]:
        track_buf = np.ascontiguousarray(
            np.concatenate(
                [track_buf[total_latency:], np.zeros((total_latency, track_buf.shape[1]), dtype=np.float32)],
                axis=0,
            ),
            dtype=np.float32,
        )
    return track_buf


def _render_track_mono(
    track: Track,
    project: Project,
    start_beat: float,
    end_beat: float,
    start_frame: int,
    total_frames: int,
    warnings: list | None = None,
) -> np.ndarray:
    mono_buf = np.zeros(total_frames, dtype=np.float32)
    is_drum = track.kind == "drum"
    notes = effective_notes(track)
    if not is_drum and getattr(track, "arp", None) is not None and track.arp.enabled:
        notes = performance.expand_arpeggio(notes, project, start_beat, end_beat, track.arp)
    plugin_slot = None if is_drum else getattr(track, "plugin_instrument", None)
    if plugin_slot is not None and getattr(plugin_slot, "enabled", True):
        try:
            active = plugin_host.is_plugin_active(plugin_slot.plugin_id)
        except Exception:
            active = False
        if active:
            plugin_mono = _render_plugin_instrument(
                track, plugin_slot, notes, project, start_beat, end_beat, start_frame, total_frames, warnings,
            )
            if plugin_mono is not None:
                return plugin_mono
    legato = _vocal_legato(notes, project) if (not is_drum and track.instrument in VOCAL_INSTRUMENTS) else {}
    synth_params = getattr(track, "synth_params", None) or None
    sampler_src = None
    if not is_drum and track.instrument == SAMPLER_INSTRUMENT:
        sampler_src = _load_sampler_source(project, track)
        if sampler_src is None:
            return mono_buf
    handled_phrase: set[int] = set()
    ext_spec = None if (is_drum or track.instrument not in VOCAL_INSTRUMENTS) else _extensions.extension_instrument(track.instrument)
    has_controllers = not is_drum and bool(
        getattr(track, "bend_curve", None) or getattr(track, "mod_curve", None)
        or getattr(track, "aftertouch_curve", None) or getattr(track, "cc_curves", None)
        or any(getattr(n, "bend_points", None) or getattr(n, "mod_points", None) for n in notes)
    )
    if ext_spec is not None and getattr(ext_spec, "phrase_render", None) is not None and not has_controllers:
        for group in _vocal_phrase_groups(notes, project):
            if len(group) < 2:
                continue
            if not any(start_beat - 1e-9 <= n.start < end_beat for n in group):
                continue
            base_s = project.beat_to_seconds(group[0].start)
            phrase_notes = []
            for n in group:
                n_start = project.beat_to_seconds(n.start)
                n_dur = max(0.03, project.beat_to_seconds(n.start + n.length) - n_start)
                phrase_notes.append(_extensions.PhraseNote(
                    pitch=int(n.pitch),
                    start_s=max(0.0, n_start - base_s),
                    duration_s=n_dur,
                    velocity=int(n.velocity),
                    lyric=str(n.lyric or ""),
                ))
            wave = synth.render_vocal_phrase(phrase_notes, track.instrument, params=synth_params)
            if wave.size == 0:
                continue
            offset = frames_for_beat(project, group[0].start) - start_frame
            src0 = 0
            if offset < 0:
                src0 = -offset
                offset = 0
            n_copy = min(int(wave.size) - src0, total_frames - offset)
            if n_copy <= 0:
                continue
            mono_buf[offset:offset + n_copy] += wave[src0:src0 + n_copy]
            for item in group:
                handled_phrase.add(id(item))
    for note in notes:
        if note.start < start_beat - 1e-9 or note.start >= end_beat:
            continue
        if id(note) in handled_phrase:
            continue
        if is_drum:
            mono = synth.render_drum(note.pitch, note.velocity)
        else:
            dur_s = max(0.03, project.beat_to_seconds(note.start + note.length) - project.beat_to_seconds(note.start))
            if track.instrument == SAMPLER_INSTRUMENT and sampler_src is not None:
                settings = track.sampler
                mono = synth.render_sampler(
                    sampler_src[0], sampler_src[1], note.pitch, settings.root_note, dur_s, note.velocity,
                    low_note=settings.low_note, high_note=settings.high_note,
                    loop_enabled=settings.loop_enabled, loop_start=settings.loop_start, loop_end=settings.loop_end,
                    params=synth_params,
                )
            elif track.instrument in VOCAL_INSTRUMENTS and note.lyric:
                lin, lout, pos_off = legato.get(id(note), (False, False, 0.0))
                mono = synth.render_vocal_lyric(note.pitch, dur_s, note.velocity, note.lyric, track.instrument,
                                                legato_in=lin, legato_out=lout, pos_offset_s=pos_off,
                                                params=synth_params)
            else:
                mono = synth.render_melodic(track.instrument, note.pitch, dur_s, note.velocity, params=synth_params,
                                            seed=_note_variation_seed(note))
        if mono.size == 0:
            continue
        note_frame = frames_for_beat(project, note.start)
        if not is_drum and (getattr(track, "bend_curve", None) or getattr(track, "mod_curve", None)
                            or getattr(track, "aftertouch_curve", None) or getattr(track, "cc_curves", None)
                            or getattr(note, "bend_points", None) or getattr(note, "mod_points", None)):
            mono = _apply_note_controllers(mono, note, track, project, note_frame)
        offset = note_frame - start_frame
        if offset < 0:
            offset = 0
        n = min(mono.size, total_frames - offset)
        if n <= 0:
            continue
        mono_buf[offset:offset + n] += mono[:n]
    return mono_buf


def missing_audio_files(project: Project) -> list[str]:
    """工程中引用了但文件不存在的音频路径列表。"""
    if not hasattr(project, "missing_audio_clips"):
        return []
    return [clip.path or "(?)" for _track, clip in project.missing_audio_clips()]


def _processed_audio(project: Project, clip, stretch_eff: float, abs_path_override: str | None = None) -> np.ndarray | None:
    """加载并处理（变调 + 时间拉伸）音频片段（或指定 take）的源文件；文件缺失或解码失败返回 None。"""
    if abs_path_override:
        abs_path = abs_path_override
    else:
        abs_path = project.audio_clip_abs_path(clip) if hasattr(project, "audio_clip_abs_path") else clip.path
    try:
        st = os.stat(abs_path)
    except OSError:
        return None
    pitch = round(float(clip.pitch), 2)
    key = (abs_path, int(st.st_mtime_ns), int(st.st_size), pitch, round(float(stretch_eff), 4))
    with _AUDIO_CACHE_LOCK:
        hit = _AUDIO_PROC_CACHE.get(key)
        if hit is not None:
            _AUDIO_PROC_CACHE.move_to_end(key)
            return hit
    try:
        audio, sr = audio_io.load_audio(abs_path)
    except Exception:
        return None
    if int(sr) != SAMPLE_RATE:
        audio = audio_io.resample_audio(audio, sr, SAMPLE_RATE)
    if abs(pitch) >= 0.01 or abs(stretch_eff - 1.0) >= 1e-4:
        audio = stretch_mod.process_audio(audio, SAMPLE_RATE, pitch=pitch, stretch=stretch_eff)
    audio = np.ascontiguousarray(audio, dtype=np.float32)
    with _AUDIO_CACHE_LOCK:
        _AUDIO_PROC_CACHE[key] = audio
        while len(_AUDIO_PROC_CACHE) > _AUDIO_CACHE_MAX:
            _AUDIO_PROC_CACHE.popitem(last=False)
    return audio


def _comp_segments(clip) -> list[tuple[float, float, str]]:
    segments = getattr(clip, "comp", None)
    if not segments or not getattr(clip, "takes", None):
        return []
    try:
        from .model import audio_clip_comp_ranges
        return audio_clip_comp_ranges(clip)
    except Exception:
        return []


def audio_clip_peak(project: Project, clip) -> float:
    """片段实际播放区间（考虑偏移 / 拉伸 / 变调 / take 拼接）内的峰值（线性，不含增益与淡化）。"""
    if clip is None or float(clip.length) <= 0:
        return 0.0
    bpm = project.bpm_at_beat(clip.start)
    stretch_eff = audio_clip_effective_stretch(clip, bpm)
    bpm = max(1.0, float(bpm))
    out_len = max(1, int(round(float(clip.length) * 60.0 / bpm * SAMPLE_RATE)))

    def _seg_peak(processed, proc_start: int, n: int) -> float:
        if processed is None or len(processed) == 0 or proc_start < 0 or proc_start >= len(processed) or n <= 0:
            return 0.0
        seg = processed[proc_start:proc_start + n]
        if len(seg) == 0:
            return 0.0
        return float(np.max(np.abs(seg)))

    def _base_peak(beat_a: float, beat_b: float) -> float:
        ga = max(0, int(round(beat_a * 60.0 / bpm * SAMPLE_RATE)))
        gb = min(out_len, int(round(beat_b * 60.0 / bpm * SAMPLE_RATE)))
        if gb <= ga:
            return 0.0
        processed = _processed_audio(project, clip, stretch_eff)
        proc_start = max(0, int(round((float(clip.offset) + beat_a * 60.0 / bpm * stretch_eff) * SAMPLE_RATE)))
        return _seg_peak(processed, proc_start, gb - ga)

    comp = _comp_segments(clip)
    if not comp:
        return _base_peak(0.0, float(clip.length))
    peak = 0.0
    try:
        from .model import audio_clip_source_offset, audio_clip_source_path, resolve_audio_path
        prev = 0.0
        for sa, sb, tid in comp:
            if sa > prev + 1e-4:
                peak = max(peak, _base_peak(prev, sa))
            ga = max(0, int(round(sa * 60.0 / bpm * SAMPLE_RATE)))
            gb = min(out_len, int(round(sb * 60.0 / bpm * SAMPLE_RATE)))
            take_path = audio_clip_source_path(clip, tid)
            abs_take = resolve_audio_path(project.base_dir, take_path) if hasattr(project, "base_dir") else take_path
            processed = _processed_audio(project, clip, stretch_eff, abs_take)
            src_off = audio_clip_source_offset(clip, tid) + sa * 60.0 / bpm * stretch_eff
            if gb > ga:
                peak = max(peak, _seg_peak(processed, max(0, int(round(src_off * SAMPLE_RATE))), gb - ga))
            prev = max(prev, sb)
        if prev < float(clip.length) - 1e-4:
            peak = max(peak, _base_peak(prev, float(clip.length)))
    except Exception:
        pass
    return peak


def _render_track_audio(track: Track, project: Project, start_frame: int, total_frames: int) -> np.ndarray:
    """把音频轨上的所有音频片段混成 (total_frames, 2) 立体声缓冲（含片段增益与淡入淡出）。"""
    buf = np.zeros((total_frames, 2), dtype=np.float32)
    for clip in getattr(track, "audio_clips", []) or []:
        if clip.muted or clip.length <= 0:
            continue
        clip_start_f = frames_for_beat(project, clip.start) - start_frame
        clip_end_f = frames_for_beat(project, clip.start + clip.length) - start_frame
        if clip_end_f <= 0 or clip_start_f >= total_frames:
            continue
        bpm = project.bpm_at_beat(clip.start)
        stretch_eff = audio_clip_effective_stretch(clip, bpm)
        processed = _processed_audio(project, clip, stretch_eff)
        if processed is None or len(processed) == 0:
            continue
        proc_start = int(round(float(clip.offset) * stretch_eff * SAMPLE_RATE))
        if proc_start < 0:
            proc_start = 0
        if proc_start >= len(processed):
            continue
        out_len = clip_end_f - clip_start_f
        seg = processed[proc_start:proc_start + out_len]
        comp = _comp_segments(clip)
        if comp:
            channels = seg.shape[1] if seg.ndim == 2 else 1
            composite = np.zeros((out_len, channels), dtype=np.float32)
            n_base = min(len(seg), out_len)
            if n_base > 0:
                composite[:n_base] = seg[:n_base].reshape(n_base, channels)
            try:
                from .model import audio_clip_source_offset, audio_clip_source_path, resolve_audio_path
                for sa, sb, tid in comp:
                    ga = max(0, int(round(sa * 60.0 / max(1.0, float(bpm)) * SAMPLE_RATE)))
                    gb = min(out_len, int(round(sb * 60.0 / max(1.0, float(bpm)) * SAMPLE_RATE)))
                    if gb <= ga:
                        continue
                    take_path = audio_clip_source_path(clip, tid)
                    abs_take = resolve_audio_path(project.base_dir, take_path) if hasattr(project, "base_dir") else take_path
                    take_proc = _processed_audio(project, clip, stretch_eff, abs_take)
                    take_start = max(0, int(round(
                        (audio_clip_source_offset(clip, tid) + sa * 60.0 / max(1.0, float(bpm)) * stretch_eff)
                        * SAMPLE_RATE
                    )))
                    take_seg = np.zeros((gb - ga, channels), dtype=np.float32)
                    if take_proc is not None and len(take_proc) > take_start:
                        chunk = take_proc[take_start:take_start + (gb - ga)]
                        m = min(len(chunk), gb - ga)
                        if m > 0:
                            take_seg[:m] = chunk[:m].reshape(m, channels)
                    composite[ga:gb] = take_seg
                seg = composite
            except Exception:
                seg = composite
        if len(seg) == 0:
            continue
        seg_owned = bool(comp)
        if getattr(clip, "reverse", False):
            seg = np.ascontiguousarray(seg[::-1])
            seg_owned = True
        if getattr(clip, "invert", False):
            seg = -seg
            seg_owned = True
        gain = 10.0 ** (float(clip.gain_db) / 20.0)
        if abs(gain - 1.0) > 1e-6:
            seg = seg * np.float32(gain)
            seg_owned = True
        if clip.fade_in > 1e-9:
            fin_f = frames_for_beat(project, clip.start + clip.fade_in) - frames_for_beat(project, clip.start)
            fin_f = min(int(fin_f), len(seg))
            if fin_f > 1:
                if not seg_owned:
                    seg = seg.copy()
                    seg_owned = True
                seg[:fin_f] *= np.linspace(0.0, 1.0, fin_f, dtype=np.float32)[:, None]
        if clip.fade_out > 1e-9:
            fout_f = frames_for_beat(project, clip.start + clip.length) - frames_for_beat(
                project, clip.start + clip.length - clip.fade_out
            )
            fout_f = min(int(fout_f), len(seg))
            if fout_f > 1:
                if not seg_owned:
                    seg = seg.copy()
                    seg_owned = True
                seg[len(seg) - fout_f:] *= np.linspace(1.0, 0.0, fout_f, dtype=np.float32)[:, None]
        dst = max(0, clip_start_f)
        src_off = dst - clip_start_f
        n = min(len(seg) - src_off, total_frames - dst)
        if n <= 0:
            continue
        buf[dst:dst + n] += seg[src_off:src_off + n]
    return buf


def _process_audio_track(
    track: Track,
    project: Project,
    start_frame: int,
    total_frames: int,
    bpm: float,
    raw_for,
) -> tuple[np.ndarray, np.ndarray | None]:
    """音频轨信号链：音频片段（拉伸 / 变调 / 增益 / 淡化）→ 立体声 EQ → 立体声压缩 → 推子（音量 / 声像平衡）→ 轨道效果。"""
    eq = getattr(track, "eq", None)
    comp = getattr(track, "comp", None)
    sends = getattr(track, "sends", [])
    volume = max(0.0, min(1.0, float(track.volume)))
    pan = max(-1.0, min(1.0, float(track.pan)))
    vol_curve = _lane_curve(track, "volume", project, start_frame, total_frames, volume)
    pan_curve = _lane_curve(track, "pan", project, start_frame, total_frames, pan)
    has_sends = any(send.level > 0 for send in sends)
    track_buf = np.zeros((total_frames, 2), dtype=np.float32)
    if volume <= 0.0 and vol_curve is None and not has_sends:
        return track_buf, None
    stereo = _render_track_audio(track, project, start_frame, total_frames)
    if eq is not None:
        low_c = _lane_curve(track, "eq.low_gain", project, start_frame, total_frames, eq.low_gain)
        mid_c = _lane_curve(track, "eq.mid_gain", project, start_frame, total_frames, eq.mid_gain)
        high_c = _lane_curve(track, "eq.high_gain", project, start_frame, total_frames, eq.high_gain)
        automated = low_c is not None or mid_c is not None or high_c is not None
        for ch in (0, 1):
            if automated:
                stereo[:, ch] = mixer.apply_eq_automated(
                    stereo[:, ch], SAMPLE_RATE, eq, low_c, mid_c, high_c
                )
            else:
                stereo[:, ch] = mixer.apply_eq(stereo[:, ch], SAMPLE_RATE, eq)
    if comp is not None and comp.enabled and comp.ratio > 1.0:
        sidechain = raw_for(comp.sidechain) if comp.sidechain else None
        thr_c = _lane_curve(track, "comp.threshold", project, start_frame, total_frames, comp.threshold)
        if sidechain is not None or thr_c is not None:
            for ch in (0, 1):
                stereo[:, ch] = mixer.apply_compressor(
                    stereo[:, ch], SAMPLE_RATE, comp, sidechain=sidechain, threshold_curve=thr_c
                )
        else:
            stereo = mixer.apply_compressor_stereo(stereo, SAMPLE_RATE, comp)
    pre_buf = None
    if any(send.pre and send.level > 0 for send in sends):
        pre_buf = stereo.copy()
        if pan_curve is None:
            if pan > 0:
                pre_buf[:, 0] *= np.float32(1.0 - pan)
            elif pan < 0:
                pre_buf[:, 1] *= np.float32(1.0 + pan)
        else:
            p_arr = np.clip(pan_curve, -1.0, 1.0).astype(np.float32)
            pre_buf[:, 0] *= np.where(p_arr > 0, 1.0 - p_arr, 1.0).astype(np.float32)
            pre_buf[:, 1] *= np.where(p_arr < 0, 1.0 + p_arr, 1.0).astype(np.float32)
    if vol_curve is None and pan_curve is None:
        l_gain = volume * (1.0 - pan if pan > 0 else 1.0)
        r_gain = volume * (1.0 + pan if pan < 0 else 1.0)
        track_buf[:, 0] = stereo[:, 0] * np.float32(l_gain)
        track_buf[:, 1] = stereo[:, 1] * np.float32(r_gain)
    else:
        vol_arr = np.full(total_frames, volume) if vol_curve is None else np.clip(vol_curve, 0.0, 1.0)
        pan_arr = np.full(total_frames, pan) if pan_curve is None else np.clip(pan_curve, -1.0, 1.0)
        l_arr = (vol_arr * np.where(pan_arr > 0, 1.0 - pan_arr, 1.0)).astype(np.float32)
        r_arr = (vol_arr * np.where(pan_arr < 0, 1.0 + pan_arr, 1.0)).astype(np.float32)
        track_buf[:, 0] = stereo[:, 0] * l_arr
        track_buf[:, 1] = stereo[:, 1] * r_arr
    effect = getattr(track, "effect", "none")
    if effect in ("delay", "reverb"):
        mix_base = max(0.0, min(1.0, float(getattr(track, "effect_mix", 1.0))))
        mix_curve = _lane_curve(track, "effect_mix", project, start_frame, total_frames, mix_base)
        if effect == "delay":
            if mix_curve is None:
                _apply_delay(track_buf, bpm, mix_base)
            else:
                _apply_delay_mix(track_buf, bpm, np.clip(mix_curve, 0.0, 1.0))
        else:
            if mix_curve is None:
                _apply_reverb(track_buf, mix_base)
            else:
                _apply_reverb_mix(track_buf, np.clip(mix_curve, 0.0, 1.0))
    return track_buf, pre_buf


def _ramp_inverse_table(beats: float, v0: float, v1: float) -> tuple[np.ndarray, np.ndarray]:
    """缓入缓出速度段的（秒 -> 拍比例）查找表；内部按 4096 段积分。"""
    x = np.linspace(0.0, 1.0, 4097)
    s = x * x * (3.0 - 2.0 * x)
    bpm = v0 + (v1 - v0) * s
    inv = 60.0 * beats / np.maximum(bpm, 1e-6)
    t = np.zeros_like(x)
    t[1:] = np.cumsum(0.5 * (inv[:-1] + inv[1:]) * np.diff(x))
    return t, x


def _beats_at_frames(start_frame: int, total_frames: int, project: Project) -> np.ndarray:
    """按速度映射把从 start_frame 开始的每个采样换算成拍位置（支持保持/线性/缓入缓出过渡）。"""
    times = (np.arange(total_frames, dtype=np.float64) + float(start_frame)) / SAMPLE_RATE
    nodes = project.tempo_nodes()
    if len(nodes) == 1:
        return times * (float(nodes[0].bpm) / 60.0)
    node_secs = np.array([project.beat_to_seconds(n.beat) for n in nodes], dtype=np.float64)
    beats = np.empty_like(times)
    filled = np.zeros(times.shape, dtype=bool)
    for i in range(len(nodes) - 1):
        n0, n1 = nodes[i], nodes[i + 1]
        seg_beats = float(n1.beat - n0.beat)
        if seg_beats <= 1e-9:
            continue
        mask = (~filled) & (times < node_secs[i + 1])
        if not mask.any():
            continue
        dt = np.maximum(times[mask] - node_secs[i], 0.0)
        v0, v1 = float(n0.bpm), float(n1.bpm)
        ramp = n0.normalized_ramp()
        if ramp == "linear" and abs(v1 - v0) > 1e-9:
            vt = v0 * np.exp(dt * (v1 - v0) / (60.0 * seg_beats))
            frac = (vt - v0) / (v1 - v0)
        elif ramp == "ease" and abs(v1 - v0) > 1e-9:
            table_t, table_x = _ramp_inverse_table(seg_beats, v0, v1)
            frac = np.interp(dt, table_t, table_x)
        else:
            frac = dt * v0 / (60.0 * seg_beats)
        beats[mask] = float(n0.beat) + seg_beats * np.clip(frac, 0.0, 1.0)
        filled |= mask
    tail = ~filled
    if tail.any():
        beats[tail] = float(nodes[-1].beat) + (times[tail] - node_secs[-1]) * float(nodes[-1].bpm) / 60.0
    return beats


def _lane_curve(holder, param: str, project: Project, start_frame: int, total_frames: int, default: float):
    """holder（Track / Project）上 param 的自动化曲线按样本采样；没有曲线返回 None。"""
    lane = get_lane(holder, param)
    if lane is None:
        return None
    beats = _beats_at_frames(start_frame, total_frames, project)
    return mixer.automation_values(lane.points, lane.mode, beats, default, getattr(lane, "beziers", None))


def _process_track(
    track: Track,
    project: Project,
    start_beat: float,
    end_beat: float,
    start_frame: int,
    total_frames: int,
    raw_for,
    warnings: list | None = None,
) -> tuple[np.ndarray, np.ndarray | None]:
    """轨道信号链：合成 → EQ → 压缩（可侧链）→ 声像 / 音量 → 轨道效果。

    返回 (处理后的立体声信号, 推子前立体声信号或 None)；音量 / 声像 / EQ 增益 /
    压缩阈值 / 效果干湿可由自动化曲线按样本逐点控制。
    """
    bpm = project.bpm_at_beat(start_beat)
    if track.kind == AUDIO_KIND:
        return _process_audio_track(track, project, start_frame, total_frames, bpm, raw_for)
    eq = getattr(track, "eq", None)
    comp = getattr(track, "comp", None)
    sends = getattr(track, "sends", [])
    volume = max(0.0, min(1.0, float(track.volume)))
    pan = max(-1.0, min(1.0, float(track.pan)))
    vol_curve = _lane_curve(track, "volume", project, start_frame, total_frames, volume)
    pan_curve = _lane_curve(track, "pan", project, start_frame, total_frames, pan)
    angle = (pan + 1.0) * (np.pi / 4.0)
    gl = float(np.cos(angle) * volume)
    gr = float(np.sin(angle) * volume)
    has_sends = any(send.level > 0 for send in sends)
    track_buf = np.zeros((total_frames, 2), dtype=np.float32)
    if gl == 0.0 and gr == 0.0 and vol_curve is None and not has_sends:
        return track_buf, None
    mono = _render_track_mono(track, project, start_beat, end_beat, start_frame, total_frames, warnings)
    if eq is not None:
        low_c = _lane_curve(track, "eq.low_gain", project, start_frame, total_frames, eq.low_gain)
        mid_c = _lane_curve(track, "eq.mid_gain", project, start_frame, total_frames, eq.mid_gain)
        high_c = _lane_curve(track, "eq.high_gain", project, start_frame, total_frames, eq.high_gain)
        if low_c is not None or mid_c is not None or high_c is not None:
            mono = mixer.apply_eq_automated(mono, SAMPLE_RATE, eq, low_c, mid_c, high_c)
        else:
            mono = mixer.apply_eq(mono, SAMPLE_RATE, eq)
    if comp is not None:
        sidechain = raw_for(comp.sidechain) if comp.sidechain else None
        thr_c = _lane_curve(track, "comp.threshold", project, start_frame, total_frames, comp.threshold)
        if sidechain is not None or thr_c is not None:
            mono = mixer.apply_compressor(mono, SAMPLE_RATE, comp, sidechain=sidechain, threshold_curve=thr_c)
        else:
            mono = mixer.apply_compressor(mono, SAMPLE_RATE, comp)
    pre_buf = None
    if any(send.pre and send.level > 0 for send in sends):
        pre_buf = np.empty((total_frames, 2), dtype=np.float32)
        if pan_curve is None:
            ang_p = (pan + 1.0) * (np.pi / 4.0)
            pre_buf[:, 0] = mono * np.float32(np.cos(ang_p))
            pre_buf[:, 1] = mono * np.float32(np.sin(ang_p))
        else:
            ang_p = (np.clip(pan_curve, -1.0, 1.0) + 1.0) * (np.pi / 4.0)
            m32 = mono.astype(np.float32, copy=False)
            pre_buf[:, 0] = m32 * np.cos(ang_p).astype(np.float32)
            pre_buf[:, 1] = m32 * np.sin(ang_p).astype(np.float32)
    if vol_curve is None and pan_curve is None:
        track_buf[:, 0] += mono * np.float32(gl)
        track_buf[:, 1] += mono * np.float32(gr)
    else:
        vol_arr = np.full(total_frames, volume) if vol_curve is None else np.clip(vol_curve, 0.0, 1.0)
        pan_arr = np.full(total_frames, pan) if pan_curve is None else np.clip(pan_curve, -1.0, 1.0)
        ang = (pan_arr + 1.0) * (np.pi / 4.0)
        m32 = mono.astype(np.float32, copy=False)
        track_buf[:, 0] = m32 * (np.cos(ang) * vol_arr).astype(np.float32)
        track_buf[:, 1] = m32 * (np.sin(ang) * vol_arr).astype(np.float32)
    effect = getattr(track, "effect", "none")
    if effect in ("delay", "reverb"):
        mix_base = max(0.0, min(1.0, float(getattr(track, "effect_mix", 1.0))))
        mix_curve = _lane_curve(track, "effect_mix", project, start_frame, total_frames, mix_base)
        if effect == "delay":
            if mix_curve is None:
                _apply_delay(track_buf, bpm, mix_base)
            else:
                _apply_delay_mix(track_buf, bpm, np.clip(mix_curve, 0.0, 1.0))
        else:
            if mix_curve is None:
                _apply_reverb(track_buf, mix_base)
            else:
                _apply_reverb_mix(track_buf, np.clip(mix_curve, 0.0, 1.0))
    return track_buf, pre_buf


def _process_bus(bus, buf: np.ndarray, bpm: float) -> np.ndarray:
    """总线处理：EQ（左右声道分别）→ 压缩（立体声联动）→ 声像 / 音量 → 效果。"""
    eq = getattr(bus, "eq", None)
    if eq is not None and eq.enabled and mixer.eq_has_gains(eq):
        buf[:, 0] = mixer.apply_eq(buf[:, 0], SAMPLE_RATE, eq)
        buf[:, 1] = mixer.apply_eq(buf[:, 1], SAMPLE_RATE, eq)
    comp = getattr(bus, "comp", None)
    if mixer.comp_active(comp):
        buf = mixer.apply_compressor_stereo(buf, SAMPLE_RATE, comp)
    volume = max(0.0, min(1.0, float(bus.volume)))
    pan = max(-1.0, min(1.0, float(bus.pan)))
    angle = (pan + 1.0) * (np.pi / 4.0)
    gl = float(np.cos(angle) * volume * math.sqrt(2.0))
    gr = float(np.sin(angle) * volume * math.sqrt(2.0))
    if gl != 1.0:
        buf[:, 0] *= np.float32(gl)
    if gr != 1.0:
        buf[:, 1] *= np.float32(gr)
    effect = getattr(bus, "effect", "none")
    if effect == "delay":
        _apply_delay(buf, bpm)
    elif effect == "reverb":
        _apply_reverb(buf)
    return buf


DELAY_TAPS = 4
DELAY_FEEDBACK = 0.48
DELAY_WET = 0.42
REVERB_LENGTH_S = 1.1
REVERB_DECAY_S = 0.26
REVERB_WET = 0.34
_REVERB_IR_CACHE: dict[int, np.ndarray] = {}


def _delay_wet(dry: np.ndarray, bpm: float) -> np.ndarray:
    """乒乓延迟的湿声（不含干声）：附点八分音符为一拍间隔（限制在 60–600 ms），奇偶拍左右交替。"""
    delay_s = max(0.06, min(0.6, 0.75 * 60.0 / max(1.0, float(bpm))))
    d = int(round(delay_s * SAMPLE_RATE))
    n = len(dry)
    wet = np.zeros_like(dry)
    if d <= 0 or n <= d:
        return wet
    mono = (dry[:, 0] + dry[:, 1]) * np.float32(0.5)
    gain = DELAY_WET
    for k in range(1, DELAY_TAPS + 1):
        shift = k * d
        if shift >= n:
            break
        seg = mono[: n - shift] * np.float32(gain * (DELAY_FEEDBACK ** (k - 1)))
        ch = 1 if k % 2 == 1 else 0
        wet[shift:, ch] += seg
    return wet


def _apply_delay(buf: np.ndarray, bpm: float, mix: float = 1.0) -> None:
    """把乒乓延迟混入 buf；mix 为湿声比例（0 = 不处理，1 = 默认湿度）。"""
    mix = max(0.0, min(1.0, float(mix)))
    if mix <= 0.0:
        return
    if mix < 1.0:
        buf += _delay_wet(buf, bpm) * np.float32(mix)
        return
    delay_s = max(0.06, min(0.6, 0.75 * 60.0 / max(1.0, float(bpm))))
    d = int(round(delay_s * SAMPLE_RATE))
    n = len(buf)
    if d <= 0 or n <= d:
        return
    dry = buf.copy()
    mono = (dry[:, 0] + dry[:, 1]) * np.float32(0.5)
    gain = DELAY_WET
    for k in range(1, DELAY_TAPS + 1):
        shift = k * d
        if shift >= n:
            break
        seg = mono[: n - shift] * np.float32(gain * (DELAY_FEEDBACK ** (k - 1)))
        ch = 1 if k % 2 == 1 else 0
        buf[shift:, ch] += seg


def _apply_delay_mix(buf: np.ndarray, bpm: float, mix_curve: np.ndarray) -> None:
    wet = _delay_wet(buf, bpm)
    buf += wet * mix_curve[: len(buf)].astype(np.float32)[:, None]


def _reverb_ir(nfft: int) -> np.ndarray:
    """合成混响脉冲响应（双频段衰减噪声 + 早期反射）的 FFT，缓存复用。"""
    cached = _REVERB_IR_CACHE.get(nfft)
    if cached is not None:
        return cached
    length = int(REVERB_LENGTH_S * SAMPLE_RATE)
    t = np.arange(length, dtype=np.float64) / SAMPLE_RATE
    decay_low = np.exp(-t / max(0.05, REVERB_DECAY_S * 1.25))
    decay_high = np.exp(-t / max(0.03, REVERB_DECAY_S * 0.55))
    spec_len = 1 << (length - 1).bit_length()
    freqs = np.fft.rfftfreq(spec_len, 1.0 / SAMPLE_RATE)
    fc = 2400.0
    low_shape = 1.0 / np.sqrt(1.0 + (freqs / fc) ** 4)
    high_shape = (freqs / fc) / np.sqrt(1.0 + (freqs / fc) ** 4)
    early_delays = (0.011, 0.017, 0.023, 0.031, 0.043, 0.059, 0.079)
    early_gains = (0.62, -0.48, 0.40, -0.32, 0.25, -0.19, 0.14)
    ir = np.zeros((2, nfft), dtype=np.float64)
    for ch in range(2):
        rng = np.random.default_rng(11 + ch)
        noise = rng.standard_normal(length)
        spectrum = np.fft.rfft(noise, spec_len)
        low = np.fft.irfft(spectrum * low_shape, spec_len)[:length]
        high = np.fft.irfft(spectrum * high_shape, spec_len)[:length]
        tail = low * decay_low + high * decay_high * 0.8
        # 前 80 ms 加入稀疏早期反射，让空间轮廓更清晰
        early = np.zeros(length, dtype=np.float64)
        for d, g in zip(early_delays, early_gains):
            idx = int((d + (0.0017 if ch else 0.0)) * SAMPLE_RATE)
            if 0 <= idx < length:
                early[idx] += g * (1.0 if ch == 0 or int(d * 1000) % 2 == 0 else -1.0)
        impulse = tail + early * 0.26
        energy = float(np.sqrt(np.sum(impulse ** 2))) or 1.0
        impulse = impulse / energy * 0.5
        if length < nfft:
            ir[ch, :length] = impulse
        else:
            ir[ch, :] = impulse[:nfft]
    spec = np.fft.rfft(ir, axis=1)
    _REVERB_IR_CACHE[nfft] = spec
    return spec


def _reverb_wet(dry: np.ndarray) -> np.ndarray:
    """轻量混响湿声（不含干声）：与衰减噪声脉冲响应做 FFT 卷积。"""
    n = len(dry)
    wet = np.zeros_like(dry)
    if n == 0:
        return wet
    nfft = 1 << (n - 1).bit_length()
    spec = _reverb_ir(nfft)
    for ch in range(2):
        d = dry[:, ch].astype(np.float64)
        w = np.fft.irfft(np.fft.rfft(d, nfft) * spec[ch], nfft)[:n]
        wet[:, ch] = (w * REVERB_WET).astype(np.float32)
    return wet


def _apply_reverb(buf: np.ndarray, mix: float = 1.0) -> None:
    """把混响混入 buf；mix 为湿声比例（0 = 不处理，1 = 默认湿度）。"""
    mix = max(0.0, min(1.0, float(mix)))
    if mix <= 0.0:
        return
    if mix < 1.0:
        buf += _reverb_wet(buf) * np.float32(mix)
        return
    n = len(buf)
    if n == 0:
        return
    nfft = 1 << (n - 1).bit_length()
    spec = _reverb_ir(nfft)
    for ch in range(2):
        dry = buf[:, ch].astype(np.float64)
        wet = np.fft.irfft(np.fft.rfft(dry, nfft) * spec[ch], nfft)[:n]
        buf[:, ch] += (wet * REVERB_WET).astype(np.float32)


def _apply_reverb_mix(buf: np.ndarray, mix_curve: np.ndarray) -> None:
    wet = _reverb_wet(buf)
    buf += wet * mix_curve[: len(buf)].astype(np.float32)[:, None]


def _mix_metronome(
    buf: np.ndarray,
    project: Project,
    start_beat: float,
    end_beat: float,
    start_frame: int,
) -> None:
    total_frames = len(buf)
    if project.bars <= 0:
        return
    start = max(0.0, float(start_beat))
    end = max(start, float(end_beat))
    bar_first = project.bar_at_beat(start)
    bar_last = project.bar_at_beat(max(start, end - 1e-6))
    for bar in range(bar_first, bar_last + 1):
        sig = project.signature_at_bar(bar)
        num, den = int(sig[0]), int(sig[1])
        if not is_valid_time_signature(num, den):
            num, den = 4, 4
        unit = time_signature_beat_unit(num, den)
        accent_every = time_signature_accent_every(num, den)
        bar_start = project.bar_start_beat(bar)
        for k in range(num):
            beat = bar_start + k * unit
            if beat < start - 1e-9 or beat > end + 1e-9:
                continue
            click = synth.render_click(k % accent_every == 0)
            offset = frames_for_beat(project, beat) - start_frame
            if offset < 0 or offset >= total_frames:
                continue
            n = min(click.size, total_frames - offset)
            seg = click[:n] * np.float32(0.5)
            buf[offset:offset + n, 0] += seg
            buf[offset:offset + n, 1] += seg


def _has_master_automation(project: Project) -> bool:
    return get_lane(project, MASTER_LANE) is not None


def _apply_master_chain(buf: np.ndarray, project: Project, settings, start_frame: int, master_volume: float) -> np.ndarray:
    """母带链：主均衡 → 总线压缩 → 主音量 → 响度目标增益 → 砖墙限幅（真峰值安全）。"""
    eq = getattr(settings, "eq", None)
    if eq is not None and eq.enabled and mixer.eq_has_gains(eq):
        for ch in (0, 1):
            buf[:, ch] = mixer.apply_eq(buf[:, ch], SAMPLE_RATE, eq)
    comp = getattr(settings, "comp", None)
    if mixer.comp_active(comp):
        buf = mixer.apply_compressor_stereo(buf, SAMPLE_RATE, comp)
    master = max(0.0, min(1.0, float(master_volume)))
    lane = get_lane(project, MASTER_LANE)
    if lane is not None:
        beats = _beats_at_frames(start_frame, len(buf), project)
        curve = mixer.automation_values(lane.points, lane.mode, beats, master, getattr(lane, "beziers", None))
        curve = np.clip(curve, 0.0, 1.0).astype(np.float32)
        buf = buf * curve[:, None]
    elif master != 1.0:
        buf = buf * np.float32(master)
    target = float(getattr(settings, "loudness_target", 0.0))
    if target < -0.001:
        current = loudness.integrated_lufs(buf, SAMPLE_RATE)
        if math.isfinite(current):
            gain = 10.0 ** ((target - current) / 20.0)
            gain = max(0.01, min(100.0, gain))
            buf = (buf * np.float32(gain)).astype(np.float32)
    if getattr(project, "master_limiter", True):
        buf, _info = mastering.brickwall_limiter(
            buf,
            SAMPLE_RATE,
            ceiling_db=float(getattr(settings, "ceiling_db", -1.0)),
            release_ms=float(getattr(settings, "release_ms", 80.0)),
        )
    return buf


def render_range(
    project: Project,
    start_beat: float,
    end_beat: float,
    *,
    master_volume: float = 1.0,
    include_metronome: bool = False,
    collect: dict | None = None,
    warnings: list | None = None,
    cache: TrackRenderCache | None = None,
    cancel: threading.Event | None = None,
    progress=None,
) -> np.ndarray:
    """渲染 [start_beat, end_beat) 区间，返回 (frames, 2) float32 立体声。

    信号流：轨道 →（总线）→ 主输出；发送 → 返回轨（混响 / 延迟）→ 主输出；
    主输出 → 淡入淡出 → 限幅（可选）→ 主音量（存在主音量自动化曲线时以曲线为准）。
    collect 非空时收集各通道处理后的立体声缓冲（供电平表显示，不影响音频）。
    cache 非空时按轨道指纹缓存处理后的轨道缓冲；cancel 置位时尽快抛出 RenderCancelled。
    progress 非空时以 progress(0..1, 已本地化的阶段文本) 报告进度。
    """
    start_beat = float(start_beat)
    end_beat = float(end_beat)
    if end_beat <= start_beat:
        end_beat = start_beat + 0.25
    if cancel is not None and cancel.is_set():
        raise RenderCancelled()
    start_frame = frames_for_beat(project, start_beat)
    end_frame = frames_for_beat(project, end_beat)
    range_frames = max(1, end_frame - start_frame)
    tail_frames = int(TAIL_SECONDS * SAMPLE_RATE)
    total_frames = range_frames + tail_frames
    buf = np.zeros((total_frames, 2), dtype=np.float32)
    bus_bufs: dict[str, np.ndarray] = {}
    return_bufs: dict[str, np.ndarray] = {}
    track_bufs: dict[str, np.ndarray] = {}
    raw_cache: dict[str, np.ndarray] = {}
    raw_lock = threading.Lock()
    by_id = {track.id: track for track in project.tracks}

    def raw_for(track_id: str) -> np.ndarray | None:
        if not track_id:
            return None
        src = by_id.get(track_id)
        if src is None:
            return None
        with raw_lock:
            hit = raw_cache.get(track_id)
            if hit is not None:
                return hit
            mono = _render_track_mono(src, project, start_beat, end_beat, start_frame, total_frames, warnings)
            raw_cache[track_id] = mono
            return mono

    audible = audible_tracks(project)
    use_cache = cache is not None
    ctx_digest = _digest(_render_context_dict(project)) if use_cache else ""
    sidechain_digest = _sidechain_scope_digest(project) if use_cache else None
    progress_total = len(audible)
    progress_lock = threading.Lock()
    progress_done = 0

    def note_track_done(track: Track) -> None:
        nonlocal progress_done
        if progress is None:
            return
        with progress_lock:
            progress_done += 1
            done = progress_done
        _report_progress(
            progress,
            0.80 * done / max(1, progress_total),
            t("正在渲染轨道 {done}/{total}：{name}", done=done, total=progress_total, name=track.name),
        )

    def render_one(track: Track) -> tuple[np.ndarray, np.ndarray | None]:
        if cancel is not None and cancel.is_set():
            raise RenderCancelled()
        sends = getattr(track, "sends", [])
        want_pre = any(send.pre and send.level > 0 for send in sends)
        key = None
        if use_cache and not _track_uses_plugin(track):
            key = _track_render_key(
                project, track, ctx_digest, sidechain_digest, start_beat, end_beat, start_frame, total_frames,
            )
            hit = cache.get(key, want_pre)
            if hit is not None:
                note_track_done(track)
                return hit
        track_buf, pre_buf = _process_track(
            track, project, start_beat, end_beat, start_frame, total_frames, raw_for, warnings,
        )
        track_buf = _apply_plugin_effects(track, track_buf, warnings)
        if key is not None:
            cache.put(key, track_buf, pre_buf, want_pre)
        note_track_done(track)
        return track_buf, pre_buf

    track_results: dict[str, tuple[np.ndarray, np.ndarray | None]] = {}
    parallel: list[Track] = []
    serial: list[Track] = []
    for track in audible:
        (serial if _needs_serial_track(track) else parallel).append(track)
    workers = min(_MAX_RENDER_WORKERS, os.cpu_count() or 1, len(parallel))
    if workers >= 2:
        ordered = sorted(parallel, key=_track_sort_cost, reverse=True)
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="farismc-track") as pool:
            futures = [pool.submit(render_one, track) for track in ordered]
            try:
                for track, future in zip(ordered, futures):
                    track_results[track.id] = future.result()
            except BaseException:
                for future in futures:
                    future.cancel()
                raise
    else:
        for track in parallel:
            track_results[track.id] = render_one(track)
    for track in serial:
        if cancel is not None and cancel.is_set():
            raise RenderCancelled()
        track_results[track.id] = render_one(track)
    if cancel is not None and cancel.is_set():
        raise RenderCancelled()
    _report_progress(progress, 0.82, t("正在混合总线与返回效果…"))

    buses = list(getattr(project, "buses", []) or [])
    returns = list(getattr(project, "returns", []) or [])
    bus_ids = {bus.id for bus in buses}
    return_ids = {ret.id for ret in returns}
    for track in audible:
        track_buf, pre_buf = track_results.pop(track.id)
        if collect is not None:
            track_bufs[track.id] = track_buf
        for send in getattr(track, "sends", []):
            if send.level <= 0 or send.to not in return_ids:
                continue
            src_buf = pre_buf if send.pre else track_buf
            if src_buf is None:
                continue
            rbuf = return_bufs.get(send.to)
            if rbuf is None:
                rbuf = np.zeros((total_frames, 2), dtype=np.float32)
                return_bufs[send.to] = rbuf
            rbuf += src_buf * np.float32(send.level)
        bus_id = getattr(track, "bus", "")
        if bus_id and bus_id in bus_ids:
            bbuf = bus_bufs.get(bus_id)
            if bbuf is None:
                bbuf = np.zeros((total_frames, 2), dtype=np.float32)
                bus_bufs[bus_id] = bbuf
            bbuf += track_buf
        else:
            buf += track_buf
    region_bpm = project.bpm_at_beat(start_beat)
    for bus in buses:
        bbuf = bus_bufs.get(bus.id)
        if bbuf is None:
            continue
        out = _process_bus(bus, bbuf, region_bpm)
        if collect is not None:
            collect[f"bus:{bus.id}"] = out
        buf += out
    for ret in returns:
        rbuf = return_bufs.get(ret.id)
        if rbuf is None:
            continue
        if ret.effect == "delay":
            wet = _delay_wet(rbuf, region_bpm)
        else:
            wet = _reverb_wet(rbuf)
        wet *= np.float32(max(0.0, min(1.0, float(ret.level))))
        if collect is not None:
            collect[f"return:{ret.id}"] = wet
        buf += wet
    if include_metronome:
        _mix_metronome(buf, project, start_beat, end_beat, start_frame)
    if cancel is not None and cancel.is_set():
        raise RenderCancelled()
    _report_progress(progress, 0.90, t("正在应用母带处理…"))
    buf = buf[:range_frames]
    _apply_fades(buf)
    master_settings = getattr(project, "master", None)
    if master_settings is not None and not master_settings.is_default():
        buf = _apply_master_chain(buf, project, master_settings, start_frame, master_volume)
    else:
        if getattr(project, "master_limiter", True):
            buf = soft_limit(buf)
        master = max(0.0, min(1.0, float(master_volume)))
        lane = get_lane(project, MASTER_LANE)
        if lane is not None:
            beats = _beats_at_frames(start_frame, range_frames, project)
            curve = mixer.automation_values(lane.points, lane.mode, beats, master, getattr(lane, "beziers", None))
            curve = np.clip(curve, 0.0, 1.0).astype(np.float32)
            buf = buf * curve[:, None]
        elif master != 1.0:
            buf = buf * np.float32(master)
    result = np.ascontiguousarray(buf, dtype=np.float32)
    if collect is not None:
        collect["master"] = result
        for track_id, tbuf in track_bufs.items():
            collect[f"track:{track_id}"] = tbuf
    _report_progress(progress, 1.0, "")
    return result


def render_playback(
    project: Project,
    collect: dict | None = None,
    warnings: list | None = None,
    cache: TrackRenderCache | None = None,
    cancel: threading.Event | None = None,
) -> np.ndarray:
    """播放缓冲：整首曲子（含节拍器、不含总音量——总音量由音频引擎实时施加；主音量自动化已烘焙）。"""
    return render_range(
        project,
        0.0,
        project.total_beats,
        master_volume=1.0,
        include_metronome=project.metronome,
        collect=collect,
        warnings=warnings,
        cache=cache,
        cancel=cancel,
    )


def compute_meter_levels(
    buffers: dict, window_s: float = METER_WINDOW_SECONDS
) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """把各通道立体声缓冲按时间窗统计成 (峰值, RMS) 数组，供混音台电平表显示。"""
    w = max(1, int(round(window_s * SAMPLE_RATE)))
    levels: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    for key, buf in buffers.items():
        arr = np.asarray(buf, dtype=np.float32)
        n = len(arr)
        if n == 0:
            levels[key] = (np.zeros(0, dtype=np.float32), np.zeros(0, dtype=np.float32))
            continue
        count = (n + w - 1) // w
        pad = count * w - n
        if pad:
            arr = np.concatenate([arr, np.zeros((pad, arr.shape[1]), dtype=np.float32)], axis=0)
        blocks = arr.reshape(count, w, arr.shape[1])
        peaks = np.abs(blocks).max(axis=(1, 2)).astype(np.float32)
        rms = np.sqrt(np.mean(blocks.astype(np.float64) ** 2, axis=(1, 2))).astype(np.float32)
        levels[key] = (peaks, rms)
    return levels


def _resolve_export_range(project: Project, start_beat, end_beat, loop_only: bool) -> tuple[float, float]:
    if start_beat is not None and end_beat is not None:
        s, e = float(start_beat), float(end_beat)
        if e <= s:
            raise ValueError(t("导出区间无效：结束位置必须晚于开始位置"))
        return s, e
    if loop_only:
        return float(project.bar_start_beat(project.loop.start_bar)), float(project.bar_start_beat(project.loop.end_bar))
    return 0.0, float(project.total_beats)


def _ensure_audio_files(project: Project) -> None:
    missing = missing_audio_files(project)
    if missing:
        raise ValueError(t("导出失败：找不到音频文件：{path}", path=missing[0]))


OVERSAMPLE_FACTORS = (1, 2, 4)


def _normalize_oversample(value) -> int:
    try:
        factor = int(value)
    except (TypeError, ValueError):
        factor = 0
    if factor not in OVERSAMPLE_FACTORS:
        raise ValueError(t("过采样倍数仅支持 1× / 2× / 4×"))
    return factor


def _resample_export_buffer(audio: np.ndarray, sample_rate: int, oversample: int = 1) -> np.ndarray:
    """按导出采样率与过采样倍数处理缓冲：过采样时先升频做真峰值处理，再抗混叠降采样。"""
    factor = _normalize_oversample(oversample)
    if factor > 1 and len(audio):
        hi_sr = SAMPLE_RATE * factor
        hi = audio_io.resample_audio_hq(audio, SAMPLE_RATE, hi_sr)
        tp = loudness.true_peak_db(hi)
        if tp > 0.0:
            hi = (hi * np.float32(10.0 ** (-tp / 20.0))).astype(np.float32)
        return audio_io.resample_audio_hq(hi, hi_sr, int(sample_rate))
    if int(sample_rate) != SAMPLE_RATE:
        return audio_io.resample_audio(audio, SAMPLE_RATE, int(sample_rate))
    return audio


EXPORT_FORMATS: tuple[str, ...] = ("wav", "flac", "aiff", "mp3", "ogg")
EXPORT_LOSSY_FORMATS: tuple[str, ...] = ("mp3", "ogg")


def _report_progress(progress, fraction: float, message: str = "") -> None:
    if progress is None:
        return
    try:
        progress(max(0.0, min(1.0, float(fraction))), message)
    except Exception:
        pass


def _scaled_progress(progress, start: float, span: float):
    if progress is None:
        return None
    return lambda frac, message="": _report_progress(progress, start + span * float(frac), message)


def _check_cancel(cancel: threading.Event | None) -> None:
    if cancel is not None and cancel.is_set():
        raise RenderCancelled()


def _pedalboard_audio_file():
    try:
        from pedalboard.io import AudioFile  # type: ignore
    except Exception:
        return None
    return AudioFile


def export_format_available(fmt: str) -> bool:
    """该导出格式在当前环境是否可用（WAV 始终可用；FLAC/AIFF/OGG 依赖内置 pedalboard；MP3 回退到 pedalboard）。"""
    fmt = str(fmt or "").lower()
    if fmt == "wav":
        return True
    if fmt == "mp3":
        return bool(mp3_encoder_available())
    if fmt in ("flac", "aiff", "ogg"):
        return _pedalboard_audio_file() is not None
    return False


def _render_export_audio(
    project: Project,
    start_beat: float,
    end_beat: float,
    sample_rate: int = SAMPLE_RATE,
    collect: dict | None = None,
    oversample: int = 1,
    progress=None,
    cancel: threading.Event | None = None,
) -> tuple[np.ndarray, int]:
    """渲染导出区间（含主音量与母带链、末尾静音、重采样 / 过采样），返回 (音频, 区间帧数)。

    progress 收到映射到 0..0.62 的渲染进度（其余权重留给重采样、真峰值与写入/编码）。
    """
    factor = _normalize_oversample(oversample)
    _check_cancel(cancel)
    audio = render_range(
        project,
        start_beat,
        end_beat,
        master_volume=project.master_volume,
        include_metronome=False,
        collect=collect,
        cancel=cancel,
        progress=_scaled_progress(progress, 0.0, 0.62),
    )
    _check_cancel(cancel)
    range_frames = len(audio)
    tail = np.zeros((int(EXPORT_TAIL_SILENCE * SAMPLE_RATE), 2), dtype=np.float32)
    audio = np.concatenate([audio, tail], axis=0)
    if factor > 1:
        _report_progress(progress, 0.64, t("正在重采样输出（{n}× 过采样）…", n=factor))
    else:
        _report_progress(progress, 0.64, t("正在处理导出缓冲…"))
    audio = _resample_export_buffer(audio, sample_rate, oversample)
    _check_cancel(cancel)
    _report_progress(progress, 0.88, t("正在检查真峰值…"))
    if len(audio):
        tp = loudness.true_peak_db(audio)
        if tp > 0.0:
            audio = (audio * np.float32(10.0 ** (-tp / 20.0))).astype(np.float32)
    return audio, range_frames


def _apply_export_dither(audio: np.ndarray, bit_depth: int) -> np.ndarray:
    """给 16/24-bit 无损编码（FLAC / AIFF）加与 WAV 一致的 TPDF 抖动，按块处理以控制峰值内存。"""
    arr = np.array(np.asarray(audio, dtype=np.float32), copy=True)
    if arr.ndim == 1:
        arr = arr[:, None]
    if arr.size == 0:
        return arr
    lsb = np.float32(1.0 / float(1 << (int(bit_depth) - 1)))
    rng = np.random.default_rng(20260103 + int(bit_depth))
    block = 1 << 20
    for start in range(0, arr.shape[0], block):
        seg = arr[start:start + block]
        noise = (rng.random(seg.shape, dtype=np.float32) - rng.random(seg.shape, dtype=np.float32)) * lsb
        seg += noise
        np.clip(seg, -1.0, 1.0, out=seg)
    return arr


def _encode_with_pedalboard(
    audio: np.ndarray,
    sample_rate: int,
    out_path: str,
    fmt: str,
    *,
    bit_depth: int = 16,
    bitrate_kbps: int = 320,
    progress=None,
    cancel: threading.Event | None = None,
    base: float = 0.0,
    span: float = 1.0,
    label: str = "",
) -> None:
    """用内置 pedalboard 编码 FLAC / AIFF / OGG / MP3（分块写入，可报告进度与取消），原子替换目标文件。"""
    AudioFile = _pedalboard_audio_file()
    if AudioFile is None:
        raise RuntimeError(t("当前环境不支持编码 {fmt} 文件（缺少内置音频编码器 pedalboard）", fmt=fmt.upper()))
    data = np.asarray(audio, dtype=np.float32)
    if data.ndim == 1:
        data = data[:, None]
    if data.shape[1] == 1:
        data = np.repeat(data, 2, axis=1)
    elif data.shape[1] > 2:
        data = data[:, :2]
    frames = int(data.shape[0])
    channels = int(data.shape[1])
    kwargs: dict = {}
    if fmt in ("flac", "aiff"):
        depth = int(bit_depth)
        if depth not in (16, 24):
            depth = 24 if depth > 24 else 16
        kwargs["bit_depth"] = depth
    elif fmt in ("mp3", "ogg"):
        kwargs["quality"] = int(max(64, min(320, int(bitrate_kbps))))
    name = label or os.path.basename(out_path)
    directory = os.path.dirname(os.path.abspath(out_path)) or "."
    fd, tmp = tempfile.mkstemp(prefix=".farismc-export-", suffix=f".{fmt}", dir=directory)
    os.close(fd)
    block = max(1024, int(sample_rate) // 2)
    total_blocks = max(1, (frames + block - 1) // block)
    try:
        with AudioFile(tmp, "w", samplerate=int(sample_rate), num_channels=channels, **kwargs) as fh:
            for index in range(total_blocks):
                _check_cancel(cancel)
                start = index * block
                chunk = np.ascontiguousarray(data[start:start + block].T)
                fh.write(chunk)
                _report_progress(
                    progress, base + span * ((index + 1) / total_blocks), t("正在编码 {name}", name=name)
                )
        _check_cancel(cancel)
        os.replace(tmp, out_path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _encode_mp3_external(
    audio: np.ndarray, sample_rate: int, out_path: str, encoder: str, bitrate_kbps: int = 320
) -> None:
    rate = int(max(64, min(320, int(bitrate_kbps))))
    fd, tmp = tempfile.mkstemp(prefix=".farismc-mp3-", suffix=".wav", dir=os.path.dirname(os.path.abspath(out_path)) or ".")
    os.close(fd)
    try:
        audio_io.write_wav(tmp, audio, sample_rate=sample_rate, bit_depth=16)
        if os.path.basename(encoder).lower().startswith("ffmpeg"):
            cmd = [encoder, "-y", "-loglevel", "error", "-i", tmp, "-codec:a", "libmp3lame", "-b:a", f"{rate}k", out_path]
        else:
            cmd = [encoder, "-b", str(rate), tmp, out_path]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True)
        except OSError as exc:
            raise RuntimeError(t("MP3 编码失败：{error}", error=exc)) from None
        if proc.returncode != 0 or not os.path.isfile(out_path):
            detail = (proc.stderr or proc.stdout or "").strip().splitlines()
            raise RuntimeError(t("MP3 编码失败：{error}", error=detail[-1] if detail else proc.returncode))
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def export_audio(
    project: Project,
    path: str | os.PathLike,
    *,
    fmt: str = "wav",
    loop_only: bool = False,
    start_beat: float | None = None,
    end_beat: float | None = None,
    bit_depth: int = 16,
    sample_rate: int = SAMPLE_RATE,
    dither: bool = True,
    oversample: int = 1,
    bitrate_kbps: int = 320,
    progress=None,
    cancel: threading.Event | None = None,
) -> float:
    """导出音频：WAV / FLAC / AIFF（16/24-bit 无损，WAV 另支持 32-bit 浮点）或 MP3 / OGG（有损）。

    progress 非空时以 progress(0..1, 阶段文本) 报告进度；cancel 置位时尽快抛出 RenderCancelled 并清理临时文件。
    返回时长（秒）。
    """
    fmt = str(fmt or "wav").lower()
    if fmt not in EXPORT_FORMATS:
        raise ValueError(t("不支持的导出格式：{fmt}", fmt=fmt))
    encoder = mp3_encoder_available() if fmt == "mp3" else ""
    if fmt == "mp3" and not encoder:
        raise RuntimeError(t("未找到外置 MP3 编码器（请安装 ffmpeg 或 lame）"))
    if fmt == "ogg" and _pedalboard_audio_file() is None:
        raise RuntimeError(t("当前环境不支持编码 {fmt} 文件（缺少内置音频编码器 pedalboard）", fmt=fmt.upper()))
    _check_cancel(cancel)
    _report_progress(progress, 0.0, t("准备导出…"))
    _ensure_audio_files(project)
    s, e = _resolve_export_range(project, start_beat, end_beat, loop_only)
    audio, _frames = _render_export_audio(
        project, s, e, sample_rate=sample_rate, oversample=oversample, progress=progress, cancel=cancel
    )
    _check_cancel(cancel)
    name = os.path.basename(os.fspath(path))
    if fmt == "wav":
        _report_progress(progress, 0.95, t("正在写入 {name}", name=name))
        audio_io.write_wav(path, audio, sample_rate=sample_rate, bit_depth=int(bit_depth), dither=bool(dither))
    elif fmt == "mp3" and not encoder.startswith("pedalboard"):
        _report_progress(progress, 0.95, t("正在编码 {name}", name=name))
        _encode_mp3_external(audio, int(sample_rate), os.fspath(path), encoder, int(bitrate_kbps))
    else:
        _report_progress(progress, 0.95, t("正在编码 {name}", name=name))
        encoded = audio
        if fmt in ("flac", "aiff") and dither and int(bit_depth) in (16, 24):
            encoded = _apply_export_dither(audio, int(bit_depth))
        _encode_with_pedalboard(
            encoded, int(sample_rate), os.fspath(path), fmt,
            bit_depth=int(bit_depth), bitrate_kbps=int(bitrate_kbps),
            progress=progress, cancel=cancel, base=0.95, span=0.049, label=name,
        )
    _report_progress(progress, 1.0, t("导出完成"))
    return len(audio) / float(sample_rate)


def export_wav(
    project: Project,
    path: str | os.PathLike,
    *,
    loop_only: bool = False,
    start_beat: float | None = None,
    end_beat: float | None = None,
    bit_depth: int = 16,
    sample_rate: int = SAMPLE_RATE,
    dither: bool = True,
    oversample: int = 1,
    progress=None,
    cancel: threading.Event | None = None,
) -> float:
    """导出 WAV（默认 44.1kHz / 16-bit / 立体声，PCM 自动启用 TPDF 抖动；oversample 1/2/4 倍过采样），返回时长（秒）。"""
    return export_audio(
        project, path, fmt="wav", loop_only=loop_only, start_beat=start_beat, end_beat=end_beat,
        bit_depth=bit_depth, sample_rate=sample_rate, dither=dither, oversample=oversample,
        progress=progress, cancel=cancel,
    )


def analyze_export(
    project: Project,
    *,
    loop_only: bool = False,
    start_beat: float | None = None,
    end_beat: float | None = None,
    oversample: int = 1,
) -> dict:
    """导出前分析：对导出区间（含母带链）估算采样峰值、真峰值与积分响度。"""
    factor = _normalize_oversample(oversample)
    _ensure_audio_files(project)
    s, e = _resolve_export_range(project, start_beat, end_beat, loop_only)
    audio = render_range(
        project,
        s,
        e,
        master_volume=project.master_volume,
        include_metronome=False,
    )
    if factor > 1 and len(audio):
        hi_sr = SAMPLE_RATE * factor
        audio = audio_io.resample_audio_hq(audio, SAMPLE_RATE, hi_sr)
        return loudness.analyze_loudness(audio, hi_sr)
    return loudness.analyze_loudness(audio, SAMPLE_RATE)


def _safe_filename(name: str, fallback: str = "track") -> str:
    clean = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", str(name or "")).strip().strip(".")
    clean = re.sub(r"\s+", " ", clean)
    return clean[:50] or fallback


def export_stems(
    project: Project,
    dest_dir: str | os.PathLike,
    *,
    bit_depth: int = 16,
    sample_rate: int = SAMPLE_RATE,
    start_beat: float | None = None,
    end_beat: float | None = None,
    folder_name: str | None = None,
    include_master: bool = True,
    dither: bool = True,
    oversample: int = 1,
    progress=None,
    cancel: threading.Event | None = None,
) -> list[str]:
    """分轨导出：每条可听轨一个独立 WAV（含轨道效果与自动化，不含主总线/母带）+ 总混音；写入 dest_dir/<工程名>/。"""
    _normalize_oversample(oversample)
    _check_cancel(cancel)
    _ensure_audio_files(project)
    s, e = _resolve_export_range(project, start_beat, end_beat, False)
    collect: dict = {}
    master_audio, range_frames = _render_export_audio(
        project, s, e, sample_rate=sample_rate, collect=collect, oversample=oversample,
        progress=_scaled_progress(progress, 0.0, 0.50), cancel=cancel,
    )
    tail = np.zeros((int(EXPORT_TAIL_SILENCE * SAMPLE_RATE), 2), dtype=np.float32)

    def finalize(buf: np.ndarray) -> np.ndarray:
        seg = np.asarray(buf, dtype=np.float32)[:range_frames]
        if len(seg) < range_frames:
            seg = np.concatenate([seg, np.zeros((range_frames - len(seg), 2), dtype=np.float32)], axis=0)
        seg = np.concatenate([seg, tail], axis=0)
        return _resample_export_buffer(seg, sample_rate, oversample)

    project_name = _safe_filename(project.title, "FarisMC")
    folder = _safe_filename(folder_name if folder_name else (project.title or "FarisMC"), "FarisMC")
    out_dir = os.path.join(os.fspath(dest_dir), folder)
    os.makedirs(out_dir, exist_ok=True)
    written: list[str] = []
    tracks = audible_tracks(project)
    total_steps = max(1, len(tracks) + (1 if include_master else 0))
    step = 0
    for index, track in enumerate(tracks, 1):
        _check_cancel(cancel)
        tbuf = collect.get(f"track:{track.id}")
        if tbuf is None:
            tbuf = np.zeros((range_frames, 2), dtype=np.float32)
        fname = f"{project_name}_{index:02d}_{_safe_filename(track.name, 'track')}.wav"
        target = os.path.join(out_dir, fname)
        _report_progress(
            progress,
            0.50 + 0.44 * (step / total_steps),
            t("正在写入分轨 {done}/{total}：{name}", done=index, total=len(tracks), name=track.name),
        )
        audio_io.write_wav(target, finalize(tbuf), sample_rate=sample_rate, bit_depth=bit_depth, dither=bool(dither))
        written.append(target)
        step += 1
    if include_master:
        _check_cancel(cancel)
        _report_progress(progress, 0.50 + 0.44 * (step / total_steps), t("正在写入总混音…"))
        target = os.path.join(out_dir, f"{project_name}_Master.wav")
        audio_io.write_wav(target, master_audio, sample_rate=sample_rate, bit_depth=bit_depth, dither=bool(dither))
        written.append(target)
        step += 1
    _report_progress(progress, 1.0, t("导出完成"))
    return written


# ---------------------------------------------------------------- MP3 / 有损编码
def mp3_encoder_available() -> str:
    """返回可用的 MP3 编码器：优先外置 ffmpeg / lame，否则用内置 pedalboard（返回 "pedalboard"）；都没有返回空字符串。"""
    for name in ("ffmpeg", "lame"):
        found = shutil.which(name)
        if found:
            return found
    if _pedalboard_audio_file() is not None:
        return "pedalboard"
    return ""


def export_mp3(
    project: Project,
    path: str | os.PathLike,
    *,
    loop_only: bool = False,
    start_beat: float | None = None,
    end_beat: float | None = None,
    bitrate_kbps: int = 320,
    sample_rate: int = SAMPLE_RATE,
    oversample: int = 1,
    progress=None,
    cancel: threading.Event | None = None,
) -> float:
    """导出 MP3（优先外置 ffmpeg / lame，没有则用内置踏板编码器），返回时长（秒）；编码器不可用时抛出 RuntimeError。"""
    return export_audio(
        project, path, fmt="mp3", loop_only=loop_only, start_beat=start_beat, end_beat=end_beat,
        bit_depth=16, sample_rate=sample_rate, dither=False, oversample=oversample,
        bitrate_kbps=bitrate_kbps, progress=progress, cancel=cancel,
    )
