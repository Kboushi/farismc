"""实时音频引擎：播放预渲染缓冲 + 实时试听（sounddevice / CoreAudio）。"""
from __future__ import annotations

import logging
import os
import sys
import threading

import numpy as np

from . import synth
from .i18n import t
from .model import DRUM_INSTRUMENT, VOCAL_INSTRUMENTS

SAMPLE_RATE = synth.SAMPLE_RATE
BLOCK_SIZE = 512
RELEASE_SECONDS = 0.03
MAX_VOICES = 24
LIVE_HOLD_SECONDS = synth.LIVE_HOLD_SECONDS
MONITOR_RING_SIZE = 16384
MONITOR_INPUT_BLOCKSIZE = 128  # 监听时输入流用更小缓冲，降低延迟
MONITOR_DEFAULT_LATENCY_MS = 24
MONITOR_LATENCY_RANGE_MS = (8, 120)
MONITOR_LOW_WATER = 160
SOFT_KNEE = 0.85
SOFT_CEILING = 0.98


def soft_limit(audio: np.ndarray, knee: float = SOFT_KNEE, ceiling: float = SOFT_CEILING) -> np.ndarray:
    """把超过 knee 的峰值用 tanh 平滑压到 ceiling 以内，避免硬削波爆音。"""
    arr = np.asarray(audio, dtype=np.float32)
    if arr.size == 0:
        return arr
    mag = np.abs(arr)
    if float(np.max(mag)) <= knee:
        return arr
    out = arr.copy()
    span = float(ceiling - knee)
    over = mag > knee
    out[over] = np.sign(arr[over]) * (knee + span * np.tanh((mag[over] - knee) / span))
    return out


def list_input_devices() -> list[dict]:
    """可用的音频输入设备列表（无音频后端时返回空列表）。"""
    try:
        import sounddevice as sd
    except Exception:
        return []
    try:
        devices = sd.query_devices()
        default_in = None
        try:
            default_in = sd.default.device[0]
        except Exception:
            default_in = None
        result: list[dict] = []
        for index, dev in enumerate(devices):
            try:
                max_in = int(dev.get("max_input_channels", 0))
            except Exception:
                max_in = 0
            if max_in <= 0:
                continue
            result.append(
                {
                    "index": index,
                    "name": str(dev.get("name", f"Input {index}")),
                    "max_channels": max_in,
                    "default_samplerate": float(dev.get("default_samplerate", 44100.0) or 44100.0),
                    "default": index == default_in,
                }
            )
        result.sort(key=lambda d: (not d["default"], d["index"]))
        return result
    except Exception:
        return []


class _Voice:
    __slots__ = ("id", "buf", "pos", "gain_l", "gain_r", "release_total", "release_left")

    def __init__(self, vid: int, buf: np.ndarray, gain_l: float = 1.0, gain_r: float = 1.0) -> None:
        self.id = vid
        self.buf = buf
        self.pos = 0
        self.gain_l = gain_l
        self.gain_r = gain_r
        self.release_total = 0
        self.release_left = 0


class AudioEngine:
    """播放引擎。

    有音频设备时：sounddevice 回调线程从预渲染缓冲拷数据并叠加实时试听音。
    无音频设备（或测试时设置 FARISMC_DISABLE_AUDIO=1）时：仍维护逻辑播放状态，
    由界面定时器调用 advance() 推进播放位置，保证 UI 可用且可测试。
    """

    def __init__(self, enabled: bool = True) -> None:
        self._lock = threading.RLock()
        self._buffer = np.zeros((0, 2), dtype=np.float32)
        self._pos = 0
        self._playing = False
        self._loop_enabled = False
        self._loop_start = 0
        self._loop_end = 0
        self._master = 0.8
        self._voices: list[_Voice] = []
        self._next_id = 1
        self._preview_buffer = np.zeros((0, 2), dtype=np.float32)
        self._preview_pos = 0
        self._preview_playing = False
        self._play_on_preview_end = False
        self.last_peak = 0.0
        self._stream = None
        self.available = False
        self.error = ""
        # 录音状态
        self._rec_lock = threading.RLock()
        self._rec_stream = None
        self._recording = False
        self._rec_chunks: list[np.ndarray] = []
        self._rec_sr = SAMPLE_RATE
        self._rec_channels = 1
        self._rec_monitor = False
        self._rec_monitor_gain = 0.8
        self._rec_peak = 0.0
        self._rec_rms = 0.0
        self._rec_frames = 0
        self._rec_clip = 0
        self._rec_wait_playback = False
        self._rec_wave: list[float] = []
        self._monitor_ring = np.zeros(MONITOR_RING_SIZE, dtype=np.float32)
        self._monitor_w = 0
        self._monitor_r = 0
        self._monitor_avail = 0
        self._monitor_target = int(round(SAMPLE_RATE * MONITOR_DEFAULT_LATENCY_MS / 1000.0))
        self._monitor_tail = np.zeros(0, dtype=np.float32)
        self._monitor_phase = 0.0
        self._monitor_out_active = False
        self._disabled = False
        if enabled and os.environ.get("FARISMC_DISABLE_AUDIO") != "1":
            self._open_stream()
        else:
            self._disabled = os.environ.get("FARISMC_DISABLE_AUDIO") == "1"

    # ------------------------------------------------------------------ 设备
    def _open_stream(self) -> None:
        try:
            import sounddevice as sd

            stream = sd.OutputStream(
                samplerate=SAMPLE_RATE,
                channels=2,
                dtype="float32",
                blocksize=BLOCK_SIZE,
                callback=self._callback,
            )
            stream.start()
            self._stream = stream
            self.available = True
            # 音频回调是 Python 线程，缩短 GIL 切换间隔可减少界面重绘导致的回调迟到/欠载
            if sys.getswitchinterval() > 0.001:
                sys.setswitchinterval(0.001)
        except Exception as exc:  # 无输出设备 / PortAudio 初始化失败等
            self.error = str(exc)
            self.available = False
            self._stream = None
            logging.getLogger(__name__).warning("音频输出不可用: %s", exc)

    def close(self) -> None:
        stream = self._stream
        self._stream = None
        self._playing = False
        self._stop_recording_stream()
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                logging.getLogger(__name__).warning("关闭音频流失败", exc_info=True)
        self.available = False
        with self._lock:
            self._voices.clear()
            self._preview_playing = False
            self._play_on_preview_end = False
            self._preview_pos = 0

    # ------------------------------------------------------------------ 录音
    @property
    def is_recording(self) -> bool:
        return self._recording

    def recording_levels(self) -> tuple[float, float]:
        """当前录音电平 (峰值, RMS)，0..1。"""
        with self._rec_lock:
            return float(self._rec_peak), float(self._rec_rms)

    def recording_waveform(self) -> np.ndarray:
        """本次录音的逐块峰值波形（每个音频块一个 0..1 峰值）。"""
        with self._rec_lock:
            return np.asarray(self._rec_wave, dtype=np.float32)

    def recording_clip_count(self) -> int:
        """本次录音中接近满幅（≥0.98）的采样数，用于提示输入过载。"""
        with self._rec_lock:
            return int(self._rec_clip)

    def start_recording(
        self,
        device: int | None = None,
        channels: int = 1,
        samplerate: int = SAMPLE_RATE,
        monitor: bool = False,
        monitor_gain: float = 0.6,
        wait_for_playback: bool = False,
        monitor_latency_ms: int = MONITOR_DEFAULT_LATENCY_MS,
    ) -> int:
        """开始录音（返回实际采样率）。设备不可用时抛出 RuntimeError。"""
        if self._disabled:
            raise RuntimeError(t("当前环境没有可用的音频设备，无法录音"))
        if self._recording:
            raise RuntimeError(t("已经在录音中"))
        try:
            import sounddevice as sd
        except Exception as exc:
            raise RuntimeError(t("当前环境没有可用的音频设备，无法录音")) from exc
        channels = 2 if int(channels) >= 2 else 1
        try:
            latency_ms = int(monitor_latency_ms)
        except (TypeError, ValueError):
            latency_ms = MONITOR_DEFAULT_LATENCY_MS
        lo_ms, hi_ms = MONITOR_LATENCY_RANGE_MS
        latency_ms = max(lo_ms, min(hi_ms, latency_ms))
        input_block = MONITOR_INPUT_BLOCKSIZE if monitor else BLOCK_SIZE

        def _open(sr: int):
            return sd.InputStream(
                device=device,
                channels=channels,
                samplerate=int(sr),
                dtype="float32",
                blocksize=input_block,
                callback=self._input_callback,
            )

        stream = None
        last_exc: Exception | None = None
        candidates = [int(samplerate)]
        try:
            if device is not None:
                dev_info = sd.query_devices(device)
            else:
                dev_info = sd.query_devices(kind="input")
            dev_sr = int(round(float(dev_info.get("default_samplerate", samplerate))))
            if dev_sr not in candidates:
                candidates.append(dev_sr)
        except Exception as exc:
            last_exc = exc
        for sr in candidates:
            try:
                stream = _open(sr)
                stream.start()
                break
            except Exception as exc:
                last_exc = exc
                stream = None
        if stream is None:
            raise RuntimeError(t("无法打开录音设备：{error}", error=last_exc or "?"))
        with self._rec_lock:
            self._rec_stream = stream
            self._rec_sr = int(round(float(stream.samplerate)))
            self._rec_channels = channels
            self._rec_chunks = []
            self._rec_monitor = bool(monitor)
            self._rec_monitor_gain = max(0.0, min(2.0, float(monitor_gain)))
            self._rec_peak = 0.0
            self._rec_rms = 0.0
            self._rec_frames = 0
            self._rec_clip = 0
            self._rec_wait_playback = bool(wait_for_playback) and self.available
            self._rec_wave = []
            self._monitor_w = 0
            self._monitor_r = 0
            self._monitor_avail = 0
            self._monitor_target = max(256, int(round(SAMPLE_RATE * latency_ms / 1000.0)))
            self._monitor_tail = np.zeros(0, dtype=np.float32)
            self._monitor_phase = 0.0
            self._monitor_out_active = False
            self._recording = True
        return self._rec_sr

    def set_monitor(self, enabled: bool) -> None:
        with self._rec_lock:
            self._rec_monitor = bool(enabled)
            if not enabled:
                self._monitor_w = 0
                self._monitor_r = 0
                self._monitor_avail = 0
                self._monitor_out_active = False
            self._monitor_tail = np.zeros(0, dtype=np.float32)
            self._monitor_phase = 0.0

    def set_monitor_latency(self, latency_ms: int) -> int:
        """设置监听抖动缓冲目标时长（8–120 ms），返回实际生效的毫秒数。"""
        lo_ms, hi_ms = MONITOR_LATENCY_RANGE_MS
        try:
            ms = max(lo_ms, min(hi_ms, int(latency_ms)))
        except (TypeError, ValueError):
            ms = MONITOR_DEFAULT_LATENCY_MS
        with self._rec_lock:
            self._monitor_target = max(256, int(round(SAMPLE_RATE * ms / 1000.0)))
            if self._monitor_avail > self._monitor_target:
                excess = self._monitor_avail - self._monitor_target
                self._monitor_r = (self._monitor_r + excess) % MONITOR_RING_SIZE
                self._monitor_avail = self._monitor_target
        return ms

    def _stop_recording_stream(self) -> None:
        with self._rec_lock:
            stream = self._rec_stream
            self._rec_stream = None
            self._recording = False
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                logging.getLogger(__name__).warning("关闭录音流失败", exc_info=True)

    def stop_recording(self) -> tuple[np.ndarray, int]:
        """停止录音，返回 (音频数组 (frames, channels) float32, 采样率)。"""
        self._stop_recording_stream()
        with self._rec_lock:
            chunks = self._rec_chunks
            self._rec_chunks = []
            channels = self._rec_channels
            sr = self._rec_sr
            self._rec_peak = 0.0
            self._rec_rms = 0.0
            self._monitor_avail = 0
            self._monitor_tail = np.zeros(0, dtype=np.float32)
            self._monitor_phase = 0.0
            self._monitor_out_active = False
            self._rec_wait_playback = False
        if not chunks:
            return np.zeros((0, channels), dtype=np.float32), sr
        audio = np.concatenate(chunks, axis=0).astype(np.float32, copy=False)
        return audio, sr

    def _input_callback(self, indata, frames, time_info, status) -> None:
        try:
            data = np.array(indata[:frames], dtype=np.float32, copy=True)
        except Exception:
            return
        if data.ndim == 1:
            data = data[:, None]
        peak = float(np.max(np.abs(data))) if data.size else 0.0
        sq = float(np.mean(data.astype(np.float64) ** 2)) if data.size else 0.0
        rms = sq ** 0.5
        with self._rec_lock:
            if not self._recording:
                return
            if self._rec_wait_playback:
                return
            self._rec_chunks.append(data)
            self._rec_frames += len(data)
            if data.size and peak >= 0.98:
                self._rec_clip += int(np.count_nonzero(np.abs(data) >= 0.98))
            self._rec_peak = peak
            self._rec_wave.append(min(1.0, max(0.0, peak)))
            self._rec_rms = 0.65 * self._rec_rms + 0.35 * rms
            if self._rec_monitor:
                mono = data.mean(axis=1).astype(np.float32) * np.float32(self._rec_monitor_gain)
                mono = self._monitor_resample_locked(mono)
                n = len(mono)
                if n >= MONITOR_RING_SIZE:
                    mono = mono[-MONITOR_RING_SIZE:]
                    n = len(mono)
                if n > 0:
                    write = self._monitor_w
                    first = min(n, MONITOR_RING_SIZE - write)
                    self._monitor_ring[write:write + first] = mono[:first]
                    if n > first:
                        self._monitor_ring[: n - first] = mono[first:]
                    self._monitor_w = (write + n) % MONITOR_RING_SIZE
                    self._monitor_avail = min(MONITOR_RING_SIZE, self._monitor_avail + n)
                    excess = self._monitor_avail - self._monitor_target
                    if excess > 0:
                        # 有界抖动缓冲：只保留最新的目标长度，避免两路时钟漂移导致监听延迟越积越大
                        self._monitor_r = (self._monitor_r + excess) % MONITOR_RING_SIZE
                        self._monitor_avail = self._monitor_target

    def _monitor_resample_locked(self, mono: np.ndarray) -> np.ndarray:
        """把录音采样率的监听信号流式重采样到引擎输出采样率（调用方持有 _rec_lock）。"""
        if self._rec_sr == SAMPLE_RATE:
            return mono
        step = float(self._rec_sr) / float(SAMPLE_RATE)
        buf = np.concatenate([self._monitor_tail, mono]) if self._monitor_tail.size else mono
        if len(buf) < 2:
            self._monitor_tail = buf.copy()
            return np.zeros(0, dtype=np.float32)
        pos = float(self._monitor_phase)
        if pos >= len(buf) - 1:
            pos = float(len(buf) - 2)
        n_out = int((len(buf) - 1 - pos) / step) + 1
        if n_out <= 0:
            self._monitor_tail = buf[-1:].copy()
            self._monitor_phase = 0.0
            return np.zeros(0, dtype=np.float32)
        idx = pos + step * np.arange(n_out, dtype=np.float64)
        i0 = np.floor(idx).astype(np.int64)
        frac = (idx - i0).astype(np.float32)
        i0 = np.clip(i0, 0, len(buf) - 1)
        i1 = np.minimum(i0 + 1, len(buf) - 1)
        out = buf[i0] * (1.0 - frac) + buf[i1] * frac
        next_pos = pos + step * n_out
        keep = int(np.floor(next_pos))
        self._monitor_tail = buf[keep:].copy()
        self._monitor_phase = next_pos - keep
        return out.astype(np.float32, copy=False)

    # ------------------------------------------------------------------ 状态
    @property
    def is_playing(self) -> bool:
        return self._playing

    @property
    def position(self) -> int:
        return self._pos

    @property
    def buffer_length(self) -> int:
        return len(self._buffer)

    @property
    def loop_enabled(self) -> bool:
        return self._loop_enabled

    # ------------------------------------------------------------------ 播放控制
    def set_buffer(self, buffer: np.ndarray) -> None:
        """替换播放缓冲；播放/暂停中按比例保持当前播放位置。"""
        with self._lock:
            old_len = len(self._buffer)
            self._buffer = buffer
            new_len = len(buffer)
            if old_len > 0 and new_len > 0:
                frac = self._pos / old_len
                self._pos = int(round(frac * new_len))
            else:
                self._pos = 0
            self._pos = max(0, min(self._pos, new_len))

    def set_loop(self, start_frame: int, end_frame: int, enabled: bool) -> None:
        with self._lock:
            total = len(self._buffer)
            start = max(0, min(int(start_frame), total))
            end = max(0, min(int(end_frame), total))
            self._loop_start = start
            self._loop_end = end
            self._loop_enabled = bool(enabled) and end > start

    def set_master(self, volume: float) -> None:
        with self._lock:
            self._master = max(0.0, min(1.0, float(volume)))

    def set_position(self, frame: int) -> None:
        with self._lock:
            self._pos = max(0, min(int(frame), len(self._buffer)))

    def _start_playback_locked(self) -> None:
        total = len(self._buffer)
        if total == 0:
            return
        if self._loop_enabled and not (self._loop_start <= self._pos < self._loop_end):
            self._pos = self._loop_start
        elif self._pos >= total:
            self._pos = 0
        self._playing = True

    def play(self) -> None:
        with self._lock:
            self._start_playback_locked()

    def pause(self) -> None:
        with self._lock:
            self._playing = False
            self._play_on_preview_end = False

    def advance(self, frames: int) -> None:
        """逻辑推进播放位置（无音频设备时由界面定时器调用，也用于测试）。"""
        if frames <= 0:
            return
        with self._lock:
            if self._preview_playing:
                total_p = len(self._preview_buffer)
                if total_p == 0:
                    self._preview_playing = False
                else:
                    p = self._preview_pos + int(frames)
                    if p >= total_p:
                        p = total_p
                        self._preview_playing = False
                    self._preview_pos = p
            if self._play_on_preview_end and not self._preview_playing:
                self._play_on_preview_end = False
                with self._rec_lock:
                    self._rec_wait_playback = False
                self._start_playback_locked()
        with self._lock:
            if not self._playing:
                return
            total = len(self._buffer)
            if total == 0:
                self._playing = False
                return
            pos = self._pos + int(frames)
            if self._loop_enabled and 0 <= self._loop_start < self._loop_end <= total:
                ls, le = self._loop_start, self._loop_end
                length = le - ls
                if pos >= le:
                    pos = ls + (pos - ls) % length
            elif pos >= total:
                pos = total
                self._playing = False
            self._pos = pos

    # ------------------------------------------------------------------ 实时试听
    def note_on(self, instrument: str, pitch: int, velocity: int = 100) -> int:
        """虚拟钢琴按下琴键：返回 voice id（无音频设备时返回 0）。"""
        if not self.available:
            return 0
        if instrument == DRUM_INSTRUMENT:
            buf = synth.render_drum(pitch, velocity)
        else:
            buf = synth.render_melodic(instrument, pitch, LIVE_HOLD_SECONDS, velocity)
        if buf.size == 0:
            return 0
        with self._lock:
            if len(self._voices) >= MAX_VOICES:
                self._voices.pop(0)
            vid = self._next_id
            self._next_id += 1
            self._voices.append(_Voice(vid, buf))
        return vid

    def note_off(self, voice_id: int) -> None:
        if not voice_id:
            return
        with self._lock:
            for voice in self._voices:
                if voice.id == voice_id and voice.release_total == 0:
                    voice.release_total = max(1, int(RELEASE_SECONDS * SAMPLE_RATE))
                    voice.release_left = voice.release_total
                    break

    def play_once(self, instrument: str, pitch: int, velocity: int = 100, duration_s: float = 0.35,
                  lyric: str = "") -> None:
        """一次性试听（点音符、点鼓格、鼓垫等），不需要松开按键；lyric 为带歌词的人声音节。"""
        if not self.available:
            return
        if instrument == DRUM_INSTRUMENT:
            buf = synth.render_drum(pitch, velocity)
        elif instrument in VOCAL_INSTRUMENTS and lyric:
            buf = synth.render_vocal_lyric(pitch, max(0.03, duration_s), velocity, lyric, instrument)
        else:
            buf = synth.render_melodic(instrument, pitch, max(0.03, duration_s), velocity)
        if buf.size == 0:
            return
        with self._lock:
            if len(self._voices) >= MAX_VOICES:
                self._voices.pop(0)
            vid = self._next_id
            self._next_id += 1
            self._voices.append(_Voice(vid, buf))

    # ------------------------------------------------------------------ 素材试听
    @property
    def preview_playing(self) -> bool:
        return self._preview_playing

    @property
    def preview_position(self) -> int:
        return self._preview_pos

    def play_preview(self, buffer) -> bool:
        """播放素材库试听缓冲（独立于工程播放缓冲，不打断工程播放）。"""
        arr = np.asarray(buffer, dtype=np.float32)
        if arr.ndim == 1:
            arr = np.stack([arr, arr], axis=1)
        if arr.ndim != 2 or arr.shape[1] != 2 or arr.shape[0] == 0:
            return False
        arr = np.nan_to_num(np.ascontiguousarray(arr, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)
        with self._lock:
            self._preview_buffer = arr
            self._preview_pos = 0
            self._preview_playing = True
            self._play_on_preview_end = False
        return True

    def stop_preview(self) -> None:
        with self._lock:
            self._preview_playing = False
            self._play_on_preview_end = False
            self._preview_pos = 0

    def play_after_preview(self) -> bool:
        """安排在当前试听/预备拍缓冲播完的那一帧紧接着开始工程播放（采样级对齐）。"""
        with self._lock:
            if not self._available_for_schedule() or not self._preview_playing:
                return False
            self._play_on_preview_end = True
            return True

    def _available_for_schedule(self) -> bool:
        return bool(self.available and len(self._buffer) > 0)

    @property
    def playback_scheduled(self) -> bool:
        return self._play_on_preview_end

    def _fill_preview(self, out: np.ndarray) -> int:
        if not self._preview_playing:
            return 0
        total = len(self._preview_buffer)
        if total == 0:
            self._preview_playing = False
            return 0
        frames = len(out)
        pos = self._preview_pos
        filled = 0
        while filled < frames and pos < total:
            n = min(frames - filled, total - pos)
            out[filled:filled + n] += self._preview_buffer[pos:pos + n]
            pos += n
            filled += n
        self._preview_pos = pos
        if pos >= total:
            self._preview_playing = False
        return filled

    # ------------------------------------------------------------------ 音频回调
    def _callback(self, outdata, frames, time_info, status) -> None:
        out = np.zeros((frames, 2), dtype=np.float32)
        with self._lock:
            if self._playing and len(self._buffer):
                self._fill_playback(out)
                self._fill_preview(out)
                self._play_on_preview_end = False
            else:
                filled = self._fill_preview(out)
                if self._play_on_preview_end and not self._preview_playing:
                    self._play_on_preview_end = False
                    with self._rec_lock:
                        self._rec_wait_playback = False
                    self._start_playback_locked()
                    if self._playing and filled < frames:
                        self._fill_playback(out[filled:])
            self._mix_voices(out)
            out *= np.float32(self._master)
        self._mix_monitor(out)
        with self._lock:
            self.last_peak = float(np.max(np.abs(out))) if out.size else 0.0
        outdata[:] = out

    def _mix_monitor(self, out: np.ndarray) -> None:
        """把录音监听信号混入输出（带低水位抖动保护，限制监听延迟）。"""
        if not self._rec_monitor:
            return
        with self._rec_lock:
            if not self._rec_monitor or self._monitor_avail <= 0:
                return
            low_water = max(MONITOR_LOW_WATER, self._monitor_target // 2)
            if self._monitor_avail < low_water:
                self._monitor_out_active = False
                return
            n = min(len(out), self._monitor_avail)
            r = self._monitor_r
            first = min(n, MONITOR_RING_SIZE - r)
            seg = np.empty(n, dtype=np.float32)
            seg[:first] = self._monitor_ring[r:r + first]
            if n > first:
                seg[first:] = self._monitor_ring[: n - first]
            self._monitor_r = (r + n) % MONITOR_RING_SIZE
            self._monitor_avail -= n
            start = not self._monitor_out_active
            self._monitor_out_active = True
        if start and n > 0:
            ramp = min(n, 64)
            seg = seg.copy()
            seg[:ramp] *= np.linspace(0.0, 1.0, ramp, dtype=np.float32)
        out[:n, 0] += seg
        out[:n, 1] += seg
        out[:] = soft_limit(out)

    def _fill_playback(self, out: np.ndarray, offset: int = 0) -> None:
        if offset >= len(out):
            return
        target = out[offset:]
        frames = len(target)
        buf = self._buffer
        total = len(buf)
        pos = self._pos
        loop_on = self._loop_enabled and 0 <= self._loop_start < self._loop_end <= total
        filled = 0
        while filled < frames:
            if loop_on:
                if pos < self._loop_start or pos >= self._loop_end:
                    pos = self._loop_start
                n = min(frames - filled, self._loop_end - pos)
            else:
                if pos >= total:
                    self._playing = False
                    break
                n = min(frames - filled, total - pos)
            target[filled:filled + n] = buf[pos:pos + n]
            pos += n
            filled += n
            if loop_on and pos >= self._loop_end:
                pos = self._loop_start
            if not loop_on and pos >= total:
                self._playing = False
                break
        self._pos = pos

    def _mix_voices(self, out: np.ndarray) -> None:
        if not self._voices:
            return
        frames = len(out)
        alive: list[_Voice] = []
        for voice in self._voices:
            n = min(frames, len(voice.buf) - voice.pos)
            if n <= 0:
                continue
            seg = voice.buf[voice.pos:voice.pos + n]
            drop = False
            if voice.release_left > 0:
                m = min(n, voice.release_left)
                start = voice.release_left / voice.release_total
                ramp = (start - np.arange(m, dtype=np.float32) / voice.release_total).astype(np.float32)
                seg = seg[:m] * ramp
                voice.release_left -= m
                if voice.release_left <= 0:
                    drop = True
            out[:seg.size, 0] += seg * np.float32(voice.gain_l)
            out[:seg.size, 1] += seg * np.float32(voice.gain_r)
            voice.pos += n
            if not drop and voice.pos < len(voice.buf):
                alive.append(voice)
        self._voices = alive
