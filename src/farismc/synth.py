"""内置合成器：61 种旋律音色（键盘 / 合成器 / 弦乐 / 木管 / 铜管 / 打击乐 / 民族乐器 / 人声）+ 24 种鼓音色。人声 Vocal 使用内置真人合唱元音采样
（epic-choir，源自 VocalSet，CC BY 4.0，见 assets/choir/ATTRIBUTION.txt）按歌词元音演唱，超出采样音域时退回程序合成；
男声 Vocal 为共振峰合成（声道更短、共振峰下移），适合男声演唱与说唱。歌词支持英文音节与日文假名（一拍一音）。"""
from __future__ import annotations

import wave as _wave_mod
from pathlib import Path

import numpy as np

from . import extensions as _extensions
from .model import lyric_is_background, lyric_text

SAMPLE_RATE = 44100
NYQUIST = SAMPLE_RATE / 2.0

# 实时弹奏时单个音最多渲染这么长（松开按键时再做快速淡出）
LIVE_HOLD_SECONDS = 4.0

# 乐器宏参数：(键, 最小值, 最大值, 默认值)。默认值保持内置音色原有渲染结果不变。
SYNTH_PARAM_SPECS: list[tuple[str, float, float, float]] = [
    ("attack", 0.0, 2.0, 0.0),
    ("decay", 0.0, 2.0, 0.0),
    ("sustain", 0.0, 1.0, 1.0),
    ("release", 0.0, 3.0, 0.0),
    ("cutoff", 200.0, 20000.0, 20000.0),
    ("resonance", 0.3, 12.0, 0.7),
    ("detune", 0.0, 50.0, 0.0),
    ("tone", -1.0, 1.0, 0.0),
    ("vibrato", 0.0, 50.0, 0.0),
    ("vibrato_rate", 3.0, 9.0, 5.5),
    ("mix", 0.0, 1.0, 1.0),
    ("natural", 0.0, 100.0, 0.0),
]
SYNTH_PARAM_DEFAULTS: dict[str, float] = {name: default for name, _lo, _hi, default in SYNTH_PARAM_SPECS}
SYNTH_PARAM_RANGES: dict[str, tuple[float, float]] = {name: (lo, hi) for name, lo, hi, _d in SYNTH_PARAM_SPECS}
SYNTH_PARAM_KEYS: tuple[str, ...] = tuple(SYNTH_PARAM_DEFAULTS)


def sanitize_synth_params(params: object) -> dict[str, float]:
    """只保留已知宏参数并钳位 / 四舍五入；与默认值相同的项被移除（空字典 = 原始音色）。"""
    if not isinstance(params, dict):
        return {}
    out: dict[str, float] = {}
    for key, value in params.items():
        if key not in SYNTH_PARAM_DEFAULTS:
            continue
        try:
            num = float(value)
        except (TypeError, ValueError):
            continue
        if num != num or num in (float("inf"), float("-inf")):
            continue
        lo, hi = SYNTH_PARAM_RANGES[key]
        num = round(_clamp(num, lo, hi), 4)
        if abs(num - SYNTH_PARAM_DEFAULTS[key]) > 1e-9:
            out[key] = num
    return out


def resolved_synth_params(params: object) -> dict[str, float]:
    merged = dict(SYNTH_PARAM_DEFAULTS)
    merged.update(sanitize_synth_params(params))
    return merged


def _params_cache_key(params: dict[str, float]) -> tuple:
    return tuple(sorted((k, round(float(v), 4)) for k, v in sanitize_synth_params(params).items()))


def _resample_cubic(wave: np.ndarray, positions: np.ndarray) -> np.ndarray:
    """Catmull-Rom 插值重采样，比线性插值更少高频衰减。"""
    arr = np.asarray(wave, dtype=np.float64)
    n = len(arr)
    if n <= 1:
        return arr.copy()
    pos = np.clip(np.asarray(positions, dtype=np.float64), 0.0, n - 1.0)
    i1 = np.floor(pos).astype(np.intp)
    f = pos - i1
    i0 = np.maximum(i1 - 1, 0)
    i2 = np.minimum(i1 + 1, n - 1)
    i3 = np.minimum(i1 + 2, n - 1)
    y0, y1, y2, y3 = arr[i0], arr[i1], arr[i2], arr[i3]
    c1 = 0.5 * (y2 - y0)
    c2 = y0 - 2.5 * y1 + 2.0 * y2 - 0.5 * y3
    c3 = 0.5 * (y3 - y0) + 1.5 * (y1 - y2)
    return ((c3 * f + c2) * f + c1) * f + y1


def _resample_linear(wave: np.ndarray, ratio: float) -> np.ndarray:
    n = len(wave)
    if n <= 1 or abs(ratio - 1.0) < 1e-9:
        return np.asarray(wave, dtype=np.float64).copy()
    idx = np.minimum(np.arange(n, dtype=np.float64) * ratio, n - 1.0)
    return _resample_cubic(wave, idx)


def _tilt_curve(freqs: np.ndarray, amount: float, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """对数频率轴上的倾斜增益：低频 10^-amount、高频 10^+amount（amount=0.3 约 ±6 dB）。"""
    nyq = max(40.0, float(sample_rate) * 0.5)
    x = np.log2(np.maximum(freqs, 20.0) / 20.0) / float(np.log2(nyq / 20.0))
    x = np.clip(x, 0.0, 1.0)
    return 10.0 ** (float(amount) * (2.0 * x - 1.0))


def _apply_tilt(wave: np.ndarray, amount: float, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """零相位频谱倾斜（正 amount 提亮高频并削弱低频，负 amount 变暖）。"""
    arr = np.asarray(wave, dtype=np.float64)
    n = len(arr)
    if n < 8 or abs(amount) < 1e-6:
        return arr
    freqs = np.fft.rfftfreq(n, 1.0 / float(sample_rate))
    return np.fft.irfft(np.fft.rfft(arr) * _tilt_curve(freqs, amount, sample_rate), n=n)


def apply_synth_params(wave: np.ndarray, params: object, *, hold_s: float | None = None,
                       release_s: float = 0.0, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """把宏参数作用到已渲染波形：Cutoff/Resonance 零相位低通、Tone 频谱倾斜、Vibrato 颤音（频率调制）、
    Detune 微失谐叠加、Mix 干湿混合、Attack/Decay/Sustain/Release 音量包络。
    参数为中性时返回原波形（不改结果）。"""
    clean = sanitize_synth_params(params)
    arr = np.asarray(wave, dtype=np.float64)
    if not clean or arr.size == 0:
        return arr
    resolved = dict(SYNTH_PARAM_DEFAULTS)
    resolved.update(clean)
    n = len(arr)
    dry = arr.copy()
    wet = arr.copy()
    vibrato = float(resolved["vibrato"])
    if vibrato > 1e-6 and n > 1:
        rate = max(0.5, float(resolved["vibrato_rate"]))
        t_arr = np.arange(n, dtype=np.float64) / float(sample_rate)
        # 颤音延迟进入并缓慢加深，避免起音瞬间就跑调
        ramp = np.clip((t_arr - 0.12) / 0.22, 0.0, 1.0)
        cents = vibrato * ramp * np.sin(2.0 * np.pi * rate * t_arr)
        ratio = 2.0 ** (cents / 1200.0)
        pos = np.empty(n, dtype=np.float64)
        pos[0] = 0.0
        np.cumsum(ratio[:-1], out=pos[1:])
        wet = _resample_cubic(wet, pos)
    cutoff = float(resolved["cutoff"])
    resonance = float(resolved["resonance"])
    tone = float(resolved["tone"])
    use_filter = cutoff < 19999.5 or abs(resonance - SYNTH_PARAM_DEFAULTS["resonance"]) > 1e-6
    use_tilt = abs(tone) > 1e-6
    if use_filter or use_tilt:
        freqs = np.fft.rfftfreq(n, 1.0 / float(sample_rate))
        mag = _tilt_curve(freqs, 0.3 * tone, sample_rate) if use_tilt else None
        if use_filter:
            q = max(0.3, resonance)
            w = freqs / max(50.0, cutoff)
            low = 1.0 / np.sqrt((1.0 - w * w) ** 2 + (w / q) ** 2)
            low = np.minimum(low, 3.5)
            mag = low if mag is None else mag * low
        wet = np.fft.irfft(np.fft.rfft(wet) * mag, n=n)
    detune = float(resolved["detune"])
    if detune > 1e-9:
        cents_ratio = 2.0 ** (detune / 1200.0)
        up = _resample_linear(wet, cents_ratio)
        down = _resample_linear(wet, 1.0 / cents_ratio)
        wet = 0.5 * wet + 0.25 * up + 0.25 * down
    mix = _clamp(float(resolved["mix"]), 0.0, 1.0)
    out = wet if abs(mix - 1.0) < 1e-9 else dry * (1.0 - mix) + wet * mix

    attack = float(resolved["attack"])
    decay = float(resolved["decay"])
    sustain = _clamp(float(resolved["sustain"]), 0.0, 1.0)
    release = float(resolved["release"])
    hold_n = int(round(max(0.0, hold_s if hold_s is not None else len(arr) / float(sample_rate)) * sample_rate))
    hold_n = max(0, min(n, hold_n))
    if attack > 0.0 or decay > 0.0 or sustain < 1.0 - 1e-9:
        env = np.ones(n, dtype=np.float64)
        attack_n = min(hold_n, int(round(attack * sample_rate))) if attack > 0 else 0
        if attack_n > 1:
            env[:attack_n] = np.linspace(0.0, 1.0, attack_n, endpoint=False)
        decay_n = min(max(0, hold_n - attack_n), int(round(decay * sample_rate))) if decay > 0 else 0
        if decay_n > 0 and sustain < 1.0 - 1e-9:
            env[attack_n:attack_n + decay_n] = np.linspace(1.0, sustain, decay_n, endpoint=False)
        if sustain < 1.0 - 1e-9:
            env[attack_n + decay_n:hold_n] = sustain
            if hold_n < n:
                env[hold_n:] = sustain
        out = out * env
    if release > 0.0:
        release_n = int(round(release * sample_rate))
        if hold_s is not None:
            if n > hold_n:
                tail_len = n - hold_n
                env = np.ones(n, dtype=np.float64)
                fade_n = min(tail_len, release_n)
                if fade_n > 0:
                    env[hold_n:hold_n + fade_n] = np.cos(np.linspace(0.0, np.pi * 0.5, fade_n, endpoint=True)) ** 2
                    env[hold_n + fade_n:] = 0.0
                out = out * env
            else:
                fade_n = min(n, max(1, release_n))
                env = np.ones(n, dtype=np.float64)
                env[n - fade_n:] = np.cos(np.linspace(0.0, np.pi * 0.5, fade_n, endpoint=True)) ** 2
                out = out * env
        else:
            fade_n = min(n, max(1, release_n))
            env = np.ones(n, dtype=np.float64)
            env[n - fade_n:] = np.cos(np.linspace(0.0, np.pi * 0.5, fade_n, endpoint=True)) ** 2
            out = out * env
    return out

_MELODIC_GAIN = {
    "epiano": 0.62,
    "lead": 0.42,
    "bass": 0.55,
    "pad": 0.34,
    "pluck": 0.48,
    "bell": 0.52,
    "organ": 0.5,
    "distlead": 0.62,
    "vocal": 1.9,
    "vocal_male": 1.3,
    "violin": 0.42,
    "viola": 0.44,
    "cello": 0.46,
    "contrabass": 0.5,
    "strings": 0.36,
    "pizzicato": 0.48,
    "harp": 0.5,
    "guitar": 0.54,
    "flute": 0.42,
    "piccolo": 0.34,
    "oboe": 0.38,
    "clarinet": 0.44,
    "bassoon": 0.44,
    "sax": 0.4,
    "trumpet": 0.36,
    "horn": 0.44,
    "trombone": 0.38,
    "tuba": 0.46,
    "piano": 0.56,
    "harpsichord": 0.42,
    "timpani": 0.55,
    "marimba": 0.5,
    "xylophone": 0.46,
    "glockenspiel": 0.44,
    "tubular_bells": 0.42,
    "clavinet": 0.42,
    "pipe_organ": 0.42,
    "accordion": 0.4,
    "celesta": 0.46,
    "supersaw": 0.38,
    "synth_brass": 0.42,
    "arp": 0.46,
    "choir_pad": 0.34,
    "bass_808": 0.62,
    "tremolo_strings": 0.36,
    "fiddle": 0.42,
    "recorder": 0.44,
    "ocarina": 0.48,
    "pan_flute": 0.44,
    "english_horn": 0.4,
    "flugelhorn": 0.42,
    "brass_section": 0.38,
    "vibraphone": 0.46,
    "steel_drum": 0.46,
    "music_box": 0.44,
    "kalimba": 0.48,
    "guzheng": 0.46,
    "pipa": 0.48,
    "sitar": 0.42,
    "erhu": 0.42,
    "dizi": 0.42,
    "duduk": 0.44,
}
_MELODIC_RELEASE = {
    "epiano": 0.35,
    "lead": 0.09,
    "bass": 0.06,
    "pad": 0.5,
    "pluck": 0.08,
    "bell": 0.25,
    "organ": 0.06,
    "distlead": 0.1,
    "vocal": 0.22,
    "vocal_male": 0.1,
    "violin": 0.14,
    "viola": 0.15,
    "cello": 0.18,
    "contrabass": 0.2,
    "strings": 0.4,
    "pizzicato": 0.06,
    "harp": 0.25,
    "guitar": 0.16,
    "flute": 0.09,
    "piccolo": 0.08,
    "oboe": 0.08,
    "clarinet": 0.08,
    "bassoon": 0.1,
    "sax": 0.1,
    "trumpet": 0.1,
    "horn": 0.16,
    "trombone": 0.12,
    "tuba": 0.15,
    "piano": 0.2,
    "harpsichord": 0.09,
    "timpani": 0.3,
    "marimba": 0.12,
    "xylophone": 0.08,
    "glockenspiel": 0.35,
    "tubular_bells": 0.5,
    "clavinet": 0.08,
    "pipe_organ": 0.25,
    "accordion": 0.12,
    "celesta": 0.32,
    "supersaw": 0.16,
    "synth_brass": 0.12,
    "arp": 0.08,
    "choir_pad": 0.6,
    "bass_808": 0.12,
    "tremolo_strings": 0.3,
    "fiddle": 0.1,
    "recorder": 0.06,
    "ocarina": 0.07,
    "pan_flute": 0.08,
    "english_horn": 0.09,
    "flugelhorn": 0.14,
    "brass_section": 0.14,
    "vibraphone": 0.4,
    "steel_drum": 0.25,
    "music_box": 0.35,
    "kalimba": 0.22,
    "guzheng": 0.3,
    "pipa": 0.12,
    "sitar": 0.25,
    "erhu": 0.13,
    "dizi": 0.08,
    "duduk": 0.14,
}


def midi_to_freq(midi: float) -> float:
    return 440.0 * 2.0 ** ((float(midi) - 69.0) / 12.0)


def _clamp(value: float, lo: float, hi: float) -> float:
    return lo if value < lo else hi if value > hi else value


def _vel_amp(velocity: int) -> float:
    return 0.15 + 0.85 * (_clamp(velocity, 1, 127) / 127.0)


def _additive(t: np.ndarray, freq: float, harmonics: int, rolloff: float = 1.0, phase: float = 0.0) -> np.ndarray:
    """带限锯齿波：sum sin(2πkft + p)/k^rolloff，避免高频混叠。"""
    out = np.zeros_like(t)
    for k in range(1, harmonics + 1):
        if freq * k >= NYQUIST - 200.0:
            break
        out += np.sin(2.0 * np.pi * freq * k * t + phase * k) / (k ** rolloff)
    return out


def _attack_env(n_hold: int, n_rel: int, attack_s: float, decay_s: float = 0.0, sustain: float = 1.0) -> np.ndarray:
    """线性起音 → 线性衰减到 sustain → 保持 → 线性释放。"""
    env = np.ones(n_hold + n_rel, dtype=np.float64)
    na = min(n_hold, int(attack_s * SAMPLE_RATE)) if attack_s > 0 else 0
    if na > 1:
        env[:na] = np.linspace(0.0, 1.0, na, endpoint=False)
    nd = min(n_hold - na, int(decay_s * SAMPLE_RATE)) if decay_s > 0 else 0
    if nd > 0:
        env[na:na + nd] = np.linspace(1.0, sustain, nd, endpoint=False)
        env[na + nd:n_hold] = sustain
    if n_rel > 0:
        level = env[n_hold - 1] if n_hold > 0 else sustain
        env[n_hold:] = level * np.linspace(1.0, 0.0, n_rel, endpoint=False)
    return env


# ---------------------------------------------------------------------------
# 旋律音色
# ---------------------------------------------------------------------------

def _epiano(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    n_hold = max(1, int(round(hold_s * SAMPLE_RATE)))
    n_rel = max(1, int(round(rel_s * SAMPLE_RATE)))
    t = np.arange(n_hold + n_rel) / SAMPLE_RATE
    w = 2.0 * np.pi * freq * t
    index = 1.5 * np.exp(-t / 0.12) + 0.12
    tone = np.sin(w + index * np.sin(2.0 * w)) + 0.22 * np.sin(4.0 * w) * np.exp(-t / 0.02)
    body = 0.55 + 0.45 * np.exp(-t / 0.9)
    return tone * body * _attack_env(n_hold, n_rel, 0.005)


def _lead(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    n_hold = max(1, int(round(hold_s * SAMPLE_RATE)))
    n_rel = max(1, int(round(rel_s * SAMPLE_RATE)))
    t = np.arange(n_hold + n_rel) / SAMPLE_RATE
    tone = (
        0.6 * _additive(t, freq, 12, 1.0)
        + 0.45 * _additive(t, freq * 1.006, 10, 1.0, phase=0.4)
        + 0.5 * np.sin(2.0 * np.pi * freq * t)
    )
    env = _attack_env(n_hold, n_rel, 0.008, decay_s=0.12, sustain=0.78)
    return tone * env * 0.5


def _bass(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    n_hold = max(1, int(round(hold_s * SAMPLE_RATE)))
    n_rel = max(1, int(round(rel_s * SAMPLE_RATE)))
    t = np.arange(n_hold + n_rel) / SAMPLE_RATE
    tone = 0.55 * _additive(t, freq, 8, 1.3) + 0.85 * np.sin(2.0 * np.pi * freq * t)
    env = _attack_env(n_hold, n_rel, 0.01, decay_s=0.18, sustain=0.82)
    return tone * env * 0.48


def _pad(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    n_hold = max(1, int(round(hold_s * SAMPLE_RATE)))
    n_rel = max(1, int(round(rel_s * SAMPLE_RATE)))
    t = np.arange(n_hold + n_rel) / SAMPLE_RATE
    tone = (
        0.45 * _additive(t, freq * 0.994, 8, 1.15)
        + 0.4 * _additive(t, freq, 8, 1.15)
        + 0.45 * _additive(t, freq * 1.006, 8, 1.15, phase=1.1)
    )
    env = _attack_env(n_hold, n_rel, 0.28)
    return tone * env * 0.3


def _pluck(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    n_hold = max(1, int(round(hold_s * SAMPLE_RATE)))
    n_rel = max(1, int(round(rel_s * SAMPLE_RATE)))
    t = np.arange(n_hold + n_rel) / SAMPLE_RATE
    tone = _additive(t, freq, 8, 1.5)
    decay = np.exp(-t / 0.22)
    return tone * decay * _attack_env(n_hold, n_rel, 0.003) * 0.55


def _bell(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    n_hold = max(1, int(round(hold_s * SAMPLE_RATE)))
    n_rel = max(1, int(round(rel_s * SAMPLE_RATE)))
    t = np.arange(n_hold + n_rel) / SAMPLE_RATE
    tone = np.zeros_like(t)
    for ratio, amp, tau in ((1.0, 1.0, 0.6), (2.76, 0.4, 0.32), (5.4, 0.2, 0.16), (8.93, 0.08, 0.08)):
        if freq * ratio < NYQUIST - 500.0:
            tone += amp * np.sin(2.0 * np.pi * freq * ratio * t) * np.exp(-t / tau)
    return tone * _attack_env(n_hold, n_rel, 0.002) * 0.62


def _organ(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    n_hold = max(1, int(round(hold_s * SAMPLE_RATE)))
    n_rel = max(1, int(round(rel_s * SAMPLE_RATE)))
    t = np.arange(n_hold + n_rel) / SAMPLE_RATE
    tone = np.zeros_like(t)
    # 拉杆风琴音栓：1' 之外的 8' 4' 2 2/3' 2' 1 3/5' 1' 谐波叠加
    for ratio, amp in ((0.5, 0.35), (1.0, 1.0), (1.5, 0.3), (2.0, 0.55), (3.0, 0.2), (4.0, 0.3), (6.0, 0.1)):
        if freq * ratio < NYQUIST - 300.0:
            tone += amp * np.sin(2.0 * np.pi * freq * ratio * t)
    tremolo = 1.0 + 0.06 * np.sin(2.0 * np.pi * 6.2 * t)
    env = _attack_env(n_hold, n_rel, 0.012)
    return tone * tremolo * env * 0.42


def _distlead(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    n_hold = max(1, int(round(hold_s * SAMPLE_RATE)))
    n_rel = max(1, int(round(rel_s * SAMPLE_RATE)))
    t = np.arange(n_hold + n_rel) / SAMPLE_RATE
    raw = (
        0.75 * _additive(t, freq, 14, 1.0)
        + 0.4 * _additive(t, freq * 1.007, 10, 1.0, phase=0.6)
        + 0.5 * np.sin(2.0 * np.pi * freq * t)
    )
    driven = np.tanh(3.5 * raw)
    env = _attack_env(n_hold, n_rel, 0.006, decay_s=0.15, sustain=0.8)
    return driven * env * 0.55


# 人声：元音"啊"的共振峰 (中心频率 Hz, 带宽 Hz, 相对幅度)
_VOCAL_FORMANTS = (
    (760.0, 90.0, 1.0),
    (1150.0, 110.0, 0.55),
    (2650.0, 170.0, 0.22),
    (3500.0, 230.0, 0.08),
)
_VOCAL_VIBRATO_HZ = 5.4
_VOCAL_VIBRATO_DEPTH = 0.012  # 音高摆动 ±1.2%（约 ±20 音分）
_VOCAL_MAX_HARMONICS = 96


def _vocal(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    """共振峰合成人声：谐波源经元音共振峰加权，带延迟颤音与轻微气声。"""
    n_hold = max(1, int(round(hold_s * SAMPLE_RATE)))
    n_rel = max(1, int(round(rel_s * SAMPLE_RATE)))
    n = n_hold + n_rel
    t = np.arange(n) / SAMPLE_RATE
    vibrato_ramp = np.clip((t - 0.14) / 0.28, 0.0, 1.0)
    vibrato = vibrato_ramp * np.sin(2.0 * np.pi * _VOCAL_VIBRATO_HZ * t)
    phase = 2.0 * np.pi * np.cumsum(freq * (1.0 + _VOCAL_VIBRATO_DEPTH * vibrato)) / SAMPLE_RATE
    tone = np.zeros(n, dtype=np.float64)
    k_max = min(_VOCAL_MAX_HARMONICS, int((NYQUIST - 400.0) / max(freq, 1.0)))
    for k in range(1, k_max + 1):
        f = freq * k
        weight = 0.0
        for fc, bw, amp in _VOCAL_FORMANTS:
            half = bw * 0.5
            weight += amp * (half * half) / ((f - fc) ** 2 + half * half)
        weight = (weight + 0.02) / (k ** 1.15)
        if weight < 1e-4:
            continue
        tone += weight * np.sin(k * phase)
    peak = float(np.max(np.abs(tone))) if tone.size else 0.0
    if peak > 0.0:
        tone /= peak
    breath = np.diff(np.random.default_rng(21).standard_normal(n), prepend=0.0)
    breath_peak = float(np.max(np.abs(breath))) or 1.0
    tone += breath / breath_peak * 0.05
    tremolo = 1.0 + 0.04 * vibrato_ramp * np.sin(2.0 * np.pi * _VOCAL_VIBRATO_HZ * t + 0.7)
    env = _attack_env(n_hold, n_rel, 0.06, decay_s=0.35, sustain=0.88)
    return tone * tremolo * env * 0.6


# ---------------------------------------------------------------------------
# 英文歌声合成：按音节（近似 ARPAbet 音素）逐个演唱
# ---------------------------------------------------------------------------

# 元音共振峰 (F1, F2, F3) Hz，美式英语近似值
_VOWEL_FORMANTS = {
    "IY": (280.0, 2250.0, 2950.0),
    "IH": (400.0, 1920.0, 2550.0),
    "EH": (550.0, 1780.0, 2480.0),
    "AE": (690.0, 1660.0, 2400.0),
    "AA": (720.0, 1100.0, 2550.0),
    "AO": (560.0, 860.0, 2450.0),
    "UH": (450.0, 1030.0, 2250.0),
    "UW": (320.0, 870.0, 2250.0),
    "AH": (620.0, 1200.0, 2450.0),
    "ER": (500.0, 1400.0, 1700.0),
}
# 双元音：起始元音 → 目标元音
_DIPHTHONGS = {
    "AY": ("AA", "IH"),
    "EY": ("EH", "IY"),
    "OW": ("AO", "UW"),
    "AW": ("AA", "UH"),
    "OY": ("AO", "IY"),
}
# 浊辅音（近音 / 鼻音 / 浊擦音）：(F1, F2, F3, 幅度)
_SONORANTS = {
    "R": (320.0, 1100.0, 1500.0, 0.7),
    "L": (380.0, 1300.0, 2700.0, 0.6),
    "W": (320.0, 650.0, 2200.0, 0.7),
    "Y": (280.0, 2250.0, 2950.0, 0.7),
    "M": (260.0, 1000.0, 2200.0, 0.4),
    "N": (260.0, 1500.0, 2600.0, 0.4),
    "NG": (260.0, 2000.0, 2700.0, 0.4),
    "DH": (300.0, 1400.0, 2500.0, 0.4),
    "V": (300.0, 1200.0, 2400.0, 0.32),
    "Z": (300.0, 1600.0, 2500.0, 0.32),
    "ZH": (300.0, 1800.0, 2500.0, 0.32),
}
# 清擦音 / 送气：((噪声低频, 高频), 时长 s, 峰值)
_FRICATIVES = {
    "S": ((4000.0, 9000.0), 0.075, 0.5),
    "SH": ((1800.0, 4500.0), 0.08, 0.5),
    "F": ((1200.0, 8000.0), 0.07, 0.28),
    "TH": ((3000.0, 8000.0), 0.07, 0.26),
    "HH": ((600.0, 2800.0), 0.055, 0.3),
}
# 浊擦音附带的摩擦噪声：((低频, 高频), 时长 s, 峰值)
_VOICED_FRIC_NOISE = {
    "Z": ((4000.0, 9000.0), 0.065, 0.22),
    "V": ((1200.0, 8000.0), 0.06, 0.15),
    "DH": ((3000.0, 8000.0), 0.06, 0.14),
    "ZH": ((1800.0, 4500.0), 0.065, 0.22),
}
# 塞音：(闭塞时长 s, 爆破噪声频带, 爆破时长 s, 峰值)
_STOPS = {
    "P": (0.045, (300.0, 1500.0), 0.012, 0.38),
    "T": (0.045, (2500.0, 7000.0), 0.014, 0.46),
    "K": (0.045, (1200.0, 3500.0), 0.016, 0.46),
    "B": (0.04, (300.0, 1500.0), 0.01, 0.28),
    "D": (0.04, (2500.0, 7000.0), 0.01, 0.32),
    "G": (0.04, (1200.0, 3500.0), 0.012, 0.32),
}
_VOWEL_SET = set(_VOWEL_FORMANTS) | set(_DIPHTHONGS)
_CONSONANT_SET = set(_SONORANTS) | set(_FRICATIVES) | set(_VOICED_FRIC_NOISE) | set(_STOPS)

# 常用英文音节（小写）→ 音素
_SYLLABLE_PHONEMES: dict[str, tuple[str, ...]] = {
    "a": ("AH",),
    "i": ("AY",),
    "the": ("DH", "AH"),
    "we": ("W", "IY"),
    "you": ("Y", "UW"),
    "you're": ("Y", "AO", "R"),
    "your": ("Y", "AO", "R"),
    "my": ("M", "AY"),
    "me": ("M", "IY"),
    "so": ("S", "OW"),
    "no": ("N", "OW"),
    "on": ("AA", "N"),
    "in": ("IH", "N"),
    "and": ("AE", "N", "D"),
    "rain": ("R", "EY", "N"),
    "coat": ("K", "OW", "T"),
    "shook": ("SH", "UH", "K"),
    "off": ("AO", "F"),
    "cold": ("K", "OW", "L", "D"),
    "laugh": ("L", "AE", "F"),
    "like": ("L", "AY", "K"),
    "sun": ("S", "AH", "N"),
    "light": ("L", "AY", "T"),
    "that": ("DH", "AE", "T"),
    "night": ("N", "AY", "T"),
    "nights": ("N", "AY", "T", "S"),
    "sum": ("S", "AH", "M"),
    "mer": ("M", "ER"),
    "talked": ("T", "AO", "K", "T"),
    "through": ("TH", "R", "UW"),
    "best": ("B", "EH", "S", "T"),
    "friend": ("F", "R", "EH", "N", "D"),
    "till": ("T", "IH", "L"),
    "end": ("EH", "N", "D"),
    "glass": ("G", "L", "AE", "S"),
    "but": ("B", "AH", "T"),
    "far": ("F", "AA", "R"),
    "way": ("W", "EY"),
    "more": ("M", "AO", "R"),
    "yes": ("Y", "EH", "S"),
    "ter": ("T", "ER"),
    "day": ("D", "EY"),
    "held": ("HH", "EH", "L", "D"),
    "close": ("K", "L", "OW", "S"),
    "world": ("W", "ER", "L", "D"),
    "went": ("W", "EH", "N", "T"),
    "still": ("S", "T", "IH", "L"),
    "said": ("S", "EH", "D"),
    "good": ("G", "UH", "D"),
    "bye": ("B", "AY"),
    "oh": ("OW",),
    "ooh": ("UW",),
    "yeah": ("Y", "EH"),
    "hey": ("HH", "EY"),
    "to": ("T", "UW"),
    "do": ("D", "UW"),
    "go": ("G", "OW"),
    "be": ("B", "IY"),
    "see": ("S", "IY"),
    "love": ("L", "AH", "V"),
    "one": ("W", "AH", "N"),
    "heart": ("HH", "AA", "R", "T"),
    "home": ("HH", "OW", "M"),
    "goodbye": ("G", "UH", "D", "B", "AY"),
    "don't": ("D", "OW", "N", "T"),
    "can't": ("K", "AE", "N", "T"),
    "i'm": ("AY", "M"),
    "it's": ("IH", "T", "S"),
    "forever": ("F", "ER", "EH", "V", "ER"),
}
# 拼读回退用的字母组合（长组合在前）
_GRAPHEME_PHONEMES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("igh", ("AY",)),
    ("tch", ("T", "SH")),
    ("dge", ("D", "ZH")),
    ("ch", ("T", "SH")),
    ("sh", ("SH",)),
    ("ph", ("F",)),
    ("th", ("TH",)),
    ("wh", ("W",)),
    ("ck", ("K",)),
    ("ng", ("NG",)),
    ("qu", ("K", "W")),
    ("ee", ("IY",)),
    ("ea", ("IY",)),
    ("oo", ("UW",)),
    ("ou", ("AW",)),
    ("ow", ("OW",)),
    ("oa", ("OW",)),
    ("ay", ("EY",)),
    ("ai", ("EY",)),
    ("aw", ("AO",)),
    ("oy", ("OY",)),
    ("oi", ("OY",)),
    ("ar", ("AA", "R")),
    ("or", ("AO", "R")),
    ("er", ("ER",)),
    ("ir", ("ER",)),
    ("ur", ("ER",)),
)
_LETTER_PHONEMES: dict[str, tuple[str, ...]] = {
    "a": ("AE",), "e": ("EH",), "i": ("IH",), "o": ("AA",), "u": ("AH",), "y": ("IY",),
    "b": ("B",), "c": ("K",), "d": ("D",), "f": ("F",), "g": ("G",), "h": ("HH",),
    "j": ("D", "ZH"), "k": ("K",), "l": ("L",), "m": ("M",), "n": ("N",), "p": ("P",),
    "q": ("K",), "r": ("R",), "s": ("S",), "t": ("T",), "v": ("V",), "w": ("W",),
    "x": ("K", "S",), "z": ("Z",),
}


def _spell_to_phonemes(word: str) -> list[str]:
    """未知单词的拼读回退：先匹配常见字母组合，再逐字母映射。"""
    text = word
    if len(text) > 2 and text.endswith("e") and text[-2] not in "aeiouy":
        text = text[:-1]
    out: list[str] = []
    i = 0
    while i < len(text):
        for graphemes, phonemes in _GRAPHEME_PHONEMES:
            if text.startswith(graphemes, i):
                out.extend(phonemes)
                i += len(graphemes)
                break
        else:
            ch = text[i]
            if ch == "y" and i == 0:
                out.append("Y")
            elif ch in _LETTER_PHONEMES:
                out.extend(_LETTER_PHONEMES[ch])
            i += 1
    return out


# 日文假名（平假名 / 片假名）→ 音素：一个假名（音拍）对应一个音符；片假名先转平假名再查表
_KANA_PHONEMES: dict[str, tuple[str, ...]] = {
    "あ": ("AA",), "い": ("IY",), "う": ("UW",), "え": ("EH",), "お": ("OW",),
    "か": ("K", "AA"), "き": ("K", "IY"), "く": ("K", "UW"), "け": ("K", "EH"), "こ": ("K", "OW"),
    "が": ("G", "AA"), "ぎ": ("G", "IY"), "ぐ": ("G", "UW"), "げ": ("G", "EH"), "ご": ("G", "OW"),
    "さ": ("S", "AA"), "し": ("SH", "IY"), "す": ("S", "UW"), "せ": ("S", "EH"), "そ": ("S", "OW"),
    "ざ": ("Z", "AA"), "じ": ("ZH", "IY"), "ず": ("Z", "UW"), "ぜ": ("Z", "EH"), "ぞ": ("Z", "OW"),
    "た": ("T", "AA"), "ち": ("T", "SH", "IY"), "つ": ("T", "S", "UW"), "て": ("T", "EH"), "と": ("T", "OW"),
    "だ": ("D", "AA"), "ぢ": ("D", "ZH", "IY"), "づ": ("D", "Z", "UW"), "で": ("D", "EH"), "ど": ("D", "OW"),
    "な": ("N", "AA"), "に": ("N", "IY"), "ぬ": ("N", "UW"), "ね": ("N", "EH"), "の": ("N", "OW"),
    "は": ("HH", "AA"), "ひ": ("HH", "IY"), "ふ": ("F", "UW"), "へ": ("HH", "EH"), "ほ": ("HH", "OW"),
    "ば": ("B", "AA"), "び": ("B", "IY"), "ぶ": ("B", "UW"), "べ": ("B", "EH"), "ぼ": ("B", "OW"),
    "ぱ": ("P", "AA"), "ぴ": ("P", "IY"), "ぷ": ("P", "UW"), "ぺ": ("P", "EH"), "ぽ": ("P", "OW"),
    "ま": ("M", "AA"), "み": ("M", "IY"), "む": ("M", "UW"), "め": ("M", "EH"), "も": ("M", "OW"),
    "や": ("Y", "AA"), "ゆ": ("Y", "UW"), "よ": ("Y", "OW"),
    "ら": ("R", "AA"), "り": ("R", "IY"), "る": ("R", "UW"), "れ": ("R", "EH"), "ろ": ("R", "OW"),
    "わ": ("W", "AA"), "ゐ": ("W", "IY"), "ゑ": ("W", "EH"), "を": ("OW",), "ゔ": ("V", "UW"),
    "ん": ("N", "AH"), "っ": ("T",), "ー": ("AA",),
    "きゃ": ("K", "Y", "AA"), "きゅ": ("K", "Y", "UW"), "きょ": ("K", "Y", "OW"),
    "ぎゃ": ("G", "Y", "AA"), "ぎゅ": ("G", "Y", "UW"), "ぎょ": ("G", "Y", "OW"),
    "しゃ": ("SH", "AA"), "しゅ": ("SH", "UW"), "しょ": ("SH", "OW"),
    "じゃ": ("D", "ZH", "AA"), "じゅ": ("D", "ZH", "UW"), "じょ": ("D", "ZH", "OW"),
    "ちゃ": ("T", "SH", "AA"), "ちゅ": ("T", "SH", "UW"), "ちょ": ("T", "SH", "OW"),
    "にゃ": ("N", "Y", "AA"), "にゅ": ("N", "Y", "UW"), "にょ": ("N", "Y", "OW"),
    "ひゃ": ("HH", "Y", "AA"), "ひゅ": ("HH", "Y", "UW"), "ひょ": ("HH", "Y", "OW"),
    "びゃ": ("B", "Y", "AA"), "びゅ": ("B", "Y", "UW"), "びょ": ("B", "Y", "OW"),
    "ぴゃ": ("P", "Y", "AA"), "ぴゅ": ("P", "Y", "UW"), "ぴょ": ("P", "Y", "OW"),
    "みゃ": ("M", "Y", "AA"), "みゅ": ("M", "Y", "UW"), "みょ": ("M", "Y", "OW"),
    "りゃ": ("R", "Y", "AA"), "りゅ": ("R", "Y", "UW"), "りょ": ("R", "Y", "OW"),
    "ふぁ": ("F", "AA"), "ふぃ": ("F", "IY"), "ふぇ": ("F", "EH"), "ふぉ": ("F", "OW"),
    "てぃ": ("T", "IY"), "でぃ": ("D", "IY"), "とぅ": ("T", "UW"), "どぅ": ("D", "UW"),
    "うぃ": ("W", "IY"), "うぇ": ("W", "EH"), "うぉ": ("W", "OW"), "ゔぁ": ("V", "AA"),
    "しぇ": ("SH", "EH"), "じぇ": ("D", "ZH", "EH"), "ちぇ": ("T", "SH", "EH"), "つぁ": ("T", "S", "AA"),
}
_KANA_PUNCT = "、。！？・…「」『』（）()\u3000"


def _kana_normalize(text: str) -> str:
    out: list[str] = []
    for ch in text:
        code = ord(ch)
        if 0x30A1 <= code <= 0x30F6:  # 片假名 → 平假名
            ch = chr(code - 0x60)
        out.append(ch)
    return "".join(out)


def _has_kana(text: str) -> bool:
    return any("\u3041" <= ch <= "\u309f" or ch == "ー" for ch in _kana_normalize(text))


def _kana_phonemes(key: str) -> list[str]:
    out: list[str] = []
    i = 0
    while i < len(key):
        pair = key[i:i + 2]
        if len(pair) == 2 and pair in _KANA_PHONEMES:
            out.extend(_KANA_PHONEMES[pair])
            i += 2
            continue
        single = _KANA_PHONEMES.get(key[i])
        if single is not None:
            out.extend(single)
        i += 1
    return out


def syllable_phonemes(text: str) -> tuple[str, ...]:
    """把歌词音节转成音素序列：英文（内置常用词表 + 拼读回退）或日文假名（一拍一音）；保证至少含一个元音。"""
    key = text.strip().lower().strip(".,!?;:\"'")
    if not key:
        return ()
    if _has_kana(key):
        raw = _kana_phonemes(_kana_normalize(key).strip(_KANA_PUNCT))
    else:
        raw = _SYLLABLE_PHONEMES.get(key)
        if raw is None:
            raw = _spell_to_phonemes(key)
    phonemes = [p for p in raw if p in _VOWEL_SET or p in _CONSONANT_SET]
    if not any(p in _VOWEL_SET for p in phonemes):
        phonemes.append("AH")
    return tuple(phonemes)


def _consonant_duration(p: str) -> float:
    if p in _SONORANTS:
        return 0.05
    if p in _FRICATIVES:
        return _FRICATIVES[p][1]
    if p in _VOICED_FRIC_NOISE:
        return _VOICED_FRIC_NOISE[p][1]
    if p in _STOPS:
        closure, _, burst, _ = _STOPS[p]
        return closure + burst
    return 0.0


def _band_noise(n: int, rng, lo: float, hi: float, peak: float, fade_s: float = 0.01) -> np.ndarray:
    """带通滤波的噪声段（FFT 掩膜，峰值归一，两端淡入淡出）。"""
    if n <= 0:
        return np.zeros(0, dtype=np.float64)
    spec = np.fft.rfft(rng.standard_normal(n))
    freqs = np.fft.rfftfreq(n, 1.0 / SAMPLE_RATE)
    edge = max((hi - lo) * 0.2, 1.0)
    spec *= np.clip((freqs - lo) / edge, 0.0, 1.0) * np.clip((hi - freqs) / edge, 0.0, 1.0)
    y = np.fft.irfft(spec, n)
    m = float(np.max(np.abs(y)))
    if m > 0.0:
        y *= peak / m
    nf = min(n // 2, int(fade_s * SAMPLE_RATE))
    if nf > 1:
        ramp = np.linspace(0.0, 1.0, nf)
        y[:nf] *= ramp
        y[-nf:] *= ramp[::-1]
    return y


_MALE_FORMANT_SCALE = 0.86  # 男声音道更短：共振峰整体下移约 14%
_MALE_VIBRATO_HZ = 5.0
_MALE_VIBRATO_DEPTH = 0.007
_MALE_TILT = 1.28  # 谐波衰减更快，音色更厚实


def _vocal_syllable(freq: float, hold_s: float, rel_s: float, phonemes: tuple[str, ...], *, male: bool = False) -> np.ndarray:
    """共振峰演唱一个音节：辅音占音头/音尾，元音居中；双元音在元音段内滑向目标元音。male=True 时用男声共振峰。"""
    fs = _MALE_FORMANT_SCALE if male else 1.0
    tilt = _MALE_TILT if male else 1.0
    vib_hz = _MALE_VIBRATO_HZ if male else _VOCAL_VIBRATO_HZ
    vib_depth = _MALE_VIBRATO_DEPTH if male else _VOCAL_VIBRATO_DEPTH
    n_hold = max(1, int(round(hold_s * SAMPLE_RATE)))
    n_rel = max(1, int(round(rel_s * SAMPLE_RATE)))
    n = n_hold + n_rel
    hold = n_hold / SAMPLE_RATE
    t = np.arange(n) / SAMPLE_RATE

    vowel_idx = next(i for i, p in enumerate(phonemes) if p in _VOWEL_SET)
    bases = [0.0 if p in _VOWEL_SET else _consonant_duration(p) for p in phonemes]
    c_total = sum(bases)
    max_c = hold * 0.62
    if c_total > max_c > 0.0:
        scale = max_c / c_total
        bases = [b * scale for b in bases]
        c_total = max_c
    vowel_dur = max(0.02, hold - c_total)
    segments: list[tuple[str, float, float]] = []
    cursor = 0.0
    for i, p in enumerate(phonemes):
        if i == vowel_idx:
            segments.append((p, cursor, cursor + vowel_dur))
            cursor += vowel_dur
        else:
            d = bases[i]
            segments.append((p, cursor, cursor + d))
            cursor += d

    # 共振峰关键帧：(时间, F1, F2, F3, 浊音幅度)
    keys: list[tuple[float, float, float, float, float]] = []
    last_formants = tuple(v * fs for v in _VOWEL_FORMANTS["AH"])
    for p, t0, t1 in segments:
        if t1 <= t0:
            continue
        mid = 0.5 * (t0 + t1)
        dur = t1 - t0
        if p in _VOWEL_FORMANTS:
            f1, f2, f3 = (v * fs for v in _VOWEL_FORMANTS[p])
            last_formants = (f1, f2, f3)
            # 共振峰在元音开始后约 0.09s 内滑到目标并保持，避免长音迟迟不到位
            keys.append((t0 + min(0.09, dur * 0.5), f1, f2, f3, 1.0))
        elif p in _DIPHTHONGS:
            fa = tuple(v * fs for v in _VOWEL_FORMANTS[_DIPHTHONGS[p][0]])
            fb = tuple(v * fs for v in _VOWEL_FORMANTS[_DIPHTHONGS[p][1]])
            last_formants = fb
            keys.append((t0 + dur * 0.25, *fa, 1.0))
            keys.append((t0 + dur * 0.8, *fb, 0.95))
        elif p in _SONORANTS:
            f1, f2, f3, amp = _SONORANTS[p]
            keys.append((mid, f1 * fs, f2 * fs, f3 * fs, amp))
        elif p in _STOPS:
            amp = 0.12 if p in ("B", "D", "G") else 0.0
            keys.append((mid, *last_formants, amp))
        else:
            keys.append((mid, *last_formants, 0.0))
    if not keys:
        return _vocal(freq, hold_s, rel_s)
    if phonemes[-1] not in _VOWEL_SET:
        keys.append((hold, *last_formants, 0.0))
    keys.sort(key=lambda k: k[0])
    kt = np.array([k[0] for k in keys])
    f1t = np.interp(t, kt, [k[1] for k in keys])
    f2t = np.interp(t, kt, [k[2] for k in keys])
    f3t = np.interp(t, kt, [k[3] for k in keys])
    ampt = np.interp(t, kt, [k[4] for k in keys])

    ramp_start = 0.22 if male else 0.14
    vibrato_ramp = np.clip((t - ramp_start) / 0.28, 0.0, 1.0)
    vibrato = vibrato_ramp * np.sin(2.0 * np.pi * vib_hz * t)
    phase = 2.0 * np.pi * np.cumsum(freq * (1.0 + vib_depth * vibrato)) / SAMPLE_RATE

    out = np.zeros(n, dtype=np.float64)
    k_max = min(_VOCAL_MAX_HARMONICS, int((NYQUIST - 400.0) / max(freq, 1.0)))
    k_max = min(k_max, max(1, int(4600.0 / max(freq, 1.0))))
    b1 = 45.0 * 45.0
    b2 = 55.0 * 55.0
    b3 = 90.0 * 90.0
    for k in range(1, k_max + 1):
        fk = freq * k
        weight = (
            b1 / ((fk - f1t) ** 2 + b1)
            + 0.7 * b2 / ((fk - f2t) ** 2 + b2)
            + 0.32 * b3 / ((fk - f3t) ** 2 + b3)
            + 0.015
        ) * ampt / (k ** tilt)
        out += weight * np.sin(k * phase)

    # 辅音噪声：清擦音 / 浊擦音摩擦 / 塞音爆破
    rng = np.random.default_rng(21)
    for p, t0, t1 in segments:
        if t1 <= t0:
            continue
        if p in _FRICATIVES:
            (lo, hi), _, peak = _FRICATIVES[p]
            i0 = max(0, int(round(t0 * SAMPLE_RATE)))
            i1 = min(n, int(round(t1 * SAMPLE_RATE)))
            out[i0:i1] += _band_noise(i1 - i0, rng, lo, hi, peak, fade_s=0.012)
        elif p in _VOICED_FRIC_NOISE:
            (lo, hi), _, peak = _VOICED_FRIC_NOISE[p]
            i0 = max(0, int(round(t0 * SAMPLE_RATE)))
            i1 = min(n, int(round(t1 * SAMPLE_RATE)))
            out[i0:i1] += _band_noise(i1 - i0, rng, lo, hi, peak, fade_s=0.012)
        elif p in _STOPS:
            closure, (lo, hi), burst, peak = _STOPS[p]
            if peak <= 0.0:
                continue
            b_len = max(0.004, min(burst, (t1 - t0) - closure))
            i0 = max(0, int(round((t1 - b_len) * SAMPLE_RATE)))
            i1 = min(n, int(round(t1 * SAMPLE_RATE)))
            m = i1 - i0
            if m <= 4:
                continue
            noise = _band_noise(m, rng, lo, hi, peak, fade_s=0.001)
            out[i0:i1] += noise * np.exp(-np.arange(m) / (0.004 * SAMPLE_RATE))

    out *= _attack_env(n_hold, n_rel, 0.015, decay_s=0.3, sustain=0.9)
    peak = float(np.max(np.abs(out))) if out.size else 0.0
    if peak > 0.0:
        out /= peak
    # 辅音与释放尾音会拉低平均响度：轻度软饱和补偿，让歌词人声与纯元音哼鸣响度接近
    rms = float(np.sqrt(np.mean(out * out))) if out.size else 0.0
    drive = min(2.8, max(1.0, 0.37 / max(rms, 1e-9)))
    if drive > 1.0:
        out = np.tanh(out * drive) / np.tanh(drive)
    return out * 0.6


def _vocal_male(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    """男声纯元音哼鸣（“啊”）；带歌词时由 render_vocal_lyric(..., "vocal_male") 按音节演唱。"""
    return _vocal_syllable(freq, hold_s, rel_s, ("AA",), male=True)


# ---------------------------------------------------------------------------
# 管弦乐与其他原声音色（全部加法/物理模态合成，返回峰值约 1 的波形）
# ---------------------------------------------------------------------------

def _norm_wave(x: np.ndarray, peak: float = 1.0) -> np.ndarray:
    m = float(np.max(np.abs(x))) if x.size else 0.0
    return x * (peak / m) if m > 0.0 else x


def _split_t(hold_s: float, rel_s: float) -> tuple[int, int, np.ndarray]:
    n_hold = max(1, int(round(hold_s * SAMPLE_RATE)))
    n_rel = max(1, int(round(rel_s * SAMPLE_RATE)))
    t = np.arange(n_hold + n_rel) / SAMPLE_RATE
    return n_hold, n_rel, t


def _formant_weight(f: float, formants: tuple[tuple[float, float, float], ...]) -> float:
    """共振峰加权：每个 (中心 Hz, 宽度 Hz, 增益) 在中心附近抬高谐波幅度。"""
    weight = 1.0
    for fc, width, gain in formants:
        weight += gain * float(np.exp(-((f - fc) / width) ** 2))
    return weight


def _bowed(
    freq: float,
    hold_s: float,
    rel_s: float,
    *,
    harmonics: int,
    rolloff: float,
    formants: tuple[tuple[float, float, float], ...] = (),
    attack_s: float,
    vib_hz: float = 0.0,
    vib_cents: float = 0.0,
    sustain: float = 1.0,
    decay_s: float = 0.0,
    detune_cents: float = 0.0,
    vib_delay_s: float = 0.13,
) -> np.ndarray:
    """弓弦/吹管类通用加法合成：带限谐波 + 共振峰加权 + 延迟颤音。"""
    n_hold, n_rel, t = _split_t(hold_s, rel_s)
    n = n_hold + n_rel
    f0 = freq * (2.0 ** (detune_cents / 1200.0))
    depth = 2.0 ** (vib_cents / 1200.0) - 1.0 if vib_cents > 0.0 else 0.0
    if depth:
        ramp = np.clip((t - vib_delay_s) / 0.28, 0.0, 1.0)
        vib = ramp * np.sin(2.0 * np.pi * vib_hz * t)
    else:
        vib = np.zeros(n, dtype=np.float64)
    phase = 2.0 * np.pi * np.cumsum(f0 * (1.0 + depth * vib)) / SAMPLE_RATE
    tone = np.zeros(n, dtype=np.float64)
    sin_cur = np.sin(phase)
    sin_prev = np.zeros(n, dtype=np.float64)
    two_cos = 2.0 * np.cos(phase)
    for k in range(1, harmonics + 1):
        fk = f0 * k
        if fk >= NYQUIST - 300.0:
            break
        amp = (1.0 / (k ** rolloff)) * (_formant_weight(fk, formants) if formants else 1.0)
        tone += amp * sin_cur
        nxt = two_cos * sin_cur - sin_prev
        sin_prev, sin_cur = sin_cur, nxt
    env = _attack_env(n_hold, n_rel, attack_s, decay_s=decay_s, sustain=sustain)
    return _norm_wave(tone * env)


def _wind(
    freq: float,
    hold_s: float,
    rel_s: float,
    *,
    harmonics: int,
    rolloff: float,
    formants: tuple[tuple[float, float, float], ...] = (),
    attack_s: float,
    vib_hz: float,
    vib_cents: float,
    breath: float = 0.0,
    sustain: float = 0.92,
    decay_s: float = 0.25,
) -> np.ndarray:
    """木管：在 _bowed 基础上叠加随包络起伏的气流噪声。"""
    wave = _bowed(
        freq, hold_s, rel_s, harmonics=harmonics, rolloff=rolloff, formants=formants,
        attack_s=attack_s, vib_hz=vib_hz, vib_cents=vib_cents, sustain=sustain, decay_s=decay_s,
    )
    if breath > 0.0:
        n_hold, n_rel, t = _split_t(hold_s, rel_s)
        noise = np.random.default_rng(23).standard_normal(n_hold + n_rel)
        air = np.diff(noise, prepend=0.0)
        env = _attack_env(n_hold, n_rel, attack_s, decay_s=decay_s, sustain=sustain)
        wave = _norm_wave(wave + breath * _norm_wave(air * env))
    return wave


def _brass(
    freq: float,
    hold_s: float,
    rel_s: float,
    *,
    harmonics: int,
    rolloff: float,
    formants: tuple[tuple[float, float, float], ...] = (),
    attack_s: float,
    drive: float,
    vib_hz: float = 5.2,
    vib_cents: float = 4.0,
    sustain: float = 0.88,
) -> np.ndarray:
    """铜管：带限谐波经随时间增强的 tanh 驱动，模拟越吹越亮的铜管质感。"""
    n_hold, n_rel, t = _split_t(hold_s, rel_s)
    n = n_hold + n_rel
    depth = 2.0 ** (vib_cents / 1200.0) - 1.0 if vib_cents > 0.0 else 0.0
    if depth:
        ramp = np.clip((t - 0.16) / 0.3, 0.0, 1.0)
        vib = ramp * np.sin(2.0 * np.pi * vib_hz * t)
    else:
        vib = np.zeros(n, dtype=np.float64)
    phase = 2.0 * np.pi * np.cumsum(freq * (1.0 + depth * vib)) / SAMPLE_RATE
    tone = np.zeros(n, dtype=np.float64)
    sin_cur = np.sin(phase)
    sin_prev = np.zeros(n, dtype=np.float64)
    two_cos = 2.0 * np.cos(phase)
    for k in range(1, harmonics + 1):
        fk = freq * k
        if fk >= NYQUIST - 300.0:
            break
        amp = (1.0 / (k ** rolloff)) * (_formant_weight(fk, formants) if formants else 1.0)
        tone += amp * sin_cur
        nxt = two_cos * sin_cur - sin_prev
        sin_prev, sin_cur = sin_cur, nxt
    tone = _norm_wave(tone)
    brightness = 0.75 + (drive - 0.75) * (1.0 - np.exp(-t / 0.07))
    driven = np.tanh(brightness * tone)
    env = _attack_env(n_hold, n_rel, attack_s, decay_s=0.2, sustain=sustain)
    return _norm_wave(driven * env)


def _pluck_string(
    freq: float,
    hold_s: float,
    rel_s: float,
    *,
    harmonics: int,
    rolloff: float,
    tau: float,
    attack_s: float,
    formants: tuple[tuple[float, float, float], ...] = (),
    click: float = 0.0,
    seed: int = 7,
    damping: float = 0.22,
) -> np.ndarray:
    """拨弦/击弦类：高次谐波衰减更快，整体按指数衰减。"""
    n_hold, n_rel, t = _split_t(hold_s, rel_s)
    n = n_hold + n_rel
    tone = np.zeros(n, dtype=np.float64)
    theta = (2.0 * np.pi * freq) * t
    sin_cur = np.sin(theta)
    sin_prev = np.zeros(n, dtype=np.float64)
    two_cos = 2.0 * np.cos(theta)
    decay = np.exp(-t / tau)
    decay_step = np.exp(-(damping / tau) * t)
    amp_prev = 1.0
    for k in range(1, harmonics + 1):
        fk = freq * k
        if fk >= NYQUIST - 300.0:
            break
        amp = (1.0 / (k ** rolloff)) * (_formant_weight(fk, formants) if formants else 1.0)
        decay *= amp / amp_prev
        amp_prev = amp
        tone += decay * sin_cur
        nxt = two_cos * sin_cur - sin_prev
        sin_prev, sin_cur = sin_cur, nxt
        decay *= decay_step
    if click > 0.0 and n > 8:
        noise = np.random.default_rng(seed).standard_normal(n)
        tone += click * _norm_wave(noise) * np.exp(-t / 0.003)
    env = _attack_env(n_hold, n_rel, attack_s)
    return _norm_wave(tone * env)


def _struck(
    freq: float,
    hold_s: float,
    rel_s: float,
    *,
    specs: tuple[tuple[float, float, float], ...],
    attack_s: float,
    noise: float = 0.0,
    seed: int = 8,
    noise_tau: float = 0.01,
) -> np.ndarray:
    """有音高的打击乐：若干（频率比, 幅度, 衰减时间常数）模态的叠加。"""
    n_hold, n_rel, t = _split_t(hold_s, rel_s)
    n = n_hold + n_rel
    tone = np.zeros(n, dtype=np.float64)
    for ratio, amp, tau in specs:
        fk = freq * ratio
        if fk >= NYQUIST - 300.0:
            continue
        tone += amp * np.sin(2.0 * np.pi * fk * t) * np.exp(-t / tau)
    if noise > 0.0:
        thump = np.random.default_rng(seed).standard_normal(n) * np.exp(-t / noise_tau)
        tone += noise * _norm_wave(thump)
    env = _attack_env(n_hold, n_rel, attack_s)
    return _norm_wave(tone * env)


# ---- 弦乐 ----

def _violin(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _bowed(
        freq, hold_s, rel_s, harmonics=24, rolloff=1.02,
        formants=((280.0, 130.0, 0.5), (520.0, 170.0, 0.4), (2600.0, 950.0, 0.5), (4300.0, 1300.0, 0.22)),
        attack_s=0.05, vib_hz=5.8, vib_cents=11.0, sustain=0.86, decay_s=0.22,
    )


def _viola(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _bowed(
        freq, hold_s, rel_s, harmonics=22, rolloff=1.12,
        formants=((220.0, 110.0, 0.5), (420.0, 160.0, 0.45), (1500.0, 520.0, 0.4), (3000.0, 850.0, 0.18)),
        attack_s=0.06, vib_hz=5.6, vib_cents=9.0, sustain=0.88, decay_s=0.25,
    )


def _cello(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _bowed(
        freq, hold_s, rel_s, harmonics=24, rolloff=1.1,
        formants=((140.0, 75.0, 0.55), (300.0, 120.0, 0.5), (850.0, 360.0, 0.42), (1800.0, 520.0, 0.18)),
        attack_s=0.065, vib_hz=5.4, vib_cents=9.0, sustain=0.88, decay_s=0.25,
    )


def _contrabass(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _bowed(
        freq, hold_s, rel_s, harmonics=22, rolloff=1.22,
        formants=((90.0, 55.0, 0.55), (220.0, 95.0, 0.5), (520.0, 210.0, 0.38), (1100.0, 360.0, 0.14)),
        attack_s=0.08, vib_hz=5.0, vib_cents=6.0, sustain=0.9, decay_s=0.3,
    )


def _strings(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    kw = dict(
        harmonics=16, rolloff=1.32,
        formants=((300.0, 180.0, 0.35), (700.0, 380.0, 0.3), (2200.0, 1200.0, 0.35)),
        attack_s=0.22, sustain=1.0,
    )
    tone = (
        _bowed(freq, hold_s, rel_s, detune_cents=-7.0, vib_hz=5.3, vib_cents=7.0, **kw)
        + _bowed(freq, hold_s, rel_s, vib_hz=5.7, vib_cents=8.0, **kw)
        + _bowed(freq, hold_s, rel_s, detune_cents=7.0, vib_hz=6.0, vib_cents=6.0, **kw)
    )
    return _norm_wave(tone)


def _pizzicato(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _pluck_string(
        freq, hold_s, rel_s, harmonics=16, rolloff=1.05, tau=0.16, attack_s=0.002,
        formants=((300.0, 140.0, 0.35), (900.0, 350.0, 0.3), (2400.0, 700.0, 0.2)),
        click=0.05, seed=31, damping=0.3,
    )


def _harp(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _pluck_string(
        freq, hold_s, rel_s, harmonics=16, rolloff=1.35, tau=0.6, attack_s=0.004,
        formants=((280.0, 140.0, 0.3), (900.0, 420.0, 0.25)),
        click=0.02, seed=32, damping=0.2,
    )


def _guitar(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _pluck_string(
        freq, hold_s, rel_s, harmonics=22, rolloff=1.22, tau=0.8, attack_s=0.003,
        formants=((95.0, 55.0, 0.35), (190.0, 85.0, 0.45), (420.0, 160.0, 0.3), (2300.0, 1100.0, 0.28), (4600.0, 1700.0, 0.1)),
        click=0.035, seed=71, damping=0.26,
    )


# ---- 木管 ----

def _flute(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _wind(
        freq, hold_s, rel_s, harmonics=6, rolloff=2.0,
        formants=((1200.0, 600.0, 0.12),), attack_s=0.05, vib_hz=5.0, vib_cents=5.0, breath=0.055,
    )


def _piccolo(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _wind(
        freq, hold_s, rel_s, harmonics=8, rolloff=1.75,
        formants=((2400.0, 900.0, 0.2),), attack_s=0.035, vib_hz=5.5, vib_cents=6.0, breath=0.045,
    )


def _oboe(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _wind(
        freq, hold_s, rel_s, harmonics=20, rolloff=0.82,
        formants=((950.0, 220.0, 0.9), (1400.0, 320.0, 0.55), (2900.0, 520.0, 0.3), (4200.0, 700.0, 0.12)),
        attack_s=0.03, vib_hz=5.3, vib_cents=6.0, breath=0.02,
    )


def _clarinet(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    n_hold, n_rel, t = _split_t(hold_s, rel_s)
    n = n_hold + n_rel
    depth = 2.0 ** (4.0 / 1200.0) - 1.0
    ramp = np.clip((t - 0.16) / 0.3, 0.0, 1.0)
    vib = ramp * np.sin(2.0 * np.pi * 5.0 * t)
    phase = 2.0 * np.pi * np.cumsum(freq * (1.0 + depth * vib)) / SAMPLE_RATE
    tone = np.zeros(n, dtype=np.float64)
    for k in range(1, 20):
        fk = freq * k
        if fk >= NYQUIST - 300.0:
            break
        amp = 1.0 / (k ** 1.05) if k % 2 == 1 else 0.12 / (k ** 1.5)
        tone += amp * np.sin(k * phase)
    env = _attack_env(n_hold, n_rel, 0.03, decay_s=0.25, sustain=0.9)
    return _norm_wave(tone * env)


def _bassoon(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _wind(
        freq, hold_s, rel_s, harmonics=22, rolloff=1.12,
        formants=((480.0, 140.0, 0.95), (1150.0, 260.0, 0.55), (2100.0, 420.0, 0.22)),
        attack_s=0.04, vib_hz=4.8, vib_cents=5.0, breath=0.02,
    )


def _sax(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _wind(
        freq, hold_s, rel_s, harmonics=20, rolloff=0.9,
        formants=((700.0, 200.0, 0.85), (1500.0, 360.0, 0.5), (2700.0, 520.0, 0.22)),
        attack_s=0.025, vib_hz=5.4, vib_cents=9.0, breath=0.015, sustain=0.9,
    )


# ---- 铜管 ----

def _trumpet(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _brass(
        freq, hold_s, rel_s, harmonics=18, rolloff=0.92,
        formants=((1200.0, 520.0, 0.35), (2400.0, 700.0, 0.15)),
        attack_s=0.035, drive=2.2, vib_hz=5.5, vib_cents=4.0, sustain=0.86,
    )


def _horn(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _brass(
        freq, hold_s, rel_s, harmonics=14, rolloff=1.35,
        formants=((430.0, 190.0, 0.65), (900.0, 320.0, 0.22)),
        attack_s=0.075, drive=1.15, vib_hz=4.9, vib_cents=3.0, sustain=0.9,
    )


def _trombone(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _brass(
        freq, hold_s, rel_s, harmonics=16, rolloff=1.0,
        formants=((520.0, 210.0, 0.75), (1150.0, 400.0, 0.3)),
        attack_s=0.045, drive=1.8, vib_hz=5.0, vib_cents=4.0, sustain=0.88,
    )


def _tuba(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _brass(
        freq, hold_s, rel_s, harmonics=14, rolloff=1.22,
        formants=((250.0, 110.0, 0.75), (560.0, 220.0, 0.35)),
        attack_s=0.06, drive=1.4, vib_hz=4.6, vib_cents=3.0, sustain=0.9,
    )


# ---- 键盘 ----

def _piano(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    n_hold, n_rel, t = _split_t(hold_s, rel_s)
    n = n_hold + n_rel
    tone = np.zeros(n, dtype=np.float64)
    stretch = 0.0004
    formants = ((220.0, 120.0, 0.35), (1800.0, 900.0, 0.25), (4200.0, 1500.0, 0.12))
    decay = np.exp(-t / 1.5)
    decay_step = np.exp(-t / 3.0)
    for k in range(1, 16):
        fk = freq * k * float(np.sqrt(1.0 + stretch * k * k))
        if fk >= NYQUIST - 300.0:
            break
        amp = (1.0 / (k ** 1.25)) * _formant_weight(fk, formants)
        tone += (amp * decay) * np.sin(2.0 * np.pi * fk * t)
        decay *= decay_step
    thump = np.random.default_rng(41).standard_normal(n) * np.exp(-t / 0.008)
    tone += 0.05 * _norm_wave(thump)
    env = _attack_env(n_hold, n_rel, 0.004)
    return _norm_wave(tone * env)


def _harpsichord(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _pluck_string(
        freq, hold_s, rel_s, harmonics=20, rolloff=0.88, tau=0.95, attack_s=0.0015,
        formants=((260.0, 120.0, 0.3), (1400.0, 700.0, 0.3), (3500.0, 1000.0, 0.2)),
        click=0.08, seed=42, damping=0.16,
    )


# ---- 有音高的打击乐 ----

def _timpani(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _struck(
        freq, hold_s, rel_s,
        specs=((1.0, 1.0, 0.55), (1.5, 0.5, 0.36), (1.98, 0.32, 0.26),
               (2.44, 0.2, 0.18), (2.9, 0.12, 0.12), (3.7, 0.08, 0.08)),
        attack_s=0.005, noise=0.12, seed=51, noise_tau=0.012,
    )


def _marimba(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _struck(
        freq, hold_s, rel_s,
        specs=((1.0, 1.0, 0.34), (3.98, 0.32, 0.07), (9.2, 0.12, 0.03)),
        attack_s=0.002, noise=0.06, seed=52, noise_tau=0.004,
    )


def _xylophone(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _struck(
        freq, hold_s, rel_s,
        specs=((1.0, 1.0, 0.18), (3.0, 0.42, 0.055), (6.0, 0.2, 0.025), (9.5, 0.08, 0.012)),
        attack_s=0.0015, noise=0.08, seed=53, noise_tau=0.003,
    )


def _glockenspiel(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _struck(
        freq, hold_s, rel_s,
        specs=((1.0, 1.0, 0.95), (2.76, 0.5, 0.5), (5.4, 0.28, 0.24), (8.93, 0.12, 0.11)),
        attack_s=0.001, noise=0.03, seed=54, noise_tau=0.002,
    )


def _tubular_bells(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _struck(
        freq, hold_s, rel_s,
        specs=((0.5, 0.55, 1.5), (1.0, 1.0, 1.1), (1.2, 0.55, 0.8), (1.5, 0.35, 0.55),
               (2.0, 0.5, 0.45), (2.5, 0.28, 0.32), (3.0, 0.22, 0.24), (4.0, 0.14, 0.16)),
        attack_s=0.0015, noise=0.06, seed=55, noise_tau=0.005,
    )


# ---- 新增：键盘 / 合成器 / 弦乐 / 木管 / 铜管 / 打击乐 / 民族乐器 ----

def _clavinet(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _pluck_string(
        freq, hold_s, rel_s, harmonics=20, rolloff=0.95, tau=0.45, attack_s=0.001,
        formants=((500.0, 250.0, 0.45), (1600.0, 700.0, 0.32), (3200.0, 1100.0, 0.2)),
        click=0.1, seed=62, damping=0.2,
    )


def _pipe_organ(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    n_hold, n_rel, t = _split_t(hold_s, rel_s)
    n = n_hold + n_rel
    tone = np.zeros(n, dtype=np.float64)
    # 主音管：16' 8' 4' 2 2/3' 2' 3 1/5' 4' 5 1/3' 6' 8' 混合音栓
    for ratio, amp in ((0.5, 0.5), (1.0, 1.0), (1.5, 0.28), (2.0, 0.6), (2.5, 0.15),
                       (3.0, 0.35), (4.0, 0.28), (5.0, 0.1), (6.0, 0.16), (8.0, 0.1)):
        fk = freq * ratio
        if fk < NYQUIST - 300.0:
            tone += amp * np.sin(2.0 * np.pi * fk * t)
    # 第二排略失谐音管形成合唱感
    for ratio, amp in ((0.5, 0.24), (1.0, 0.5), (2.0, 0.28), (3.0, 0.15), (4.0, 0.12)):
        fk = freq * 1.003 * ratio
        if fk < NYQUIST - 300.0:
            tone += amp * np.sin(2.0 * np.pi * fk * t + 0.6)
    noise = np.random.default_rng(71).standard_normal(n) * np.exp(-t / 0.03)
    tone += 0.05 * _norm_wave(noise)
    env = _attack_env(n_hold, n_rel, 0.09, decay_s=0.25, sustain=0.94)
    return _norm_wave(tone * env)


def _accordion(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    kw = dict(
        harmonics=18, rolloff=1.05,
        formants=((650.0, 260.0, 0.55), (1700.0, 480.0, 0.35), (3200.0, 900.0, 0.14)),
        attack_s=0.03, vib_hz=5.1, vib_cents=4.0, sustain=0.93, decay_s=0.18,
    )
    tone = (
        _bowed(freq * 0.9965, hold_s, rel_s, **kw)
        + _bowed(freq, hold_s, rel_s, **kw)
        + _bowed(freq * 1.0035, hold_s, rel_s, **kw)
    )
    return _norm_wave(tone)


def _celesta(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _struck(
        freq, hold_s, rel_s,
        specs=((1.0, 1.0, 0.9), (2.0, 0.25, 0.35), (3.0, 0.18, 0.2),
               (4.2, 0.3, 0.12), (6.3, 0.1, 0.06)),
        attack_s=0.002, noise=0.02, seed=61, noise_tau=0.002,
    )


def _supersaw(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    n_hold, n_rel, t = _split_t(hold_s, rel_s)
    tone = np.zeros_like(t)
    for i, cents in enumerate((-22.0, -11.0, 0.0, 11.0, 22.0)):
        f = freq * 2.0 ** (cents / 1200.0)
        if f < NYQUIST - 500.0:
            tone += (0.8 if cents == 0.0 else 0.55) * _additive(t, f, 11, 1.28, phase=i * 0.7)
    env = _attack_env(n_hold, n_rel, 0.008, decay_s=0.15, sustain=0.85)
    return _norm_wave(tone * env)


def _synth_brass(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    n_hold, n_rel, t = _split_t(hold_s, rel_s)
    n = n_hold + n_rel
    depth = 2.0 ** (5.0 / 1200.0) - 1.0
    ramp = np.clip((t - 0.14) / 0.3, 0.0, 1.0)
    vib = ramp * np.sin(2.0 * np.pi * 5.1 * t)
    phase = 2.0 * np.pi * np.cumsum(freq * (1.0 + depth * vib)) / SAMPLE_RATE
    raw = np.zeros(n, dtype=np.float64)
    for k in range(1, 15):
        fk = freq * k
        if fk >= NYQUIST - 300.0:
            break
        weight = _formant_weight(fk, ((900.0, 400.0, 0.6), (2000.0, 700.0, 0.3)))
        raw += (1.0 / (k ** 1.05)) * weight * np.sin(k * phase)
    brightness = 0.9 + 1.2 * (1.0 - np.exp(-t / 0.09))
    driven = np.tanh(brightness * _norm_wave(raw))
    env = _attack_env(n_hold, n_rel, 0.045, decay_s=0.22, sustain=0.86)
    return _norm_wave(driven * env)


def _arp(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    n_hold, n_rel, t = _split_t(hold_s, rel_s)
    raw = 0.7 * _additive(t, freq, 12, 1.3) + 0.45 * _additive(t, freq * 1.004, 8, 1.4, phase=0.5)
    decay = 0.85 * np.exp(-t / 0.11) + 0.15
    env = _attack_env(n_hold, n_rel, 0.002, decay_s=0.08, sustain=0.55)
    return _norm_wave(raw * decay * env)


def _choir_pad(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    kw = dict(
        harmonics=36, rolloff=1.1,
        formants=((620.0, 150.0, 1.0), (1080.0, 200.0, 0.55),
                  (2550.0, 360.0, 0.2), (3400.0, 500.0, 0.08)),
        attack_s=0.32, sustain=0.97, decay_s=0.2,
        vib_hz=5.0, vib_cents=6.0, vib_delay_s=0.25,
    )
    tone = (
        _bowed(freq * 0.995, hold_s, rel_s, **kw)
        + _bowed(freq, hold_s, rel_s, **kw)
        + _bowed(freq * 1.005, hold_s, rel_s, **kw)
    )
    return _norm_wave(tone)


def _bass_808(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    n_hold, n_rel, t = _split_t(hold_s, rel_s)
    bend = 2.0 ** (0.9 * np.exp(-t / 0.035) / 12.0)
    phase = 2.0 * np.pi * np.cumsum(freq * bend) / SAMPLE_RATE
    core = np.sin(phase) + 0.45 * np.sin(2.0 * phase) * np.exp(-t / 0.3)
    driven = np.tanh(1.5 * core) * 0.8
    env = _attack_env(n_hold, n_rel, 0.004, decay_s=0.25, sustain=0.86)
    return _norm_wave(driven * env * (0.75 + 0.25 * np.exp(-t / 0.6)))


def _tremolo_strings(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    n_hold, n_rel, t = _split_t(hold_s, rel_s)
    kw = dict(
        harmonics=20, rolloff=1.15,
        formants=((300.0, 160.0, 0.4), (750.0, 380.0, 0.35), (2400.0, 1000.0, 0.38)),
        attack_s=0.12, sustain=0.95, decay_s=0.2,
    )
    tone = (
        _bowed(freq * 0.997, hold_s, rel_s, vib_hz=5.6, vib_cents=5.0, **kw)
        + _bowed(freq, hold_s, rel_s, vib_hz=5.9, vib_cents=6.0, **kw)
        + _bowed(freq * 1.003, hold_s, rel_s, vib_hz=6.2, vib_cents=5.0, **kw)
    )
    trem = 1.0 + 0.32 * np.sin(2.0 * np.pi * 9.5 * t) * np.clip(t / 0.15, 0.0, 1.0)
    return _norm_wave(_norm_wave(tone) * trem)


def _fiddle(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _bowed(
        freq, hold_s, rel_s, harmonics=28, rolloff=0.95,
        formants=((350.0, 150.0, 0.5), (700.0, 220.0, 0.4), (2800.0, 1000.0, 0.5), (4500.0, 1300.0, 0.2)),
        attack_s=0.025, vib_hz=6.3, vib_cents=14.0, sustain=0.82, decay_s=0.2, vib_delay_s=0.08,
    )


def _recorder(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _wind(
        freq, hold_s, rel_s, harmonics=5, rolloff=2.2,
        formants=((900.0, 500.0, 0.15),), attack_s=0.025, vib_hz=4.6, vib_cents=3.0,
        breath=0.075, sustain=0.9, decay_s=0.2,
    )


def _ocarina(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _wind(
        freq, hold_s, rel_s, harmonics=4, rolloff=2.5,
        formants=((600.0, 300.0, 0.3), (1300.0, 500.0, 0.1)), attack_s=0.035,
        vib_hz=4.8, vib_cents=5.0, breath=0.11, sustain=0.88, decay_s=0.2,
    )


def _pan_flute(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _wind(
        freq, hold_s, rel_s, harmonics=6, rolloff=1.9,
        formants=((800.0, 500.0, 0.2),), attack_s=0.03, vib_hz=4.5, vib_cents=6.0,
        breath=0.17, sustain=0.85, decay_s=0.22,
    )


def _english_horn(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _wind(
        freq, hold_s, rel_s, harmonics=18, rolloff=0.95,
        formants=((560.0, 170.0, 0.9), (1000.0, 260.0, 0.55), (2500.0, 500.0, 0.25)),
        attack_s=0.035, vib_hz=5.0, vib_cents=5.0, breath=0.02, sustain=0.9, decay_s=0.22,
    )


def _flugelhorn(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _brass(
        freq, hold_s, rel_s, harmonics=12, rolloff=1.55,
        formants=((480.0, 220.0, 0.7), (1050.0, 360.0, 0.25)),
        attack_s=0.06, drive=1.25, vib_hz=4.9, vib_cents=3.0, sustain=0.9,
    )


def _brass_section(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    tone = (
        _brass(freq * 0.994, hold_s, rel_s, harmonics=16, rolloff=1.05,
               formants=((900.0, 420.0, 0.4), (2000.0, 700.0, 0.2)),
               attack_s=0.045, drive=1.7, vib_hz=5.1, vib_cents=3.0, sustain=0.86)
        + _brass(freq, hold_s, rel_s, harmonics=18, rolloff=0.95,
                 formants=((1100.0, 480.0, 0.38), (2300.0, 700.0, 0.18)),
                 attack_s=0.035, drive=2.0, vib_hz=5.5, vib_cents=4.0, sustain=0.86)
        + _brass(freq * 1.006, hold_s, rel_s, harmonics=14, rolloff=1.25,
                 formants=((430.0, 190.0, 0.65), (900.0, 320.0, 0.22)),
                 attack_s=0.07, drive=1.2, vib_hz=4.9, vib_cents=3.0, sustain=0.88)
    )
    return _norm_wave(tone)


def _vibraphone(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    n_hold, n_rel, t = _split_t(hold_s, rel_s)
    wave = _struck(
        freq, hold_s, rel_s,
        specs=((1.0, 1.0, 1.0), (3.98, 0.32, 0.26), (9.6, 0.1, 0.06)),
        attack_s=0.002, noise=0.025, seed=63, noise_tau=0.002,
    )
    trem = 1.0 + 0.22 * np.sin(2.0 * np.pi * 5.5 * t)
    return _norm_wave(wave * trem)


def _steel_drum(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _struck(
        freq, hold_s, rel_s,
        specs=((1.0, 1.0, 0.5), (2.0, 0.55, 0.3), (3.0, 0.22, 0.15), (4.1, 0.12, 0.08)),
        attack_s=0.0015, noise=0.05, seed=64, noise_tau=0.004,
    )


def _music_box(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _struck(
        freq, hold_s, rel_s,
        specs=((1.0, 0.85, 0.7), (2.0, 0.35, 0.3), (4.0, 0.5, 0.15),
               (6.0, 0.2, 0.08), (9.0, 0.1, 0.04)),
        attack_s=0.001, noise=0.04, seed=65, noise_tau=0.002,
    )


def _kalimba(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _struck(
        freq, hold_s, rel_s,
        specs=((1.0, 1.0, 0.5), (2.0, 0.15, 0.2), (5.2, 0.35, 0.06), (8.5, 0.12, 0.03)),
        attack_s=0.001, noise=0.07, seed=66, noise_tau=0.003,
    )


def _guzheng(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _pluck_string(
        freq, hold_s, rel_s, harmonics=20, rolloff=1.15, tau=0.9, attack_s=0.002,
        formants=((320.0, 150.0, 0.4), (1100.0, 450.0, 0.3), (2800.0, 800.0, 0.2)),
        click=0.04, seed=67, damping=0.18,
    )


def _pipa(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _pluck_string(
        freq, hold_s, rel_s, harmonics=18, rolloff=1.05, tau=0.32, attack_s=0.0015,
        formants=((500.0, 220.0, 0.45), (1400.0, 500.0, 0.35), (3200.0, 900.0, 0.25)),
        click=0.08, seed=68, damping=0.24,
    )


def _sitar(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    wave = _pluck_string(
        freq, hold_s, rel_s, harmonics=26, rolloff=0.85, tau=1.1, attack_s=0.002,
        formants=((250.0, 90.0, 0.3), (800.0, 280.0, 0.6), (2500.0, 700.0, 0.45)),
        click=0.12, seed=69, damping=0.12,
    )
    return _norm_wave(np.tanh(2.2 * wave))


def _erhu(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _bowed(
        freq, hold_s, rel_s, harmonics=22, rolloff=1.05,
        formants=((320.0, 130.0, 0.55), (650.0, 200.0, 0.5), (1900.0, 650.0, 0.45), (3200.0, 900.0, 0.15)),
        attack_s=0.055, vib_hz=5.9, vib_cents=13.0, sustain=0.86, decay_s=0.2, vib_delay_s=0.1,
    )


def _dizi(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _wind(
        freq, hold_s, rel_s, harmonics=10, rolloff=1.35,
        formants=((1500.0, 700.0, 0.25), (3000.0, 1000.0, 0.15)),
        attack_s=0.025, vib_hz=5.6, vib_cents=7.0, breath=0.09, sustain=0.88, decay_s=0.2,
    )


def _duduk(freq: float, hold_s: float, rel_s: float) -> np.ndarray:
    return _wind(
        freq, hold_s, rel_s, harmonics=12, rolloff=1.5,
        formants=((450.0, 160.0, 0.85), (900.0, 280.0, 0.5), (2100.0, 500.0, 0.15)),
        attack_s=0.07, vib_hz=5.2, vib_cents=8.0, breath=0.12, sustain=0.88, decay_s=0.22,
    )


_BUILDERS = {
    "epiano": _epiano,
    "lead": _lead,
    "bass": _bass,
    "pad": _pad,
    "pluck": _pluck,
    "bell": _bell,
    "organ": _organ,
    "distlead": _distlead,
    "vocal": _vocal,
    "vocal_male": _vocal_male,
    "violin": _violin,
    "viola": _viola,
    "cello": _cello,
    "contrabass": _contrabass,
    "strings": _strings,
    "pizzicato": _pizzicato,
    "harp": _harp,
    "guitar": _guitar,
    "flute": _flute,
    "piccolo": _piccolo,
    "oboe": _oboe,
    "clarinet": _clarinet,
    "bassoon": _bassoon,
    "sax": _sax,
    "trumpet": _trumpet,
    "horn": _horn,
    "trombone": _trombone,
    "tuba": _tuba,
    "piano": _piano,
    "harpsichord": _harpsichord,
    "timpani": _timpani,
    "marimba": _marimba,
    "xylophone": _xylophone,
    "glockenspiel": _glockenspiel,
    "tubular_bells": _tubular_bells,
    "clavinet": _clavinet,
    "pipe_organ": _pipe_organ,
    "accordion": _accordion,
    "celesta": _celesta,
    "supersaw": _supersaw,
    "synth_brass": _synth_brass,
    "arp": _arp,
    "choir_pad": _choir_pad,
    "bass_808": _bass_808,
    "tremolo_strings": _tremolo_strings,
    "fiddle": _fiddle,
    "recorder": _recorder,
    "ocarina": _ocarina,
    "pan_flute": _pan_flute,
    "english_horn": _english_horn,
    "flugelhorn": _flugelhorn,
    "brass_section": _brass_section,
    "vibraphone": _vibraphone,
    "steel_drum": _steel_drum,
    "music_box": _music_box,
    "kalimba": _kalimba,
    "guzheng": _guzheng,
    "pipa": _pipa,
    "sitar": _sitar,
    "erhu": _erhu,
    "dizi": _dizi,
    "duduk": _duduk,
}

# ---------------------------------------------------------------------------
# 真人合唱元音采样（epic-choir / VocalSet，CC BY 4.0）— 人声 Vocal 优先用它
# ---------------------------------------------------------------------------

_CHOIR_DIR = Path(__file__).resolve().parent / "assets" / "choir"
_CHOIR_MAX_SHIFT = 3  # 离锚点采样最多移调 ±3 半音，再远就退回共振峰合成
_CHOIR_LOOP_S = 1.0  # 长音循环片段长度（秒）
_CHOIR_XFADE_S = 0.08  # 循环接缝交叉淡化（秒）
_CHOIR_LEGATO_FADE_S = 0.035  # 连音音符之间交叉淡化长度（秒）
_PHONEME_TO_CHOIR = {
    "AA": "ah", "AH": "ah", "AE": "ah", "AW": "ah", "AY": "ah",
    "EH": "eh", "EY": "eh", "ER": "eh",
    "IY": "ee", "IH": "ee",
    "AO": "oh", "OW": "oh", "OY": "oh",
    "UW": "oo", "UH": "oo",
}
_choir_index: dict[str, list[int]] | None = None
_choir_cache: dict[tuple[str, int], tuple[np.ndarray, int, int]] = {}


def _choir_index_paths() -> dict[str, list[int]]:
    global _choir_index
    if _choir_index is None:
        index: dict[str, list[int]] = {}
        if _CHOIR_DIR.is_dir():
            for vowel in ("ah", "eh", "ee", "oh", "oo"):
                for midi in range(128):
                    if (_CHOIR_DIR / f"{vowel}_{midi}.wav").is_file():
                        index.setdefault(vowel, []).append(midi)
        _choir_index = index
    return _choir_index


def choir_vowel(phonemes) -> str:
    """把歌词音素里的元音映射到 5 个合唱元音之一；没有元音（哼唱）时用 ah。"""
    for p in phonemes:
        v = _PHONEME_TO_CHOIR.get(p)
        if v is not None:
            return v
    return "ah"


def _choir_source_for(vowel: str, pitch: int) -> tuple[str, int] | None:
    index = _choir_index_paths()
    anchors = index.get(vowel) or []
    if not anchors:
        vowel = "ah"
        anchors = index.get("ah") or []
    if not anchors:
        return None
    anchor = min(anchors, key=lambda a: (abs(a - pitch), a))
    if abs(anchor - pitch) > _CHOIR_MAX_SHIFT:
        return None
    return vowel, anchor


def _load_choir_source(vowel: str, anchor: int) -> tuple[np.ndarray, int, int] | None:
    key = (vowel, anchor)
    cached = _choir_cache.get(key)
    if cached is not None:
        return cached
    try:
        with _wave_mod.open(str(_CHOIR_DIR / f"{vowel}_{anchor}.wav"), "rb") as wf:
            if wf.getframerate() != SAMPLE_RATE or wf.getsampwidth() != 2 or wf.getnchannels() != 1:
                return None
            data = np.frombuffer(wf.readframes(wf.getnframes()), dtype="<i2").astype(np.float32) / 32768.0
    except (OSError, _wave_mod.Error):
        return None
    n = len(data)
    if n < 64:
        return None
    loop_end = n
    loop_start = max(0, n - int(_CHOIR_LOOP_S * SAMPLE_RATE))
    xf = min(int(_CHOIR_XFADE_S * SAMPLE_RATE), loop_start)
    if xf > 0 and loop_end - loop_start > xf:
        ramp = (0.5 - 0.5 * np.cos(np.linspace(0.0, np.pi, xf, dtype=np.float32))).astype(np.float32)
        data = data.copy()
        data[loop_end - xf:loop_end] = (
            data[loop_end - xf:loop_end] * (1.0 - ramp) + data[loop_start - xf:loop_start] * ramp
        )
    padded = np.concatenate([data, data[loop_start:loop_start + 1]])  # 循环回绕处的插值终点
    out = (padded, loop_start, loop_end)
    _choir_cache[key] = out
    return out


def _choir_render(pitch: int, hold_s: float, rel_s: float, vowel: str, *,
                  legato_in: bool = False, legato_out: bool = False,
                  pos_offset_s: float = 0.0) -> np.ndarray | None:
    """用真人合唱采样唱一个元音：按音高移调重采样，长音用交叉淡化循环延长；无采样或超音域返回 None。
    连音（legato）：相邻音符用 pos_offset_s 接续采样位置，短交叉淡化代替重新起音/尾音释放。"""
    picked = _choir_source_for(vowel, pitch)
    if picked is None:
        return None
    vowel, anchor = picked
    source = _load_choir_source(vowel, anchor)
    if source is None:
        return None
    padded, loop_start, loop_end = source
    ratio = 2.0 ** ((pitch - anchor) / 12.0)
    n_hold = max(1, int(round(hold_s * SAMPLE_RATE)))
    n_rel = max(0, int(round(rel_s * SAMPLE_RATE)))
    n = n_hold + n_rel
    pos = (max(0.0, pos_offset_s) * SAMPLE_RATE + np.arange(n, dtype=np.float64)) * ratio
    loop_len = loop_end - loop_start
    if loop_len > 0:
        over = pos >= loop_end
        if over.any():
            pos = np.where(over, loop_start + np.mod(pos - loop_end, loop_len), pos)
    pos = np.minimum(pos, loop_end - 1e-4)
    i0 = pos.astype(np.int64)
    frac = (pos - i0).astype(np.float32)
    wave = padded[i0] * (1.0 - frac) + padded[i0 + 1] * frac
    if legato_in:
        n_in = min(n, int(_CHOIR_LEGATO_FADE_S * SAMPLE_RATE))
        if n_in > 0:
            ramp = 0.5 - 0.5 * np.cos(np.linspace(0.0, np.pi, n_in, dtype=np.float32))
            wave[:n_in] *= ramp
    else:
        n_in = min(n, int(0.003 * SAMPLE_RATE))
        if n_in > 0:
            wave[:n_in] *= np.linspace(0.0, 1.0, n_in, dtype=np.float32)
    if n_rel > 0:
        t = np.linspace(0.0, np.pi * 0.5, n_rel, dtype=np.float32)
        wave[n_hold:] *= np.cos(t) ** 2
    return wave


_MELODIC_CACHE_LIMIT = 512
_melodic_cache: dict[tuple, np.ndarray] = {}

# 自然变化（Natural）宏里会额外加随机起音噪声的拨弦 / 击弦类音色
_NATURAL_PLUCK_INSTRUMENTS: frozenset[str] = frozenset({
    "guzheng", "pipa", "sitar", "guitar", "harp", "pizzicato", "harpsichord", "pluck", "clavinet",
    "kalimba", "piano", "epiano", "bell", "marimba", "xylophone", "glockenspiel", "tubular_bells",
    "celesta", "music_box", "steel_drum", "vibraphone", "timpani",
})


def _apply_natural_variation(wave: np.ndarray, natural: float, seed: int, instrument: str) -> np.ndarray:
    """逐音自然变化：由 seed 确定性地生成微失谐、音量、明暗、余音长度，拨弦 / 击弦类再加起音噪声。
    natural 为 0–100 的百分比，幅度随它线性放大；0 时原样返回。"""
    amt = _clamp(float(natural) / 100.0, 0.0, 1.0)
    arr = np.asarray(wave, dtype=np.float64)
    if amt <= 1e-6 or arr.size == 0:
        return arr
    rng = np.random.default_rng(int(seed) & 0xFFFFFFFF)
    n = arr.size
    cents = float(rng.uniform(-1.0, 1.0)) * (0.6 + 2.4 * amt)
    if abs(cents) > 1e-3:
        arr = _resample_linear(arr, 2.0 ** (cents / 1200.0))
    arr = arr * (10.0 ** (float(rng.uniform(-1.0, 1.0)) * (0.8 + 2.2 * amt) / 20.0))
    arr = _apply_tilt(arr, float(rng.uniform(-1.0, 1.0)) * (0.03 + 0.12 * amt))
    sigma = float(rng.uniform(-1.0, 1.0)) * 0.25 * amt
    if n > 16 and abs(sigma) > 1e-6:
        t = np.arange(n, dtype=np.float64) / float(SAMPLE_RATE)
        arr = arr * np.exp(-sigma * t)
    if instrument in _NATURAL_PLUCK_INSTRUMENTS and n > 64:
        peak = float(np.max(np.abs(arr))) or 1.0
        amp = float(rng.uniform(0.0, 1.0)) * (0.02 + 0.07 * amt) * peak
        noise = _hp_noise(n, int(rng.integers(0, 1 << 30)), order=2)
        nz_peak = float(np.max(np.abs(noise))) or 1.0
        tau = 0.002 + 0.005 * float(rng.uniform(0.0, 1.0))
        t = np.arange(n, dtype=np.float64) / float(SAMPLE_RATE)
        arr = arr + amp * (noise / nz_peak) * np.exp(-t / tau)
    return arr


def render_melodic(instrument: str, pitch: int, duration_s: float, velocity: int,
                   params: dict | None = None, seed: int | None = None) -> np.ndarray:
    """渲染一个旋律音（含释放尾音），返回单声道 float32。外接扩展音色由扩展渲染，失败回退电钢琴。
    params 为可选乐器宏参数（Attack / Decay / Sustain / Release / Cutoff / Resonance / Detune /
    Tone / Vibrato / Vibrato Rate / Mix / Natural）；力度还会影响音色明暗（越响越亮、越轻越暖）。
    seed 配合 Natural 使用：同一音符（同一 seed）每次渲染结果一致，不同 seed 得到不同的微失谐、
    音量、明暗、余音长度与起音噪声。参数为空或全为默认值时走基础渲染与缓存。"""
    clean_all = sanitize_synth_params(params)
    natural = float(clean_all.get("natural", 0.0))
    clean_params = {k: v for k, v in clean_all.items() if k != "natural"}
    params_key = _params_cache_key(clean_params)
    if natural > 1e-6 and seed is not None:
        vkey = (instrument, int(pitch), round(max(0.03, float(duration_s)), 4), int(velocity),
                params_key, round(natural, 4), int(seed) & 0xFFFFFFFF)
        cached_v = _melodic_cache.get(vkey)
        if cached_v is not None:
            return cached_v
        base = render_melodic(instrument, pitch, duration_s, velocity, params=clean_params, seed=None)
        if base.size == 0:
            return base
        varied = _apply_natural_variation(np.asarray(base, dtype=np.float64), natural, int(seed), instrument)
        peak = float(np.max(np.abs(varied))) if varied.size else 0.0
        if peak > 0.98:
            varied *= 0.98 / peak
        out = np.asarray(varied, dtype=np.float32)
        if len(_melodic_cache) >= _MELODIC_CACHE_LIMIT:
            _melodic_cache.clear()
        _melodic_cache[vkey] = out
        return out
    if instrument not in _BUILDERS:
        key = ("ext", instrument, int(pitch), round(max(0.03, float(duration_s)), 4), int(velocity), params_key)
        cached = _melodic_cache.get(key)
        if cached is not None:
            return cached
        wave = _extensions.render_extension(instrument, pitch, duration_s, velocity, "")
        if wave is not None:
            if params_key:
                hold_s = max(0.03, float(duration_s))
                wave = np.asarray(wave, dtype=np.float64) * _vel_amp(int(velocity))
                shaped = apply_synth_params(wave, clean_params, hold_s=hold_s)
                peak = float(np.max(np.abs(shaped))) if shaped.size else 0.0
                if peak > 0.95:
                    shaped *= 0.95 / peak
                wave = np.asarray(shaped, dtype=np.float32)
            if len(_melodic_cache) >= _MELODIC_CACHE_LIMIT:
                _melodic_cache.clear()
            _melodic_cache[key] = wave
            return wave
        instrument = "epiano"
    pitch = int(_clamp(pitch, 0, 127))
    velocity = int(_clamp(velocity, 1, 127))
    hold_s = max(0.03, float(duration_s))
    if params_key:
        key = (instrument, pitch, round(hold_s, 4), velocity, params_key)
    else:
        key = (instrument, pitch, round(hold_s, 4), velocity)
    cached = _melodic_cache.get(key)
    if cached is not None:
        return cached
    freq = midi_to_freq(pitch)
    release_s = _MELODIC_RELEASE[instrument]
    render_hold = hold_s
    if params_key:
        resolved = resolved_synth_params(clean_params)
        if resolved["release"] > release_s:
            render_hold = hold_s + (resolved["release"] - release_s)
    wave = _choir_render(pitch, render_hold, release_s, "ah") if instrument == "vocal" else None
    if wave is None:
        wave = _BUILDERS[instrument](freq, render_hold, release_s)
    wave = np.asarray(wave, dtype=np.float64)
    vel_tilt = _clamp((velocity - 100) / 140.0, -0.16, 0.16)
    if abs(vel_tilt) > 1e-3:
        wave = _apply_tilt(wave, vel_tilt)
    wave = wave * (_MELODIC_GAIN[instrument] * _vel_amp(velocity))
    if params_key:
        wave = apply_synth_params(wave, clean_params, hold_s=hold_s, release_s=release_s)
    peak = float(np.max(np.abs(wave))) if wave.size else 0.0
    if peak > 0.95:
        wave *= 0.95 / peak
    out = np.asarray(wave, dtype=np.float32)
    if len(_melodic_cache) >= _MELODIC_CACHE_LIMIT:
        _melodic_cache.clear()
    _melodic_cache[key] = out
    return out


_lyric_cache: dict[tuple, np.ndarray] = {}
# 背景人声（歌词用括号包住，如 (ooh)）的相对音量
BACKGROUND_VOCAL_GAIN = 0.5


def render_vocal_lyric(pitch: int, duration_s: float, velocity: int, lyric: str,
                       instrument: str = "vocal", *, legato_in: bool = False,
                       legato_out: bool = False, pos_offset_s: float = 0.0,
                       params: dict | None = None) -> np.ndarray:
    """渲染人声轨的一个带歌词音符（按音节演唱英文或日文假名），返回单声道 float32。
    instrument="vocal" 为女声合唱采样（回退共振峰合成），"vocal_male" 为男声共振峰合成；
    外接扩展人声音色交给扩展渲染，失败或未安装时回退内置人声。
    括号包住的歌词（如 (ooh)、(ah)）作为背景和声，去掉括号后按较低音量演唱。
    连音：legato_in / legato_out 表示与前/后一个同轨相接音符连唱（不重新起音、短交叉淡化），
    pos_offset_s 为相对乐句起点的秒数，用于接续合唱采样位置（仅内置女声合唱）。"""
    pitch = int(_clamp(pitch, 0, 127))
    velocity = int(_clamp(velocity, 1, 127))
    hold_s = max(0.03, float(duration_s))
    clean_params = sanitize_synth_params(params)
    params_key = _params_cache_key(clean_params)
    background = lyric_is_background(lyric)
    text = lyric_text(lyric)
    backing_gain = BACKGROUND_VOCAL_GAIN if background else 1.0
    ext_spec = _extensions.extension_instrument(instrument)
    if ext_spec is not None:
        if not ext_spec.vocal:
            return render_melodic(instrument, pitch, hold_s, velocity, params=clean_params)
        if not text:
            return render_melodic(instrument, pitch, hold_s, velocity, params=clean_params)
        key = ("lyric", instrument, pitch, round(hold_s, 4), velocity, text, background, params_key)
        cached = _lyric_cache.get(key)
        if cached is not None:
            return cached
        wave = _extensions.render_extension(instrument, pitch, hold_s, velocity, text)
        if wave is not None:
            if background:
                wave = np.asarray(wave, dtype=np.float32) * np.float32(backing_gain)
            if params_key:
                wave = apply_synth_params(wave, clean_params, hold_s=hold_s)
                peak = float(np.max(np.abs(wave))) if wave.size else 0.0
                if peak > 0.95:
                    wave *= 0.95 / peak
                wave = np.asarray(wave, dtype=np.float32)
            if len(_lyric_cache) >= _MELODIC_CACHE_LIMIT:
                _lyric_cache.clear()
            _lyric_cache[key] = wave
            return wave
    instrument = "vocal_male" if instrument == "vocal_male" else "vocal"
    phonemes = syllable_phonemes(text)
    if not phonemes:
        return render_melodic(instrument, pitch, hold_s, velocity, params=clean_params)
    key = ("lyric", instrument, pitch, round(hold_s, 4), velocity, phonemes, background,
           bool(legato_in), bool(legato_out), round(max(0.0, pos_offset_s), 3), params_key)
    cached = _lyric_cache.get(key)
    if cached is not None:
        return cached
    release_s = _MELODIC_RELEASE[instrument]
    legato = instrument == "vocal" and (legato_in or legato_out)
    if legato and legato_out:
        release_s = min(release_s, _CHOIR_LEGATO_FADE_S)
    wave = None
    if instrument == "vocal":
        wave = _choir_render(pitch, hold_s, release_s, choir_vowel(phonemes),
                             legato_in=legato and legato_in, legato_out=legato and legato_out,
                             pos_offset_s=pos_offset_s if legato else 0.0)
    if wave is None:
        wave = _vocal_syllable(midi_to_freq(pitch), hold_s, release_s, phonemes, male=(instrument == "vocal_male"))
    wave = np.asarray(wave, dtype=np.float64) * (_MELODIC_GAIN[instrument] * _vel_amp(velocity) * backing_gain)
    if params_key:
        wave = apply_synth_params(wave, clean_params, hold_s=hold_s, release_s=release_s)
    peak = float(np.max(np.abs(wave))) if wave.size else 0.0
    if peak > 0.95:
        wave *= 0.95 / peak
    out = np.asarray(wave, dtype=np.float32)
    if len(_lyric_cache) >= _MELODIC_CACHE_LIMIT:
        _lyric_cache.clear()
    _lyric_cache[key] = out
    return out


_phrase_cache: dict[tuple, np.ndarray] = {}
_PHRASE_CACHE_LIMIT = 128


def render_vocal_phrase(notes: list[object], instrument: str, *, params: dict | None = None) -> np.ndarray:
    """渲染整条人声乐句：把音符列表交给扩展音色的 phrase_render（乐句级合成），
    返回覆盖从乐句起点到最后一个音符结束（含释放尾音）的单声道 float32 波形；
    扩展未实现乐句渲染或失败时返回空数组，由渲染器回退逐音渲染。"""
    if not notes:
        return np.zeros(0, dtype=np.float32)
    clean_params = sanitize_synth_params(params)
    params_key = _params_cache_key(clean_params)
    background = lyric_is_background(getattr(notes[0], "lyric", ""))
    key = (
        "phrase", instrument,
        tuple(
            (int(n.pitch), round(float(n.start_s), 4), round(float(n.duration_s), 4),
             int(n.velocity), str(getattr(n, "lyric", "")))
            for n in notes
        ),
        background, params_key,
    )
    cached = _phrase_cache.get(key)
    if cached is not None:
        return cached
    wave = _extensions.render_phrase_extension(instrument, notes)
    if wave is None:
        return np.zeros(0, dtype=np.float32)
    if background:
        wave = np.asarray(wave, dtype=np.float32) * np.float32(BACKGROUND_VOCAL_GAIN)
    if params_key:
        total_s = max(float(n.start_s) + float(n.duration_s) for n in notes)
        wave = apply_synth_params(wave, clean_params, hold_s=total_s)
        peak = float(np.max(np.abs(wave))) if wave.size else 0.0
        if peak > 0.95:
            wave *= 0.95 / peak
        wave = np.asarray(wave, dtype=np.float32)
    if len(_phrase_cache) >= _PHRASE_CACHE_LIMIT:
        _phrase_cache.clear()
    _phrase_cache[key] = wave
    return wave


_sampler_cache: dict[tuple, np.ndarray] = {}
_SAMPLER_CACHE_LIMIT = 512


def render_sampler(
    sample: np.ndarray,
    sample_rate: int,
    pitch: int,
    root_note: int,
    duration_s: float,
    velocity: int,
    *,
    low_note: int = 0,
    high_note: int = 127,
    loop_enabled: bool = False,
    loop_start: float = 0.0,
    loop_end: float = 0.0,
    params: dict | None = None,
) -> np.ndarray:
    """用户采样器：把单声道采样按根音移调后渲染一个音符，返回 float32。
    音高超出 low_note..high_note、采样为空或采样率无效时返回空数组（该音静音）。
    循环开启且 loop_end > loop_start 时在循环区间内反复播放以维持长音。"""
    if sample is None:
        return np.zeros(0, dtype=np.float32)
    src = np.asarray(sample, dtype=np.float32).reshape(-1)
    if src.size < 2:
        return np.zeros(0, dtype=np.float32)
    pitch = int(_clamp(pitch, 0, 127))
    if pitch < int(low_note) or pitch > int(high_note):
        return np.zeros(0, dtype=np.float32)
    sample_rate = int(sample_rate) if int(sample_rate) > 0 else SAMPLE_RATE
    velocity = int(_clamp(velocity, 1, 127))
    hold_s = max(0.03, float(duration_s))
    root_note = int(_clamp(root_note, 0, 127))
    clean_params = sanitize_synth_params(params)
    params_key = _params_cache_key(clean_params)
    stride = max(1, src.size // 64)
    fingerprint = (
        int(src.size), float(src[0]), float(src[src.size // 2]), float(src[-1]),
        float(src[::stride].sum()),
    )
    key = (
        id(sample), fingerprint, sample_rate, pitch, root_note, round(hold_s, 4), velocity,
        int(low_note), int(high_note), bool(loop_enabled), round(float(loop_start), 4),
        round(float(loop_end), 4), params_key,
    )
    cached = _sampler_cache.get(key)
    if cached is not None:
        return cached
    ratio = 2.0 ** ((pitch - root_note) / 12.0) * (sample_rate / float(SAMPLE_RATE))
    hold_n = max(1, int(round(hold_s * SAMPLE_RATE)))
    fade_n = min(hold_n, int(round(0.01 * SAMPLE_RATE)))
    loop_start_i = max(0.0, float(loop_start) * sample_rate)
    loop_end_i = min(float(src.size - 1), float(loop_end) * sample_rate) if loop_end > 0 else 0.0
    use_loop = bool(loop_enabled) and loop_end_i > loop_start_i + 2.0
    if use_loop:
        out_n = hold_n + fade_n
    else:
        natural_n = int(np.floor((src.size - 1) / max(1e-9, ratio))) + 1
        out_n = max(1, min(hold_n + fade_n, natural_n))
    pos = np.arange(out_n, dtype=np.float64) * ratio
    if use_loop:
        loop_len = loop_end_i - loop_start_i
        over = pos >= loop_end_i
        if over.any():
            pos = np.where(over, loop_start_i + np.mod(pos - loop_end_i, loop_len), pos)
    pos = np.clip(pos, 0.0, float(src.size - 1) - 1e-4)
    wave = _resample_cubic(src, pos)
    wave = np.asarray(wave, dtype=np.float64) * _vel_amp(velocity)
    if fade_n > 0 and out_n > fade_n:
        wave[out_n - fade_n:] *= np.linspace(1.0, 0.0, fade_n, endpoint=True)
    elif out_n > 1:
        fade = max(1, min(out_n, int(0.004 * SAMPLE_RATE)))
        wave[out_n - fade:] *= np.linspace(1.0, 0.0, fade, endpoint=True)
    if clean_params:
        wave = apply_synth_params(wave, clean_params, hold_s=hold_s)
    peak = float(np.max(np.abs(wave))) if wave.size else 0.0
    if peak > 0.95:
        wave *= 0.95 / peak
    out = np.asarray(wave, dtype=np.float32)
    if len(_sampler_cache) >= _SAMPLER_CACHE_LIMIT:
        _sampler_cache.clear()
    _sampler_cache[key] = out
    return out


def clear_sampler_cache() -> None:
    _sampler_cache.clear()


# ---------------------------------------------------------------------------
# 鼓音色
# ---------------------------------------------------------------------------

def _norm_peak(x: np.ndarray, peak: float = 0.9) -> np.ndarray:
    m = float(np.max(np.abs(x))) if x.size else 0.0
    return x * (peak / m) if m > 0 else x


def _drum_kick() -> np.ndarray:
    n = int(0.45 * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    freq = 44.0 + (150.0 - 44.0) * np.exp(-t / 0.035)
    phase = 2.0 * np.pi * np.cumsum(freq) / SAMPLE_RATE
    body = np.sin(phase) * np.exp(-t / 0.16)
    click = np.random.default_rng(1).standard_normal(n) * np.exp(-t / 0.002) * 0.25
    return _norm_peak(body + click, 0.92)


def _drum_snare() -> np.ndarray:
    n = int(0.3 * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    tone = np.sin(2.0 * np.pi * 185.0 * t) * np.exp(-t / 0.055)
    noise = np.diff(np.random.default_rng(2).standard_normal(n), prepend=0.0)
    hiss = _norm_peak(noise) * np.exp(-t / 0.085)
    return _norm_peak(0.5 * tone + 0.62 * hiss, 0.9)


def _drum_hat(is_open: bool) -> np.ndarray:
    dur = 0.5 if is_open else 0.09
    tau = 0.14 if is_open else 0.022
    n = int(dur * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    noise = np.random.default_rng(3 if is_open else 4).standard_normal(n)
    hp = np.diff(np.diff(noise, prepend=0.0), prepend=0.0)
    tone = _norm_peak(hp)
    env = np.exp(-t / tau)
    return _norm_peak(tone * env, 0.8)


def _drum_clap() -> np.ndarray:
    n = int(0.35 * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    noise = np.diff(np.random.default_rng(5).standard_normal(n), prepend=0.0)
    env = np.zeros(n)
    for delay in (0.0, 0.011, 0.023, 0.035):
        mask = t >= delay
        env[mask] += np.exp(-(t[mask] - delay) / 0.007) * 0.8
    env += 0.45 * np.exp(-t / 0.1)
    return _norm_peak(_norm_peak(noise) * env, 0.85)


def _drum_tom() -> np.ndarray:
    n = int(0.4 * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    freq = 92.0 + (175.0 - 92.0) * np.exp(-t / 0.05)
    phase = 2.0 * np.pi * np.cumsum(freq) / SAMPLE_RATE
    body = np.sin(phase) * np.exp(-t / 0.16)
    click = np.random.default_rng(6).standard_normal(n) * np.exp(-t / 0.004) * 0.12
    return _norm_peak(body + click, 0.88)


def _hp_noise(n: int, seed: int, order: int = 2) -> np.ndarray:
    noise = np.random.default_rng(seed).standard_normal(n)
    for _ in range(order):
        noise = np.diff(noise, prepend=0.0)
    return noise


def _drum_tom_at(seed: int, f_lo: float, f_hi: float, tau: float = 0.16) -> np.ndarray:
    n = int(0.4 * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    freq = f_lo + (f_hi - f_lo) * np.exp(-t / 0.05)
    phase = 2.0 * np.pi * np.cumsum(freq) / SAMPLE_RATE
    body = np.sin(phase) * np.exp(-t / tau)
    click = np.random.default_rng(seed).standard_normal(n) * np.exp(-t / 0.004) * 0.12
    return _norm_peak(body + click, 0.88)


def _drum_side_stick() -> np.ndarray:
    n = int(0.08 * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    click = _norm_peak(_hp_noise(n, 11, 1)) * np.exp(-t / 0.0025)
    tone = np.sin(2.0 * np.pi * 1650.0 * t) * np.exp(-t / 0.008) + 0.6 * np.sin(2.0 * np.pi * 430.0 * t) * np.exp(-t / 0.014)
    return _norm_peak(0.6 * tone + 0.55 * click, 0.84)


def _drum_snare_e() -> np.ndarray:
    n = int(0.32 * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    tone = np.sin(2.0 * np.pi * 205.0 * t) * np.exp(-t / 0.05) + 0.5 * np.sin(2.0 * np.pi * 340.0 * t) * np.exp(-t / 0.03)
    noise = _norm_peak(_hp_noise(n, 12, 1))
    env = np.exp(-t / 0.12)
    for delay in (0.0, 0.016):
        mask = t >= delay
        env[mask] += 0.35 * np.exp(-(t[mask] - delay) / 0.03)
    return _norm_peak(0.45 * tone + 0.7 * noise * env, 0.9)


def _drum_pedal_hat() -> np.ndarray:
    n = int(0.08 * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    noise = _norm_peak(_hp_noise(n, 13, 2))
    tone = 0.18 * np.sin(2.0 * np.pi * 780.0 * t)
    return _norm_peak((noise + tone) * np.exp(-t / 0.02), 0.72)


def _cymbal(seed: int, dur: float, tau: float, partials: tuple[float, ...], noise_amp: float,
            noise_order: int = 2, noise_tau: float | None = None) -> np.ndarray:
    n = int(dur * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    rng = np.random.default_rng(seed)
    tone = np.zeros(n, dtype=np.float64)
    for i, f in enumerate(partials):
        if f >= NYQUIST - 500.0:
            continue
        detune = 1.0 + float(rng.uniform(-0.004, 0.004))
        amp = 1.0 / (1.0 + 0.25 * i)
        tone += amp * np.sin(2.0 * np.pi * f * detune * t + float(rng.uniform(0.0, 6.28))) * np.exp(
            -t / (tau * (1.0 - 0.04 * min(i, 8)))
        )
    noise = _norm_peak(_hp_noise(n, seed + 100, noise_order)) * np.exp(-t / (noise_tau if noise_tau else tau * 0.8))
    shimmer = 1.0 + 0.12 * np.sin(2.0 * np.pi * 2.7 * t + 0.5)
    return _norm_peak((_norm_peak(tone) + noise_amp * noise) * shimmer, 0.84)


def _drum_crash() -> np.ndarray:
    return _cymbal(
        21, 2.2, 0.55,
        (320.0, 487.0, 631.0, 853.0, 1117.0, 1421.0, 1803.0, 2251.0, 2791.0, 3420.0, 4105.0, 5021.0),
        noise_amp=0.75, noise_order=2, noise_tau=0.4,
    )


def _drum_splash() -> np.ndarray:
    return _cymbal(
        23, 1.0, 0.22,
        (420.0, 610.0, 845.0, 1130.0, 1480.0, 1900.0, 2400.0, 3050.0, 3800.0, 4700.0),
        noise_amp=0.7, noise_order=2, noise_tau=0.16,
    )


def _drum_china() -> np.ndarray:
    return _cymbal(
        22, 1.3, 0.3,
        (210.0, 355.0, 470.0, 620.0, 790.0, 1010.0, 1290.0, 1640.0, 2050.0, 2600.0),
        noise_amp=1.1, noise_order=1, noise_tau=0.22,
    )


def _drum_ride() -> np.ndarray:
    return _cymbal(
        24, 1.8, 0.5,
        (520.0, 1180.0, 1830.0, 2650.0, 3610.0, 4520.0, 5600.0),
        noise_amp=0.35, noise_order=2, noise_tau=0.025,
    )


def _drum_ride_bell() -> np.ndarray:
    return _cymbal(
        25, 1.2, 0.35,
        (760.0, 1520.0, 2290.0, 3050.0, 4110.0, 5300.0),
        noise_amp=0.3, noise_order=2, noise_tau=0.02,
    )


def _drum_tambourine() -> np.ndarray:
    n = int(0.4 * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    noise = _norm_peak(_hp_noise(n, 31, 2))
    env = np.zeros(n)
    for delay, amp in ((0.0, 1.0), (0.012, 0.7), (0.026, 0.5), (0.05, 0.35)):
        mask = t >= delay
        env[mask] += amp * np.exp(-(t[mask] - delay) / 0.055)
    metal = sum(a * np.sin(2.0 * np.pi * f * t) for f, a in ((5200.0, 1.0), (6800.0, 0.7), (8100.0, 0.45)))
    tone = _norm_peak(noise + 0.4 * _norm_peak(metal))
    return _norm_peak(tone * env, 0.8)


def _drum_cowbell() -> np.ndarray:
    n = int(0.32 * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    tone = np.zeros(n, dtype=np.float64)
    for freq, amp in ((540.0, 1.0), (800.0, 0.85), (1220.0, 0.25)):
        for k in (1, 3, 5, 7):
            fk = freq * k
            if fk >= NYQUIST - 300.0:
                break
            tone += amp / k * np.sin(2.0 * np.pi * fk * t)
    return _norm_peak(tone * np.exp(-t / 0.09), 0.86)


def _drum_claves() -> np.ndarray:
    n = int(0.1 * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    tone = np.sin(2.0 * np.pi * 2500.0 * t) * np.exp(-t / 0.016) + 0.3 * np.sin(2.0 * np.pi * 3900.0 * t) * np.exp(-t / 0.006)
    click = _norm_peak(_hp_noise(n, 32, 1)) * np.exp(-t / 0.0015) * 0.25
    return _norm_peak(tone + click, 0.82)


def _drum_woodblock() -> np.ndarray:
    n = int(0.14 * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    tone = np.sin(2.0 * np.pi * 1050.0 * t) * np.exp(-t / 0.028) + 0.4 * np.sin(2.0 * np.pi * 2520.0 * t) * np.exp(-t / 0.01)
    click = np.random.default_rng(33).standard_normal(n) * np.exp(-t / 0.002) * 0.2
    return _norm_peak(tone + click, 0.84)


def _drum_maracas() -> np.ndarray:
    n = int(0.14 * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    noise = _norm_peak(_hp_noise(n, 34, 2))
    env = (1.0 - np.exp(-t / 0.002)) * np.exp(-t / 0.035)
    return _norm_peak(noise * env, 0.72)


def _drum_shaker() -> np.ndarray:
    n = int(0.22 * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    noise = _norm_peak(_hp_noise(n, 35, 1))
    env = (1.0 - np.exp(-t / 0.012)) * np.exp(-t / 0.06)
    return _norm_peak(noise * env, 0.72)


def _drum_triangle() -> np.ndarray:
    n = int(1.5 * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    tone = np.zeros(n, dtype=np.float64)
    for f, amp, tau in ((4186.0, 1.0, 0.7), (5920.0, 0.55, 0.5), (7390.0, 0.4, 0.4),
                        (9050.0, 0.28, 0.3), (11200.0, 0.18, 0.2)):
        if f >= NYQUIST - 500.0:
            continue
        beat = 0.75 + 0.25 * np.sin(2.0 * np.pi * (2.1 + f / 8000.0) * t)
        tone += amp * np.sin(2.0 * np.pi * f * t) * np.exp(-t / tau) * beat
    tick = np.random.default_rng(36).standard_normal(n) * np.exp(-t / 0.002) * 0.15
    return _norm_peak(tone + tick, 0.76)


_DRUM_BUILDERS = {
    36: _drum_kick,
    38: _drum_snare,
    42: lambda: _drum_hat(False),
    46: lambda: _drum_hat(True),
    39: _drum_clap,
    45: _drum_tom,
    41: lambda: _drum_tom_at(7, 66.0, 122.0, 0.2),
    47: lambda: _drum_tom_at(8, 106.0, 200.0, 0.14),
    50: lambda: _drum_tom_at(9, 128.0, 242.0, 0.12),
    37: _drum_side_stick,
    40: _drum_snare_e,
    44: _drum_pedal_hat,
    49: _drum_crash,
    55: _drum_splash,
    52: _drum_china,
    51: _drum_ride,
    53: _drum_ride_bell,
    54: _drum_tambourine,
    56: _drum_cowbell,
    75: _drum_claves,
    76: _drum_woodblock,
    70: _drum_maracas,
    82: _drum_shaker,
    81: _drum_triangle,
}
_drum_cache: dict[tuple, np.ndarray] = {}


def render_drum(pitch: int, velocity: int) -> np.ndarray:
    """渲染一个鼓音，返回单声道 float32；未知鼓位返回空数组。"""
    pitch = int(pitch)
    velocity = int(_clamp(velocity, 1, 127))
    key = (pitch, velocity)
    cached = _drum_cache.get(key)
    if cached is not None:
        return cached
    builder = _DRUM_BUILDERS.get(pitch)
    if builder is None:
        return np.zeros(0, dtype=np.float32)
    wave = builder() * _vel_amp(velocity)
    out = np.asarray(wave, dtype=np.float32)
    _drum_cache[key] = out
    return out


_click_cache: dict[bool, np.ndarray] = {}


def render_click(accent: bool) -> np.ndarray:
    """节拍器咔哒声（accent=小节第一拍重音）。"""
    key = bool(accent)
    cached = _click_cache.get(key)
    if cached is not None:
        return cached
    n = int(0.045 * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    freq = 2093.0 if accent else 1568.0
    wave = np.sin(2.0 * np.pi * freq * t) * np.exp(-t / 0.012) * (0.9 if accent else 0.6)
    out = np.asarray(wave, dtype=np.float32)
    _click_cache[key] = out
    return out


def clear_cache() -> None:
    _melodic_cache.clear()
    _lyric_cache.clear()
    _phrase_cache.clear()
    _drum_cache.clear()
    _click_cache.clear()
    _extensions.clear_extension_caches()
