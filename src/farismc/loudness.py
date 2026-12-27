"""响度与峰值分析：ITU-R BS.1770 K 加权积分响度（LUFS）、采样峰值与 4× 过采样真峰值（dBTP）。"""
from __future__ import annotations

import math
import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np

LOUDNESS_TARGETS: tuple[float, ...] = (-14.0, -16.0, -23.0)
_SILENCE_DB = -120.0


def _k_weighting_coeffs(sr: int):
    """BS.1770 K 加权两级双二阶系数（按采样率由模拟原型双线性变换得到；48k 下与标准表一致）。"""
    sr = float(sr)
    # 高频搁架
    f0, gain_db, q = 1681.974450955533, 3.999843853973347, 0.7071752369554196
    k = math.tan(math.pi * f0 / sr)
    vh = 10.0 ** (gain_db / 20.0)
    vb = vh ** 0.4996667741545416
    a0 = 1.0 + k / q + k * k
    sb0 = (vh + vb * k / q + k * k) / a0
    sb1 = 2.0 * (k * k - vh) / a0
    sb2 = (vh - vb * k / q + k * k) / a0
    sa1 = 2.0 * (k * k - 1.0) / a0
    sa2 = (1.0 - k / q + k * k) / a0
    # 高通
    f1, q1 = 38.13547087602444, 0.5003270373238773
    k1 = math.tan(math.pi * f1 / sr)
    a0_ = 1.0 + k1 / q1 + k1 * k1
    hb0 = 1.0 / a0_
    hb1 = -2.0 / a0_
    hb2 = 1.0 / a0_
    ha1 = 2.0 * (k1 * k1 - 1.0) / a0_
    ha2 = (1.0 - k1 / q1 + k1 * k1) / a0_
    return (sb0, sb1, sb2, sa1, sa2), (hb0, hb1, hb2, ha1, ha2)


def _k_weighted(audio: np.ndarray, sr: int) -> np.ndarray:
    """FFT 域施加 K 加权（两级双二阶），返回与输入同形状的 float64 数组。"""
    arr = np.asarray(audio, dtype=np.float64)
    if arr.ndim == 1:
        arr = arr[:, None]
    n = len(arr)
    if n == 0:
        return arr
    (sb0, sb1, sb2, sa1, sa2), (hb0, hb1, hb2, ha1, ha2) = _k_weighting_coeffs(sr)
    z1 = np.exp(-2j * np.pi * np.arange(n // 2 + 1) / n)
    z2 = z1 * z1
    h = ((sb0 + sb1 * z1 + sb2 * z2) / (1.0 + sa1 * z1 + sa2 * z2)) * (
        (hb0 + hb1 * z1 + hb2 * z2) / (1.0 + ha1 * z1 + ha2 * z2)
    )
    out = np.empty_like(arr)
    for ch in range(arr.shape[1]):
        out[:, ch] = np.fft.irfft(np.fft.rfft(arr[:, ch]) * h, n)
    return out


def integrated_lufs(audio: np.ndarray, sr: int) -> float:
    """积分响度（LUFS-I），400 ms 块 / 100 ms 步进，-70 LUFS 绝对门限与 -10 LU 相对门限。"""
    weighted = _k_weighted(audio, sr)
    if weighted.ndim == 1:
        weighted = weighted[:, None]
    n = len(weighted)
    block = int(round(0.4 * sr))
    step = int(round(0.1 * sr))
    if block <= 0 or step <= 0:
        return float("-inf")
    if n == 0:
        return float("-inf")
    if n < block:
        weighted = np.concatenate([weighted, np.zeros((block - n, weighted.shape[1]))], axis=0)
        n = block
    power = np.sum(weighted * weighted, axis=1)  # 每采样多声道平方和
    csum = np.concatenate([[0.0], np.cumsum(power)])
    starts = np.arange(0, n - block + 1, step)
    energies = (csum[starts + block] - csum[starts]) / float(block)
    loudness = -0.691 + 10.0 * np.log10(energies + 1e-12)
    abs_gate = loudness > -70.0
    if not np.any(abs_gate):
        return float("-inf")
    rel_threshold = -0.691 + 10.0 * math.log10(float(np.mean(energies[abs_gate])) + 1e-12) - 10.0
    keep = abs_gate & (loudness > rel_threshold)
    if not np.any(keep):
        return float("-inf")
    return -0.691 + 10.0 * math.log10(float(np.mean(energies[keep])) + 1e-12)


def peak_db(audio: np.ndarray) -> float:
    """采样峰值（dBFS），静音返回 -120。"""
    arr = np.asarray(audio, dtype=np.float64)
    if arr.size == 0:
        return _SILENCE_DB
    peak = float(np.max(np.abs(arr)))
    if peak <= 1e-12:
        return _SILENCE_DB
    return 20.0 * math.log10(peak)


def _oversampled_peak(seg: np.ndarray, oversample: int) -> float:
    m = len(seg)
    if m < 2:
        return float(np.max(np.abs(seg))) if m else 0.0
    spec = np.fft.rfft(seg)
    out_len = m * oversample
    padded = np.zeros(out_len // 2 + 1, dtype=np.complex128)
    padded[: len(spec)] = spec
    up = np.fft.irfft(padded, out_len) * oversample
    return float(np.max(np.abs(up)))


def _peak_chunks(x: np.ndarray) -> tuple[float, list[np.ndarray]]:
    arr = np.asarray(x, dtype=np.float64)
    n = len(arr)
    if n == 0:
        return 0.0, []
    if n == 1:
        return float(abs(arr[0])), []
    peak = float(np.max(np.abs(arr)))
    chunk = 1 << 19
    if n <= chunk:
        return peak, [arr]
    segs: list[np.ndarray] = []
    step = chunk // 2
    for start in range(0, n, step):
        seg = arr[start:start + chunk]
        if len(seg) < 2:
            break
        segs.append(seg)
        if start + chunk >= n:
            break
    return peak, segs


def _true_peak_channel(x: np.ndarray, oversample: int = 4) -> float:
    peak, segs = _peak_chunks(x)
    if segs:
        peak = max(peak, max(_oversampled_peak(seg, oversample) for seg in segs))
    return peak


def true_peak_db(audio: np.ndarray, oversample: int = 4) -> float:
    """真峰值（dBTP），4× 带限过采样。"""
    arr = np.asarray(audio, dtype=np.float64)
    if arr.size == 0:
        return _SILENCE_DB
    if arr.ndim == 1:
        arr = arr[:, None]
    peak = 0.0
    jobs: list[np.ndarray] = []
    for ch in range(arr.shape[1]):
        ch_peak, segs = _peak_chunks(arr[:, ch])
        if ch_peak > peak:
            peak = ch_peak
        jobs.extend(segs)
    if jobs:
        workers = min(4, os.cpu_count() or 1, len(jobs))
        if workers >= 2:
            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="farismc-tp") as pool:
                chunk_peaks = list(pool.map(lambda seg: _oversampled_peak(seg, oversample), jobs))
        else:
            chunk_peaks = [_oversampled_peak(seg, oversample) for seg in jobs]
        if chunk_peaks:
            peak = max(peak, max(chunk_peaks))
    if peak <= 1e-12:
        return _SILENCE_DB
    return 20.0 * math.log10(peak)


def analyze_loudness(audio: np.ndarray, sr: int) -> dict:
    """综合响度分析：采样峰值、真峰值与积分响度。"""
    arr = np.asarray(audio, dtype=np.float32)
    n = len(arr)
    return {
        "peak_db": peak_db(arr),
        "true_peak_db": true_peak_db(arr),
        "lufs": integrated_lufs(arr, sr),
        "duration": n / float(sr) if sr else 0.0,
    }
