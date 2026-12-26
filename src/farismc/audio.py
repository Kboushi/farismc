"""实时音频引擎：播放预渲染缓冲 + 实时试听（sounddevice / CoreAudio）。"""
from __future__ import annotations

import logging
import os
import threading

import numpy as np

from . import synth
from .model import DRUM_INSTRUMENT, VOCAL_INSTRUMENTS

SAMPLE_RATE = synth.SAMPLE_RATE
BLOCK_SIZE = 512
RELEASE_SECONDS = 0.03
MAX_VOICES = 24
LIVE_HOLD_SECONDS = synth.LIVE_HOLD_SECONDS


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
        self.last_peak = 0.0
        self._stream = None
        self.available = False
        self.error = ""
        if enabled and os.environ.get("FARISMC_DISABLE_AUDIO") != "1":
            self._open_stream()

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
        except Exception as exc:  # 无输出设备 / PortAudio 初始化失败等
            self.error = str(exc)
            self.available = False
            self._stream = None
            logging.getLogger(__name__).warning("音频输出不可用: %s", exc)

    def close(self) -> None:
        stream = self._stream
        self._stream = None
        self._playing = False
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                logging.getLogger(__name__).warning("关闭音频流失败", exc_info=True)
        self.available = False
        with self._lock:
            self._voices.clear()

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

    def play(self) -> None:
        with self._lock:
            if len(self._buffer) == 0:
                return
            total = len(self._buffer)
            if self._loop_enabled and not (self._loop_start <= self._pos < self._loop_end):
                self._pos = self._loop_start
            elif self._pos >= total:
                self._pos = 0
            self._playing = True

    def pause(self) -> None:
        with self._lock:
            self._playing = False

    def advance(self, frames: int) -> None:
        """逻辑推进播放位置（无音频设备时由界面定时器调用，也用于测试）。"""
        if frames <= 0:
            return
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

    # ------------------------------------------------------------------ 音频回调
    def _callback(self, outdata, frames, time_info, status) -> None:
        out = np.zeros((frames, 2), dtype=np.float32)
        with self._lock:
            if self._playing and len(self._buffer):
                self._fill_playback(out)
            self._mix_voices(out)
            out *= np.float32(self._master)
            self.last_peak = float(np.max(np.abs(out))) if out.size else 0.0
        outdata[:] = out

    def _fill_playback(self, out: np.ndarray) -> None:
        frames = len(out)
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
            out[filled:filled + n] = buf[pos:pos + n]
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
