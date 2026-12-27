"""离线音频分析：音频分离（人声 / 伴奏 / 鼓 / 贝斯 / 其他）、自动扒谱（旋律 / 鼓点）与歌词（元音音节）识别。

设计约束：
- 只依赖 NumPy、pyworld（均为工程既有依赖），不联网、不下载模型；
- 结果全部映射到工程现有的音频轨 / 旋律轨 / 鼓轨与 Note.lyric，不新增 .fmc 字段；
- 算法细节与验收标准见 docs/音频分析功能需求文档.md。
"""
from __future__ import annotations

import math
import warnings
from dataclasses import dataclass, field

import numpy as np

from .i18n import t
from .lrc import LyricLine, build_lrc
from .model import MIDI_MAX, MIDI_MIN, Note

EPS = 1e-9
FRAME_MS = 10.0

STEM_LABELS: dict[str, str] = {
    "vocals": "人声",
    "accompaniment": "伴奏",
    "drums": "鼓",
    "bass": "贝斯",
    "other": "其他",
}
STEM_ORDER: tuple[str, ...] = ("vocals", "accompaniment", "drums", "bass", "other")
MODE_STEMS: dict[str, tuple[str, ...]] = {
    "2": ("vocals", "accompaniment"),
    "4": ("vocals", "drums", "bass", "other"),
}
VOWEL_TOKENS: tuple[str, ...] = ("a", "e", "i", "o", "u")
KEY_NAMES: tuple[str, ...] = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")

_MAJOR_PROFILE = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88], dtype=np.float64)
_MINOR_PROFILE = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17], dtype=np.float64)


# ============================================================================ 结果数据结构


@dataclass
class TranscriptionResult:
    """扒谱结果（旋律或鼓点）。"""

    kind: str  # "melody" | "drum"
    notes: list[Note] = field(default_factory=list)
    key_tonic: int = -1
    key_mode: str = ""
    source_duration: float = 0.0
    max_beat: float = 0.0


@dataclass
class Syllable:
    """识别出的一个歌词音节（元音级）。"""

    start_sec: float
    end_sec: float
    start_beat: float
    length_beats: float
    token: str = "a"
    pitch: int = 60
    velocity: int = 90
    f1: float = 0.0
    f2: float = 0.0


@dataclass
class LyricsResult:
    syllables: list[Syllable] = field(default_factory=list)
    source_duration: float = 0.0

    @property
    def text(self) -> str:
        return " ".join(s.token for s in self.syllables)


# ============================================================================ 基础工具


def _to_mono(audio) -> np.ndarray:
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim == 2:
        arr = arr.mean(axis=1)
    elif arr.ndim > 2:
        arr = arr.reshape(arr.shape[0], -1).mean(axis=1)
    return np.ascontiguousarray(arr, dtype=np.float32)


def duration_seconds(audio, sr: int) -> float:
    arr = np.asarray(audio)
    if arr.ndim == 0 or int(sr) <= 0 or len(arr) == 0:
        return 0.0
    return float(len(arr)) / float(sr)


def _clamp_sensitivity(value) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        v = 0.5
    if not math.isfinite(v):
        v = 0.5
    return max(0.0, min(1.0, v))


def _midi_to_hz(pitch: float) -> float:
    return 440.0 * 2.0 ** ((float(pitch) - 69.0) / 12.0)


def _frame_rms(mono: np.ndarray, hop: int, n_frames: int) -> np.ndarray:
    rms = np.zeros(max(0, int(n_frames)), dtype=np.float32)
    if hop <= 0 or len(mono) == 0:
        return rms
    limit = min(len(rms), int(math.ceil(len(mono) / hop)) + 1)
    for i in range(limit):
        a = i * hop
        seg = mono[a:a + hop]
        if len(seg):
            rms[i] = float(np.sqrt(np.mean(seg.astype(np.float64) ** 2)))
    return rms


# ============================================================================ STFT / ISTFT / HPSS


def _hann(n_fft: int) -> np.ndarray:
    return (0.5 - 0.5 * np.cos(2.0 * np.pi * np.arange(n_fft) / n_fft)).astype(np.float32)


def stft(x: np.ndarray, n_fft: int = 2048, hop: int = 1024) -> tuple[np.ndarray, np.ndarray]:
    """居中分帧短时傅里叶变换，返回 (幅度复数谱 [帧, bin]，窗函数)。"""
    mono = np.asarray(x, dtype=np.float32)
    if mono.ndim > 1:
        mono = mono.mean(axis=1)
    n_fft = int(n_fft)
    hop = max(1, int(hop))
    lag = n_fft // 2
    n_frames = int(math.ceil(len(mono) / hop)) + 1
    xp_len = (n_frames - 1) * hop + n_fft
    xp = np.zeros(max(xp_len, n_fft), dtype=np.float32)
    if len(mono):
        end = min(len(xp), lag + len(mono))
        xp[lag:end] = mono[:end - lag]
    frames = np.lib.stride_tricks.sliding_window_view(xp, n_fft)[::hop]
    win = _hann(n_fft)
    spec = np.fft.rfft(frames * win, axis=-1).astype(np.complex64)
    return spec, win


def istft(spec: np.ndarray, n_fft: int, hop: int, length: int, window: np.ndarray) -> np.ndarray:
    """逆 STFT：窗平方重叠加归一化，取居中后的 length 个样本。"""
    n_fft = int(n_fft)
    hop = max(1, int(hop))
    length = max(0, int(length))
    frames = np.fft.irfft(spec.astype(np.complex128), n=n_fft, axis=-1).astype(np.float32)
    if len(frames) == 0 or length == 0:
        return np.zeros(length, dtype=np.float32)
    total = (len(frames) - 1) * hop + n_fft
    out = np.zeros(total, dtype=np.float32)
    norm = np.zeros(total, dtype=np.float32)
    w2 = (window * window).astype(np.float32)
    for i in range(len(frames)):
        a = i * hop
        out[a:a + n_fft] += frames[i] * window
        norm[a:a + n_fft] += w2
    out /= np.maximum(norm, 1e-3)
    pad = n_fft // 2
    return np.ascontiguousarray(out[pad:pad + length], dtype=np.float32)


def _median_filter(arr: np.ndarray, size: int, axis: int) -> np.ndarray:
    if size <= 1 or arr.shape[axis] <= 1:
        return arr.astype(np.float32)
    pad = size // 2
    pads = [(pad, pad) if i == axis else (0, 0) for i in range(arr.ndim)]
    padded = np.pad(arr, pads, mode="edge")
    windows = np.lib.stride_tricks.sliding_window_view(padded, size, axis=axis)
    return np.median(windows, axis=-1).astype(np.float32)


def _resize_nearest(arr: np.ndarray, shape: tuple[int, int]) -> np.ndarray:
    if arr.shape == shape:
        return arr
    ti = np.minimum(np.arange(shape[0], dtype=np.int64) * arr.shape[0] // max(1, shape[0]), arr.shape[0] - 1)
    fi = np.minimum(np.arange(shape[1], dtype=np.int64) * arr.shape[1] // max(1, shape[1]), arr.shape[1] - 1)
    return arr[ti][:, fi]


def _hpss_ratios(mag: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """幅度谱的谐波 / 打击乐比例（时间方向中值与频率方向中值，长音频抽样计算）。"""
    t_len, f_len = mag.shape
    if t_len == 0 or f_len == 0:
        z = np.zeros(mag.shape, dtype=np.float32)
        return z, z
    t_step = max(1, int(math.ceil(t_len / 1500.0)))
    f_step = max(1, int(math.ceil(f_len / 256.0)))
    sub = mag[::t_step, ::f_step][:, :256]
    harm_sub = _median_filter(sub, 9, axis=0)
    perc_sub = _median_filter(sub, 9, axis=1)
    harm = _resize_nearest(harm_sub, (t_len, f_len))
    perc = _resize_nearest(perc_sub, (t_len, f_len))
    h2 = harm * harm
    p2 = perc * perc
    denom = h2 + p2 + 1e-12
    return (h2 / denom).astype(np.float32), (p2 / denom).astype(np.float32)


def separate_stems(audio, sr: int, mode: str = "2") -> dict[str, np.ndarray]:
    """把音频分离为人声 / 伴奏（"2"）或人声 / 鼓 / 贝斯 / 其他（"4"）。

    输出形状与输入一致（1D 保持 1D，2D 保持立体声），float32。
    2 轨时伴奏 = 混音 − 人声，4 轨时其他 = 混音 − 人声 − 鼓 − 贝斯，保证各分轨之和严格等于原混音。
    """
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim == 0:
        return {}
    squeeze = arr.ndim == 1
    if squeeze:
        src = arr[:, None]
    elif arr.ndim == 2:
        src = arr[:, :2]
    else:
        src = arr.reshape(arr.shape[0], -1).mean(axis=1)[:, None]
    n, chans = src.shape
    if n == 0 or int(sr) <= 0 or float(np.max(np.abs(src))) <= 0.0:
        return {}
    mode_key = "4" if str(mode) == "4" else "2"
    n_fft, hop = 2048, 1024

    specs = [stft(src[:, c], n_fft, hop) for c in range(chans)]
    win = specs[0][1]
    left = specs[0][0]
    if chans >= 2:
        right = specs[1][0]
        mag_l = np.abs(left)
        mag_r = np.abs(right)
        center = np.abs(left + right) / (math.sqrt(2.0) * np.sqrt(mag_l * mag_l + mag_r * mag_r) + 1e-6)
        center = np.clip(center, 0.0, 1.0).astype(np.float32)
        spec_mix = (left + right) * 0.5
    else:
        right = None
        center = np.ones(left.shape, dtype=np.float32)
        spec_mix = left

    mag = np.abs(spec_mix)
    harm, perc = _hpss_ratios(mag)
    freqs = np.fft.rfftfreq(n_fft, 1.0 / float(sr)).astype(np.float32)
    low = (1.0 / (1.0 + (freqs / 220.0) ** 4)).astype(np.float32)
    highpass = (freqs * freqs / (freqs * freqs + 120.0 * 120.0)).astype(np.float32)

    if mode_key == "2":
        masks = {"vocals": np.clip(center * harm * highpass, 0.0, 1.0).astype(np.float32)}
        order = ["vocals", "accompaniment"]
    else:
        drums = perc
        bass = harm * low[None, :] * (0.55 + 0.45 * center)
        vocals = harm * center * (1.0 - low[None, :]) * highpass[None, :]
        total = drums + bass + vocals
        over = np.maximum(total, 1.0)
        drums = (drums / over).astype(np.float32)
        bass = (bass / over).astype(np.float32)
        vocals = (vocals / over).astype(np.float32)
        masks = {"vocals": vocals, "drums": drums, "bass": bass}
        order = ["vocals", "drums", "bass", "other"]

    result: dict[str, np.ndarray] = {}
    for key in ("vocals", "drums", "bass"):
        mask = masks.get(key)
        if mask is None:
            continue
        channels = []
        for c in range(chans):
            channels.append(istft(specs[c][0] * mask, n_fft, hop, n, win))
        result[key] = np.stack(channels, axis=1).astype(np.float32)

    if mode_key == "2":
        result["accompaniment"] = np.ascontiguousarray((src - result["vocals"]).astype(np.float32))
    else:
        result["other"] = np.ascontiguousarray(
            (src - result["vocals"] - result["drums"] - result["bass"]).astype(np.float32)
        )

    ordered: dict[str, np.ndarray] = {}
    for key in order:
        stem = result[key]
        if squeeze:
            stem = np.ascontiguousarray(stem[:, 0].astype(np.float32))
        ordered[key] = stem
    return ordered


def write_stem_wav(path: str, audio: np.ndarray, sr: int) -> float:
    """把分轨写为 24-bit WAV，返回时长（秒）。"""
    from . import audio_io

    return audio_io.write_wav(path, audio, sample_rate=int(sr), bit_depth=24)


def separate_drums(audio, sr: int) -> np.ndarray:
    """只提取鼓 / 打击乐成分（HPSS 打击乐掩膜），用于鼓点扒谱前的预处理；输出形状与输入一致。"""
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim == 1:
        src = arr[:, None]
        squeeze = True
    elif arr.ndim == 2:
        src = arr[:, :2]
        squeeze = False
    else:
        return arr
    n, chans = src.shape
    if n == 0 or int(sr) <= 0 or float(np.max(np.abs(src))) <= 0.0:
        return arr
    n_fft, hop = 2048, 1024
    out = np.zeros_like(src)
    for c in range(chans):
        spec, win = stft(src[:, c], n_fft, hop)
        _harm, perc = _hpss_ratios(np.abs(spec))
        out[:, c] = istft(spec * perc, n_fft, hop, n, win)
    if squeeze:
        return np.ascontiguousarray(out[:, 0].astype(np.float32))
    return np.ascontiguousarray(out.astype(np.float32))


def clip_audio(project, clip) -> tuple[np.ndarray, int, float]:
    """读取音频片段经过变调 / 拉伸 / 裁剪后的实际音频，返回 (float32 音频, 采样率, 片段起始拍)。"""
    from . import renderer
    from .model import audio_clip_effective_stretch

    bpm = max(1.0, float(project.bpm_at_beat(clip.start)))
    stretch_eff = float(audio_clip_effective_stretch(clip, bpm))
    err = t("无法读取音频文件：{error}", error=clip.path)
    try:
        audio = renderer._processed_audio(project, clip, stretch_eff)
    except Exception as exc:
        raise ValueError(t("无法读取音频文件：{error}", error=exc)) from None
    if audio is None or len(audio) == 0:
        raise ValueError(err)
    audio = np.asarray(audio, dtype=np.float32)
    sr = int(renderer.SAMPLE_RATE)
    proc_start = max(0, int(round(float(clip.offset) * stretch_eff * sr)))
    if proc_start >= len(audio):
        raise ValueError(err)
    out_len = int(round(float(clip.length) * 60.0 / bpm * sr))
    seg = audio[proc_start:proc_start + out_len] if out_len > 0 else audio[proc_start:]
    if len(seg) == 0:
        raise ValueError(err)
    return np.ascontiguousarray(seg, dtype=np.float32), sr, float(clip.start)


# ============================================================================ 基频 / 起音 / 音节切分


def _f0_autocorr(mono: np.ndarray, sr: int, fmin: float, fmax: float, frame_period: float):
    hop = max(1, int(round(sr * frame_period / 1000.0)))
    n = len(mono)
    max_lag = int(math.ceil(sr / max(fmin, 1.0))) + 2
    min_lag = max(2, int(math.floor(sr / max(fmax, 1.0))))
    frame_len = int(2 ** math.ceil(math.log2(max(2 * max_lag, 256))))
    n_frames = max(0, (n - frame_len) // hop + 1) if n >= frame_len else 0
    f0 = np.zeros(n_frames, dtype=np.float64)
    times = np.arange(n_frames, dtype=np.float64) * frame_period / 1000.0
    win = np.hanning(frame_len).astype(np.float64)
    for i in range(n_frames):
        a = i * hop
        frame = mono[a:a + frame_len].astype(np.float64) * win
        if float(np.dot(frame, frame)) <= 1e-10:
            continue
        spec = np.fft.rfft(frame, n=2 * frame_len)
        acf = np.fft.irfft(spec * np.conj(spec), n=2 * frame_len)[:max_lag + 1]
        if acf[0] <= EPS:
            continue
        acf = acf / acf[0]
        region = acf[min_lag:min(max_lag + 1, len(acf))]
        if len(region) == 0:
            continue
        idx = int(np.argmax(region))
        if region[idx] > 0.5:
            f0[i] = sr / float(min_lag + idx)
    return f0, times


def _extract_f0(mono: np.ndarray, sr: int, fmin: float, fmax: float, frame_period: float = FRAME_MS):
    hop = max(1, int(round(sr * frame_period / 1000.0)))
    if len(mono) < max(64, int(sr / max(fmin, 1.0)) * 2):
        return np.zeros(0, dtype=np.float64), np.zeros(0, dtype=np.float64)
    fmin = float(max(20.0, min(fmin, sr * 0.45)))
    fmax = float(max(fmin * 1.05, min(fmax, sr * 0.49)))
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            import pyworld as pw
        x = mono.astype(np.float64)
        # dio + stonemask：对纯音与带泛音的人声都稳定（harvest 对无泛音的正弦几乎全判为无声）
        f0_dio, times = pw.dio(x, int(sr), f0_floor=fmin, f0_ceil=fmax, frame_period=float(frame_period))
        f0 = pw.stonemask(x, f0_dio, times, int(sr))
        return np.asarray(f0, dtype=np.float64), np.asarray(times, dtype=np.float64)
    except Exception:
        return _f0_autocorr(mono, sr, fmin, fmax, frame_period)


def _spectral_flux(mono: np.ndarray, sr: int, n_fft: int, hop: int, n_frames: int) -> np.ndarray:
    try:
        spec, _win = stft(mono, n_fft, hop)
    except Exception:
        return np.zeros(max(0, int(n_frames)), dtype=np.float32)
    mag = np.abs(spec).astype(np.float32)
    log_mag = np.log1p(10.0 * mag)
    diff = np.zeros_like(log_mag)
    if len(log_mag) > 1:
        diff[1:] = np.maximum(log_mag[1:] - log_mag[:-1], 0.0)
    flux = diff.sum(axis=1)
    out = np.zeros(max(0, int(n_frames)), dtype=np.float32)
    n = min(len(out), len(flux))
    out[:n] = flux[:n]
    if n > 0:
        ref = float(np.percentile(out[:n], 95.0))
        if ref > 1e-6:
            out[:n] = np.clip(out[:n] / ref, 0.0, 2.0)
    return out


def _pick_onsets(env: np.ndarray, threshold: float, radius: int = 3, min_gap: int = 5) -> list[int]:
    peaks: list[int] = []
    n = len(env)
    for i in range(n):
        v = float(env[i])
        if v < threshold:
            continue
        lo = max(0, i - radius)
        hi = min(n, i + radius + 1)
        if v < float(env[lo:hi].max()) - 1e-9:
            continue
        if peaks and i - peaks[-1] < min_gap:
            if v > float(env[peaks[-1]]):
                peaks[-1] = i
            continue
        peaks.append(i)
    return peaks


def _voiced_regions(mask: np.ndarray, min_frames: int = 1, merge_gap: int = 0) -> list[tuple[int, int]]:
    regions: list[list[int]] = []
    i = 0
    n = len(mask)
    while i < n:
        if not mask[i]:
            i += 1
            continue
        a = i
        while i < n and mask[i]:
            i += 1
        regions.append([a, i])
    if merge_gap > 0 and len(regions) > 1:
        merged: list[list[int]] = [regions[0]]
        for a, b in regions[1:]:
            if a - merged[-1][1] <= merge_gap:
                merged[-1][1] = b
            else:
                merged.append([a, b])
        regions = merged
    return [(a, b) for a, b in regions if b - a >= min_frames]


def _split_long_region(rms: np.ndarray, a: int, b: int, *, max_frames: int,
                        min_frames: int = 6, out: list[tuple[int, int]] | None = None) -> list[tuple[int, int]]:
    if out is None:
        out = []
    if b <= a:
        return out
    if b - a <= max_frames or b - a < 2 * min_frames:
        out.append((a, b))
        return out
    seg = rms[a:b]
    inner = seg[min_frames:b - a - min_frames]
    if len(inner) < 2:
        out.append((a, b))
        return out
    k = int(np.argmin(inner)) + min_frames
    if float(seg[k]) > 0.75 * float(seg.max()):
        out.append((a, b))
        return out
    _split_long_region(rms, a, a + k, max_frames=max_frames, min_frames=min_frames, out=out)
    _split_long_region(rms, a + k, b, max_frames=max_frames, min_frames=min_frames, out=out)
    return out


def _smooth_env(rms: np.ndarray, radius: int = 2) -> np.ndarray:
    if len(rms) == 0:
        return rms.astype(np.float32)
    k = 2 * radius + 1
    kernel = np.ones(k, dtype=np.float32) / float(k)
    return np.convolve(rms.astype(np.float32), kernel, mode="same").astype(np.float32)


def _lyric_syllable_cuts(sm: np.ndarray, rms: np.ndarray, a: int, b: int,
                         onset_peaks: list[int], *, f0_midi: np.ndarray | None = None,
                         min_frames: int = 8) -> list[int]:
    """人声活动区间内的音节边界：起音前能量回落（重新起音）、持续音高跳变或明显的能量低谷；对颤音造成的谱通量不敏感。"""
    cuts: list[int] = []
    for p in onset_peaks:
        if p < a + min_frames or p > b - min_frames:
            continue
        prior = sm[max(a, p - 15):max(a + 1, p - 1)]
        before = sm[max(a, p - 2):max(a + 1, p - 1)]
        if len(prior) == 0 or len(before) == 0:
            continue
        if float(before.min()) < 0.7 * float(prior.max()) and float(rms[p]) > float(rms[max(a, p - 1)]) * 1.05:
            cuts.append(p)
    if f0_midi is not None and len(f0_midi):
        hi_b = min(len(f0_midi), b)
        k = a + min_frames
        while k <= hi_b - min_frames:
            left = f0_midi[max(a, k - 6):k]
            right = f0_midi[k:min(hi_b, k + 6)]
            lv = left[np.isfinite(left)]
            rv = right[np.isfinite(right)]
            if len(lv) >= 3 and len(rv) >= 3 and abs(float(np.median(lv)) - float(np.median(rv))) > 1.2:
                far = f0_midi[k:min(hi_b, k + 12)]
                fv = far[np.isfinite(far)]
                if len(fv) >= 3 and abs(float(np.median(lv)) - float(np.median(fv))) > 1.2:
                    cuts.append(k)
                    k += min_frames
                    continue
            k += 1
    region_max = float(sm[a:b].max()) if b > a else 0.0
    if region_max > 0.0:
        for k in range(a + min_frames, b - min_frames + 1):
            v = float(sm[k])
            if v > 0.6 * region_max:
                continue
            lo = max(a, k - 6)
            hi = min(b, k + 7)
            if v > float(sm[lo:hi].min()) + 1e-9:
                continue
            left = float(sm[max(a, k - 40):k].max()) if k > a else v
            right = float(sm[k + 1:min(b, k + 41)].max()) if k + 1 < b else v
            if v < 0.65 * min(left, right):
                cuts.append(k)
    dedup: list[int] = []
    for c in sorted(cuts):
        if c - a < min_frames or b - c < min_frames:
            continue
        if dedup and c - dedup[-1] < min_frames:
            continue
        dedup.append(c)
    return dedup


# ============================================================================ 旋律扒谱


def _quantize_mono(raw: list[tuple[float, float, int, int]], quantize: float) -> list[Note]:
    if not raw:
        return []
    q = float(quantize or 0.0)
    items: list[list[float]] = []
    for s, e, pitch, vel in raw:
        s = max(0.0, float(s))
        e = max(s + 0.05, float(e))
        if q > 1e-6:
            qs = round(s / q) * q
            qe = round(e / q) * q
            if qe <= qs + 1e-9:
                qe = qs + q
            s, e = qs, qe
        items.append([s, e, float(pitch), float(vel)])
    items.sort(key=lambda it: (it[0], -it[3], -(it[1] - it[0])))
    dedup: list[list[float]] = []
    for it in items:
        if dedup and abs(it[0] - dedup[-1][0]) < 1e-6:
            if it[3] > dedup[-1][3]:
                dedup[-1] = it
            continue
        dedup.append(it)
    notes: list[Note] = []
    for idx, (s, e, pitch, vel) in enumerate(dedup):
        if idx + 1 < len(dedup):
            nxt = dedup[idx + 1][0]
            if nxt <= s + 1e-6:
                continue
            e = min(e, nxt)
        length = max(0.05, e - s)
        if q > 1e-6:
            length = max(q, round(length / q) * q)
        notes.append(Note(
            pitch=int(pitch),
            start=round(float(s), 4),
            length=round(float(length), 4),
            velocity=int(max(1, min(127, int(vel)))),
        ))
    return notes


def estimate_key(notes: list[Note]) -> tuple[int, str]:
    """Krumhansl–Kessler 调性估计：返回 (主音音级 0–11, "major" | "minor")，无音符返回 (-1, "")。"""
    weights = np.zeros(12, dtype=np.float64)
    for note in notes:
        weights[int(note.pitch) % 12] += max(0.05, float(note.length))
    if float(weights.sum()) <= 0.0:
        return -1, ""
    best_corr = -2.0
    best_tonic = -1
    best_mode = ""
    for tonic in range(12):
        for mode, profile in (("major", _MAJOR_PROFILE), ("minor", _MINOR_PROFILE)):
            ref = np.roll(profile, tonic)
            wm = weights - weights.mean()
            rm = ref - ref.mean()
            denom = float(np.sqrt(np.dot(wm, wm) * np.dot(rm, rm)))
            corr = float(np.dot(wm, rm) / denom) if denom > 1e-12 else 0.0
            if corr > best_corr:
                best_corr, best_tonic, best_mode = corr, tonic, mode
    return best_tonic, best_mode


def transcribe_melody(
    audio,
    sr: int,
    *,
    bpm: float = 120.0,
    start_beat: float = 0.0,
    quantize: float = 0.25,
    min_pitch: int = MIDI_MIN,
    max_pitch: int = MIDI_MAX,
    sensitivity: float = 0.5,
    max_notes: int = 2000,
) -> TranscriptionResult:
    """单声部旋律扒谱：基频（pyworld dio + stonemask）+ 能量 / 起音分段 + 量化，输出旋律音符与估计调性。"""
    result = TranscriptionResult(kind="melody")
    mono = _to_mono(audio)
    n = len(mono)
    if n < 64 or int(sr) <= 0:
        return result
    sr = int(sr)
    result.source_duration = n / float(sr)
    bpm = max(20.0, float(bpm))
    start_beat = max(0.0, float(start_beat))
    sensitivity = _clamp_sensitivity(sensitivity)
    quantize = max(0.0, float(quantize or 0.0))
    min_pitch = int(max(MIDI_MIN, min(int(min_pitch), MIDI_MAX)))
    max_pitch = int(max(min_pitch, min(int(max_pitch), MIDI_MAX)))
    fmin = max(30.0, _midi_to_hz(min_pitch) * 0.94)
    fmax = min(sr * 0.45, _midi_to_hz(max_pitch) * 1.06)

    frame_dt = FRAME_MS / 1000.0
    hop = max(1, int(round(sr * frame_dt)))
    f0, _times = _extract_f0(mono, sr, fmin, fmax, FRAME_MS)
    n_f0 = len(f0)
    if n_f0 == 0:
        return result
    midi = np.full(n_f0, np.nan, dtype=np.float64)
    valid = np.isfinite(f0) & (f0 > 0)
    midi[valid] = 69.0 + 12.0 * np.log2(f0[valid] / 440.0)
    rms = _frame_rms(mono, hop, n_f0)
    peak_rms = float(np.percentile(rms, 99.0))
    if peak_rms <= 1e-5:
        return result
    thr = max(peak_rms * (0.10 - 0.08 * sensitivity), 1e-4)
    voiced = valid & (rms > thr)
    if not voiced.any():
        return result

    flux = _spectral_flux(mono, sr, 1024, hop, n_f0)
    strong_onsets = set(_pick_onsets(flux, max(0.05, 0.42 - 0.30 * sensitivity), radius=3, min_gap=5))

    pieces: list[tuple[int, int]] = []
    i = 0
    while i < n_f0:
        if not voiced[i]:
            i += 1
            continue
        start = i
        pitches: list[float] = [float(midi[i])]
        j = i + 1
        while j < n_f0:
            if not voiced[j]:
                k = j
                while k < n_f0 and not voiced[k] and k - j < 2:
                    k += 1
                if k < n_f0 and voiced[k] and abs(float(midi[k]) - float(np.median(pitches[-5:]))) <= 0.85:
                    j = k
                    continue
                break
            ref = float(np.median(pitches[-5:]))
            if len(pitches) >= 3 and j + 2 < n_f0 and voiced[j] and voiced[j + 1] and voiced[j + 2]:
                if min(abs(float(midi[j + d]) - ref) for d in range(3)) > 0.85:
                    break
            if j in strong_onsets and j - start >= 4:
                prior = rms[max(start, j - 15):j]
                if len(prior) and float(rms[j - 1]) < 0.8 * float(prior.max()):
                    break
            pitches.append(float(midi[j]))
            j += 1
        pieces.append((start, j))
        i = j if j > start else start + 1

    raw: list[tuple[float, float, int, int]] = []
    for a, b in pieces:
        if b <= a:
            continue
        if (b - a) * frame_dt < 0.06:
            continue
        seg_midi = midi[a:b]
        seg_midi = seg_midi[np.isfinite(seg_midi)]
        if len(seg_midi) == 0:
            continue
        pitch = int(round(float(np.median(seg_midi))))
        pitch = int(max(min_pitch, min(max_pitch, pitch)))
        seg_peak = float(rms[a:b].max())
        velocity = int(max(1, min(127, round(45 + 75 * min(1.0, seg_peak / peak_rms)))))
        s_beat = start_beat + a * frame_dt * bpm / 60.0
        e_beat = start_beat + b * frame_dt * bpm / 60.0
        raw.append((s_beat, e_beat, pitch, velocity))

    notes = _quantize_mono(raw, quantize)
    if len(notes) > max_notes:
        notes = notes[:max_notes]
    result.notes = notes
    if notes:
        tonic, mode = estimate_key(notes)
        result.key_tonic, result.key_mode = tonic, mode
        result.max_beat = max(float(n.start) + float(n.length) for n in notes)
    return result


# ============================================================================ 鼓点扒谱


def _drum_velocity(strength: float) -> int:
    s = max(0.0, min(1.0, float(strength)))
    return int(max(1, min(127, round(50 + 70 * s))))


def _quantize_drums(events: list[tuple[float, int, int]], quantize: float) -> list[Note]:
    if not events:
        return []
    q = float(quantize or 0.0)
    items: list[list[float]] = []
    for beat, pitch, vel in events:
        b = max(0.0, float(beat))
        if q > 1e-6:
            b = round(b / q) * q
        items.append([b, float(pitch), float(vel)])
    items.sort(key=lambda it: (it[0], it[1], -it[2]))
    dedup: list[list[float]] = []
    for it in items:
        if dedup and abs(it[0] - dedup[-1][0]) < 1e-6 and int(it[1]) == int(dedup[-1][1]):
            if it[2] > dedup[-1][2]:
                dedup[-1] = it
            continue
        dedup.append(it)
    length = max(0.1, q) if q > 1e-6 else 0.1
    return [
        Note(pitch=int(it[1]), start=round(float(it[0]), 4), length=round(length, 4), velocity=int(max(1, min(127, it[2]))))
        for it in dedup
    ]


def transcribe_drums(
    audio,
    sr: int,
    *,
    bpm: float = 120.0,
    start_beat: float = 0.0,
    quantize: float = 0.25,
    sensitivity: float = 0.5,
    max_notes: int = 4000,
) -> TranscriptionResult:
    """鼓点扒谱：底鼓（36）/ 军鼓（38）/ 闭镲（42）/ 开镲（46）的频带起音检测与量化。"""
    result = TranscriptionResult(kind="drum")
    mono = _to_mono(audio)
    n = len(mono)
    if n < 128 or int(sr) <= 0:
        return result
    sr = int(sr)
    result.source_duration = n / float(sr)
    bpm = max(20.0, float(bpm))
    start_beat = max(0.0, float(start_beat))
    sensitivity = _clamp_sensitivity(sensitivity)
    quantize = max(0.0, float(quantize or 0.0))
    frame_dt = FRAME_MS / 1000.0
    hop = max(1, int(round(sr * frame_dt)))
    spec, _win = stft(mono, 1024, hop)
    mag = np.abs(spec).astype(np.float32)
    if len(mag) == 0 or float(mag.max()) <= 1e-6:
        return result
    freqs = np.fft.rfftfreq(1024, 1.0 / float(sr))
    nyq = sr * 0.5
    band_masks = {
        "kick": (freqs >= 30.0) & (freqs <= min(160.0, nyq)),
        "snare": (freqs >= 180.0) & (freqs <= min(5000.0, nyq)),
        "hat": (freqs >= min(6000.0, nyq * 0.6)) & (freqs <= nyq * 0.98),
    }
    envelopes: dict[str, np.ndarray] = {}
    for key, mask in band_masks.items():
        if not mask.any():
            envelopes[key] = np.zeros(len(mag), dtype=np.float32)
        else:
            envelopes[key] = np.sqrt((mag[:, mask] ** 2).sum(axis=1)).astype(np.float32)

    thr = max(0.05, 0.45 - 0.28 * sensitivity)
    onsets: dict[str, list[tuple[int, float]]] = {}
    for key, env in envelopes.items():
        env_ref = float(np.percentile(env, 99.0)) if len(env) else 0.0
        if env_ref <= 1e-6:
            onsets[key] = []
            continue
        # 先按频带自身峰值归一，避免其它频带的串音（如镲的低频残留）触发误检
        log_env = np.log1p(30.0 * env / env_ref)
        diff = np.zeros_like(log_env)
        if len(log_env) > 1:
            diff[1:] = np.maximum(log_env[1:] - log_env[:-1], 0.0)
            if float(env[0]) > float(env[1]) * 1.05:
                # 音频第 0 帧就是衰减中的瞬态（如从第一拍开始的文件）：视为一次起音，避免漏掉开头鼓点
                diff[0] = float(log_env[0])
        ref = float(np.percentile(diff, 99.0)) if len(diff) else 0.0
        if ref <= 1e-5:
            onsets[key] = []
            continue
        norm = np.clip(diff / ref, 0.0, 2.0)
        onsets[key] = [(p, float(norm[p])) for p in _pick_onsets(norm, thr, radius=3, min_gap=5)]

    raw_events: list[tuple[float, int, int]] = []
    band_refs = {key: float(np.percentile(env, 99.0)) if len(env) else 0.0 for key, env in envelopes.items()}

    def _levels_at(p: int) -> dict[str, float]:
        lo = max(0, p - 2)
        hi = min(len(mag), p + 4)
        out: dict[str, float] = {}
        for bkey, benv in envelopes.items():
            ref = band_refs.get(bkey, 0.0)
            out[bkey] = float(benv[lo:hi].max()) / ref if ref > 1e-6 and hi > lo else 0.0
        return out

    for p, strength in onsets["kick"]:
        lv = _levels_at(p)
        if lv["kick"] >= 0.25 and lv["kick"] >= 0.9 * lv["snare"] and lv["kick"] >= 0.9 * lv["hat"]:
            raw_events.append((start_beat + p * frame_dt * bpm / 60.0, 36, _drum_velocity(strength)))
    for p, strength in onsets["snare"]:
        lv = _levels_at(p)
        if lv["snare"] >= 0.35 and lv["snare"] >= 0.8 * lv["hat"] and lv["snare"] >= 0.8 * lv["kick"]:
            raw_events.append((start_beat + p * frame_dt * bpm / 60.0, 38, _drum_velocity(strength)))
    hat_env = envelopes["hat"]
    for p, strength in onsets["hat"]:
        lv = _levels_at(p)
        if lv["hat"] < 0.3 or lv["hat"] < 0.8 * lv["snare"]:
            continue
        peak_v = float(hat_env[max(0, p - 1):min(len(hat_env), p + 3)].max()) if len(hat_env) else 0.0
        after = float(hat_env[min(len(hat_env) - 1, p + 6)]) if len(hat_env) else 0.0
        pitch = 46 if peak_v > 0.0 and after > 0.45 * peak_v else 42
        raw_events.append((start_beat + p * frame_dt * bpm / 60.0, pitch, _drum_velocity(strength)))

    notes = _quantize_drums(raw_events, quantize)
    if len(notes) > max_notes:
        notes = notes[:max_notes]
    result.notes = notes
    if notes:
        result.max_beat = max(float(n.start) + float(n.length) for n in notes)
    return result


# ============================================================================ 歌词（元音音节）识别


_FORMANT_SAMPLE_RATE = 8000.0
_FORMANT_ORDER = 10
# 元音共振峰原型 (token, F1, F2)：覆盖成年男声（含内置男声共振峰合成音色）的常见元音
_VOWEL_PROTOTYPES: tuple[tuple[str, float, float], ...] = (
    ("a", 590.0, 1400.0),  # /æ/ 如 a
    ("a", 610.0, 960.0),   # /ɑ/ /ʌ/
    ("e", 470.0, 1560.0),  # /e/
    ("i", 260.0, 1935.0),  # /i/
    ("i", 350.0, 1630.0),  # /ɪ/
    ("o", 480.0, 770.0),   # /ɔ/
    ("u", 275.0, 770.0),   # /u/
)


def _lpc_formants(segment: np.ndarray, sr: int) -> tuple[float, float]:
    """对一段音频估计前两个共振峰（F1 / F2）：下采样到 8 kHz + 预加重 + LPC 求根，多帧取中值。"""
    seg = np.asarray(segment, dtype=np.float64)
    if len(seg) < 64 or sr <= 0:
        return 0.0, 0.0
    if sr > _FORMANT_SAMPLE_RATE * 1.2:
        factor = int(round(sr / _FORMANT_SAMPLE_RATE))
        if factor > 1:
            usable = (len(seg) // factor) * factor
            if usable >= factor * 32:
                seg = seg[:usable].reshape(-1, factor).mean(axis=1)
                sr = int(sr // factor)
    seg = seg - seg.mean()
    if len(seg) < 32:
        return 0.0, 0.0
    sr = float(sr)
    pre = np.empty_like(seg)
    pre[0] = seg[0]
    pre[1:] = seg[1:] - 0.97 * seg[:-1]
    frame_len = min(len(pre), max(64, int(sr * 0.03)))
    if frame_len < 32:
        return 0.0, 0.0
    order = _FORMANT_ORDER
    nfft = 1
    while nfft < 2 * frame_len:
        nfft *= 2
    mid = len(pre) // 2
    span = max(1, len(pre) // 8)
    estimates: list[tuple[float, float]] = []
    for offset in (-span, 0, span):
        start = max(0, min(len(pre) - frame_len, mid + offset - frame_len // 2))
        frame = pre[start:start + frame_len] * np.hamming(frame_len)
        spec = np.fft.rfft(frame, n=nfft)
        acf = np.fft.irfft(spec * np.conj(spec), n=nfft)[:order + 1]
        if acf[0] <= EPS or not math.isfinite(float(acf[0])):
            continue
        a = np.zeros(order + 1, dtype=np.float64)
        a[0] = 1.0
        err = float(acf[0])
        for i in range(1, order + 1):
            acc = float(acf[i])
            for j in range(1, i):
                acc += a[j] * float(acf[i - j])
            k = -acc / err if err > 1e-12 else 0.0
            if not math.isfinite(k):
                break
            old = a.copy()
            for j in range(1, i):
                a[j] = old[j] + k * old[i - j]
            a[i] = k
            err *= (1.0 - k * k)
            if err <= 1e-12:
                break
        try:
            roots = np.roots(a)
        except Exception:
            continue
        formants: list[float] = []
        for root in roots:
            if root.imag <= 1e-6:
                continue
            radius = abs(root)
            if radius <= 0.0 or radius >= 1.0:
                continue
            freq = math.atan2(root.imag, root.real) * sr / (2.0 * math.pi)
            if not (180.0 <= freq <= 3600.0):
                continue
            bandwidth = -math.log(radius) * sr / math.pi
            if bandwidth > 600.0:
                continue
            formants.append(freq)
        formants.sort()
        if len(formants) >= 2:
            estimates.append((formants[0], formants[1]))
    if not estimates:
        return 0.0, 0.0
    estimates.sort()
    return (
        float(np.median([e[0] for e in estimates])),
        float(np.median([e[1] for e in estimates])),
    )


def _classify_vowel(f1: float, f2: float) -> str:
    """按 F1 / F2 与元音共振峰原型的加权距离把元音分类为 a / e / i / o / u。"""
    if f1 <= 0.0 or f2 <= 0.0:
        return "a"
    best_token = "a"
    best_dist = float("inf")
    for token, pf1, pf2 in _VOWEL_PROTOTYPES:
        dist = ((f1 - pf1) / 150.0) ** 2 + ((f2 - pf2) / 220.0) ** 2
        if dist < best_dist:
            best_token, best_dist = token, dist
    return best_token


def _pitch_for_frames(f0_midi: np.ndarray, a: int, b: int, fallback: float, min_pitch: int, max_pitch: int) -> int:
    hi = min(len(f0_midi), b)
    if hi > a:
        chunk = f0_midi[a:hi]
        vals = chunk[np.isfinite(chunk)]
        if len(vals):
            p = int(round(float(np.median(vals))))
            return int(max(min_pitch, min(max_pitch, p)))
    for delta in range(1, 26):
        for idx in (a - delta, b + delta - 1):
            if 0 <= idx < len(f0_midi) and math.isfinite(float(f0_midi[idx])):
                p = int(round(float(f0_midi[idx])))
                return int(max(min_pitch, min(max_pitch, p)))
    p = int(round(float(fallback)))
    return int(max(min_pitch, min(max_pitch, p)))


def _quantize_syllables(syllables: list[Syllable], quantize: float) -> list[Syllable]:
    if not syllables:
        return []
    q = float(quantize or 0.0)
    items: list[tuple[float, float, Syllable]] = []
    for s in syllables:
        start = max(0.0, float(s.start_beat))
        end = start + max(0.05, float(s.length_beats))
        if q > 1e-6:
            start = round(start / q) * q
            end = round(end / q) * q
            if end <= start + 1e-9:
                end = start + q
        items.append((start, end, s))
    items.sort(key=lambda it: it[0])
    dedup: list[tuple[float, float, Syllable]] = []
    for start, end, s in items:
        if dedup and abs(start - dedup[-1][0]) < 1e-6:
            if s.velocity > dedup[-1][2].velocity:
                dedup[-1] = (start, end, s)
            continue
        dedup.append((start, end, s))
    out: list[Syllable] = []
    for idx, (start, end, s) in enumerate(dedup):
        if idx + 1 < len(dedup):
            end = min(end, dedup[idx + 1][0])
        length = max(0.05, end - start)
        if q > 1e-6:
            length = max(q, round(length / q) * q)
        out.append(Syllable(
            start_sec=float(s.start_sec),
            end_sec=float(s.end_sec),
            start_beat=round(float(start), 4),
            length_beats=round(float(length), 4),
            token=s.token,
            pitch=int(s.pitch),
            velocity=int(s.velocity),
            f1=float(s.f1),
            f2=float(s.f2),
        ))
    return out


def transcribe_lyrics(
    audio,
    sr: int,
    *,
    bpm: float = 120.0,
    start_beat: float = 0.0,
    quantize: float = 0.25,
    sensitivity: float = 0.5,
    min_pitch: int = MIDI_MIN,
    max_pitch: int = MIDI_MAX,
    max_syllables: int = 600,
) -> LyricsResult:
    """歌词（元音音节）识别：VAD + 起音 / 能量低谷切分音节 + 基频 + 共振峰元音分类。"""
    result = LyricsResult()
    mono = _to_mono(audio)
    n = len(mono)
    if n < 256 or int(sr) <= 0:
        return result
    sr = int(sr)
    result.source_duration = n / float(sr)
    bpm = max(20.0, float(bpm))
    start_beat = max(0.0, float(start_beat))
    sensitivity = _clamp_sensitivity(sensitivity)
    quantize = max(0.0, float(quantize or 0.0))
    min_pitch = int(max(MIDI_MIN, min(int(min_pitch), MIDI_MAX)))
    max_pitch = int(max(min_pitch, min(int(max_pitch), MIDI_MAX)))

    frame_dt = FRAME_MS / 1000.0
    hop = max(1, int(round(sr * frame_dt)))
    n_frames = int(math.ceil(n / hop)) + 1
    rms = _frame_rms(mono, hop, n_frames)
    peak_rms = float(np.percentile(rms, 99.0))
    if peak_rms <= 1e-5:
        return result
    thr = max(peak_rms * (0.06 - 0.04 * sensitivity), 1e-4)
    regions = _voiced_regions(rms > thr, min_frames=4, merge_gap=4)
    if not regions:
        return result

    flux = _spectral_flux(mono, sr, 1024, hop, n_frames)
    onset_thr = max(0.10, 0.45 - 0.25 * sensitivity)
    onset_peaks = _pick_onsets(flux, onset_thr, radius=3, min_gap=8)
    sm = _smooth_env(rms, 2)

    fmin = max(30.0, _midi_to_hz(min_pitch) * 0.94)
    fmax = min(sr * 0.45, _midi_to_hz(max_pitch) * 1.06)
    f0, _times = _extract_f0(mono, sr, fmin, fmax, FRAME_MS)
    f0_midi = np.full(len(f0), np.nan, dtype=np.float64)
    f0_valid = np.isfinite(f0) & (f0 > 0)
    if f0_valid.any():
        f0_midi[f0_valid] = 69.0 + 12.0 * np.log2(f0[f0_valid] / 440.0)
    global_median = float(np.nanmedian(f0_midi[f0_valid])) if f0_valid.any() else 60.0

    frame_pieces: list[tuple[int, int]] = []
    max_frames = int(round(1.2 / frame_dt))
    for a, b in regions:
        cuts = [a] + _lyric_syllable_cuts(sm, rms, a, min(n_frames, b), onset_peaks, f0_midi=f0_midi, min_frames=8) + [b]
        for c0, c1 in zip(cuts[:-1], cuts[1:]):
            _split_long_region(sm, c0, c1, max_frames=max_frames, min_frames=8, out=frame_pieces)
    frame_pieces = [(a, b) for a, b in frame_pieces if b - a >= 6]
    if not frame_pieces:
        return result

    syllables: list[Syllable] = []
    for a, b in frame_pieces:
        t0 = a * frame_dt
        t1 = b * frame_dt
        pitch = _pitch_for_frames(f0_midi, a, b, global_median, min_pitch, max_pitch)
        seg_peak = float(rms[a:b].max())
        velocity = int(max(1, min(127, round(55 + 60 * min(1.0, seg_peak / peak_rms)))))
        i0 = max(0, int((t0 + 0.25 * (t1 - t0)) * sr))
        i1 = min(n, int((t1 - 0.25 * (t1 - t0)) * sr))
        if i1 - i0 < int(sr * 0.02):
            i0 = int(t0 * sr)
            i1 = min(n, int(t1 * sr))
        f1, f2 = _lpc_formants(mono[i0:i1], sr)
        token = _classify_vowel(f1, f2)
        s_beat = start_beat + t0 * bpm / 60.0
        e_beat = start_beat + t1 * bpm / 60.0
        syllables.append(Syllable(
            start_sec=t0,
            end_sec=t1,
            start_beat=s_beat,
            length_beats=max(0.05, e_beat - s_beat),
            token=token,
            pitch=pitch,
            velocity=velocity,
            f1=f1,
            f2=f2,
        ))
    if not syllables:
        return result
    syllables = _quantize_syllables(syllables, quantize)
    if len(syllables) > max_syllables:
        syllables = syllables[:max_syllables]
    result.syllables = syllables
    return result


def syllables_to_lrc(
    syllables: list[Syllable],
    project,
    *,
    title: str = "",
    artist: str = "",
    album: str = "",
    by: str = "FarisMC",
) -> str:
    """把识别的音节按小节合并成歌词行，生成增强型 LRC 文本。"""
    items = sorted(syllables, key=lambda s: (float(s.start_beat), float(s.start_sec)))
    if not items:
        return ""
    bpb = max(0.25, float(getattr(project, "beats_per_bar", 4) or 4))

    def _sec(beat: float) -> float:
        try:
            return float(project.beat_to_seconds(float(beat)))
        except Exception:
            return float(beat) * 60.0 / max(1.0, float(getattr(project, "bpm", 120.0)))

    groups: dict[int, list[Syllable]] = {}
    for s in items:
        beat = max(0.0, float(s.start_beat))
        if hasattr(project, "bar_at_beat"):
            bar = max(0, int(project.bar_at_beat(beat)))
        else:
            bar = max(0, int(math.floor(beat / bpb + 1e-9)))
        groups.setdefault(bar, []).append(s)
    lines: list[LyricLine] = []
    for bar in sorted(groups):
        group = groups[bar]
        tokens = [str(s.token or "a") for s in group]
        words = [(_sec(s.start_beat), str(s.token or "a")) for s in group]
        end_beat = max(float(s.start_beat) + max(0.05, float(s.length_beats)) for s in group)
        lines.append(LyricLine(
            time=_sec(group[0].start_beat),
            text=" ".join(tokens),
            tokens=tokens,
            words=words,
            end=_sec(end_beat),
        ))
    total_beat = max(float(s.start_beat) + max(0.05, float(s.length_beats)) for s in items)
    length = _sec(total_beat)
    return build_lrc(lines, title=title or str(getattr(project, "title", "") or ""), artist=artist, album=album, by=by, length=length)
