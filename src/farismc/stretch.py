"""时间拉伸（WSOLA）与变调：音高与时长相互独立。"""
from __future__ import annotations

import numpy as np

FRAME = 2048
HOP = 512
SEARCH = 441  # 约 ±10 ms @44.1k
CORR = 256

MIN_STRETCH = 0.25
MAX_STRETCH = 4.0


def _hann(n: int) -> np.ndarray:
    return (0.5 - 0.5 * np.cos(2.0 * np.pi * np.arange(n, dtype=np.float64) / n)).astype(np.float32)


def _resample_len(arr: np.ndarray, out_len: int) -> np.ndarray:
    """线性插值把 (n,) 或 (n, ch) 变到 out_len 个采样。"""
    out_len = max(1, int(out_len))
    n = len(arr)
    if n == 0:
        return np.zeros((out_len,) + arr.shape[1:], dtype=np.float32)
    if n == out_len:
        return arr.astype(np.float32, copy=True)
    if n == 1:
        return np.repeat(arr.astype(np.float32, copy=True), out_len, axis=0)
    x_old = np.arange(n, dtype=np.float64)
    x_new = np.linspace(0.0, n - 1, out_len, dtype=np.float64)
    a = arr.astype(np.float64)
    if a.ndim == 1:
        return np.interp(x_new, x_old, a).astype(np.float32)
    return np.stack(
        [np.interp(x_new, x_old, a[:, c]) for c in range(a.shape[1])], axis=1
    ).astype(np.float32)


def _fit_len(arr: np.ndarray, length: int) -> np.ndarray:
    if len(arr) >= length:
        return arr[:length]
    pad = np.zeros((length - len(arr),) + arr.shape[1:], dtype=arr.dtype)
    return np.concatenate([arr, pad], axis=0)


def time_stretch(
    audio: np.ndarray,
    stretch: float,
    *,
    frame: int = FRAME,
    hop: int = HOP,
    search: int = SEARCH,
) -> np.ndarray:
    """WSOLA 时间拉伸：stretch=2.0 时长加倍；音高不变。支持 (n,) 或 (n, ch)。"""
    arr = np.asarray(audio, dtype=np.float32)
    squeeze = arr.ndim == 1
    if squeeze:
        arr = arr[:, None]
    n = len(arr)
    if n == 0:
        return audio.copy()
    stretch = float(np.clip(stretch, MIN_STRETCH, MAX_STRETCH))
    if abs(stretch - 1.0) < 1e-4:
        return arr[:, 0].copy() if squeeze else arr.copy()
    out_len = max(1, int(round(n * stretch)))
    if n < frame * 2:
        out = _resample_len(arr, out_len)
        return out[:, 0] if squeeze else out

    corr_len = min(CORR, hop)
    pad = frame + search + corr_len + hop
    ch = arr.shape[1]
    padded = np.zeros((n + 2 * pad, ch), dtype=np.float32)
    padded[pad:pad + n] = arr
    guide = padded.mean(axis=1)
    win = _hann(frame)
    max_out = out_len + frame + hop
    out = np.zeros((max_out, ch), dtype=np.float32)
    norm = np.zeros(max_out, dtype=np.float32)

    analysis_hop = hop / stretch
    max_seg = 2 * search + corr_len + 1
    nfft = 1 << int(np.ceil(np.log2(max_seg + corr_len)))
    total = len(guide)
    prev = pad
    max_k = int(np.ceil(out_len / hop)) + 1
    for k in range(max_k):
        out_pos = k * hop
        if out_pos >= max_out:
            break
        if k == 0:
            pos = pad
        else:
            ideal = int(round(k * analysis_hop)) + pad
            lo = max(0, ideal - search)
            hi = min(total - frame - 1, ideal + search)
            if hi < lo:
                hi = lo
            num_lags = hi - lo + 1
            ref = guide[prev + hop:prev + hop + corr_len]
            if len(ref) < corr_len:
                ref = np.concatenate([ref, np.zeros(corr_len - len(ref), dtype=guide.dtype)])
            full_len = num_lags + corr_len - 1
            seg = guide[lo:lo + full_len]
            if len(seg) < full_len:
                seg = np.concatenate([seg, np.zeros(full_len - len(seg), dtype=guide.dtype)])
            spec = np.fft.rfft(seg, nfft) * np.conj(np.fft.rfft(ref, nfft))
            corr = np.fft.irfft(spec, nfft)[:num_lags]
            csum = np.concatenate([[0.0], np.cumsum(seg.astype(np.float64) ** 2)])
            energy = csum[corr_len:corr_len + num_lags] - csum[:num_lags]
            score = corr / (np.sqrt(np.maximum(energy, 0.0)) + 1e-9)
            pos = lo + int(np.argmax(score))
        pos = max(0, min(pos, total - frame))
        block = padded[pos:pos + frame]
        if len(block) < frame:
            block = np.concatenate([block, np.zeros((frame - len(block), ch), dtype=np.float32)], axis=0)
        out[out_pos:out_pos + frame] += block * win[:, None]
        norm[out_pos:out_pos + frame] += win
        prev = pos

    out = out[:out_len] / np.maximum(norm[:out_len], 1e-6)[:, None]
    return out[:, 0] if squeeze else out


def pitch_shift(audio: np.ndarray, semitones: float) -> np.ndarray:
    """变调 ±12 半音，时长不变。支持 (n,) 或 (n, ch)。"""
    arr = np.asarray(audio, dtype=np.float32)
    semitones = float(np.clip(semitones, -12.0, 12.0))
    if len(arr) == 0 or abs(semitones) < 0.01:
        return arr.copy()
    ratio = 2.0 ** (semitones / 12.0)
    n = len(arr)
    # 先变速重采样（音高 × ratio，时长 ÷ ratio），再 WSOLA 拉伸回原时长
    fast = _resample_len(arr, max(1, int(round(n / ratio))))
    return _fit_len(time_stretch(fast, ratio), n)


def process_audio(
    audio: np.ndarray,
    sample_rate: int,
    *,
    pitch: float = 0.0,
    stretch: float = 1.0,
) -> np.ndarray:
    """对音频应用变调与时间拉伸；时长缩放 stretch，音高偏移 pitch 半音，两者互不影响。"""
    del sample_rate  # 处理与采样率无关
    arr = np.asarray(audio, dtype=np.float32)
    stretch = float(np.clip(stretch, MIN_STRETCH, MAX_STRETCH))
    out = arr
    if abs(stretch - 1.0) >= 1e-4:
        out = time_stretch(out, stretch)
    if abs(pitch) >= 0.01:
        out = pitch_shift(out, pitch)
    return np.asarray(out, dtype=np.float32)
