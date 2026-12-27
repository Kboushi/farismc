"""扩展包格式 v2（声明式 `pack.json`）与内置声音引擎。

普通作者不需要写 Python：在 zip 里放一个 `pack.json`，选择内置引擎并附上采样 / 模型 / 运行库文件即可。
内置引擎：
- `samples`：把 WAV 采样按音高 / 时值 / 力度渲染（可用文件名 a.wav / e.wav / i.wav / o.wav / u.wav
  等元音命名，按歌词里的元音选采样；`default` 为默认采样）。
- `onnx-tts`：调用运行库子进程（Kokoro ONNX helper JSON 行协议）合成语音，再用 WORLD 逐音高调音演唱。

旧的 `extensions/*.py` 扩展包（格式 v1）保持兼容；`pack.json` 与 `extensions/` 也可以同时出现在一个包里。
"""
from __future__ import annotations

import atexit
import json
import logging
import os
import select
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import wave
import zipfile
from pathlib import Path, PurePosixPath

import numpy as np

from .extensions import Extension, ExtensionInstrument

log = logging.getLogger(__name__)

PACK_FORMAT = 2
SUPPORTED_ENGINES = ("samples", "onnx-tts")
SAMPLE_RATE = 44100
_FRAME_MS = 5.0
_VIBRATO_HZ = 5.2
_VIBRATO_SEMITONES = 0.22
_RELEASE_S = 0.08
_PHRASE_RELEASE_S = 0.16

_META_KEYS = (
    "format", "id", "name", "version", "description", "license", "requires",
    "min_app_version", "examples", "instruments",
)


# ---------------------------------------------------------------------------
# pack.json 解析与校验
# ---------------------------------------------------------------------------
def slugify(text: str, fallback: str = "voice-pack") -> str:
    """把包名 / 标识转成安全的目录名（仅 a-z0-9-_）。"""
    raw = str(text or "").strip().lower()
    out = "".join(ch if (ch.isalnum() and ch.isascii()) or ch in "-_" else "-" for ch in raw)
    out = "-".join(part for part in out.split("-") if part)
    return out[:48] or fallback


def _version_tuple(text: str) -> tuple[int, ...]:
    parts: list[int] = []
    for piece in str(text or "").split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:4])


def app_version() -> str:
    try:
        from . import VERSION

        return str(VERSION)
    except Exception:  # noqa: BLE001
        return "0.0.0"


def _instrument_specs(spec: dict) -> list[dict]:
    """统一成乐器配置列表；支持顶层单乐器简写（engine / label / vocal / model ... 直接写在顶层）。"""
    raw = spec.get("instruments")
    if raw is None:
        inst = {k: v for k, v in spec.items() if k not in _META_KEYS}
        inst.setdefault("key", spec.get("id") or "voice")
        inst.setdefault("label", spec.get("name") or inst["key"])
        return [inst]
    if not isinstance(raw, list) or not raw:
        raise ValueError("pack.json 的 instruments 必须是非空数组")
    out: list[dict] = []
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("pack.json 的 instruments 项必须是对象")
        out.append(dict(item))
    return out


def parse_pack_spec(raw: bytes | str, fallback_name: str = "voice-pack") -> dict:
    """解析并校验 pack.json，返回规范化元信息（不检查磁盘文件）。"""
    try:
        spec = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError(f"pack.json 不是有效的 JSON：{exc}") from None
    if not isinstance(spec, dict):
        raise ValueError("pack.json 顶层必须是对象")
    fmt = spec.get("format")
    if isinstance(fmt, bool) or not isinstance(fmt, int):
        raise ValueError("pack.json 缺少 format 字段（应为 2）")
    if fmt > PACK_FORMAT:
        raise ValueError(f"扩展包格式版本过高（format {fmt}），请更新 FarisMC")
    if fmt != PACK_FORMAT:
        raise ValueError(f"不支持的扩展包格式版本：{fmt}")
    min_app = str(spec.get("min_app_version") or "").strip()
    if min_app and _version_tuple(min_app) > _version_tuple(app_version()):
        raise ValueError(f"此扩展包需要 FarisMC {min_app} 或更高版本")
    instruments = _instrument_specs(spec)
    for inst in instruments:
        engine = inst.get("engine")
        if engine not in SUPPORTED_ENGINES:
            raise ValueError(f"不支持的引擎：{engine!r}（可用：{', '.join(SUPPORTED_ENGINES)}）")
        key = inst.get("key")
        if not isinstance(key, str) or not key.strip():
            raise ValueError("乐器缺少 key")
        if engine == "samples":
            samples = inst.get("samples")
            if isinstance(samples, str):
                if not samples.strip():
                    raise ValueError("samples 不能为空")
            elif isinstance(samples, dict):
                if not samples or not all(isinstance(k, str) and isinstance(v, str) and v.strip() for k, v in samples.items()):
                    raise ValueError("samples 必须是非空的 {名称: 相对路径} 映射")
            else:
                raise ValueError("samples 引擎需要 samples 字段（WAV 相对路径或映射）")
            root_note = inst.get("root_note", 60)
            if isinstance(root_note, bool) or not isinstance(root_note, (int, float)) or not 0 <= int(root_note) <= 127:
                raise ValueError("root_note 必须是 0–127 的整数")
        elif engine == "onnx-tts":
            for field in ("runtime", "voice", "lang", "model", "voices"):
                if field in inst and not isinstance(inst[field], str):
                    raise ValueError(f"{field} 必须是字符串")
            for field in ("speed", "phrase_speed"):
                if field in inst:
                    val = inst[field]
                    if isinstance(val, bool) or not isinstance(val, (int, float)) or not 0.5 <= float(val) <= 2.0:
                        raise ValueError(f"{field} 必须是 0.5–2.0 的数字")
    requires = spec.get("requires")
    if requires is not None and not isinstance(requires, list):
        raise ValueError("requires 必须是字符串数组")
    return {
        "format": PACK_FORMAT,
        "id": str(spec.get("id") or fallback_name).strip()[:120] or fallback_name,
        "name": str(spec.get("name") or spec.get("id") or fallback_name).strip()[:200],
        "version": str(spec.get("version") or "").strip()[:80],
        "description": str(spec.get("description") or "").strip()[:500],
        "license": str(spec.get("license") or "").strip()[:200],
        "requires": [str(x).strip() for x in (requires or []) if str(x).strip()][:20],
        "min_app_version": min_app[:40],
        "instruments": instruments,
    }


# ---------------------------------------------------------------------------
# samples 引擎
# ---------------------------------------------------------------------------
def _safe_join(root: Path, rel: str) -> Path:
    """把包内相对路径解析到 root 之下；逃逸出包目录时抛 ValueError。"""
    pure = PurePosixPath(str(rel).replace("\\", "/"))
    if pure.is_absolute() or any(part in ("..", "") for part in pure.parts) or ":" in pure.parts[0]:
        raise ValueError(f"非法文件路径：{rel}")
    target = (root / Path(*pure.parts)).resolve()
    base = root.resolve()
    if target != base and base not in target.parents:
        raise ValueError(f"非法文件路径：{rel}")
    return target


class SamplesEngine:
    """按元音 / 默认采样选择 WAV，用用户采样器渲染（移调 + 循环延长 + 力度）。"""

    def __init__(self, pack_dir: Path, cfg: dict) -> None:
        self.pack_dir = pack_dir
        raw = cfg.get("samples")
        if isinstance(raw, str):
            mapping = {"default": raw}
        else:
            mapping = {str(k): str(v) for k, v in raw.items()}
        self.samples: dict[str, Path] = {}
        for name, rel in mapping.items():
            path = _safe_join(pack_dir, rel)
            if not path.is_file():
                raise ValueError(f"缺少采样文件：{rel}")
            self.samples[name.lower()] = path
        self.root_note = int(cfg.get("root_note", 60))
        self.low_note = int(cfg.get("low_note", 0))
        self.high_note = int(cfg.get("high_note", 127))
        self.loop = bool(cfg.get("loop", False))
        self.loop_start = max(0.0, float(cfg.get("loop_start", 0.0) or 0.0))
        self.loop_end = max(0.0, float(cfg.get("loop_end", 0.0) or 0.0))
        self._cache: dict[Path, tuple[tuple[int, int], np.ndarray, int]] = {}
        self._lock = threading.RLock()

    def _pick(self, lyric: str) -> Path:
        text = str(lyric or "").strip().lower()
        if text:
            if text in self.samples:
                return self.samples[text]
            for name, path in self.samples.items():
                if name != "default" and name.isalpha() and name in text:
                    return path
            for ch in text:
                if ch in self.samples:
                    return self.samples[ch]
        return self.samples.get("default") or next(iter(self.samples.values()))

    def _load(self, path: Path) -> tuple[np.ndarray, int]:
        st = path.stat()
        key_sig = (int(st.st_mtime_ns), int(st.st_size))
        with self._lock:
            hit = self._cache.get(path)
        if hit is not None and hit[0] == key_sig:
            return hit[1], hit[2]
        from . import audio_io

        audio, sr = audio_io.load_audio(str(path))
        arr = np.asarray(audio, dtype=np.float32)
        if arr.ndim == 2:
            mono = arr.mean(axis=1).astype(np.float32) if arr.shape[1] > 1 else arr[:, 0].astype(np.float32)
        else:
            mono = arr.reshape(-1).astype(np.float32)
        if sr <= 0 or mono.size < 2:
            raise ValueError(f"采样不可用：{path.name}")
        mono = np.ascontiguousarray(mono, dtype=np.float32)
        with self._lock:
            self._cache[path] = (key_sig, mono, int(sr))
        return mono, int(sr)

    def clear_cache(self) -> None:
        with self._lock:
            self._cache.clear()
        from . import synth

        synth.clear_sampler_cache()

    def render(self, pitch: int, duration_s: float, velocity: int, lyric: str = "") -> np.ndarray | None:
        path = self._pick(lyric)
        try:
            sample, sr = self._load(path)
        except Exception:  # noqa: BLE001
            log.warning("采样读取失败：%s", path, exc_info=True)
            return None
        from . import synth

        loop_end = self.loop_end
        if self.loop and loop_end <= self.loop_start:
            loop_end = max(self.loop_start + 0.02, sample.size / float(sr) - 0.01)
        use_loop = bool(self.loop) and loop_end > self.loop_start + 0.02
        wave_out = synth.render_sampler(
            sample, sr, int(pitch), self.root_note, float(duration_s), int(velocity),
            low_note=self.low_note, high_note=self.high_note,
            loop_enabled=use_loop, loop_start=self.loop_start, loop_end=loop_end if use_loop else 0.0,
        )
        if wave_out.size == 0:
            return None
        return np.asarray(wave_out, dtype=np.float32)


# ---------------------------------------------------------------------------
# onnx-tts 引擎（运行库子进程 + WORLD 调音）
# ---------------------------------------------------------------------------
def _world():
    try:
        with __import__("warnings").catch_warnings():
            __import__("warnings").simplefilter("ignore")
            import pyworld  # type: ignore[import-not-found]

        return pyworld
    except Exception:  # noqa: BLE001
        return None


def _read_wav_mono(path: Path | str) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as wf:
        sr, ch, sw, n = wf.getframerate(), wf.getnchannels(), wf.getsampwidth(), wf.getnframes()
        if sw != 2 or n <= 0:
            raise ValueError("仅支持 16-bit PCM WAV")
        data = np.frombuffer(wf.readframes(n), dtype="<i2").astype(np.float64) / 32768.0
    if ch > 1:
        data = data.reshape(-1, ch).mean(axis=1)
    return data, int(sr)


def _resample(data: np.ndarray, sr: int, target_sr: int = SAMPLE_RATE) -> np.ndarray:
    if sr == target_sr or data.size < 2:
        return data
    new_n = max(2, int(round(data.size * target_sr / float(sr))))
    return np.interp(np.linspace(0.0, data.size - 1.0, new_n), np.arange(data.size), data)


def _trim(x: np.ndarray) -> np.ndarray:
    if x.size == 0:
        return x
    peak = float(np.max(np.abs(x)))
    if peak < 1e-4:
        return np.zeros(0, dtype=np.float64)
    above = np.where(np.abs(x) > max(0.005, peak * 0.02))[0]
    if above.size == 0:
        return np.zeros(0, dtype=np.float64)
    a = max(0, int(above[0]) - int(0.01 * SAMPLE_RATE))
    b = min(x.size, int(above[-1]) + int(0.015 * SAMPLE_RATE))
    y = x[a:b].astype(np.float64, copy=True)
    y -= float(np.mean(y))
    return y


def _fit_frames(values: np.ndarray, idxs: np.ndarray) -> np.ndarray:
    n = values.shape[0]
    i0 = np.floor(idxs).astype(np.int64)
    i1 = np.minimum(i0 + 1, n - 1)
    w = idxs - i0
    if values.ndim == 1:
        return values[i0] * (1.0 - w) + values[i1] * w
    w = w[:, None]
    return values[i0] * (1.0 - w) + values[i1] * w


def _normalize(body: np.ndarray, velocity: int) -> np.ndarray:
    rms = float(np.sqrt(np.mean(body ** 2))) if body.size else 0.0
    if rms <= 1e-6:
        return body
    gain = 0.2 / rms * (0.5 + 0.55 * (max(1, min(127, velocity)) / 100.0))
    peak = float(np.max(np.abs(body)))
    if peak * gain > 0.93:
        gain = 0.93 / peak
    return body * gain


def _finish(body: np.ndarray, hold_s: float) -> np.ndarray:
    hold_n = max(1, int(round(max(0.03, hold_s) * SAMPLE_RATE)))
    if body.size >= hold_n:
        seg = body[:hold_n].copy()
    else:
        seg = np.zeros(hold_n, dtype=np.float64)
        seg[:body.size] = body
    fade_n = min(seg.size, int(0.04 * SAMPLE_RATE))
    if fade_n > 1:
        seg[seg.size - fade_n:] *= np.cos(np.linspace(0.0, np.pi * 0.5, fade_n)) ** 2
    n_rel = int(_RELEASE_S * SAMPLE_RATE)
    out = np.zeros(hold_n + n_rel, dtype=np.float64)
    out[:hold_n] = seg
    return out


def _estimate_f0(x: np.ndarray) -> float | None:
    """自相关基频估计（无 pyworld 时的回退路径）。"""
    if x.size < 2048:
        return None
    seg = np.asarray(x[: min(x.size, 16384)], dtype=np.float64)
    seg = seg - float(seg.mean())
    if float(np.sqrt(np.mean(seg ** 2))) < 1e-3:
        return None
    ac = np.correlate(seg, seg, mode="full")[seg.size - 1:]
    lo, hi = int(SAMPLE_RATE / 900.0), min(seg.size - 1, int(SAMPLE_RATE / 55.0))
    if hi <= lo:
        return None
    lag = lo + int(np.argmax(ac[lo:hi]))
    if ac[lag] / max(ac[0], 1e-9) < 0.25:
        return None
    return SAMPLE_RATE / float(lag)


def _sing_world(spoken: np.ndarray, f0_target: float, hold_s: float) -> np.ndarray | None:
    pw = _world()
    if pw is None:
        return None
    x = np.ascontiguousarray(spoken, dtype=np.float64)
    if x.size < 1200:
        return None
    try:
        f0i, t = pw.dio(x, SAMPLE_RATE, f0_floor=60.0, f0_ceil=500.0, frame_period=_FRAME_MS)
        f0 = pw.stonemask(x, f0i, t, SAMPLE_RATE)
        sp = pw.cheaptrick(x, f0, t, SAMPLE_RATE)
        ap = pw.d4c(x, f0, t, SAMPLE_RATE)
    except Exception:  # noqa: BLE001
        log.warning("WORLD 分析失败", exc_info=True)
        return None
    voiced = (f0 > 0.0).astype(np.float64)
    if float(np.mean(voiced)) < 0.03:
        return None
    n_frames = max(2, int(round(hold_s * 1000.0 / _FRAME_MS)))
    idxs = np.linspace(0.0, float(len(f0) - 1), n_frames)
    spn = _fit_frames(sp, idxs)
    apn = _fit_frames(ap, idxs)
    vn = _fit_frames(voiced, idxs) > 0.35
    if not bool(vn.any()):
        return None
    tt = np.arange(n_frames, dtype=np.float64) * (_FRAME_MS / 1000.0)
    if hold_s > 0.32:
        depth = np.clip((tt - 0.16) / 0.18, 0.0, 1.0) * _VIBRATO_SEMITONES
        f0n = f0_target * 2.0 ** (depth * np.sin(2.0 * np.pi * _VIBRATO_HZ * tt) / 12.0)
    else:
        f0n = np.full(n_frames, f0_target, dtype=np.float64)
    f0n[~vn] = 0.0
    try:
        y = pw.synthesize(f0n, np.ascontiguousarray(spn), np.ascontiguousarray(apn), SAMPLE_RATE, _FRAME_MS)
    except Exception:  # noqa: BLE001
        log.warning("WORLD 合成失败", exc_info=True)
        return None
    return np.asarray(y, dtype=np.float64)


def _retune_fallback(spoken: np.ndarray, f0_target: float, hold_s: float) -> np.ndarray:
    """没有 pyworld 时按估计基频做简单重采样变调，再交给 _finish 补长 / 裁剪。"""
    est = _estimate_f0(spoken) or f0_target
    ratio = max(0.25, min(4.0, f0_target / max(40.0, est)))
    n_out = max(2, int(round(spoken.size / ratio)))
    src_pos = np.linspace(0.0, max(0.0, spoken.size - 1.0), n_out)
    return np.interp(src_pos, np.arange(spoken.size), spoken).astype(np.float64)


# ---------------------------------------------------------------------------
# 乐句级演唱：整句 TTS + 前缀对齐 + WORLD 重定时 / 连续音高
# ---------------------------------------------------------------------------
_PHRASE_SPEED_DEFAULT = 0.78
_MEL_FB_CACHE: dict[int, np.ndarray] = {}
_DTW_HOP = 441  # 10 ms @ 44100
_DTW_WIN = 1024


def _clean_phrase_word(lyric: str) -> str:
    text = str(lyric or "").strip()
    if len(text) >= 2 and text.startswith("(") and text.endswith(")"):
        text = text[1:-1].strip()
    return text


def _join_phrase_words(words: list[str]) -> str:
    if not words:
        return ""
    no_space = any(
        0x3040 <= ord(ch) <= 0x30FF or 0x3400 <= ord(ch) <= 0x9FFF
        or 0xAC00 <= ord(ch) <= 0xD7AF or 0xF900 <= ord(ch) <= 0xFAFF
        for word in words for ch in word
    )
    return "".join(words) if no_space else " ".join(words)


def _mel_filterbank() -> np.ndarray:
    fb = _MEL_FB_CACHE.get(SAMPLE_RATE)
    if fb is not None:
        return fb
    sr, n_fft, n_mels = SAMPLE_RATE, _DTW_WIN, 40
    fmin, fmax = 60.0, 7600.0
    hz2mel = lambda f: 2595.0 * np.log10(1.0 + f / 700.0)
    mel2hz = lambda m: 700.0 * (10.0 ** (m / 2595.0) - 1.0)
    mels = np.linspace(hz2mel(fmin), hz2mel(fmax), n_mels + 2)
    bins = np.floor((n_fft + 1) * mel2hz(mels) / sr).astype(int)
    fb = np.zeros((n_mels, n_fft // 2 + 1), dtype=np.float64)
    for i in range(n_mels):
        lo, c, hi = int(bins[i]), int(bins[i + 1]), int(bins[i + 2])
        if c <= lo:
            c = lo + 1
        if hi <= c:
            hi = c + 1
        for j in range(lo, min(c, n_fft // 2 + 1)):
            fb[i, j] = (j - lo) / max(1, c - lo)
        for j in range(c, min(hi, n_fft // 2 + 1)):
            fb[i, j] = (hi - j) / max(1, hi - c)
    _MEL_FB_CACHE[SAMPLE_RATE] = fb
    return fb


def _logmel_frames(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=np.float64).reshape(-1)
    if x.size < _DTW_WIN:
        x = np.pad(x, (0, _DTW_WIN - x.size))
    n = 1 + (x.size - _DTW_WIN) // _DTW_HOP
    idx = np.arange(_DTW_WIN)[None, :] + (np.arange(n) * _DTW_HOP)[:, None]
    frames = x[idx] * np.hanning(_DTW_WIN)[None, :]
    spec = np.abs(np.fft.rfft(frames, n=_DTW_WIN)) ** 2
    lm = np.log(spec @ _mel_filterbank().T + 1e-8)
    lm -= lm.mean(axis=0, keepdims=True)
    std = lm.std(axis=0, keepdims=True)
    std[std < 1e-6] = 1.0
    return lm / std


def _dtw_prefix_end(prefix: np.ndarray, phrase: np.ndarray) -> float | None:
    """前缀语音在整句语音中的结尾时间（秒）：起点锚定的开放终点 DTW（对数梅尔特征）。"""
    r = _logmel_frames(prefix)
    t = _logmel_frames(phrase)
    nr, nt = int(r.shape[0]), int(t.shape[0])
    if nr < 1 or nt < 1:
        return None
    rn = r / (np.linalg.norm(r, axis=1, keepdims=True) + 1e-9)
    tn = t / (np.linalg.norm(t, axis=1, keepdims=True) + 1e-9)
    dist = np.clip(1.0 - rn @ tn.T, 0.0, 2.0)
    inf = 1e18
    cost = np.full((nr + 1, nt + 1), inf, dtype=np.float64)
    cost[0, 0] = 0.0
    back = np.zeros((nr + 1, nt + 1), dtype=np.int8)
    pen = 0.05
    for i in range(1, nr + 1):
        row = cost[i]
        prev_row = cost[i - 1]
        drow = dist[i - 1]
        baff = back[i]
        for j in range(1, nt + 1):
            d = drow[j - 1]
            a = prev_row[j - 1]
            b = prev_row[j] + pen
            c = row[j - 1] + pen
            if a <= b and a <= c:
                row[j] = a + d
            elif b <= c:
                row[j] = b + d
                baff[j] = 1
            else:
                row[j] = c + d
                baff[j] = 2
    j = int(np.argmin(cost[nr, 1:])) + 1
    mapping = np.full(nr, np.nan, dtype=np.float64)
    i = nr
    guard = 0
    while i > 0 and j > 0 and guard < nr + nt + 8:
        mapping[i - 1] = float(j - 1)
        m = int(back[i, j])
        if m == 0:
            i -= 1
            j -= 1
        elif m == 1:
            i -= 1
        else:
            j -= 1
        guard += 1
    idx = np.arange(nr)
    good = ~np.isnan(mapping)
    if not bool(good.any()):
        return None
    mp = np.interp(idx, idx[good], mapping[good]) if not bool(good.all()) else mapping
    tail = mp[max(0, int(nr * 0.88)):]
    return float(np.median(tail)) * (_DTW_HOP / float(SAMPLE_RATE))


def _phrase_source_end(phrase: np.ndarray) -> float:
    """整句语音有效结尾（秒）：裁掉尾部低于阈值的低能量拖尾，让最后一个词填满末音符。"""
    dur = len(phrase) / float(SAMPLE_RATE)
    hop = int(_FRAME_MS / 1000.0 * SAMPLE_RATE)
    n = len(phrase) // hop
    if n < 3:
        return dur
    rms = np.sqrt(np.mean(phrase[: n * hop].reshape(n, hop) ** 2, axis=1))
    p90 = float(np.percentile(rms, 90))
    if p90 < 1e-4:
        return dur
    thr = max(0.018, 0.20 * p90)
    above = np.where(rms > thr)[0]
    if above.size == 0:
        return dur
    end_frames = min(n, int(above[-1]) + 1 + int(0.02 / (_FRAME_MS / 1000.0)))
    return min(dur, end_frames * hop / float(SAMPLE_RATE))


def _phrase_spans(phrase: np.ndarray, prefixes: list[np.ndarray], n: int,
                  word_bounds: list[tuple[float, float]] | None,
                  limit: float) -> list[tuple[float, float]] | None:
    """每个音符对应的源语音区间（秒）：优先使用精确词边界，否则用前缀 DTW。"""
    if word_bounds is not None and len(word_bounds) == n:
        spans: list[tuple[float, float]] = []
        prev = 0.0
        ok = True
        for k, (s_raw, e_raw) in enumerate(word_bounds):
            try:
                s = 0.0 if k == 0 else prev
                e = float(e_raw)
            except (TypeError, ValueError):
                ok = False
                break
            if k == n - 1:
                e = limit
            e = min(e, limit)
            if e <= s + 0.015:
                ok = False
                break
            spans.append((s, e))
            prev = e
        if ok:
            return spans
    bnds = [0.0]
    for pref in prefixes:
        end_s = _dtw_prefix_end(np.asarray(pref, dtype=np.float64).reshape(-1), phrase)
        if end_s is None:
            return None
        bnds.append(min(max(0.0, end_s), limit))
    bnds.append(limit)
    if len(bnds) != n + 1:
        return None
    for k in range(1, len(bnds)):
        if bnds[k] <= bnds[k - 1] + 0.015:
            return None
    return [(bnds[k], bnds[k + 1]) for k in range(n)]


def _frame_energy(x: np.ndarray, n_frames: int) -> np.ndarray:
    """5ms 帧能量，用于区分元音核与辅音。"""
    energy = np.zeros(max(0, n_frames), dtype=np.float64)
    if n_frames <= 0 or x.size == 0:
        return energy
    half = max(1, int(0.005 * SAMPLE_RATE))
    for i in range(n_frames):
        c = int(round(i * (_FRAME_MS / 1000.0) * SAMPLE_RATE))
        seg = x[max(0, c - half):min(x.size, c + half)]
        if seg.size:
            energy[i] = float(np.sqrt(np.mean(seg ** 2)))
    return energy


def _salience_source_map(a: float, b: float, n_out: int,
                         voiced: np.ndarray, energy: np.ndarray) -> np.ndarray:
    """按帧显著度把词区间 [a,b]（帧）映射到 n_out 个输出帧：
    浊音元音 > 轻浊过渡 > 清辅音 > 静音 / 闭塞；元音获得更多时值，
    低能量闭塞与停顿被压缩，减少词间空洞和“切片”感。"""
    if n_out <= 0:
        return np.zeros(0, dtype=np.float64)
    n_frames = len(voiced)
    fa = max(0, int(np.floor(a)))
    fb = min(n_frames, max(fa + 1, int(np.ceil(b))))
    if fb - fa < 2 or energy.size < fb:
        return np.linspace(a, b, n_out, endpoint=False)
    e = np.asarray(energy[fa:fb], dtype=np.float64)
    emax = float(np.max(e)) if e.size else 0.0
    rel = e / emax if emax > 1e-9 else np.zeros_like(e)
    v = voiced[fa:fb] > 0.5
    w = np.where(
        v & (rel >= 0.18),
        1.0,
        np.where(v, 0.65, np.where(rel < 0.14, 0.10, 0.42)),
    )
    cw = np.concatenate([[0.0], np.cumsum(w)])
    total = float(cw[-1])
    if total <= 1e-9:
        return np.linspace(a, b, n_out, endpoint=False)
    target = np.linspace(0.0, total, n_out, endpoint=False)
    pos = np.interp(target, cw, np.arange(cw.size, dtype=np.float64))
    return np.clip(fa + pos, a, b)


def tame_aperiodicity(apn: np.ndarray, voiced_mask: np.ndarray) -> np.ndarray:
    """压低浊音帧中高频的非周期成分，避免 WORLD 长音合成出稳定的“吹气”噪声；
    清辅音（f0=0 的帧）保持原样，齿音/气声不会被抹掉。"""
    ap = np.clip(np.asarray(apn, dtype=np.float64), 0.0, 1.0)
    if ap.ndim != 2 or ap.shape[1] < 2 or voiced_mask.size == 0:
        return ap
    mask = np.asarray(voiced_mask, dtype=bool)
    if mask.shape[0] != ap.shape[0]:
        return ap
    freqs = np.linspace(0.0, SAMPLE_RATE / 2.0, ap.shape[1])
    cap = np.interp(
        freqs,
        [0.0, 1500.0, 2500.0, 4000.0, 5000.0, SAMPLE_RATE / 2.0],
        [1.0, 1.0, 0.50, 0.28, 0.20, 0.16],
    )
    ap[mask] = np.minimum(ap[mask], cap[None, :])
    return ap


def phrase_sing(phrase: np.ndarray, prefixes: list[np.ndarray], pitches: list[int],
                durations: list[float], velocities: list[int], *,
                word_bounds: list[tuple[float, float]] | None = None,
                auto_register: bool = False) -> np.ndarray | None:
    """把整句自然语音按音符重定时并重新配音高，返回单声道 float32 演唱波形。
    phrase：整句 TTS（44100Hz，已裁剪）；prefixes：前 1..n-1 个词的前缀 TTS（用于定位词边界）；
    word_bounds：可选的逐词 (起, 止) 秒区间（来自声码器时间戳，比前缀 DTW 更准）；
    auto_register：按原声自然音高把整句按八度移到更舒适的声区；
    pitches / durations / velocities：每个音符的 MIDI 音高、时值（秒）、力度。失败返回 None。"""
    n = len(pitches)
    if n < 1 or len(durations) != n or len(velocities) != n:
        return None
    if word_bounds is None and len(prefixes) != n - 1:
        return None
    pw = _world()
    if pw is None:
        return None
    x = np.ascontiguousarray(np.asarray(phrase, dtype=np.float64).reshape(-1))
    if x.size < 1200:
        return None
    durations = [max(0.03, float(d)) for d in durations]
    total = float(sum(durations))
    try:
        f0i, t = pw.dio(x, SAMPLE_RATE, f0_floor=60.0, f0_ceil=500.0, frame_period=_FRAME_MS)
        f0 = pw.stonemask(x, f0i, t, SAMPLE_RATE)
        sp = pw.cheaptrick(x, f0, t, SAMPLE_RATE)
        ap = pw.d4c(x, f0, t, SAMPLE_RATE)
    except Exception:  # noqa: BLE001
        log.warning("乐句 WORLD 分析失败", exc_info=True)
        return None
    voiced = (f0 > 0.0).astype(np.float64)
    if float(np.mean(voiced)) < 0.03 or len(f0) < 4:
        return None
    frame_s = _FRAME_MS / 1000.0
    phrase_dur = len(x) / float(SAMPLE_RATE)
    limit = min(_phrase_source_end(x), len(f0) * frame_s, phrase_dur)
    spans = _phrase_spans(x, prefixes, n, word_bounds, limit)
    if spans is None:
        return None
    pitches = [max(24, min(96, int(p))) for p in pitches]
    if auto_register:
        vv = f0[f0 > 0.0]
        if vv.size:
            nat_midi = 69.0 + 12.0 * np.log2(float(np.median(vv)) / 440.0)
            tgt_midi = float(np.median(pitches))
            shift = int(round((nat_midi + 5.0 - tgt_midi) / 12.0))
            if shift:
                pitches = [max(24, min(96, p + 12 * shift)) for p in pitches]
    rel_n = max(1, int(round(_PHRASE_RELEASE_S * SAMPLE_RATE)))
    rel_frames = max(1, int(round(rel_n / (frame_s * SAMPLE_RATE))))
    n_out = max(2, int(round(total * 1000.0 / _FRAME_MS)))
    ext_out = n_out + rel_frames
    cum = np.cumsum([0.0] + durations)
    cuts = np.round(cum / frame_s).astype(np.int64)
    cuts[0] = 0
    cuts[-1] = ext_out
    for k in range(1, n):
        if cuts[k] <= cuts[k - 1]:
            cuts[k] = min(ext_out - 1, cuts[k - 1] + 1)
    energy = _frame_energy(x, len(f0))
    n_frames = len(f0)
    src_idx = np.zeros(ext_out, dtype=np.float64)
    for k in range(n):
        o0, o1 = int(cuts[k]), int(cuts[k + 1])
        if o1 <= o0:
            continue
        sa = max(0.0, spans[k][0] / frame_s)
        sb = max(sa + 0.5, spans[k][1] / frame_s)
        src_idx[o0:o1] = _salience_source_map(sa, sb, o1 - o0, voiced, energy)
    spn = _fit_frames(sp, src_idx)
    apn = _fit_frames(ap, src_idx)
    vn = _fit_frames(voiced, src_idx) > 0.35
    if float(np.mean(vn)) < 0.02:
        return None
    apn = tame_aperiodicity(apn, vn)
    base = np.zeros(ext_out, dtype=np.float64)
    for k in range(n):
        base[int(cuts[k]):int(cuts[k + 1])] = float(int(pitches[k]))
    # 对称高斯平滑音高阶梯（σ=25ms，约 60ms 完成过渡），让相邻音自然连音而不是硬切
    sigma = 5.0
    rad = int(np.ceil(3.0 * sigma))
    kx = np.arange(-rad, rad + 1, dtype=np.float64)
    kern = np.exp(-0.5 * (kx / sigma) ** 2)
    kern /= float(kern.sum())
    semis = np.convolve(np.pad(base, (rad, rad), mode="edge"), kern, mode="valid")
    tt = np.arange(ext_out, dtype=np.float64) * frame_s
    # 乐句首音从下方轻微滑入，接近真人起音
    semis -= 0.25 * np.exp(-tt / 0.030)
    starts = cum[:-1]
    vib = np.zeros(ext_out, dtype=np.float64)
    for k in range(n):
        if durations[k] <= 0.32:
            continue
        o0, o1 = int(cuts[k]), int(cuts[k + 1])
        local = tt[o0:o1] - starts[k]
        fade_in = np.clip((local - 0.06) / 0.16, 0.0, 1.0)
        fade_out = np.clip((durations[k] - local) / 0.07, 0.0, 1.0)
        env = fade_in * fade_out
        env = env * env * (3.0 - 2.0 * env)
        vib[o0:o1] = 1.1 * _VIBRATO_SEMITONES * env * np.sin(
            2.0 * np.pi * _VIBRATO_HZ * local + 0.6
        )
    if ext_out > n_out:
        prog = (np.arange(ext_out - n_out, dtype=np.float64) + 1.0) / float(ext_out - n_out)
        semis[n_out:] -= 0.25 * prog
    f0n = 440.0 * 2.0 ** ((semis + vib - 69.0) / 12.0)
    f0n[~vn] = 0.0
    try:
        y = pw.synthesize(
            np.ascontiguousarray(f0n), np.ascontiguousarray(spn), np.ascontiguousarray(apn),
            SAMPLE_RATE, _FRAME_MS,
        )
    except Exception:  # noqa: BLE001
        log.warning("乐句 WORLD 合成失败", exc_info=True)
        return None
    y = np.asarray(y, dtype=np.float64)
    hold_n = max(1, int(round(total * SAMPLE_RATE)))
    total_n = hold_n + rel_n
    if y.size < total_n:
        y = np.pad(y, (0, total_n - y.size))
    y = y[:total_n]
    span_samples = [(min(hold_n, int(round(cum[k] * SAMPLE_RATE))),
                     min(hold_n, int(round(cum[k + 1] * SAMPLE_RATE)))) for k in range(n)]
    frame_n = max(1, int(round(frame_s * SAMPLE_RATE)))
    voiced_sample = np.repeat(vn, frame_n)
    if voiced_sample.size < total_n:
        voiced_sample = np.pad(voiced_sample, (0, total_n - voiced_sample.size))
    voiced_sample = voiced_sample[:total_n]
    note_rms = []
    for s0, e0 in span_samples:
        if e0 <= s0:
            note_rms.append(0.0)
            continue
        seg = y[s0:e0]
        mask = voiced_sample[s0:e0]
        use = seg[mask] if int(mask.sum()) >= max(1, seg.size // 8) else seg
        note_rms.append(float(np.sqrt(np.mean(use ** 2))) if use.size else 0.0)
    valid_rms = [r for r in note_rms if r > 1e-4]
    target_rms = 0.9 * float(np.mean(valid_rms)) if valid_rms else 0.0
    centers = np.zeros(n, dtype=np.float64)
    levels = np.ones(n, dtype=np.float64)
    for k, (s0, e0) in enumerate(span_samples):
        centers[k] = 0.5 * (s0 + e0) if e0 > s0 else float(cum[k]) * SAMPLE_RATE
        vel_gain = 0.55 + 0.45 * (max(1, min(127, int(velocities[k]))) / 110.0)
        balance = 1.0
        if target_rms > 0.0 and note_rms[k] > 1e-4:
            balance = max(0.45, min(2.8, target_rms / note_rms[k]))
        levels[k] = vel_gain * balance
    gains = np.interp(np.arange(total_n, dtype=np.float64), centers, levels)
    kern_len = min(total_n, int(round(0.07 * SAMPLE_RATE)))
    if kern_len >= 3:
        kern = np.hanning(kern_len)
        kern /= kern.sum()
        half = kern_len // 2
        gains = np.convolve(np.pad(gains, (half, half), mode="edge"), kern, mode="valid")[:total_n]
    y *= gains
    if total_n > hold_n:
        u = np.linspace(0.0, 1.0, total_n - hold_n, endpoint=True)
        y[hold_n:] *= np.exp(-2.2 * u) * np.cos(0.5 * np.pi * u) ** 2
    y = _normalize(y, int(round(float(np.mean(velocities)))))
    return y.astype(np.float32)


class OnnxTtsEngine:
    """运行库子进程（JSON 行协议）合成语音 → WORLD 按音高重唱。"""

    def __init__(self, pack_dir: Path, cfg: dict) -> None:
        from . import extensions as ext_mod

        self.pack_dir = pack_dir
        self.runtime_name = str(cfg.get("runtime") or pack_dir.name).strip()
        self.runtime_dir = ext_mod.runtimes_dir() / self.runtime_name
        if not (self.runtime_dir / "kokoro_helper.py").is_file():
            alt = pack_dir / "runtime" / self.runtime_name
            if (alt / "kokoro_helper.py").is_file():
                self.runtime_dir = alt
            else:
                raise ValueError(f"缺少运行库：{self.runtime_name}（需要 kokoro_helper.py）")
        helper = self.runtime_dir / "kokoro_helper.py"
        self.helper = helper
        self.voice = str(cfg.get("voice") or "af_heart").strip() or "af_heart"
        self.lang = str(cfg.get("lang") or "en-us").strip() or "en-us"
        self.sample_rate = int(cfg.get("sample_rate") or 24000)
        try:
            self.speed = max(0.5, min(2.0, float(cfg.get("speed", 1.0))))
        except (TypeError, ValueError):
            self.speed = 1.0
        try:
            self.phrase_speed = max(0.5, min(2.0, float(cfg.get("phrase_speed", _PHRASE_SPEED_DEFAULT))))
        except (TypeError, ValueError):
            self.phrase_speed = _PHRASE_SPEED_DEFAULT
        model_rel = cfg.get("model")
        voices_rel = cfg.get("voices")
        self.model_path = self._resolve_asset(model_rel, "model.onnx")
        self.voices_path = self._resolve_asset(voices_rel, "voices.bin")
        self._proc: subprocess.Popen | None = None
        self._rx = bytearray()
        self._lock = threading.RLock()
        self._cache: dict[tuple[str, str, str], np.ndarray] = {}
        self._tmp_dir = Path(tempfile.mkdtemp(prefix="farismc_tts_"))
        self._seq = 0
        _ENGINES.append(self)

    def _resolve_asset(self, rel: str | None, default_name: str) -> Path | None:
        if rel:
            cand = _safe_join(self.pack_dir, rel)
            if cand.is_file():
                return cand
        rt = self.runtime_dir / default_name
        return rt if rt.is_file() else None

    def _python(self) -> str:
        for rel in ("python/bin/python3.12", "python/bin/python3", "python/bin/python"):
            cand = self.runtime_dir / rel
            if cand.is_file() and os.access(cand, os.X_OK):
                return str(cand)
        return sys.executable

    def _kill(self) -> None:
        proc, self._proc = self._proc, None
        self._rx.clear()
        if proc is not None:
            try:
                if proc.poll() is None and proc.stdin is not None:
                    proc.stdin.write(b'{"cmd":"quit"}\n')
                    proc.stdin.flush()
                    proc.wait(timeout=1.0)
            except Exception:  # noqa: BLE001
                pass
            try:
                if proc.poll() is None:
                    proc.kill()
            except Exception:  # noqa: BLE001
                pass
            for stream in (proc.stdin, proc.stdout):
                try:
                    if stream is not None:
                        stream.close()
                except Exception:  # noqa: BLE001
                    pass

    def _read_json(self, proc: subprocess.Popen, timeout: float) -> dict | None:
        fd = proc.stdout.fileno() if proc.stdout is not None else -1
        if fd < 0:
            return None
        deadline = time.monotonic() + timeout
        while True:
            if b"\n" in self._rx:
                line = bytes(self._rx).split(b"\n", 1)[0]
                del self._rx[: len(line) + 1]
                try:
                    data = json.loads(line.decode("utf-8", "replace"))
                except ValueError:
                    return None
                return data if isinstance(data, dict) else None
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            try:
                ready, _, _ = select.select([fd], [], [], remaining)
            except (OSError, ValueError):
                return None
            if not ready:
                return None
            try:
                chunk = os.read(fd, 65536)
            except OSError:
                return None
            if not chunk:
                return None
            self._rx.extend(chunk)

    def _start(self) -> bool:
        cmd = [self._python(), "-I", str(self.helper), "--server"]
        if self.model_path is not None:
            cmd += ["--model", str(self.model_path)]
        if self.voices_path is not None:
            cmd += ["--voices", str(self.voices_path)]
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        try:
            proc = subprocess.Popen(
                cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                cwd=str(self.runtime_dir), env=env,
            )
        except OSError:
            log.warning("onnx-tts 运行库启动失败：%s", self.runtime_dir, exc_info=True)
            return False
        self._rx.clear()
        reply = self._read_json(proc, 120.0)
        if not reply or not reply.get("ok"):
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass
            log.warning("onnx-tts 运行库初始化失败：%s", reply)
            return False
        self._proc = proc
        return True

    def _request_wav(self, text: str, speed: float = 1.0) -> Path | None:
        with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                self._kill()
                if not self._start():
                    return None
            self._seq += 1
            out = self._tmp_dir / f"tts_{self._seq}.wav"
            payload = json.dumps(
                {"text": text, "voice": self.voice, "lang": self.lang, "speed": round(float(speed), 3),
                 "out": str(out)},
                ensure_ascii=False,
            ).encode("utf-8") + b"\n"
            try:
                assert self._proc is not None and self._proc.stdin is not None
                self._proc.stdin.write(payload)
                self._proc.stdin.flush()
            except OSError:
                self._kill()
                return None
            reply = self._read_json(self._proc, 120.0)
            if not reply or not reply.get("ok") or not out.is_file():
                log.warning("onnx-tts 合成失败：%s", reply)
                self._kill()
                return None
            return out

    def _raw_voice(self, text: str, speed: float | None = None) -> np.ndarray | None:
        spd = self.speed if speed is None else float(speed)
        key = (text, self.voice, self.lang, round(spd, 3))
        hit = self._cache.get(key)
        if hit is not None:
            return hit
        out = self._request_wav(text, spd)
        if out is None:
            return None
        try:
            data, sr = _read_wav_mono(out)
            try:
                out.unlink()
            except OSError:
                pass
            data = _trim(_resample(data, sr))
        except Exception:  # noqa: BLE001
            log.warning("onnx-tts 输出解析失败", exc_info=True)
            return None
        if data.size == 0:
            return None
        if len(self._cache) >= 256:
            self._cache.clear()
        self._cache[key] = data
        return data

    def clear_cache(self) -> None:
        with self._lock:
            self._cache.clear()

    def close(self) -> None:
        with self._lock:
            self._kill()

    def render(self, pitch: int, duration_s: float, velocity: int, lyric: str = "") -> np.ndarray | None:
        text = str(lyric or "").strip() or "a"
        spoken = self._raw_voice(text)
        if spoken is None or spoken.size == 0:
            return None
        hold_s = max(0.03, float(duration_s))
        target = 440.0 * 2.0 ** ((int(pitch) - 69) / 12.0)
        body = _sing_world(spoken, target, hold_s)
        if body is None:
            body = _retune_fallback(spoken, target, hold_s)
        body = _normalize(body, int(velocity))
        out = _finish(body, hold_s).astype(np.float32)
        return out

    def render_phrase(self, notes: list[object]) -> np.ndarray | None:
        """整句合成 + 词边界对齐 + WORLD 重定时/连续音高；失败返回 None 由渲染器回退逐音渲染。"""
        if not notes:
            return None
        words = [_clean_phrase_word(getattr(n, "lyric", "")) for n in notes]
        if any(not w for w in words):
            return None
        pitches = [int(getattr(n, "pitch", 60)) for n in notes]
        durations = [max(0.03, float(getattr(n, "duration_s", 0.3))) for n in notes]
        velocities = [int(getattr(n, "velocity", 100)) for n in notes]
        phrase_text = _join_phrase_words(words)
        phrase_raw = self._raw_voice(phrase_text, self.phrase_speed)
        if phrase_raw is None:
            return None
        prefixes: list[np.ndarray] = []
        for k in range(1, len(words)):
            pref = self._raw_voice(_join_phrase_words(words[:k]), self.phrase_speed)
            if pref is None:
                return None
            prefixes.append(pref)
        return phrase_sing(phrase_raw, prefixes, pitches, durations, velocities)


# ---------------------------------------------------------------------------
# 已创建引擎的生命周期
# ---------------------------------------------------------------------------
_ENGINES: list[OnnxTtsEngine] = []


def shutdown_all() -> None:
    for eng in list(_ENGINES):
        try:
            eng.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            shutil.rmtree(eng._tmp_dir, ignore_errors=True)
        except Exception:  # noqa: BLE001
            pass
    _ENGINES.clear()


atexit.register(shutdown_all)


# ---------------------------------------------------------------------------
# 从已安装的声明式包加载扩展
# ---------------------------------------------------------------------------
def load_pack_extension(pack_dir: Path) -> Extension:
    """读取 packs/<id>/pack.json 并构建 Extension（文件缺失 / 配置错误抛 ValueError）。"""
    raw = (pack_dir / "pack.json").read_bytes()
    meta = parse_pack_spec(raw, fallback_name=pack_dir.name)
    engines: list[object] = []
    instruments: list[ExtensionInstrument] = []
    for inst in meta["instruments"]:
        engine_name = inst["engine"]
        key = str(inst["key"]).strip()
        label = str(inst.get("label") or key).strip() or key
        vocal = bool(inst.get("vocal", False))
        if engine_name == "samples":
            eng = SamplesEngine(pack_dir, inst)
        elif engine_name == "onnx-tts":
            eng = OnnxTtsEngine(pack_dir, inst)
        else:  # pragma: no cover - 已在 parse_pack_spec 校验
            raise ValueError(f"不支持的引擎：{engine_name!r}")
        engines.append(eng)
        instruments.append(ExtensionInstrument(
            key=key, label=label, vocal=vocal, render=eng.render,
            phrase_render=getattr(eng, "render_phrase", None),
        ))

    def _clear_cache() -> None:
        for eng in engines:
            try:
                eng.clear_cache()
            except Exception:  # noqa: BLE001
                pass

    return Extension(
        id=meta["id"],
        name=meta["name"],
        version=meta["version"],
        description=meta["description"],
        instruments=instruments,
        clear_cache=_clear_cache,
        source=f"pack:{pack_dir.name}",
    )


# ---------------------------------------------------------------------------
# 打包工具（打包向导与测试使用）
# ---------------------------------------------------------------------------
def _zip_add(zf: zipfile.ZipFile, arcname: str, data: bytes, *, executable: bool = False) -> None:
    info = zipfile.ZipInfo(arcname, date_time=(2026, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = ((0o755 if executable else 0o644) << 16)
    zf.writestr(info, data)


def _zip_write_file(zf: zipfile.ZipFile, arcname: str, path: Path) -> None:
    mode = path.stat().st_mode
    _zip_add(zf, arcname, path.read_bytes(), executable=bool(mode & 0o111))


def _add_examples(zf: zipfile.ZipFile, examples: dict[str, Path] | None) -> None:
    for name, src in (examples or {}).items():
        if not isinstance(src, Path):
            src = Path(src)
        if src.is_file():
            _zip_add(zf, f"examples/{Path(name).name}", src.read_bytes())


def create_samples_pack_zip(
    dest: str | os.PathLike,
    *,
    pack_id: str,
    name: str,
    version: str = "1.0.0",
    description: str = "",
    license: str = "",
    samples: dict[str, str | os.PathLike] | list[str | os.PathLike],
    vocal: bool = True,
    root_note: int = 60,
    loop: bool = False,
    loop_start: float = 0.0,
    loop_end: float = 0.0,
    examples: dict[str, Path] | None = None,
) -> Path:
    """生成 samples 引擎的声明式扩展包 zip。"""
    pid = slugify(pack_id)
    if isinstance(samples, (list, tuple)):
        mapping = {Path(p).stem.lower(): Path(p) for p in samples}
    else:
        mapping = {str(k): Path(v) for k, v in samples.items()}
    if not mapping:
        raise ValueError("至少需要一个采样文件")
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        sample_cfg: dict[str, str] = {}
        for idx, (key, src) in enumerate(mapping.items()):
            fname = src.name or f"{key}.wav"
            arc = f"samples/{fname}"
            if arc in sample_cfg.values():
                arc = f"samples/{idx}_{fname}"
            _zip_write_file(zf, arc, src)
            sample_cfg[key] = arc
        inst = {
            "key": f"{pid}-voice",
            "label": name,
            "vocal": bool(vocal),
            "engine": "samples",
            "samples": sample_cfg,
            "root_note": int(root_note),
            "loop": bool(loop),
            "loop_start": float(loop_start),
            "loop_end": float(loop_end),
        }
        spec = {
            "format": PACK_FORMAT,
            "id": pid,
            "name": name,
            "version": version,
            "description": description,
            "license": license,
            "instruments": [inst],
        }
        _zip_add(zf, "pack.json", json.dumps(spec, ensure_ascii=False, indent=2).encode("utf-8"))
        _add_examples(zf, examples)
    return dest


def create_onnx_tts_pack_zip(
    dest: str | os.PathLike,
    *,
    pack_id: str,
    name: str,
    version: str = "1.0.0",
    description: str = "",
    license: str = "",
    runtime_dir: str | os.PathLike,
    voice: str = "af_heart",
    lang: str = "en-us",
    sample_rate: int = 24000,
    vocal: bool = True,
    speed: float | None = None,
    phrase_speed: float | None = None,
    examples: dict[str, Path] | None = None,
) -> Path:
    """生成 onnx-tts 引擎的声明式扩展包 zip（把运行库目录打进 runtime/<id>/）。"""
    for label, val in (("speed", speed), ("phrase_speed", phrase_speed)):
        if val is not None and not 0.5 <= float(val) <= 2.0:
            raise ValueError(f"{label} 必须在 0.5–2.0 之间")
    pid = slugify(pack_id)
    rt = Path(runtime_dir)
    helper = rt / "kokoro_helper.py"
    if not helper.is_file():
        raise ValueError(f"运行库目录缺少 kokoro_helper.py：{rt}")
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(rt.rglob("*")):
            if path.is_dir() or path.is_symlink() and not path.exists():
                continue
            rel = path.relative_to(rt).as_posix()
            if any(part == "__pycache__" or part.startswith(".") for part in PurePosixPath(rel).parts):
                continue
            if path.is_file():
                _zip_write_file(zf, f"runtime/{pid}/{rel}", path)
        inst = {
            "key": f"{pid}-voice",
            "label": name,
            "vocal": bool(vocal),
            "engine": "onnx-tts",
            "runtime": pid,
            "voice": voice,
            "lang": lang,
            "sample_rate": int(sample_rate),
        }
        if speed is not None:
            inst["speed"] = float(speed)
        if phrase_speed is not None:
            inst["phrase_speed"] = float(phrase_speed)
        spec = {
            "format": PACK_FORMAT,
            "id": pid,
            "name": name,
            "version": version,
            "description": description,
            "license": license,
            "requires": ["onnx-tts"],
            "instruments": [inst],
        }
        _zip_add(zf, "pack.json", json.dumps(spec, ensure_ascii=False, indent=2).encode("utf-8"))
        _add_examples(zf, examples)
    return dest
