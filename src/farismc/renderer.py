"""离线渲染与混音：把工程渲染成立体声 PCM 缓冲，并导出 WAV。"""
from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
from collections import OrderedDict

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
    lyric_is_background,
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
    return np.ascontiguousarray(mono, dtype=np.float32)


def _apply_plugin_effects(track: Track, track_buf: np.ndarray, warnings: list | None) -> np.ndarray:
    slots = [slot for slot in (getattr(track, "plugin_effects", None) or []) if getattr(slot, "enabled", True)]
    if not slots:
        return track_buf
    host = None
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
        except Exception as exc:  # noqa: BLE001 - 插件故障只旁通当前插件
            _plugin_failure(warnings, track, slot, exc)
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
                mono = synth.render_melodic(track.instrument, note.pitch, dur_s, note.velocity, params=synth_params)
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


def _processed_audio(project: Project, clip, stretch_eff: float) -> np.ndarray | None:
    """加载并处理（变调 + 时间拉伸）音频片段的源文件；文件缺失或解码失败返回 None。"""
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


def audio_clip_peak(project: Project, clip) -> float:
    """片段实际播放区间（考虑偏移 / 拉伸 / 变调）内的峰值（线性，不含增益与淡化）。"""
    if clip is None or float(clip.length) <= 0:
        return 0.0
    bpm = project.bpm_at_beat(clip.start)
    stretch_eff = audio_clip_effective_stretch(clip, bpm)
    processed = _processed_audio(project, clip, stretch_eff)
    if processed is None or len(processed) == 0:
        return 0.0
    proc_start = max(0, int(round(float(clip.offset) * stretch_eff * SAMPLE_RATE)))
    if proc_start >= len(processed):
        return 0.0
    out_len = max(1, int(round(float(clip.length) * 60.0 / max(1.0, float(bpm)) * SAMPLE_RATE)))
    seg = processed[proc_start:proc_start + out_len]
    if len(seg) == 0:
        return 0.0
    return float(np.max(np.abs(seg)))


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
        if len(seg) == 0:
            continue
        if getattr(clip, "reverse", False):
            seg = np.ascontiguousarray(seg[::-1])
        if getattr(clip, "invert", False):
            seg = -seg
        gain = 10.0 ** (float(clip.gain_db) / 20.0)
        if abs(gain - 1.0) > 1e-6:
            seg = seg * np.float32(gain)
        if clip.fade_in > 1e-9:
            fin_f = frames_for_beat(project, clip.start + clip.fade_in) - frames_for_beat(project, clip.start)
            fin_f = min(int(fin_f), len(seg))
            if fin_f > 1:
                seg = seg.copy()
                seg[:fin_f] *= np.linspace(0.0, 1.0, fin_f, dtype=np.float32)[:, None]
        if clip.fade_out > 1e-9:
            fout_f = frames_for_beat(project, clip.start + clip.length) - frames_for_beat(
                project, clip.start + clip.length - clip.fade_out
            )
            fout_f = min(int(fout_f), len(seg))
            if fout_f > 1:
                if seg is processed:
                    seg = seg.copy()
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


def _beats_at_frames(start_frame: int, total_frames: int, project: Project) -> np.ndarray:
    """按速度映射把从 start_frame 开始的每个采样换算成拍位置。"""
    times = (np.arange(total_frames, dtype=np.float64) + float(start_frame)) / SAMPLE_RATE
    nodes = project.tempo_nodes()
    if len(nodes) == 1:
        return times * (float(nodes[0].bpm) / 60.0)
    node_beats = np.array([n.beat for n in nodes], dtype=np.float64)
    node_secs = np.zeros(len(nodes), dtype=np.float64)
    for i in range(1, len(nodes)):
        node_secs[i] = node_secs[i - 1] + (nodes[i].beat - nodes[i - 1].beat) * 60.0 / float(nodes[i - 1].bpm)
    beats = np.interp(times, node_secs, node_beats)
    last = times > node_secs[-1]
    if last.any():
        beats[last] = node_beats[-1] + (times[last] - node_secs[-1]) * float(nodes[-1].bpm) / 60.0
    return beats


def _lane_curve(holder, param: str, project: Project, start_frame: int, total_frames: int, default: float):
    """holder（Track / Project）上 param 的自动化曲线按样本采样；没有曲线返回 None。"""
    lane = get_lane(holder, param)
    if lane is None:
        return None
    beats = _beats_at_frames(start_frame, total_frames, project)
    return mixer.automation_values(lane.points, lane.mode, beats, default)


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
    """合成混响脉冲响应（指数衰减噪声）的 FFT，缓存复用。"""
    cached = _REVERB_IR_CACHE.get(nfft)
    if cached is not None:
        return cached
    length = int(REVERB_LENGTH_S * SAMPLE_RATE)
    t = np.arange(length) / SAMPLE_RATE
    decay = np.exp(-t / REVERB_DECAY_S)
    ir = np.zeros((2, nfft), dtype=np.float64)
    for ch in range(2):
        noise = np.random.default_rng(11 + ch).standard_normal(length)
        # 两级一阶低通压掉脉冲响应的高频，否则卷积会把谐波抹成一片“吹气”噪声
        warm = noise
        for _ in range(2):
            y = warm.copy()
            a = 0.45
            for i in range(1, length):
                y[i] = y[i - 1] + a * (warm[i] - y[i - 1])
            warm = y
        impulse = warm * decay
        energy = float(np.sqrt(np.sum(impulse ** 2))) or 1.0
        impulse = impulse / energy * 0.5
        ir[ch, :length] = impulse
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
    first = int(np.ceil(start_beat - 1e-9))
    last = int(np.floor(end_beat - 1e-9))
    for beat in range(max(0, first), last + 1):
        bar_start = project.bar_start_beat(project.bar_at_beat(beat))
        click = synth.render_click(abs(beat - bar_start) < 1e-6)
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
        curve = mixer.automation_values(lane.points, lane.mode, beats, master)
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
) -> np.ndarray:
    """渲染 [start_beat, end_beat) 区间，返回 (frames, 2) float32 立体声。

    信号流：轨道 →（总线）→ 主输出；发送 → 返回轨（混响 / 延迟）→ 主输出；
    主输出 → 淡入淡出 → 限幅（可选）→ 主音量（存在主音量自动化曲线时以曲线为准）。
    collect 非空时收集各通道处理后的立体声缓冲（供电平表显示，不影响音频）。
    """
    start_beat = float(start_beat)
    end_beat = float(end_beat)
    if end_beat <= start_beat:
        end_beat = start_beat + 0.25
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
    by_id = {track.id: track for track in project.tracks}

    def raw_for(track_id: str) -> np.ndarray | None:
        if track_id in raw_cache:
            return raw_cache[track_id]
        src = by_id.get(track_id)
        if src is None:
            return None
        mono = _render_track_mono(src, project, start_beat, end_beat, start_frame, total_frames, warnings)
        raw_cache[track_id] = mono
        return mono

    buses = list(getattr(project, "buses", []) or [])
    returns = list(getattr(project, "returns", []) or [])
    bus_ids = {bus.id for bus in buses}
    return_ids = {ret.id for ret in returns}
    for track in audible_tracks(project):
        track_buf, pre_buf = _process_track(
            track, project, start_beat, end_beat, start_frame, total_frames, raw_for, warnings,
        )
        track_buf = _apply_plugin_effects(track, track_buf, warnings)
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
            curve = mixer.automation_values(lane.points, lane.mode, beats, master)
            curve = np.clip(curve, 0.0, 1.0).astype(np.float32)
            buf = buf * curve[:, None]
        elif master != 1.0:
            buf = buf * np.float32(master)
    result = np.ascontiguousarray(buf, dtype=np.float32)
    if collect is not None:
        collect["master"] = result
        for track_id, tbuf in track_bufs.items():
            collect[f"track:{track_id}"] = tbuf
    return result


def render_playback(project: Project, collect: dict | None = None, warnings: list | None = None) -> np.ndarray:
    """播放缓冲：整首曲子（含节拍器、不含总音量——总音量由音频引擎实时施加；主音量自动化已烘焙）。"""
    return render_range(
        project,
        0.0,
        project.total_beats,
        master_volume=1.0,
        include_metronome=project.metronome,
        collect=collect,
        warnings=warnings,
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


def _render_export_audio(
    project: Project,
    start_beat: float,
    end_beat: float,
    sample_rate: int = SAMPLE_RATE,
    collect: dict | None = None,
) -> tuple[np.ndarray, int]:
    """渲染导出区间（含主音量与母带链、末尾静音、重采样），返回 (音频, 区间帧数)。"""
    audio = render_range(
        project,
        start_beat,
        end_beat,
        master_volume=project.master_volume,
        include_metronome=False,
        collect=collect,
    )
    range_frames = len(audio)
    tail = np.zeros((int(EXPORT_TAIL_SILENCE * SAMPLE_RATE), 2), dtype=np.float32)
    audio = np.concatenate([audio, tail], axis=0)
    if int(sample_rate) != SAMPLE_RATE:
        audio = audio_io.resample_audio(audio, SAMPLE_RATE, int(sample_rate))
    if len(audio):
        tp = loudness.true_peak_db(audio)
        if tp > 0.0:
            audio = (audio * np.float32(10.0 ** (-tp / 20.0))).astype(np.float32)
    return audio, range_frames


def export_wav(
    project: Project,
    path: str | os.PathLike,
    *,
    loop_only: bool = False,
    start_beat: float | None = None,
    end_beat: float | None = None,
    bit_depth: int = 16,
    sample_rate: int = SAMPLE_RATE,
) -> float:
    """导出 WAV（默认 44.1kHz / 16-bit / 立体声；支持 16/24-bit PCM、32-bit float 与 44.1/48/96 kHz），返回时长（秒）。"""
    _ensure_audio_files(project)
    s, e = _resolve_export_range(project, start_beat, end_beat, loop_only)
    audio, _frames = _render_export_audio(project, s, e, sample_rate=sample_rate)
    audio_io.write_wav(path, audio, sample_rate=sample_rate, bit_depth=bit_depth)
    return len(audio) / float(sample_rate)


def analyze_export(
    project: Project,
    *,
    loop_only: bool = False,
    start_beat: float | None = None,
    end_beat: float | None = None,
) -> dict:
    """导出前分析：对导出区间（含母带链）估算采样峰值、真峰值与积分响度。"""
    _ensure_audio_files(project)
    s, e = _resolve_export_range(project, start_beat, end_beat, loop_only)
    audio = render_range(
        project,
        s,
        e,
        master_volume=project.master_volume,
        include_metronome=False,
    )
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
) -> list[str]:
    """分轨导出：每条可听轨一个独立 WAV（含轨道效果与自动化，不含主总线/母带）+ 总混音；写入 dest_dir/<工程名>/。"""
    _ensure_audio_files(project)
    s, e = _resolve_export_range(project, start_beat, end_beat, False)
    collect: dict = {}
    master_audio, range_frames = _render_export_audio(project, s, e, sample_rate=sample_rate, collect=collect)
    tail = np.zeros((int(EXPORT_TAIL_SILENCE * SAMPLE_RATE), 2), dtype=np.float32)

    def finalize(buf: np.ndarray) -> np.ndarray:
        seg = np.asarray(buf, dtype=np.float32)[:range_frames]
        if len(seg) < range_frames:
            seg = np.concatenate([seg, np.zeros((range_frames - len(seg), 2), dtype=np.float32)], axis=0)
        seg = np.concatenate([seg, tail], axis=0)
        if int(sample_rate) != SAMPLE_RATE:
            seg = audio_io.resample_audio(seg, SAMPLE_RATE, int(sample_rate))
        return seg

    project_name = _safe_filename(project.title, "FarisMC")
    folder = _safe_filename(folder_name if folder_name else (project.title or "FarisMC"), "FarisMC")
    out_dir = os.path.join(os.fspath(dest_dir), folder)
    os.makedirs(out_dir, exist_ok=True)
    written: list[str] = []
    for index, track in enumerate(audible_tracks(project), 1):
        tbuf = collect.get(f"track:{track.id}")
        if tbuf is None:
            tbuf = np.zeros((range_frames, 2), dtype=np.float32)
        fname = f"{project_name}_{index:02d}_{_safe_filename(track.name, 'track')}.wav"
        target = os.path.join(out_dir, fname)
        audio_io.write_wav(target, finalize(tbuf), sample_rate=sample_rate, bit_depth=bit_depth)
        written.append(target)
    if include_master:
        target = os.path.join(out_dir, f"{project_name}_Master.wav")
        audio_io.write_wav(target, master_audio, sample_rate=sample_rate, bit_depth=bit_depth)
        written.append(target)
    return written


# ---------------------------------------------------------------- MP3（外置编码器）
def mp3_encoder_available() -> str:
    """返回可用的外置 MP3 编码器路径（ffmpeg / lame），没有则返回空字符串。"""
    for name in ("ffmpeg", "lame"):
        found = shutil.which(name)
        if found:
            return found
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
) -> float:
    """通过外置编码器（ffmpeg / lame）导出 MP3，返回时长（秒）；不可用时抛出 RuntimeError。"""
    encoder = mp3_encoder_available()
    if not encoder:
        raise RuntimeError(t("未找到外置 MP3 编码器（请安装 ffmpeg 或 lame）"))
    _ensure_audio_files(project)
    s, e = _resolve_export_range(project, start_beat, end_beat, loop_only)
    audio, _frames = _render_export_audio(project, s, e, sample_rate=sample_rate)
    rate = int(max(64, min(320, int(bitrate_kbps))))
    out_path = os.fspath(path)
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
    return len(audio) / float(sample_rate)
