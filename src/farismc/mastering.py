"""母带处理：前瞻砖墙限幅器（采样峰值严格不超过 ceiling，真峰值安全缩放）。"""
from __future__ import annotations

import math

import numpy as np

from . import loudness

CEILING_MIN_DB = -6.0
CEILING_MAX_DB = -0.1
RELEASE_MIN_MS = 10.0
RELEASE_MAX_MS = 1000.0


def _forward_min(x: np.ndarray, window: int) -> np.ndarray:
    """y[n] = min(x[n : n + window])，末尾不足部分视为 1.0（增益上限）。"""
    if window <= 1:
        return x
    m = np.asarray(x, dtype=np.float64)
    covered = 1
    while covered < window:
        step = min(covered, window - covered)
        shifted = np.empty_like(m)
        shifted[:-step] = m[step:]
        shifted[-step:] = 1.0
        m = np.minimum(m, shifted)
        covered += step
    return m


def brickwall_limiter(
    audio: np.ndarray,
    sr: int,
    *,
    ceiling_db: float = -1.0,
    release_ms: float = 80.0,
    lookahead_ms: float = 1.5,
) -> tuple[np.ndarray, dict]:
    """立体声联动砖墙限幅：前瞻最小增益 + 块式指数释放；输出采样峰值 ≤ ceiling。

    返回 (限幅后音频 (n, ch) float32, 信息字典)。
    """
    arr = np.asarray(audio, dtype=np.float32)
    squeeze = arr.ndim == 1
    if squeeze:
        arr = arr[:, None]
    n = len(arr)
    ceiling_db = float(np.clip(ceiling_db, CEILING_MIN_DB, CEILING_MAX_DB))
    release_ms = float(np.clip(release_ms, RELEASE_MIN_MS, RELEASE_MAX_MS))
    ceiling_lin = 10.0 ** (ceiling_db / 20.0)
    info = {"ceiling_db": ceiling_db, "max_gain_reduction_db": 0.0}
    if n == 0:
        return (arr[:, 0].copy() if squeeze else arr.copy()), info

    peak = np.max(np.abs(arr), axis=1).astype(np.float64)
    env = np.minimum(1.0, ceiling_lin / np.maximum(peak, 1e-12))
    if np.all(env >= 1.0):
        info["true_peak_db"] = loudness.true_peak_db(arr)
        return (arr[:, 0].copy() if squeeze else arr.copy()), info

    look = max(1, int(round(lookahead_ms * 1e-3 * sr)))
    env_look = _forward_min(env, look)

    block = 128
    tau = max(1.0, release_ms * 1e-3 * sr)
    decay = math.exp(-block / tau)
    n_blocks = (n + block - 1) // block
    g = 1.0
    block_gains = np.empty(n_blocks, dtype=np.float64)
    for b in range(n_blocks):
        i = b * block
        j = min(n, i + block)
        bmin = float(np.min(env_look[i:j]))
        if bmin < g:
            g = bmin
        else:
            g = 1.0 - (1.0 - g) * decay
        block_gains[b] = g
    centers = np.minimum(np.arange(n_blocks) * block + block * 0.5, n - 1)
    gain = np.interp(np.arange(n, dtype=np.float64), centers, block_gains)
    gain = np.minimum(gain, env_look)
    min_gain = float(np.min(gain))
    info["max_gain_reduction_db"] = -20.0 * math.log10(max(min_gain, 1e-6))

    out = (arr.astype(np.float64) * gain[:, None]).astype(np.float32)
    # 真峰值安全：若过采样真峰值超过 ceiling 则整体缩放
    tp = loudness.true_peak_db(out)
    tp_lin = 10.0 ** (tp / 20.0) if tp > -119.0 else 0.0
    if tp_lin > ceiling_lin:
        scale = ceiling_lin / tp_lin
        out = (out * scale).astype(np.float32)
        tp = loudness.true_peak_db(out)
    info["true_peak_db"] = tp
    return (out[:, 0] if squeeze else out), info
