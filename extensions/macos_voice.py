"""FarisMC 外接扩展：macOS 系统语音人声（按音高演唱 / 说唱）。

这是一个独立于 FarisMC 核心的扩展包，不随核心安装：把本文件复制（或软链）到
    ~/Library/Application Support/FarisMC/extensions/
后重启 FarisMC，乐器下拉框里会出现「系统女声 Vocal」「系统男声 Vocal」。

原理：对每个带歌词音符调用系统自带的 `say` 合成该音节（日文假名自动选日语语音、英文选英语语音，
内嵌 [[pbas N]] 指令把音高设到音符音高），裁剪静音后用 WSOLA 时间伸缩对齐到音符时值；
再把念白音节按音符音高重合成“唱”：清辅音保留原声，浊音/元音用倒谱谱包络 + 谐波源按准确音高合成
（长音带轻微颤音）。结果做磁盘缓存。
适用：日文假名说唱、英文念白、中低音区旋律；高音长音的旋律唱段仍建议用内置「人声 Vocal」合唱采样。
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np

from farismc.extensions import Extension, ExtensionInstrument

log = logging.getLogger("farismc.ext.macos_voice")

KEY_FEMALE = "macos_voice_f"
KEY_MALE = "macos_voice_m"
SAMPLE_RATE = 44100
RELEASE_S = 0.05
_CACHE_VERSION = "v1"

# 每种 (语言, 性别) 的首选语音；按顺序取第一个本机已安装的
_VOICES: dict[tuple[str, str], list[str]] = {
    ("ja", "m"): [
        "Otoya", "Hattori",
        "Eddy (Japanese (Japan))", "Reed (Japanese (Japan))", "Rocko (Japanese (Japan))",
        "Grandpa (Japanese (Japan))",
    ],
    ("ja", "f"): [
        "Kyoko",
        "Flo (Japanese (Japan))", "Sandy (Japanese (Japan))", "Shelley (Japanese (Japan))",
        "Grandma (Japanese (Japan))",
    ],
    ("en", "m"): [
        "Daniel", "Alex",
        "Reed (English (US))", "Eddy (English (US))", "Grandpa (English (US))", "Rocko (English (US))",
    ],
    ("en", "f"): [
        "Samantha", "Karen", "Moira",
        "Flo (English (US))", "Sandy (English (US))", "Shelley (English (US))",
    ],
}

_VOICE_LINE = re.compile(r"^(?P<name>.+?)\s+(?P<locale>[a-z]{2}[_-][A-Za-z0-9]{2,3})\s+#")
_installed_voices: set[str] | None = None
_render_cache: dict[tuple, np.ndarray] = {}


def _available() -> bool:
    return sys.platform == "darwin" and shutil.which("say") is not None


def _installed() -> set[str]:
    global _installed_voices
    if _installed_voices is None:
        names: set[str] = set()
        try:
            out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, timeout=15).stdout
            for line in out.splitlines():
                m = _VOICE_LINE.match(line)
                if m:
                    names.add(m.group("name").strip())
        except Exception:  # noqa: BLE001
            log.warning("无法获取系统语音列表", exc_info=True)
        _installed_voices = names
    return _installed_voices


def _is_kana(ch: str) -> bool:
    code = ord(ch)
    return 0x3041 <= code <= 0x309F or 0x30A1 <= code <= 0x30F6 or ch == "ー"


def _has_kana(text: str) -> bool:
    return any(_is_kana(ch) for ch in text)


def _pick_voice(lang: str, gender: str) -> str | None:
    installed = _installed()
    for g in (gender, "f" if gender == "m" else "m"):
        for cand in _VOICES.get((lang, g), []):
            if cand in installed:
                return cand
    return None


def _voice_is_japanese(voice: str) -> bool:
    return voice in _VOICES[("ja", "m")] or voice in _VOICES[("ja", "f")]


def _cache_dir() -> Path:
    override = os.environ.get("FARISMC_VOICE_CACHE_DIR")
    if override:
        return Path(override).expanduser()
    return Path.home() / "Library" / "Caches" / "FarisMC" / "macos_voice"


def _read_wav(path: Path | str) -> np.ndarray | None:
    try:
        with wave.open(str(path), "rb") as wf:
            sr, ch, sw, n = wf.getframerate(), wf.getnchannels(), wf.getsampwidth(), wf.getnframes()
            if sw != 2 or n <= 0:
                return None
            data = np.frombuffer(wf.readframes(n), dtype="<i2").astype(np.float64) / 32768.0
    except (OSError, EOFError, wave.Error):
        return None
    if ch > 1:
        data = data.reshape(-1, ch).mean(axis=1)
    if sr != SAMPLE_RATE:
        if sr <= 0:
            return None
        new_n = int(round(len(data) * SAMPLE_RATE / sr))
        data = np.interp(np.linspace(0, len(data) - 1, new_n), np.arange(len(data)), data)
    return data


def _try_write_cache(path: Path, data: np.ndarray) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        pcm = np.clip(data * 32767.0, -32768, 32767).astype("<i2")
        tmp = path.with_suffix(".tmp")
        with wave.open(str(tmp), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(SAMPLE_RATE)
            wf.writeframes(pcm.tobytes())
        os.replace(tmp, path)
    except OSError:
        pass


def _say_raw(voice: str, pbas: int, text: str, rate: int | None) -> np.ndarray | None:
    """调用系统 say 合成一段文本（带音高指令），返回 44.1kHz 单声道波形；结果写入磁盘缓存。"""
    tag = f"{_CACHE_VERSION}|{voice}|{pbas}|{rate}|{text}"
    cache_path = _cache_dir() / (hashlib.sha1(tag.encode("utf-8")).hexdigest() + ".wav")
    cached = _read_wav(cache_path)
    if cached is not None:
        return cached
    with tempfile.TemporaryDirectory(prefix="farismc_say_") as td:
        out = os.path.join(td, "out.wav")
        cmd = ["say", "-v", voice, "--file-format=WAVE", "--data-format=LEI16@44100", "-o", out]
        if rate is not None:
            cmd += ["-r", str(int(rate))]
        cmd.append(f"[[pbas {pbas}]]{text}")
        try:
            subprocess.run(cmd, capture_output=True, timeout=20, check=False)
        except (OSError, subprocess.SubprocessError):
            log.warning("say 调用失败: voice=%s text=%r", voice, text, exc_info=True)
            return None
        data = _read_wav(out)
    if data is None or data.size == 0:
        return None
    _try_write_cache(cache_path, data)
    return data


def _trim_silence(x: np.ndarray) -> np.ndarray:
    if x.size == 0:
        return x
    peak = float(np.max(np.abs(x)))
    if peak < 1e-4:
        return np.zeros(0, dtype=np.float64)
    above = np.where(np.abs(x) > max(0.006, peak * 0.02))[0]
    if above.size == 0:
        return np.zeros(0, dtype=np.float64)
    pre = int(0.012 * SAMPLE_RATE)
    post = int(0.015 * SAMPLE_RATE)
    a = max(0, int(above[0]) - pre)
    b = min(len(x), int(above[-1]) + post)
    y = x[a:b].astype(np.float64, copy=True)
    y -= float(np.mean(y))
    n_in = min(len(y) // 4, int(0.003 * SAMPLE_RATE))
    if n_in > 1:
        y[:n_in] *= np.linspace(0.0, 1.0, n_in)
    return y


def _wsola(x: np.ndarray, target_len: int) -> np.ndarray:
    """WSOLA 时间伸缩（保持音高）：把 x 拉长/压缩到 target_len 个采样。"""
    n = len(x)
    target_len = max(1, int(target_len))
    if n < 64:
        return np.zeros(target_len, dtype=np.float64)
    frame = min(int(0.028 * SAMPLE_RATE), max(256, (n // 2) & ~1))
    frame -= frame % 2
    if frame < 64:
        return np.zeros(target_len, dtype=np.float64)
    hop = frame // 2
    win = 0.5 - 0.5 * np.cos(2.0 * np.pi * (np.arange(frame) + 0.5) / frame)
    speed = target_len / float(n)
    ha = hop / speed
    delta = int(0.008 * SAMPLE_RATE)
    out = np.zeros(target_len + 2 * frame + hop, dtype=np.float64)
    prev_pos: int | None = None
    k = 0
    while k * hop < target_len + hop:
        ideal = int(round(k * ha))
        ideal = min(max(ideal, 0), max(0, n - frame))
        pos = ideal
        if prev_pos is not None:
            ta = prev_pos + hop
            tmpl = x[ta: ta + hop]
            if len(tmpl) == hop:
                lo = max(0, ideal - delta)
                hi = min(n - frame, ideal + delta)
                if hi > lo:
                    seg = x[lo: hi + hop]
                    corr = np.correlate(seg, tmpl, mode="valid")
                    pos = lo + int(np.argmax(corr))
        grain = x[pos: pos + frame]
        if len(grain) < frame:
            grain = np.pad(grain, (0, frame - len(grain)))
        out[k * hop: k * hop + frame] += grain * win
        prev_pos = pos
        k += 1
    return out[:target_len].copy()


def _fit_length(x: np.ndarray, target_len: int) -> np.ndarray:
    n = len(x)
    if n == 0:
        return np.zeros(target_len, dtype=np.float64)
    if target_len <= 0:
        return np.zeros(0, dtype=np.float64)
    ratio = target_len / float(n)
    if 0.95 <= ratio <= 1.05:
        if n >= target_len:
            return x[:target_len].copy()
        return np.pad(x, (0, target_len - n))
    return _wsola(x, target_len)


_SING_FFT = 2048
_SING_HOP = 441


def _analyze_frames(x: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """逐帧求倒谱平滑的谱包络、浊音度（自相关峰比）与帧 RMS。"""
    n_fft, hop = _SING_FFT, _SING_HOP
    pad = n_fft // 2
    xp = np.pad(x, (pad, pad + n_fft))
    n_frames = 1 + (len(xp) - n_fft) // hop
    win = np.hanning(n_fft)
    q = max(8, int(0.0013 * SAMPLE_RATE))
    lifter = np.zeros(n_fft)
    taper = 0.5 * (1.0 + np.cos(np.pi * np.arange(q + 1) / (q + 1)))
    lifter[: q + 1] = taper
    lifter[n_fft - q:] = taper[1:][::-1]
    envs = np.zeros((n_frames, n_fft // 2 + 1))
    voiced = np.zeros(n_frames)
    rms = np.zeros(n_frames)
    lo, hi = int(SAMPLE_RATE / 500), int(SAMPLE_RATE / 60)
    for i in range(n_frames):
        fr = xp[i * hop: i * hop + n_fft] * win
        rms[i] = float(np.sqrt(np.mean(fr ** 2)))
        spec = np.fft.rfft(fr)
        mag = np.abs(spec)
        cep = np.fft.irfft(np.log(np.maximum(mag, 1e-5)), n=n_fft)
        envs[i] = np.exp(np.fft.rfft(cep * lifter, n=n_fft).real)
        ac = np.fft.irfft(mag ** 2, n=n_fft)
        if ac[0] > 1e-9:
            voiced[i] = float(np.max(ac[lo:hi])) / float(ac[0])
    return envs, voiced, rms


def _sing(spoken: np.ndarray, f0: float) -> np.ndarray:
    """把念白的音节按音符音高重合成“唱”：清辅音保留原声，浊音/元音用谱包络 + 谐波源按 f0 合成。"""
    n = len(spoken)
    if n < 512:
        return spoken.copy()
    envs, voiced, rms = _analyze_frames(spoken)
    n_frames = len(rms)
    t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
    frame_t = np.arange(n_frames, dtype=np.float64) * _SING_HOP / SAMPLE_RATE
    dur = n / float(SAMPLE_RATE)
    if dur > 0.28:
        depth = np.clip((t - 0.10) / 0.15, 0.0, 1.0) * 0.22
        f_inst = f0 * 2.0 ** (depth * np.sin(2.0 * np.pi * 5.2 * t) / 12.0)
    else:
        f_inst = np.full(n, f0)
    phase = 2.0 * np.pi * np.cumsum(f_inst) / SAMPLE_RATE
    bin_hz = SAMPLE_RATE / _SING_FFT
    kmax = max(1, int(min(9000.0, SAMPLE_RATE / 2.0 - 500.0) / f0))
    ks = np.arange(1, kmax + 1)
    fbins = np.clip(np.round(ks * f0 / bin_hz).astype(int), 1, _SING_FFT // 2)
    phases = np.random.default_rng(1234).uniform(0.0, 2.0 * np.pi, kmax)
    rolloff = 1.0 / np.sqrt(ks)
    y = np.zeros(n, dtype=np.float64)
    for j in range(kmax):
        a = np.interp(t, frame_t, envs[:, fbins[j]] * rolloff[j])
        y += a * np.sin(ks[j] * phase + phases[j])
    y_rms = float(np.sqrt(np.mean(y ** 2)))
    sp_rms = float(np.sqrt(np.mean(spoken ** 2)))
    if y_rms > 1e-9 and sp_rms > 1e-9:
        y *= sp_rms / y_rms
    w_frames = np.clip((voiced - 0.25) / 0.25, 0.0, 1.0)
    w_frames = np.convolve(np.pad(w_frames, (2, 2), mode="edge"), np.ones(5) / 5.0, mode="valid")
    w = np.interp(t, frame_t, w_frames)
    return w * y + (1.0 - w) * spoken


def _render(instrument: str, gender: str, pitch: int, duration_s: float, velocity: int, lyric: str) -> np.ndarray | None:
    pitch = int(max(24, min(96, int(pitch))))
    velocity = int(max(1, min(127, int(velocity))))
    hold_s = max(0.03, float(duration_s))
    text = lyric.strip()
    if not text:
        lang = "ja"
    else:
        lang = "ja" if _has_kana(text) else "en"
    voice = _pick_voice(lang, gender)
    if voice is None:
        return None
    if not text:
        text = "あ" if _voice_is_japanese(voice) else "ah"
    key = (instrument, voice, pitch, round(hold_s, 4), velocity, text)
    cached = _render_cache.get(key)
    if cached is not None:
        return cached

    hold_n = max(1, int(round(hold_s * SAMPLE_RATE)))
    raw = _say_raw(voice, pitch, text, None)
    if raw is None:
        return None
    active = _trim_silence(raw)
    if active.size == 0:
        return None
    # 音符较长时用更慢语速重合成一次，减少过度拉伸
    if active.size * 2.2 < hold_n:
        slow = _say_raw(voice, pitch, text, 110)
        if slow is not None:
            slow_active = _trim_silence(slow)
            if slow_active.size > active.size:
                active = slow_active
    # 最多拉伸到自然时长的 2.4 倍，再长的音符保持余量静音
    fit_len = min(hold_n, int(active.size * 2.4))
    body = _fit_length(active, fit_len)
    # 按音符音高重合成“唱”（固定音高 + 轻微颤音），保留辅音的念白原声
    body = _sing(body, 440.0 * 2.0 ** ((pitch - 69) / 12.0))
    rms = float(np.sqrt(np.mean(body ** 2))) if body.size else 0.0
    if rms > 1e-6:
        vel_gain = 0.45 + 0.6 * (velocity / 100.0)
        gain = 0.22 / rms * vel_gain
        peak = float(np.max(np.abs(body)))
        if peak * gain > 0.93:
            gain = 0.93 / peak
        body *= gain
    n_rel = int(RELEASE_S * SAMPLE_RATE)
    out = np.zeros(hold_n + n_rel, dtype=np.float64)
    out[: body.size] = body
    fade_n = min(body.size, int(0.045 * SAMPLE_RATE))
    if fade_n > 1:
        out[body.size - fade_n: body.size] *= np.cos(np.linspace(0.0, np.pi * 0.5, fade_n)) ** 2
    result = out.astype(np.float32)
    if len(_render_cache) >= 512:
        _render_cache.clear()
    _render_cache[key] = result
    return result


def _render_female(pitch: int, duration_s: float, velocity: int, lyric: str) -> np.ndarray | None:
    return _render(KEY_FEMALE, "f", pitch, duration_s, velocity, lyric)


def _render_male(pitch: int, duration_s: float, velocity: int, lyric: str) -> np.ndarray | None:
    return _render(KEY_MALE, "m", pitch, duration_s, velocity, lyric)


def _clear_cache() -> None:
    _render_cache.clear()


extension = Extension(
    id="macos-voice",
    name="macOS 系统语音人声",
    version="0.2.0",
    description="用 macOS 内置语音合成日文假名 / 英文歌词（说唱、念白）",
    instruments=[
        ExtensionInstrument(key=KEY_FEMALE, label="系统女声 Vocal", vocal=True, render=_render_female),
        ExtensionInstrument(key=KEY_MALE, label="系统男声 Vocal", vocal=True, render=_render_male),
    ],
    available=_available,
    clear_cache=_clear_cache,
)
