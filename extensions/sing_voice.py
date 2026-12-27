"""FarisMC 外接扩展：真人语音调音演唱（macOS say + WORLD 变调）+「真人 + 合唱」组合。

这是一个独立于 FarisMC 核心的扩展包：把本文件复制（或软链）到
    ~/Library/Application Support/FarisMC/extensions/
后重启 FarisMC，乐器下拉框里会出现：
  - 真人女声 Vocal（sing_voice_f）：macOS 系统女声（英语 Samantha / 日语 Kyoko 等）
  - 真人男声 Vocal（sing_voice_m）：macOS 系统男声（英语 Daniel / 日语 Otoya 等）
  - 真人女声 + 合唱（sing_voice_duet）：真人女声主唱叠一层内置女声合唱铺底

原理（与「系统女声 Vocal」说唱扩展不同，这里是真正的调音演唱）：
1. 对每个带歌词音符调用 `say`（默认语速 130）合成该音节，裁掉静音；
2. 用 WORLD 声码器（pyworld，项目已安装）分析出基频 F0、谱包络与非周期成分；
3. 把 F0 整条替换成音符音高（长音带 5.2Hz 轻颤音），谱包络与非周期成分按帧重采样到音符时值，
   清辅音帧保持清音（F0=0），再用 WORLD 重新合成——保留真人音色与共振峰，不走调、不是念白；
4. 原始 `say` 输出与最终结果都做缓存（磁盘 + 内存）。

依赖：macOS（`say` 命令）+ `pyworld`（见 pyproject.toml，已作为项目依赖安装）。
缺少任一项时扩展自动跳过，工程里引用这些音色的轨道回退为内置人声。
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
import warnings
from pathlib import Path

import numpy as np

from farismc.extensions import Extension, ExtensionInstrument

log = logging.getLogger("farismc.ext.sing_voice")

KEY_FEMALE = "sing_voice_f"
KEY_MALE = "sing_voice_m"
KEY_DUET = "sing_voice_duet"
SAMPLE_RATE = 44100
RELEASE_S = 0.05
SAY_RATE = 130
_CACHE_VERSION = "v1"
_FRAME_MS = 5.0
_VIBRATO_HZ = 5.2
_VIBRATO_SEMITONES = 0.22

# 每种 (语言, 性别) 的首选语音；按顺序取第一个本机已安装的
_VOICES: dict[tuple[str, str], list[str]] = {
    ("en", "f"): [
        "Samantha", "Ava (Premium)", "Zoe (Premium)", "Allison", "Kathy",
        "Flo (English (US))", "Sandy (English (US))", "Shelley (English (US))",
        "Karen", "Moira", "Tessa",
    ],
    ("en", "m"): [
        "Daniel", "Alex", "Tom", "Evan", "Nathan", "Fred",
        "Reed (English (US))", "Eddy (English (US))", "Rocko (English (US))", "Ralph",
    ],
    ("ja", "f"): [
        "Kyoko", "O-ren", "Flo (Japanese (Japan))", "Sandy (Japanese (Japan))",
        "Shelley (Japanese (Japan))", "Grandma (Japanese (Japan))",
    ],
    ("ja", "m"): [
        "Otoya", "Hattori", "Eddy (Japanese (Japan))", "Reed (Japanese (Japan))",
        "Rocko (Japanese (Japan))", "Grandpa (Japanese (Japan))",
    ],
}

_VOICE_LINE = re.compile(r"^(?P<name>.+?)\s+(?P<locale>[a-z]{2}[_-][A-Za-z0-9]{2,3})\s+#")
_installed_voices: set[str] | None = None
_render_cache: dict[tuple, np.ndarray] = {}
_pyworld = None


def _world():
    """延迟加载 pyworld（首次调用时才导入）。"""
    global _pyworld
    if _pyworld is None:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                import pyworld  # type: ignore[import-not-found]
            _pyworld = pyworld
        except Exception:  # noqa: BLE001
            log.warning("未找到 pyworld，真人语音调音扩展不可用", exc_info=True)
            _pyworld = False
    return _pyworld or None


def _available() -> bool:
    return sys.platform == "darwin" and shutil.which("say") is not None and _world() is not None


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


def _voice_is_japanese(voice: str) -> bool:
    return voice in _VOICES[("ja", "m")] or voice in _VOICES[("ja", "f")]


def _pick_voice(lang: str, gender: str) -> str | None:
    installed = _installed()
    for g in (gender, "f" if gender == "m" else "m"):
        for cand in _VOICES.get((lang, g), []):
            if cand in installed:
                return cand
    return None


def _cache_dir() -> Path:
    override = os.environ.get("FARISMC_VOICE_CACHE_DIR")
    if override:
        return Path(override).expanduser()
    return Path.home() / "Library" / "Caches" / "FarisMC" / "sing_voice"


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


def _say_raw(voice: str, rate: int, text: str) -> np.ndarray | None:
    """调用系统 say 合成一段文本，返回 44.1kHz 单声道波形；结果写入磁盘缓存。"""
    tag = f"{_CACHE_VERSION}|{voice}|{rate}|{text}"
    cache_path = _cache_dir() / (hashlib.sha1(tag.encode("utf-8")).hexdigest() + ".wav")
    cached = _read_wav(cache_path)
    if cached is not None:
        return cached
    with tempfile.TemporaryDirectory(prefix="farismc_sing_") as td:
        out = os.path.join(td, "out.wav")
        cmd = ["say", "-v", voice, "--file-format=WAVE", "--data-format=LEI16@44100",
               "-r", str(int(rate)), "-o", out, text]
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
    return y


def _fit_frames(values: np.ndarray, idxs: np.ndarray) -> np.ndarray:
    """按浮点帧索引对二维数组做线性插值重采样。"""
    n = values.shape[0]
    i0 = np.floor(idxs).astype(np.int64)
    i1 = np.minimum(i0 + 1, n - 1)
    w = (idxs - i0)
    if values.ndim == 1:
        return values[i0] * (1.0 - w) + values[i1] * w
    w = w[:, None]
    return values[i0] * (1.0 - w) + values[i1] * w


def _sing_world(spoken: np.ndarray, f0_target: float, hold_s: float) -> np.ndarray | None:
    """WORLD 变调演唱：保留谱包络（音色 / 共振峰）与非周期成分，把 F0 整条换成音符音高。"""
    pw = _world()
    if pw is None:
        return None
    x = np.ascontiguousarray(spoken, dtype=np.float64)
    if x.size < 1024:
        return None
    try:
        f0i, t = pw.dio(x, SAMPLE_RATE, f0_floor=60.0, f0_ceil=450.0, frame_period=_FRAME_MS)
        f0 = pw.stonemask(x, f0i, t, SAMPLE_RATE)
        sp = pw.cheaptrick(x, f0, t, SAMPLE_RATE)
        ap = pw.d4c(x, f0, t, SAMPLE_RATE)
    except Exception:  # noqa: BLE001
        log.warning("WORLD 分析失败", exc_info=True)
        return None
    voiced = (f0 > 0.0).astype(np.float64)
    if float(np.mean(voiced)) < 0.05:
        return None
    n_frames = max(2, int(round(hold_s * 1000.0 / _FRAME_MS)))
    idxs = np.linspace(0.0, float(len(f0) - 1), n_frames)
    spn = _fit_frames(sp, idxs)
    apn = _fit_frames(ap, idxs)
    vn = _fit_frames(voiced, idxs) > 0.35
    if not bool(vn.any()):
        return None
    try:
        from farismc import voice_packs as core_packs

        apn = core_packs.tame_aperiodicity(apn, vn)
    except Exception:  # noqa: BLE001
        pass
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


def _normalize(body: np.ndarray, velocity: int) -> np.ndarray:
    rms = float(np.sqrt(np.mean(body ** 2))) if body.size else 0.0
    if rms <= 1e-6:
        return body
    vel_gain = 0.5 + 0.55 * (velocity / 100.0)
    gain = 0.2 / rms * vel_gain
    peak = float(np.max(np.abs(body)))
    if peak * gain > 0.93:
        gain = 0.93 / peak
    return body * gain


def _finish(body: np.ndarray, hold_n: int) -> np.ndarray:
    """把演唱主体对齐到 hold_n 个采样，补释放尾音并做尾部淡出。"""
    if body.size >= hold_n:
        seg = body[:hold_n].copy()
    else:
        seg = np.zeros(hold_n, dtype=np.float64)
        seg[:body.size] = body
    fade_n = min(seg.size, int(0.05 * SAMPLE_RATE))
    if fade_n > 1:
        seg[seg.size - fade_n:] *= np.cos(np.linspace(0.0, np.pi * 0.5, fade_n)) ** 2
    n_rel = int(RELEASE_S * SAMPLE_RATE)
    out = np.zeros(hold_n + n_rel, dtype=np.float64)
    out[:hold_n] = seg
    return out


def _render_voice(gender: str, pitch: int, duration_s: float, velocity: int, lyric: str) -> np.ndarray | None:
    pitch = int(max(24, min(96, int(pitch))))
    velocity = int(max(1, min(127, int(velocity))))
    hold_s = max(0.03, float(duration_s))
    text = lyric.strip()
    lang = "ja" if (text and _has_kana(text)) else "en"
    voice = _pick_voice(lang, gender)
    if voice is None:
        return None
    if not text:
        text = "あ" if _voice_is_japanese(voice) else "ah"
    key = (gender, voice, pitch, round(hold_s, 4), velocity, text)
    cached = _render_cache.get(key)
    if cached is not None:
        return cached

    hold_n = max(1, int(round(hold_s * SAMPLE_RATE)))
    raw = _say_raw(voice, SAY_RATE, text)
    if raw is None:
        return None
    active = _trim_silence(raw)
    if active.size == 0:
        return None
    f0_target = 440.0 * 2.0 ** ((pitch - 69) / 12.0)
    body = _sing_world(active, f0_target, hold_s)
    if body is None:
        return None
    body = _normalize(body, velocity)
    result = _finish(body, hold_n).astype(np.float32)
    if len(_render_cache) >= 512:
        _render_cache.clear()
    _render_cache[key] = result
    return result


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


def _render_phrase_voice(gender: str, notes: list) -> np.ndarray | None:
    """乐句级真人语音调音：整句 say + 前缀对齐 + 共享的平滑乐句重定时（失败返回 None 回退逐音）。"""
    if not notes or len(notes) < 2:
        return None
    try:
        from farismc import voice_packs
    except Exception:  # noqa: BLE001
        return None
    words = [_clean_phrase_word(getattr(n, "lyric", "")) for n in notes]
    if any(not w for w in words):
        return None
    text = _join_phrase_words(words)
    lang = "ja" if _has_kana(text) else "en"
    voice = _pick_voice(lang, gender)
    if voice is None:
        return None
    pitches = [int(max(24, min(96, int(n.pitch)))) for n in notes]
    durations = [max(0.03, float(n.duration_s)) for n in notes]
    velocities = [int(max(1, min(127, int(n.velocity)))) for n in notes]
    key = ("phrase", gender, voice, tuple(
        (p, round(float(n.start_s), 4), round(d, 4), v, w)
        for p, d, v, w, n in zip(pitches, durations, velocities, words, notes)
    ))
    cached = _render_cache.get(key)
    if cached is not None:
        return cached
    raw = _say_raw(voice, SAY_RATE, text)
    if raw is None:
        return None
    phrase = _trim_silence(raw)
    if phrase.size < 1200:
        return None
    prefixes: list[np.ndarray] = []
    for k in range(1, len(words)):
        pref_raw = _say_raw(voice, SAY_RATE, _join_phrase_words(words[:k]))
        if pref_raw is None:
            return None
        pref = _trim_silence(pref_raw)
        if pref.size < 400:
            return None
        prefixes.append(pref)
    out = voice_packs.phrase_sing(phrase, prefixes, pitches, durations, velocities)
    if out is None:
        return None
    if len(_render_cache) >= 512:
        _render_cache.clear()
    _render_cache[key] = out
    return out


def _render_phrase_female(notes: list) -> np.ndarray | None:
    return _render_phrase_voice("f", notes)


def _render_phrase_male(notes: list) -> np.ndarray | None:
    return _render_phrase_voice("m", notes)


def _render_phrase_duet(notes: list) -> np.ndarray | None:
    """乐句级真人女声主唱 + 内置合唱铺底。"""
    lead = _render_phrase_voice("f", notes)
    if lead is None:
        return None
    try:
        from farismc import synth as core_synth

        pads: list[tuple[int, np.ndarray]] = []
        count = len(notes)
        for i, n in enumerate(notes):
            pad = core_synth.render_vocal_lyric(
                int(n.pitch), max(0.03, float(n.duration_s)), int(n.velocity), str(n.lyric or ""), "vocal",
                legato_in=i > 0, legato_out=i < count - 1, pos_offset_s=float(n.start_s),
            )
            if pad.size:
                pads.append((int(round(float(n.start_s) * SAMPLE_RATE)), np.asarray(pad, dtype=np.float32)))
        total_len = max([len(lead)] + [off + len(pad) for off, pad in pads])
        out = np.zeros(total_len, dtype=np.float32)
        out[:len(lead)] += np.asarray(lead, dtype=np.float32)
        for off, pad in pads:
            end = min(total_len, off + len(pad))
            if end > off:
                out[off:end] += pad[: end - off] * np.float32(0.55)
        peak = float(np.max(np.abs(out))) if out.size else 0.0
        if peak > 0.93:
            out *= np.float32(0.93 / peak)
        return out
    except Exception:  # noqa: BLE001
        log.warning("乐句合唱铺底渲染失败，仅保留真人主唱", exc_info=True)
        return lead


def _render_female(pitch: int, duration_s: float, velocity: int, lyric: str) -> np.ndarray | None:
    return _render_voice("f", pitch, duration_s, velocity, lyric)


def _render_male(pitch: int, duration_s: float, velocity: int, lyric: str) -> np.ndarray | None:
    return _render_voice("m", pitch, duration_s, velocity, lyric)


def _render_duet(pitch: int, duration_s: float, velocity: int, lyric: str) -> np.ndarray | None:
    """真人女声主唱 + 内置女声合唱铺底（组合人声）。"""
    lead = _render_voice("f", pitch, duration_s, velocity, lyric)
    if lead is None:
        return None
    try:
        from farismc import synth as core_synth

        pad = core_synth.render_vocal_lyric(int(pitch), max(0.03, float(duration_s)), int(velocity),
                                            lyric, "vocal")
    except Exception:  # noqa: BLE001
        log.warning("合唱铺底渲染失败，仅保留真人主唱", exc_info=True)
        return lead
    pad = np.asarray(pad, dtype=np.float32)
    out = np.zeros(max(len(lead), len(pad)), dtype=np.float32)
    out[:len(lead)] += lead
    out[:len(pad)] += pad * np.float32(0.55)
    peak = float(np.max(np.abs(out))) if out.size else 0.0
    if peak > 0.93:
        out *= np.float32(0.93 / peak)
    return out


def _clear_cache() -> None:
    _render_cache.clear()


extension = Extension(
    id="sing-voice",
    name="真人语音调音演唱",
    version="0.1.0",
    description="macOS say 真人语音 + WORLD 变调按音高演唱，含真人+合唱组合音色",
    instruments=[
        ExtensionInstrument(key=KEY_FEMALE, label="真人女声 Vocal", vocal=True, render=_render_female,
                            phrase_render=_render_phrase_female),
        ExtensionInstrument(key=KEY_MALE, label="真人男声 Vocal", vocal=True, render=_render_male,
                            phrase_render=_render_phrase_male),
        ExtensionInstrument(key=KEY_DUET, label="真人女声 + 合唱", vocal=True, render=_render_duet,
                            phrase_render=_render_phrase_duet),
    ],
    available=_available,
    clear_cache=_clear_cache,
)
