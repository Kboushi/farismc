"""录音设备噪音处理：高通滤波、电源哼声消除、谱降噪、噪声门与场景预设。

所有处理只衰减不放大，纯 NumPy 实现（无额外依赖），输入输出均为 float32：
- 高通：零相位 4 阶巴特沃斯响应，去除空调/桌面震动/近讲喷麦的低频轰鸣；
- 哼声：自动判断 50 Hz 还是 60 Hz 电源哼声，在基频与 2~4 次谐波做窄带陷波；
- 谱降噪：STFT 维纳增益 + 频点下限，底噪谱可用「采集环境底噪」或自动从最安静片段估计；
- 噪声门：向下扩展器（联动声道），阈值 = 检测到的底噪 + 相对余量，避免固定阈值忽高忽低；
- 预设：人声 / 语音 / 乐器 / 环境背景 / 强力降噪，覆盖唱歌、旁白、乐器与背景声录制。
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

N_FFT = 2048
HOP = 512
GATE_MIN_DYNAMIC_RANGE_DB = 10.0

SPECTRAL_FFT_CHOICES = (1024, 2048, 4096)
HIGHPASS_ORDER_CHOICES = (2, 4, 6)
HUM_HARMONICS_RANGE = (1, 8)
GATE_RATIO_RANGE = (1.2, 10.0)
GATE_ATTACK_RANGE_MS = (0.5, 50.0)
GATE_HOLD_RANGE_MS = (0, 300)
GATE_RELEASE_RANGE_MS = (20, 1000)
GATE_RANGE_RANGE_DB = (10, 90)
DECLICK_RANGE_PCT = (0, 100)
DEESS_RANGE_DB = (0, 12)
MIX_RANGE_PCT = (0, 100)
ADAPT_RANGE_PCT = (0, 100)


@dataclass(frozen=True)
class NoiseSettings:
    """一次录音的噪音处理参数（界面上由预设 + 普通/专业微调得到）。"""

    preset: str = "vocal"
    highpass_hz: float = 80.0
    hum_mode: str = "auto"  # "off" | "auto" | "50" | "60"
    reduction_db: float = 12.0  # 谱降噪量（噪声段最多衰减多少 dB），0 为关闭
    gate_margin_db: float = 6.0  # 噪声门阈值 = 底噪 + 该值，0 为关闭
    # 专业参数（默认值保持与基础版本一致）
    mix: float = 1.0  # 干湿混合 0..1，1 为完全处理
    highpass_order: int = 4
    hum_harmonics: int = 4
    spectral_fft: int = 2048
    stereo_link: bool = True  # 左右声道联动，保持声像
    adapt: float = 0.0  # 自适应底噪 0..1
    gate_ratio: float = 3.5
    gate_attack_ms: float = 3.0
    gate_hold_ms: float = 0.0
    gate_release_ms: float = 140.0
    gate_range_db: float = 60.0
    declick: float = 0.0  # 去咔哒 0..1
    deess_db: float = 0.0  # 去齿音最大衰减 dB，0 为关闭


PRESET_KEYS: tuple[str, ...] = ("off", "vocal", "speech", "instrument", "ambient", "strong")

_PRESETS: dict[str, NoiseSettings] = {
    "off": NoiseSettings("off", 0.0, "off", 0.0, 0.0),
    "vocal": NoiseSettings("vocal", 80.0, "auto", 12.0, 6.0),
    "speech": NoiseSettings("speech", 100.0, "auto", 18.0, 5.0),
    "instrument": NoiseSettings("instrument", 60.0, "auto", 8.0, 0.0),
    "ambient": NoiseSettings("ambient", 40.0, "auto", 6.0, 0.0),
    "strong": NoiseSettings("strong", 120.0, "auto", 24.0, 6.0),
}

REDUCTION_RANGE_DB = (0, 36)
GATE_MARGIN_RANGE_DB = (0, 24)
HIGHPASS_RANGE_HZ = (0, 300)


def preset_settings(key: str) -> NoiseSettings:
    return _PRESETS.get(key, _PRESETS["vocal"])


def settings_active(settings: NoiseSettings) -> bool:
    if settings.preset == "off":
        return False
    return (
        settings.highpass_hz > 0.05
        or settings.hum_mode in ("auto", "50", "60")
        or settings.reduction_db > 0.05
        or settings.gate_margin_db > 0.05
        or settings.declick > 0.005
        or settings.deess_db > 0.05
    )


# ------------------------------------------------------------------ 电平分析
def _mono(audio) -> np.ndarray:
    x = np.asarray(audio, dtype=np.float64)
    if x.ndim == 1:
        return x
    if x.size == 0:
        return np.zeros(0, dtype=np.float64)
    return x.mean(axis=1)


def _frame_rms(mono: np.ndarray, sr: int, frame_s: float = 0.03) -> np.ndarray:
    frame = max(16, int(sr * frame_s))
    if len(mono) < frame:
        return np.array([max(1e-10, float(np.sqrt(np.mean(mono * mono))))])
    count = len(mono) // frame
    block = mono[: count * frame].reshape(count, frame)
    return np.sqrt(np.mean(block * block, axis=1) + 1e-20)


def noise_floor_db(audio, sr: int) -> float:
    """以 30 ms 帧 RMS 最安静的 10% 分位数估计底噪（dBFS）。"""
    mono = _mono(audio)
    if mono.size == 0 or sr <= 0:
        return -120.0
    frames = np.sort(_frame_rms(mono, int(sr)))
    k = max(1, min(len(frames), int(np.ceil(len(frames) * 0.1))))
    quiet = frames[:k]
    rms = max(1e-6, float(np.sqrt(np.mean(quiet * quiet))))
    return float(20.0 * np.log10(rms))


def _dynamic_range_db(audio, sr: int) -> float:
    mono = _mono(audio)
    if mono.size == 0 or sr <= 0:
        return 0.0
    frames = _frame_rms(mono, int(sr))
    if len(frames) < 4:
        return 0.0
    lo, hi = np.percentile(frames, [10.0, 90.0])
    return float(20.0 * np.log10(max(hi, 1e-9) / max(lo, 1e-9)))


# ------------------------------------------------------------------ 底噪谱
def _stft(x: np.ndarray, w: np.ndarray, hop: int, n_frames: int) -> np.ndarray:
    n_fft = len(w)
    pad = n_fft
    xp = np.zeros(n_fft + (n_frames - 1) * hop, dtype=np.float64)
    xp[pad:pad + len(x)] = x
    frames = np.lib.stride_tricks.sliding_window_view(xp, n_fft)[::hop][:n_frames]
    return np.fft.rfft(frames * w[None, :], axis=1)


def _istft(spec: np.ndarray, w: np.ndarray, hop: int, pad: int, length: int) -> np.ndarray:
    n_fft = len(w)
    frames = np.fft.irfft(spec, n=n_fft, axis=1) * w[None, :]
    total = hop * (len(frames) - 1) + n_fft
    out = np.zeros(total, dtype=np.float64)
    norm = np.zeros(total, dtype=np.float64)
    w2 = w * w
    for i in range(len(frames)):
        s = i * hop
        out[s:s + n_fft] += frames[i]
        norm[s:s + n_fft] += w2
    out /= np.maximum(norm, 1e-8)
    return out[pad:pad + length]


def capture_noise_profile(audio, sr: int | None = None) -> np.ndarray:
    """从一段纯环境底噪录音估计每个频点的平均幅度谱（供谱降噪使用）。"""
    mono = _mono(audio)
    if mono.size < N_FFT // 4:
        return np.zeros(N_FFT // 2 + 1, dtype=np.float32)
    w = np.hanning(N_FFT)
    n_frames = 1 + (len(mono) + 2 * N_FFT) // HOP
    spec = _stft(mono, w, HOP, n_frames)
    return np.abs(spec).mean(axis=0).astype(np.float32)


def resample_noise_profile(profile, sr_from: int, sr_to: int) -> np.ndarray:
    """底噪谱按采样率重映射（采集底噪与实际录音采样率不同时使用）。"""
    p = np.asarray(profile, dtype=np.float64).ravel()
    if not p.size or not sr_from or not sr_to or int(sr_from) == int(sr_to):
        return p.astype(np.float32)
    bins = p.size
    freqs_from = np.linspace(0.0, 0.5 * float(sr_from), bins)
    freqs_to = np.linspace(0.0, 0.5 * float(sr_to), bins)
    return np.interp(freqs_to, freqs_from, p, left=p[0], right=p[-1]).astype(np.float32)


def _match_profile(profile, bins: int) -> np.ndarray:
    p = np.asarray(profile, dtype=np.float64).ravel()
    if p.size == bins:
        return p.copy()
    if p.size == 0:
        return np.zeros(bins, dtype=np.float64)
    src = np.linspace(0.0, 1.0, p.size)
    dst = np.linspace(0.0, 1.0, bins)
    return np.interp(dst, src, p)


def _auto_noise_mag(mag: np.ndarray) -> np.ndarray:
    """从最安静的 12% 帧估计底噪幅度谱；整段都是持续声音时限制估计值，避免压掉主体。"""
    power = mag * mag
    energy = power.mean(axis=1)
    n = len(energy)
    if n <= 4:
        return mag.mean(axis=0)
    k = max(3, min(int(round(n * 0.12)), max(1, n // 2)))
    idx = np.argpartition(energy, k - 1)[:k]
    base = mag[idx].mean(axis=0)
    est_power = float(np.mean(base * base))
    cap = 0.25 * float(np.median(energy))
    if est_power > cap > 0.0:
        base = base * float(np.sqrt(cap / est_power))
    return base


def _adaptive_noise_mag(mag: np.ndarray, sr: int, hop: int, base: np.ndarray) -> np.ndarray:
    """分块最小值跟踪底噪，跟随环境噪声的缓慢变化（只上调、不压低主体）。"""
    n_frames = len(mag)
    if n_frames < 8 or sr <= 0 or hop <= 0:
        return base[None, :].repeat(n_frames, axis=0)
    block = max(4, int(round(0.2 * sr / hop)))
    n_blocks = int(np.ceil(n_frames / block))
    if n_blocks < 2:
        return base[None, :].repeat(n_frames, axis=0)
    pad = n_blocks * block - n_frames
    padded = np.pad(mag, ((0, pad), (0, 0)), mode="edge") if pad else mag
    blocks = padded.reshape(n_blocks, block, -1)
    k = max(1, int(round(block * 0.25)))
    # 25% 分位均值 ≈ 瑞利分布均值的 0.39 倍，乘 2.55 校准回噪声平均幅度
    part = np.partition(blocks, k - 1, axis=1)[:, :k, :].mean(axis=1) * 2.55
    tracked_blocks = part.copy()
    for i in range(1, n_blocks):
        prev = tracked_blocks[i - 1]
        cur = part[i]
        tracked_blocks[i] = np.where(cur > prev, prev + 0.5 * (cur - prev), prev + 0.15 * (cur - prev))
    tracked = np.repeat(tracked_blocks, block, axis=0)[:n_frames]
    base_b = np.maximum(base, 1e-9)[None, :]
    tracked = np.clip(tracked, base_b, base_b * 3.0)
    return np.maximum(base_b, tracked)


def _smooth_gain(g: np.ndarray) -> np.ndarray:
    """频点 3 点平滑 + 时间一阶平滑（快速打开、缓慢关闭），减少音乐噪声。"""
    out = g.copy()
    if out.shape[1] >= 3:
        out[:, 1:-1] = 0.25 * g[:, :-2] + 0.5 * g[:, 1:-1] + 0.25 * g[:, 2:]
    prev = out[0]
    for i in range(1, len(out)):
        cur = out[i]
        out[i] = np.maximum(cur, 0.6 * prev + 0.4 * cur)
        prev = out[i]
    return out


def _spectral_gain(
    power: np.ndarray,
    mag: np.ndarray,
    sr: int,
    hop: int,
    reduction_db: float,
    profile,
    adapt: float,
) -> np.ndarray:
    floor = float(10.0 ** (-max(0.0, min(60.0, float(reduction_db))) / 20.0))
    nm = np.asarray(_match_profile(profile, mag.shape[1]) if profile is not None else _auto_noise_mag(mag), dtype=np.float64)
    if nm.size >= 3:
        nm = 0.25 * np.concatenate([nm[:1], nm[:-1]]) + 0.5 * nm + 0.25 * np.concatenate([nm[1:], nm[-1:]])
    nm = np.maximum(nm, 1e-9)
    beta = 1.6
    if adapt > 0.005:
        tracked = _adaptive_noise_mag(mag, sr, hop, nm)
        nm_t = (1.0 - adapt) * nm[None, :] + adapt * tracked
        if nm_t.shape[1] >= 3:
            sm = nm_t.copy()
            sm[:, 1:-1] = 0.25 * nm_t[:, :-2] + 0.5 * nm_t[:, 1:-1] + 0.25 * nm_t[:, 2:]
            nm_t = sm
        g2 = 1.0 - beta * (nm_t * nm_t) / np.maximum(power, 1e-18)
    else:
        g2 = 1.0 - beta * (nm * nm)[None, :] / np.maximum(power, 1e-18)
    g = np.sqrt(np.clip(g2, floor * floor, 1.0))
    return _smooth_gain(g)


def _spectral_denoise_channels(
    y: np.ndarray,
    sr: int,
    reduction_db: float,
    profile,
    *,
    n_fft: int = N_FFT,
    stereo_link: bool = True,
    adapt: float = 0.0,
) -> np.ndarray:
    n, ch = y.shape
    n_fft = int(n_fft) if int(n_fft) in SPECTRAL_FFT_CHOICES else N_FFT
    hop = max(1, n_fft // 4)
    if n < n_fft // 8:
        return y.copy()
    w = np.hanning(n_fft)
    n_frames = 1 + (n + 2 * n_fft) // hop
    specs: list[np.ndarray] = []
    powers: list[np.ndarray] = []
    for c in range(ch):
        s = _stft(y[:, c], w, hop, n_frames)
        specs.append(s)
        powers.append(s.real * s.real + s.imag * s.imag)
    out = np.empty_like(y)
    if stereo_link or ch == 1:
        power = powers[0] if ch == 1 else sum(powers) / float(ch)
        mag = np.sqrt(power)
        g = _spectral_gain(power, mag, sr, hop, reduction_db, profile, float(adapt))
        for c in range(ch):
            out[:, c] = _istft(specs[c] * g, w, hop, n_fft, n)
        return out
    for c in range(ch):
        power = powers[c]
        mag = np.sqrt(power)
        g = _spectral_gain(power, mag, sr, hop, reduction_db, profile, float(adapt))
        out[:, c] = _istft(specs[c] * g, w, hop, n_fft, n)
    return out


# ------------------------------------------------------------------ 修复
def _declick_channels(y: np.ndarray, sr: int, strength: float) -> np.ndarray:
    """去除极短的脉冲咔哒声（麦克风磕碰、静电），用邻近样本插值替换。"""
    s = float(np.clip(strength, 0.0, 1.0))
    if s <= 0.0 or len(y) < 32 or sr <= 0:
        return y
    out = y.copy()
    max_run = max(1, int(sr * 0.004))
    k = 12.0 - 7.0 * s
    for c in range(out.shape[1]):
        x = out[:, c]
        for _ in range(2):
            pred = np.empty_like(x)
            pred[1:-1] = 0.5 * (x[:-2] + x[2:])
            pred[0] = x[1]
            pred[-1] = x[-2]
            err = x - pred
            med = float(np.median(err))
            sigma = 1.4826 * float(np.median(np.abs(err - med)))
            if sigma <= 0.0:
                break
            thresh = max(k * sigma, 1e-4)
            bad = np.abs(err) > thresh
            if not bad.any():
                break
            idx = np.flatnonzero(bad)
            breaks = np.where(np.diff(idx) > 1)[0] + 1
            changed = False
            for run in np.split(idx, breaks):
                if len(run) > max_run:
                    continue
                i0 = int(run[0])
                i1 = int(run[-1])
                if i0 <= 0 or i1 >= len(x) - 1:
                    continue
                left = i0 - 1
                right = i1 + 1
                span = right - left
                x[left + 1:right] = x[left] + (x[right] - x[left]) * (np.arange(1, span) / float(span))
                changed = True
            if not changed:
                break
        out[:, c] = x
    return out


def _band_weight(freqs: np.ndarray, sr: int) -> np.ndarray:
    """去齿音频带权重：4.5~10 kHz 全权重，两侧余弦过渡。"""
    hi = min(12000.0, sr * 0.45)
    lo_f0, lo_f1 = 4000.0, 5000.0
    hi_f0, hi_f1 = 10000.0, hi
    w = np.zeros_like(freqs, dtype=np.float64)
    flat = (freqs >= lo_f1) & (freqs <= hi_f0)
    w[flat] = 1.0
    if lo_f1 > lo_f0:
        m = (freqs > lo_f0) & (freqs < lo_f1)
        w[m] = 0.5 - 0.5 * np.cos(np.pi * (freqs[m] - lo_f0) / (lo_f1 - lo_f0))
    if hi_f1 > hi_f0:
        m = (freqs > hi_f0) & (freqs < hi_f1)
        w[m] = 0.5 + 0.5 * np.cos(np.pi * (freqs[m] - hi_f0) / (hi_f1 - hi_f0))
    return w


def _deess_channels(y: np.ndarray, sr: int, amount_db: float) -> np.ndarray:
    """动态去齿音：检测到高频齿音能量相对语音过强时，只在齿音频带衰减。"""
    amount = float(np.clip(amount_db, 0.0, 18.0))
    if amount <= 0.05 or sr <= 2000 or len(y) < 256:
        return y
    n, ch = y.shape
    n_fft = 1024
    hop = n_fft // 4
    w = np.hanning(n_fft)
    n_frames = 1 + (n + 2 * n_fft) // hop
    specs: list[np.ndarray] = []
    power = np.zeros((n_frames, n_fft // 2 + 1), dtype=np.float64)
    for c in range(ch):
        s = _stft(y[:, c], w, hop, n_frames)
        specs.append(s)
        power += s.real * s.real + s.imag * s.imag
    power /= max(1, ch)
    freqs = np.fft.rfftfreq(n_fft, 1.0 / float(sr))
    lo_mask = (freqs >= 250.0) & (freqs <= 4000.0)
    hi_mask = (freqs >= 4500.0) & (freqs <= 10000.0)
    if not lo_mask.any() or not hi_mask.any():
        return y
    lo_p = power[:, lo_mask].sum(axis=1)
    hi_p = power[:, hi_mask].sum(axis=1)
    ratio_db = 10.0 * np.log10((hi_p + 1e-18) / (lo_p + 1e-18))
    excess = np.maximum(0.0, ratio_db - (-8.0))
    target_db = np.minimum(amount, excess * 0.8)
    frame_s = hop / float(sr)
    attack = float(np.exp(-frame_s / 0.002))
    release = float(np.exp(-frame_s / 0.040))
    red = np.empty(n_frames, dtype=np.float64)
    cur = float(target_db[0])
    red[0] = cur
    for i in range(1, n_frames):
        tgt = float(target_db[i])
        coef = attack if tgt > cur else release
        cur = coef * cur + (1.0 - coef) * tgt
        red[i] = cur
    weight = _band_weight(freqs, sr)
    if float(weight.max()) <= 0.0:
        return y
    g = 10.0 ** (-(red[:, None] * weight[None, :]) / 20.0)
    out = np.empty_like(y)
    for c in range(ch):
        out[:, c] = _istft(specs[c] * g, w, hop, n_fft, n)
    return out


# ------------------------------------------------------------------ 滤波
def _fft_length(n: int) -> int:
    return 1 << max(10, (n - 1).bit_length())


def _highpass_channels(y: np.ndarray, sr: int, cutoff_hz: float, order: int = 4) -> np.ndarray:
    n = len(y)
    if n < 64 or cutoff_hz <= 0.0:
        return y
    nfft = _fft_length(n)
    freqs = np.fft.rfftfreq(nfft, 1.0 / float(sr))
    ratio = np.maximum(freqs, 1e-12) / float(cutoff_hz)
    order = max(1, min(8, int(order)))
    h = (ratio ** order) / np.sqrt(1.0 + ratio ** (2 * order))
    h[0] = 0.0
    out = np.empty_like(y)
    for c in range(y.shape[1]):
        out[:, c] = np.fft.irfft(np.fft.rfft(y[:, c], n=nfft) * h, n=nfft)[:n]
    return out


def _hum_prominence(spec: np.ndarray, freqs: np.ndarray, f0: float) -> float:
    total = 0.0
    for k in (1, 2, 3):
        f = f0 * k
        if f >= freqs[-1] - 20.0:
            continue
        near = np.abs(freqs - f) <= max(1.0, f * 0.012)
        band = (np.abs(freqs - f) >= max(2.0, f * 0.02)) & (np.abs(freqs - f) <= max(8.0, f * 0.08))
        if not near.any() or not band.any():
            continue
        peak = max(1e-12, float(spec[near].max()))
        ref = float(np.median(spec[band])) + 1e-12
        total += max(0.0, 20.0 * float(np.log10(peak / ref)))
    return total


def detect_hum_frequency(audio, sr: int) -> int:
    """判断电源哼声基频（50 或 60 Hz）；没有明显哼声时返回 0。"""
    mono = _mono(audio)
    n = len(mono)
    if n < int(sr * 0.25) or sr <= 1000:
        return 0
    x = mono - mono.mean()
    nfft = _fft_length(n)
    spec = np.abs(np.fft.rfft(x * np.hanning(n), n=nfft))
    freqs = np.fft.rfftfreq(nfft, 1.0 / float(sr))
    p50 = _hum_prominence(spec, freqs, 50.0)
    p60 = _hum_prominence(spec, freqs, 60.0)
    if max(p50, p60) < 24.0 or abs(p50 - p60) < 8.0:
        return 0
    return 50 if p50 > p60 else 60


def _hum_notch_channels(y: np.ndarray, sr: int, mode: str, harmonics: int = 4) -> np.ndarray:
    if mode == "off" or sr <= 1000:
        return y
    if mode in ("50", "60"):
        base = int(mode)
    else:
        base = detect_hum_frequency(y, sr)
    n = len(y)
    if base <= 0 or n < 64:
        return y
    nfft = _fft_length(n)
    freqs = np.fft.rfftfreq(nfft, 1.0 / float(sr))
    sigma = max(0.8, base * 0.02)
    h = np.ones(freqs.shape, dtype=np.float64)
    for k in range(1, max(1, min(12, int(harmonics))) + 1):
        f = base * k
        if f >= sr * 0.5 - 20.0:
            break
        h *= 1.0 - np.exp(-0.5 * ((freqs - f) / sigma) ** 2)
    out = np.empty_like(y)
    for c in range(y.shape[1]):
        out[:, c] = np.fft.irfft(np.fft.rfft(y[:, c], n=nfft) * h, n=nfft)[:n]
    return out


# ------------------------------------------------------------------ 噪声门
def noise_gate(
    audio,
    sr: int,
    threshold_db: float,
    *,
    ratio: float = 3.5,
    attack_ms: float = 3.0,
    release_ms: float = 140.0,
    range_db: float = 60.0,
    hold_ms: float = 0.0,
):
    """向下扩展噪声门（声道联动）。threshold_db 为绝对门限（dBFS）。"""
    x = np.asarray(audio, dtype=np.float32)
    if x.size == 0 or threshold_db <= -119.0:
        return x.copy()
    squeeze = x.ndim == 1
    y = x[:, None] if squeeze else x
    n, ch = y.shape
    if n < 64:
        return x.copy()
    hop = max(1, int(round(sr * 0.005)))
    n_frames = max(1, int(np.ceil(n / hop)))
    total_power = np.sum(y.astype(np.float64) ** 2, axis=1)
    pad_len = n_frames * hop - n
    if pad_len:
        total_power = np.concatenate([total_power, np.zeros(pad_len, dtype=np.float64)])
    frame_power = total_power.reshape(n_frames, hop).mean(axis=1) / max(1, ch)
    env_db = 10.0 * np.log10(np.maximum(frame_power, 1e-12))
    slope = max(0.5, float(ratio) - 1.0)
    range_db = max(1.0, min(120.0, float(range_db)))
    gain_db = np.where(env_db >= threshold_db, 0.0, np.maximum(-range_db, (env_db - threshold_db) * slope))
    target = 10.0 ** (gain_db / 20.0)
    hold_frames = int(round(max(0.0, float(hold_ms)) / 1000.0 * sr / hop))
    if hold_frames > 0:
        eff = target.copy()
        hold = 0
        for i in range(n_frames):
            if env_db[i] >= threshold_db:
                hold = hold_frames
            elif hold > 0:
                eff[i] = 1.0
                hold -= 1
        target = eff
    frame_s = hop / float(sr)
    attack_coef = float(np.exp(-frame_s / max(0.0005, float(attack_ms) / 1000.0)))
    release_coef = float(np.exp(-frame_s / max(0.001, float(release_ms) / 1000.0)))
    env = np.empty(n_frames, dtype=np.float64)
    g = float(target[0])
    env[0] = g
    for i in range(1, n_frames):
        tgt = float(target[i])
        coef = attack_coef if tgt > g else release_coef
        g = coef * g + (1.0 - coef) * tgt
        env[i] = g
    centers = (np.arange(n_frames, dtype=np.float64) + 0.5) * hop - 0.5
    g_samples = np.interp(np.arange(n, dtype=np.float64), centers, env)
    out = (y.astype(np.float64) * g_samples[:, None]).astype(np.float32)
    return out[:, 0] if squeeze else out


# ------------------------------------------------------------------ 分析 / 智能优化
def analyze_recording(audio, sr: int) -> dict[str, float | int]:
    """测量底噪、动态范围与电源哼声，用于界面提示和「一键优化」。"""
    x = np.asarray(audio, dtype=np.float32)
    if x.size == 0 or not sr or sr <= 0:
        return {"floor_db": -120.0, "dynamic_range_db": 0.0, "hum_hz": 0, "peak_db": -120.0}
    peak = float(np.max(np.abs(x)))
    return {
        "floor_db": noise_floor_db(x, int(sr)),
        "dynamic_range_db": _dynamic_range_db(x, int(sr)),
        "hum_hz": int(detect_hum_frequency(x, int(sr))),
        "peak_db": float(20.0 * np.log10(max(1e-9, peak))),
    }


def suggest_settings(audio, sr: int, preset_key: str = "vocal") -> NoiseSettings:
    """按录音实测噪声特征微调预设参数；保留预设的修复与门限风格。"""
    base = preset_settings(preset_key)
    if preset_key == "off":
        return base
    info = analyze_recording(audio, sr)
    floor = float(info["floor_db"])
    dr = float(info["dynamic_range_db"])
    reduction = base.reduction_db
    if floor > -42.0:
        reduction = min(REDUCTION_RANGE_DB[1], reduction + 8.0)
    elif floor > -50.0:
        reduction = min(REDUCTION_RANGE_DB[1], reduction + 4.0)
    elif floor < -64.0:
        reduction = max(2.0, reduction - 4.0)
    gate = base.gate_margin_db
    if gate > 0.05:
        if dr < 12.0:
            gate = 0.0
        elif dr > 28.0:
            gate = min(GATE_MARGIN_RANGE_DB[1], gate + 2.0)
    hum_mode = base.hum_mode
    hum_hz = int(info.get("hum_hz") or 0)
    if hum_mode != "off" and hum_hz in (50, 60):
        hum_mode = str(hum_hz)
    return replace(base, reduction_db=reduction, gate_margin_db=gate, hum_mode=hum_mode)


# ------------------------------------------------------------------ 总入口
def process_recording(
    audio,
    sr: int,
    settings: NoiseSettings | None = None,
    noise_profile=None,
):
    """按设置处理一段录音，返回与输入同形状的 float32 数组（只衰减不放大）。"""
    x = np.asarray(audio, dtype=np.float32)
    if x.size == 0:
        return x.copy()
    if settings is None:
        settings = preset_settings("vocal")
    if not settings_active(settings) or not sr or sr <= 0:
        return x.copy()
    squeeze = x.ndim == 1
    y = x[:, None].astype(np.float64) if squeeze else x.astype(np.float64)
    original = y.copy()
    sr = int(sr)
    y = y - y.mean(axis=0, keepdims=True)
    if settings.declick > 0.005:
        y = _declick_channels(y, sr, settings.declick)
    if settings.highpass_hz > 0.05:
        y = _highpass_channels(y, sr, settings.highpass_hz, settings.highpass_order)
    if settings.hum_mode != "off":
        y = _hum_notch_channels(y, sr, settings.hum_mode, settings.hum_harmonics)
    gate_threshold: float | None = None
    if settings.gate_margin_db > 0.05 and _dynamic_range_db(y, sr) >= GATE_MIN_DYNAMIC_RANGE_DB:
        gate_threshold = noise_floor_db(y, sr) + float(settings.gate_margin_db)
    if settings.reduction_db > 0.05:
        y = _spectral_denoise_channels(
            y, sr, settings.reduction_db, noise_profile,
            n_fft=settings.spectral_fft,
            stereo_link=settings.stereo_link,
            adapt=settings.adapt,
        )
    if settings.deess_db > 0.05:
        y = _deess_channels(y, sr, settings.deess_db)
    if gate_threshold is not None:
        y = noise_gate(
            y, sr, gate_threshold,
            ratio=settings.gate_ratio,
            attack_ms=settings.gate_attack_ms,
            release_ms=settings.gate_release_ms,
            range_db=settings.gate_range_db,
            hold_ms=settings.gate_hold_ms,
        )
    mix = float(np.clip(settings.mix, 0.0, 1.0))
    if mix <= 0.0005:
        return x.copy()
    if mix < 0.9995:
        y = original + mix * (y - original)
    y = np.clip(y, -1.0, 1.0).astype(np.float32)
    return y[:, 0] if squeeze else y
