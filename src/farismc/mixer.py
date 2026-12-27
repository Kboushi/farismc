"""混音 DSP：三段均衡（FFT 频域）、压缩器（控制速率包络）、侧链 / 高通滤波与自动化曲线采样。"""
from __future__ import annotations

import math
import threading
from collections import OrderedDict

import numpy as np

from .model import CompSettings, EQSettings

COMP_KNEE_DB = 6.0
_EQ_TAIL_SECONDS = 0.5  # 均衡 FFT 末尾补零，避免循环卷积回卷
_PEAK_ATTACK_HZ = 690.0  # 压缩器控制速率（约 1.45 ms @ 44.1 kHz）
_EQ_AUTO_BLOCK = 4096  # 自动化均衡的分块大小（50% 重叠 Hann）


def _biquad(kind: str, f0: float, gain_db: float, q: float, sr: float) -> tuple[float, float, float, float, float]:
    """RBJ 双二阶系数，返回归一化后的 (b0, b1, b2, a1, a2)。"""
    a = 10.0 ** (gain_db / 40.0)
    w0 = 2.0 * math.pi * max(1.0, min(float(f0), sr * 0.49)) / sr
    cos_w0 = math.cos(w0)
    sin_w0 = math.sin(w0)
    if kind == "peak":
        alpha = sin_w0 / (2.0 * max(0.05, float(q)))
        b0 = 1.0 + alpha * a
        b1 = -2.0 * cos_w0
        b2 = 1.0 - alpha * a
        a0 = 1.0 + alpha / a
        a1 = -2.0 * cos_w0
        a2 = 1.0 - alpha / a
    else:
        alpha = sin_w0 / 2.0 * math.sqrt(2.0)  # 架式斜率 S = 1
        two_sqrt_a_alpha = 2.0 * math.sqrt(a) * alpha
        if kind == "low_shelf":
            b0 = a * ((a + 1.0) - (a - 1.0) * cos_w0 + two_sqrt_a_alpha)
            b1 = 2.0 * a * ((a - 1.0) - (a + 1.0) * cos_w0)
            b2 = a * ((a + 1.0) - (a - 1.0) * cos_w0 - two_sqrt_a_alpha)
            a0 = (a + 1.0) + (a - 1.0) * cos_w0 + two_sqrt_a_alpha
            a1 = -2.0 * ((a - 1.0) + (a + 1.0) * cos_w0)
            a2 = (a + 1.0) + (a - 1.0) * cos_w0 - two_sqrt_a_alpha
        else:
            b0 = a * ((a + 1.0) + (a - 1.0) * cos_w0 + two_sqrt_a_alpha)
            b1 = -2.0 * a * ((a - 1.0) + (a + 1.0) * cos_w0)
            b2 = a * ((a + 1.0) + (a - 1.0) * cos_w0 - two_sqrt_a_alpha)
            a0 = (a + 1.0) - (a - 1.0) * cos_w0 + two_sqrt_a_alpha
            a1 = 2.0 * ((a - 1.0) - (a + 1.0) * cos_w0)
            a2 = (a + 1.0) - (a - 1.0) * cos_w0 - two_sqrt_a_alpha
    return (b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0)


def _response(coeffs: tuple[float, float, float, float, float], freqs: np.ndarray, sr: float) -> np.ndarray:
    b0, b1, b2, a1, a2 = coeffs
    z1 = np.exp(-2j * math.pi * np.asarray(freqs, dtype=np.float64) / sr)
    z2 = z1 * z1
    return (b0 + b1 * z1 + b2 * z2) / (1.0 + a1 * z1 + a2 * z2)


def eq_has_gains(eq: EQSettings | None) -> bool:
    if eq is None:
        return False
    return abs(eq.low_gain) > 1e-9 or abs(eq.mid_gain) > 1e-9 or abs(eq.high_gain) > 1e-9


def eq_filters(eq: EQSettings, sr: float) -> list[tuple[float, float, float, float, float]]:
    filters: list[tuple[float, float, float, float, float]] = []
    if abs(eq.low_gain) > 1e-9:
        filters.append(_biquad("low_shelf", eq.low_freq, eq.low_gain, 0.7071, sr))
    if abs(eq.mid_gain) > 1e-9:
        filters.append(_biquad("peak", eq.mid_freq, eq.mid_gain, eq.mid_q, sr))
    if abs(eq.high_gain) > 1e-9:
        filters.append(_biquad("high_shelf", eq.high_freq, eq.high_gain, 0.7071, sr))
    return filters


def eq_magnitude_db(eq: EQSettings, freqs, sr: float = 44100.0) -> np.ndarray:
    """三段均衡在给定频率处的幅度响应（dB）。"""
    freqs = np.asarray(freqs, dtype=np.float64)
    h = np.ones(freqs.shape, dtype=np.complex128)
    for coeffs in eq_filters(eq, sr):
        h *= _response(coeffs, freqs, sr)
    return 20.0 * np.log10(np.maximum(np.abs(h), 1e-12))


_EQ_RESPONSE_CACHE: "OrderedDict[tuple, np.ndarray]" = OrderedDict()
_EQ_RESPONSE_CACHE_MAX = 4
_EQ_RESPONSE_LOCK = threading.RLock()


def _fast_fft_len(n: int) -> int:
    """不小于 n 的最小 2/3/5 平滑长度（FFT 比下一个 2 的幂更快、更省内存）。"""
    if n <= 16:
        return 16
    best = 1 << (n - 1).bit_length()
    p5 = 1
    while p5 < best:
        p35 = p5
        while p35 < best:
            value = p35
            while value < n:
                value *= 2
            if value < best:
                best = value
            p35 *= 3
        p5 *= 5
    return best


def _eq_response_cached(eq: EQSettings, sr: float, nfft: int) -> np.ndarray:
    filters = tuple(eq_filters(eq, sr))
    key = (int(nfft), round(float(sr), 4), filters)
    with _EQ_RESPONSE_LOCK:
        hit = _EQ_RESPONSE_CACHE.get(key)
        if hit is not None:
            _EQ_RESPONSE_CACHE.move_to_end(key)
            return hit
    freqs = np.fft.rfftfreq(nfft, 1.0 / sr)
    h = np.ones(freqs.shape[0], dtype=np.complex128)
    for coeffs in filters:
        h *= _response(coeffs, freqs, sr)
    h = h.astype(np.complex64)
    with _EQ_RESPONSE_LOCK:
        _EQ_RESPONSE_CACHE[key] = h
        while len(_EQ_RESPONSE_CACHE) > _EQ_RESPONSE_CACHE_MAX:
            _EQ_RESPONSE_CACHE.popitem(last=False)
    return h


def apply_eq(mono: np.ndarray, sr: float, eq: EQSettings | None) -> np.ndarray:
    """对单声道信号应用三段均衡；未启用或无增益时原样返回（逐样本不变）。"""
    if eq is None or not eq.enabled or not eq_has_gains(eq):
        return mono
    n = len(mono)
    if n == 0:
        return mono
    tail = int(min(n, _EQ_TAIL_SECONDS * sr))
    nfft = _fast_fft_len(n + tail)
    nfft = max(nfft, 16)
    h = _eq_response_cached(eq, sr, nfft)
    dtype = np.float32 if mono.dtype == np.float32 else np.float64
    x = np.zeros(nfft, dtype=dtype)
    x[:n] = mono
    y = np.fft.irfft(np.fft.rfft(x) * h, nfft)[:n]
    return y.astype(dtype, copy=False)


def _block_peaks(mono: np.ndarray, hop: int) -> np.ndarray:
    n = len(mono)
    blocks = (n + hop - 1) // hop
    padded = np.zeros(blocks * hop, dtype=np.float64)
    padded[:n] = np.abs(mono)
    return padded.reshape(blocks, hop).max(axis=1)


def comp_active(comp: CompSettings | None) -> bool:
    return bool(comp is not None and comp.enabled and comp.ratio > 1.0)


def compressor_gain_curve(
    mono: np.ndarray,
    sr: float,
    comp: CompSettings | None,
    sidechain: np.ndarray | None = None,
    threshold_curve: np.ndarray | None = None,
) -> np.ndarray:
    """返回逐样本线性增益（含补偿增益）；未启用或压缩比 ≤ 1 时全为 1。

    sidechain：侧链检测信号（长度与 mono 相同，仅驱动增益衰减，不进入输出）；
    comp.sidechain_hp > 0 时先对侧链信号做高通，压低低频对检测的影响。
    threshold_curve：逐样本阈值（dB），给出时替代 comp.threshold。
    """
    n = len(mono)
    ones = np.ones(n, dtype=np.float64)
    if not comp_active(comp) or n == 0:
        return ones
    assert comp is not None
    detector = mono
    if sidechain is not None and comp.sidechain:
        sc = np.asarray(sidechain)
        if len(sc) != n:
            fixed = np.zeros(n, dtype=np.float64)
            m = min(n, len(sc))
            if m > 0:
                fixed[:m] = sc[:m]
            sc = fixed
        if comp.sidechain_hp > 0:
            sc = apply_highpass(sc, sr, comp.sidechain_hp)
        detector = sc
    hop = max(1, int(round(sr / _PEAK_ATTACK_HZ)))
    peaks = _block_peaks(detector, hop)
    slope = 1.0 - 1.0 / float(comp.ratio)
    threshold = float(comp.threshold)
    half_knee = COMP_KNEE_DB / 2.0
    control_rate = sr / hop
    attack = math.exp(-1.0 / max(1e-4, float(comp.attack) * control_rate))
    release = math.exp(-1.0 / max(1e-4, float(comp.release) * control_rate))
    makeup = 10.0 ** (float(comp.makeup) / 20.0)
    thr_arr = None
    if threshold_curve is not None:
        thr_arr = np.asarray(threshold_curve, dtype=np.float64)
        if thr_arr.ndim > 0 and thr_arr.size < n:
            thr_arr = np.concatenate([thr_arr, np.full(n - thr_arr.size, thr_arr[-1] if thr_arr.size else threshold)])
    count = len(peaks)
    envs = np.empty(count, dtype=np.float64)
    env = 0.0
    for i in range(count):
        peak = float(peaks[i])
        coef = attack if peak > env else release
        env = coef * env + (1.0 - coef) * peak
        envs[i] = env
    level_db = np.where(envs > 1e-9, 20.0 * np.log10(np.maximum(envs, 1e-9)), -180.0)
    if thr_arr is not None:
        if thr_arr.ndim == 0:
            threshold_values = np.full(count, float(thr_arr), dtype=np.float64)
        else:
            idx = np.minimum(n - 1, ((np.arange(count, dtype=np.float64) + 0.5) * hop).astype(np.int64))
            threshold_values = thr_arr[idx]
    else:
        threshold_values = np.full(count, threshold, dtype=np.float64)
    over = level_db - threshold_values
    knee = over + half_knee
    reduction = np.where(
        over <= -half_knee,
        0.0,
        np.where(over >= half_knee, slope * over, slope * knee * knee / (2.0 * COMP_KNEE_DB)),
    )
    gains = np.power(10.0, -reduction / 20.0) * makeup
    centers = (np.arange(count, dtype=np.float64) + 0.5) * hop - 0.5
    centers = np.clip(centers, 0.0, max(0.0, n - 1))
    return np.interp(np.arange(n, dtype=np.float64), centers, gains)


def apply_compressor(
    mono: np.ndarray,
    sr: float,
    comp: CompSettings | None,
    sidechain: np.ndarray | None = None,
    threshold_curve: np.ndarray | None = None,
) -> np.ndarray:
    """对单声道信号应用压缩器；未启用或压缩比 ≤ 1 时原样返回。"""
    if not comp_active(comp) or len(mono) == 0:
        return mono
    curve = compressor_gain_curve(mono, sr, comp, sidechain=sidechain, threshold_curve=threshold_curve)
    out = mono.astype(np.float64) * curve
    return out.astype(mono.dtype, copy=False)


def _highpass_coeffs(freq: float, sr: float) -> tuple[float, float, float, float, float]:
    """RBJ 二阶高通（Butterworth Q = 0.7071）。"""
    f0 = max(1.0, min(float(freq), sr * 0.49))
    w0 = 2.0 * math.pi * f0 / sr
    cos_w0 = math.cos(w0)
    sin_w0 = math.sin(w0)
    alpha = sin_w0 / (2.0 * 0.7071)
    b0 = (1.0 + cos_w0) / 2.0
    b1 = -(1.0 + cos_w0)
    b2 = (1.0 + cos_w0) / 2.0
    a0 = 1.0 + alpha
    a1 = -2.0 * cos_w0
    a2 = 1.0 - alpha
    return (b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0)


def highpass_magnitude_db(freqs, cutoff: float, sr: float = 44100.0) -> np.ndarray:
    """二阶高通在给定频率处的幅度响应（dB）。"""
    f = np.asarray(freqs, dtype=np.float64)
    h = _response(_highpass_coeffs(cutoff, sr), f, sr)
    return 20.0 * np.log10(np.maximum(np.abs(h), 1e-12))


def apply_highpass(mono: np.ndarray, sr: float, cutoff: float) -> np.ndarray:
    """对单声道信号做二阶高通滤波（FFT 频域）；cutoff <= 0 时原样返回。"""
    if cutoff is None or float(cutoff) <= 0.0 or len(mono) == 0:
        return mono
    n = len(mono)
    tail = int(min(n, _EQ_TAIL_SECONDS * sr))
    nfft = max(16, 1 << (n + tail - 1).bit_length())
    x = np.zeros(nfft, dtype=np.float64)
    x[:n] = mono
    spec = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(nfft, 1.0 / sr)
    h = _response(_highpass_coeffs(cutoff, sr), freqs, sr)
    y = np.fft.irfft(spec * h, nfft)[:n]
    return y.astype(np.float32 if mono.dtype == np.float32 else mono.dtype, copy=False)


def _eq_response_for_gains(
    gains: tuple[float, float, float], eq: EQSettings, freqs: np.ndarray, sr: float
) -> np.ndarray:
    tmp = EQSettings(
        enabled=True,
        low_gain=gains[0],
        low_freq=eq.low_freq,
        mid_gain=gains[1],
        mid_freq=eq.mid_freq,
        mid_q=eq.mid_q,
        high_gain=gains[2],
        high_freq=eq.high_freq,
    )
    h = np.ones(freqs.shape[0], dtype=np.complex128)
    for coeffs in eq_filters(tmp, sr):
        h *= _response(coeffs, freqs, sr)
    return h


def apply_eq_automated(
    mono: np.ndarray,
    sr: float,
    eq: EQSettings | None,
    low_curve: np.ndarray | None = None,
    mid_curve: np.ndarray | None = None,
    high_curve: np.ndarray | None = None,
) -> np.ndarray:
    """三段增益随时间变化的三段均衡：50% 重叠 Hann 分块 FFT，系数取每块中心处的增益。"""
    n = len(mono)
    if eq is None or n == 0:
        return mono
    base = (float(eq.low_gain), float(eq.mid_gain), float(eq.high_gain))
    curves: list[np.ndarray] = []
    for curve, b in zip((low_curve, mid_curve, high_curve), base):
        if curve is None:
            curves.append(np.full(n, b, dtype=np.float64))
        else:
            arr = np.asarray(curve, dtype=np.float64)
            if arr.size < n:
                arr = np.concatenate([arr, np.full(n - arr.size, arr[-1] if arr.size else b)])
            curves.append(arr[:n])
    if all(float(np.ptp(c)) < 1e-9 for c in curves):
        tmp = EQSettings(
            enabled=True,
            low_gain=float(curves[0][0]),
            low_freq=eq.low_freq,
            mid_gain=float(curves[1][0]),
            mid_freq=eq.mid_freq,
            mid_q=eq.mid_q,
            high_gain=float(curves[2][0]),
            high_freq=eq.high_freq,
        )
        return apply_eq(mono, sr, tmp)
    block = _EQ_AUTO_BLOCK
    hop = block // 2
    nfft = block * 2
    win = 0.5 - 0.5 * np.cos(2.0 * np.pi * np.arange(block) / block)
    freqs = np.fft.rfftfreq(nfft, 1.0 / sr)
    x = mono.astype(np.float64, copy=False)
    out = np.zeros(n + block, dtype=np.float64)
    last_gains: tuple[float, float, float] | None = None
    h = np.ones(freqs.shape[0], dtype=np.complex128)
    for start in range(0, n, hop):
        seg = np.zeros(block, dtype=np.float64)
        chunk = x[start:start + block]
        seg[:len(chunk)] = chunk
        seg *= win
        center = min(n - 1, start + hop)
        gains = (
            round(float(curves[0][center]), 2),
            round(float(curves[1][center]), 2),
            round(float(curves[2][center]), 2),
        )
        if gains != last_gains:
            h = _eq_response_for_gains(gains, eq, freqs, sr)
            last_gains = gains
        y = np.fft.irfft(np.fft.rfft(seg, nfft) * h, nfft)[:block]
        out[start:start + block] += y * win
    return out[:n].astype(np.float32 if mono.dtype == np.float32 else mono.dtype, copy=False)


def automation_values(points, mode: str, beats: np.ndarray, default: float = 0.0, beziers=None) -> np.ndarray:
    """按拍位置采样自动化曲线（linear / hold / ease / bezier），超出首尾节点时取端点值。"""
    b = np.asarray(beats, dtype=np.float64)
    if not points:
        return np.full(b.shape, float(default), dtype=np.float64)
    bp = np.array([float(p[0]) for p in points], dtype=np.float64)
    vp = np.array([float(p[1]) for p in points], dtype=np.float64)
    if bp.size == 1:
        return np.full(b.shape, float(vp[0]), dtype=np.float64)
    if mode == "hold":
        idx = np.clip(np.searchsorted(bp, b, side="right") - 1, 0, bp.size - 1)
        return vp[idx]
    if mode in ("ease", "bezier"):
        idx = np.clip(np.searchsorted(bp, b, side="right") - 1, 0, bp.size - 2)
        b0 = bp[idx]
        b1 = bp[idx + 1]
        span = np.maximum(b1 - b0, 1e-9)
        x = np.clip((b - b0) / span, 0.0, 1.0)
        if mode == "ease":
            x = x * x * (3.0 - 2.0 * x)
        else:
            pairs = np.empty((bp.size - 1, 2), dtype=np.float64)
            pairs[:, 0] = 0.0
            pairs[:, 1] = 1.0
            items = beziers if isinstance(beziers, (list, tuple)) else []
            for i in range(min(len(items), bp.size - 1)):
                item = items[i]
                if isinstance(item, (list, tuple)) and len(item) >= 2:
                    try:
                        pairs[i, 0] = float(item[0])
                        pairs[i, 1] = float(item[1])
                    except (TypeError, ValueError):
                        pass
            pairs = np.clip(pairs, -0.5, 1.5)
            h1 = pairs[idx, 0]
            h2 = pairs[idx, 1]
            u = 1.0 - x
            x = 3.0 * u * u * x * h1 + 3.0 * u * x * x * h2 + x * x * x
        out = vp[idx] + (vp[idx + 1] - vp[idx]) * x
        out = np.where(b < bp[0], vp[0], out)
        out = np.where(b >= bp[-1], vp[-1], out)
        return out
    return np.interp(b, bp, vp, left=float(vp[0]), right=float(vp[-1]))


def apply_compressor_stereo(buf: np.ndarray, sr: float, comp: CompSettings | None) -> np.ndarray:
    """立体声联动压缩：用左右声道绝对值较大者做检测，两侧施加同一增益曲线。"""
    if not comp_active(comp) or len(buf) == 0:
        return buf
    detector = np.maximum(np.abs(buf[:, 0]), np.abs(buf[:, 1])).astype(np.float64)
    curve = compressor_gain_curve(detector, sr, comp)
    out = buf.astype(np.float64) * curve[:, None]
    return out.astype(buf.dtype, copy=False)


# ---------- v0.6 通道条内置预设 ----------
PRESET_KEYS: tuple[str, ...] = ("flat", "vocal", "drum", "bass", "piano")
PRESET_LABELS: dict[str, str] = {
    "flat": "平直",
    "vocal": "人声",
    "drum": "鼓组",
    "bass": "贝斯",
    "piano": "钢琴",
}
EQ_PRESETS: dict[str, dict] = {
    "flat": dict(enabled=False, low_gain=0.0, low_freq=120.0, mid_gain=0.0, mid_freq=1000.0, mid_q=1.0,
                 high_gain=0.0, high_freq=6000.0),
    "vocal": dict(enabled=True, low_gain=-2.0, low_freq=120.0, mid_gain=2.0, mid_freq=3000.0, mid_q=1.2,
                  high_gain=3.0, high_freq=8000.0),
    "drum": dict(enabled=True, low_gain=3.0, low_freq=80.0, mid_gain=-2.0, mid_freq=400.0, mid_q=1.0,
                 high_gain=3.0, high_freq=6000.0),
    "bass": dict(enabled=True, low_gain=4.0, low_freq=100.0, mid_gain=-1.0, mid_freq=800.0, mid_q=1.0,
                 high_gain=-2.0, high_freq=4000.0),
    "piano": dict(enabled=True, low_gain=2.0, low_freq=150.0, mid_gain=0.0, mid_freq=1000.0, mid_q=1.0,
                  high_gain=2.0, high_freq=7000.0),
}
COMP_PRESETS: dict[str, dict] = {
    "flat": dict(enabled=False, threshold=-18.0, ratio=4.0, attack=0.01, release=0.15, makeup=0.0),
    "vocal": dict(enabled=True, threshold=-18.0, ratio=3.0, attack=0.01, release=0.15, makeup=2.0),
    "drum": dict(enabled=True, threshold=-14.0, ratio=4.0, attack=0.005, release=0.08, makeup=3.0),
    "bass": dict(enabled=True, threshold=-16.0, ratio=3.5, attack=0.015, release=0.12, makeup=2.0),
    "piano": dict(enabled=True, threshold=-20.0, ratio=2.0, attack=0.02, release=0.2, makeup=1.0),
}
