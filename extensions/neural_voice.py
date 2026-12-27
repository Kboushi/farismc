"""FarisMC 外接扩展：神经人声（开源神经语音模型 Kokoro-82M + WORLD 逐音高调音演唱）。

这是一个独立于 FarisMC 核心的扩展包：把本文件复制（或软链）到
    ~/Library/Application Support/FarisMC/extensions/
（kokoro 已列在 pyproject.toml 依赖里，`uv sync` 即安装），或者通过扩展包
「神经人声增强包」一键安装（自带 ONNX 运行库，无需 PyTorch，普通用户推荐）后重启 FarisMC，
乐器下拉框里会出现：
  - 神经女声 Vocal（neural_voice_f）：Kokoro-82M 开源神经语音模型（hexgrad，Apache-2.0）+ WORLD 变调
  - 神经男声 Vocal（neural_voice_m）：同上男声
  - 神经女声 + 合唱（neural_voice_duet）：神经女声主唱叠一层内置女声合唱铺底

原理（v1.2 乐句级自然歌声）：
1. 把同一轨上连续演唱的整句歌词（以空格分词，或 CJK 连续字符）交给 Kokoro-82M 以较慢语速
   （PHRASE_SPEED = 0.78）一次合成整句自然语音；进程内 Kokoro 直接使用模型预测的逐词时间戳
   作为精确词边界（并缓存到 .timing.json），外置 ONNX 运行库没有时间戳时回退到前 1..n-1 个词前缀
   与 40 维 log-mel 前缀 DTW；
2. WORLD 声码器分析整句（F0 / 谱包络 / 非周期成分），按词边界把每个音符重定时到音符时值：
   长音只拉伸词内最稳定的浊音核（元音延续），辅音与过渡段保持自然语速，避免整词慢放；
3. 用连续指数滑音替换 F0 并按音符加颤音，再整句合成一次，保留自然连读、共振峰与词间过渡，
   而不是逐词拼接；按原声自然音高把整句整体按八度移到舒适声区（auto_register），避免 TTS
   人声被强行拉高 1–2 个八度；
4. 逐音符做力度与 RMS 响度平衡，结果做磁盘 + 内存缓存；乐句渲染失败时回退逐音渲染。

说明：Kokoro 是开源神经网络语音模型（不是 DiffSinger 那类专用歌声模型），通过乐句级
phrase_render 适配自然歌声；扩展 API 的 phrase_render 也可接入专用歌声模型。
合成来源二选一：源码环境里已安装 kokoro + PyTorch 时直接进程内合成；否则使用扩展包装好的
运行库（~/Library/Application Support/FarisMC/runtimes/neural，ONNX 版 Kokoro，由子进程
辅助进程合成）。两者都没有时扩展自动跳过，回退内置人声。
"""
from __future__ import annotations

import atexit
import hashlib
import json
import logging
import os
import select
import subprocess
import tempfile
import threading
import time
import warnings
import wave
from importlib.util import find_spec
from pathlib import Path

import numpy as np

from farismc.extensions import Extension, ExtensionInstrument, runtimes_dir

log = logging.getLogger("farismc.ext.neural_voice")

KEY_FEMALE = "neural_voice_f"
KEY_MALE = "neural_voice_m"
KEY_DUET = "neural_voice_duet"
SAMPLE_RATE = 44100
RELEASE_S = 0.05
KOKORO_SR = 24000
REPO_ID = "hexgrad/Kokoro-82M"
VOICE_FEMALE = "af_heart"
VOICE_MALE = "am_michael"
_CACHE_VERSION = "v3"
_FRAME_MS = 5.0
_VIBRATO_HZ = 5.2
_VIBRATO_SEMITONES = 0.22
PHRASE_SPEED = 0.78

_render_cache: dict[tuple, np.ndarray] = {}
_pipelines: dict[str, object] = {}
_pyworld = None
_lock = threading.Lock()
_helper_proc: subprocess.Popen | None = None
_helper_lock = threading.Lock()
RUNTIME_NAME = "neural"
_RUNTIME_PYTHON = "python/bin/python3.12"
_RUNTIME_HELPER = "kokoro_helper.py"


def _world():
    global _pyworld
    if _pyworld is None:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                import pyworld  # type: ignore[import-not-found]
            _pyworld = pyworld
        except Exception:  # noqa: BLE001
            log.warning("未找到 pyworld，神经人声扩展不可用", exc_info=True)
            _pyworld = False
    return _pyworld or None


def _runtime_dir() -> Path | None:
    d = runtimes_dir() / RUNTIME_NAME
    if (
        (d / _RUNTIME_HELPER).is_file()
        and (d / _RUNTIME_PYTHON).is_file()
        and (d / "model.onnx").is_file()
        and (d / "voices.bin").is_file()
    ):
        return d
    return None


def _has_inprocess_kokoro() -> bool:
    return find_spec("kokoro") is not None


def _available() -> bool:
    return _world() is not None and (_has_inprocess_kokoro() or _runtime_dir() is not None)


def _is_kana(ch: str) -> bool:
    code = ord(ch)
    return 0x3041 <= code <= 0x309F or 0x30A1 <= code <= 0x30F6 or ch == "ー"


def _has_kana(text: str) -> bool:
    return any(_is_kana(ch) for ch in text)


def _cache_dir() -> Path:
    override = os.environ.get("FARISMC_VOICE_CACHE_DIR")
    if override:
        return Path(override).expanduser() / "neural_voice"
    return Path.home() / "Library" / "Caches" / "FarisMC" / "neural_voice"


def _get_pipeline(lang_code: str):
    with _lock:
        pipe = _pipelines.get(lang_code)
        if pipe is not None:
            return pipe
        os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
        import torch  # type: ignore[import-not-found]

        if not hasattr(torch.jit, "script"):  # torch 2.16 移除了 TorchScript，老版 spacy 依赖它
            torch.jit.script = lambda fn=None, **kw: fn if fn is not None else (lambda f: f)  # type: ignore[attr-defined]
        from kokoro import KPipeline  # type: ignore[import-not-found]

        pipe = KPipeline(lang_code=lang_code, repo_id=REPO_ID)
        _pipelines[lang_code] = pipe
        return pipe


def _read_word_cache(path: Path) -> np.ndarray | None:
    try:
        with wave.open(str(path), "rb") as wf:
            if wf.getframerate() != KOKORO_SR or wf.getsampwidth() != 2 or wf.getnchannels() != 1:
                return None
            n = wf.getnframes()
            if n <= 0:
                return None
            return np.frombuffer(wf.readframes(n), dtype="<i2").astype(np.float64) / 32768.0
    except (OSError, EOFError, wave.Error):
        return None


def _write_word_cache(path: Path, data: np.ndarray) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        pcm = np.clip(data * 32767.0, -32768, 32767).astype("<i2")
        tmp = path.with_suffix(".tmp")
        with wave.open(str(tmp), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(KOKORO_SR)
            wf.writeframes(pcm.tobytes())
        os.replace(tmp, path)
    except OSError:
        pass


def _helper_line(proc: subprocess.Popen, timeout: float) -> dict | None:
    fd = proc.stdout.fileno() if proc.stdout is not None else -1
    if fd < 0:
        return None
    buf = bytearray()
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        ready, _, _ = select.select([fd], [], [], remaining)
        if not ready:
            return None
        chunk = os.read(fd, 65536)
        if not chunk:
            return None
        buf.extend(chunk)
        if b"\n" in buf:
            line = bytes(buf).split(b"\n", 1)[0]
            try:
                reply = json.loads(line.decode("utf-8", "replace"))
            except ValueError:
                return None
            return reply if isinstance(reply, dict) else None


def _kill_helper_locked() -> None:
    global _helper_proc
    proc = _helper_proc
    _helper_proc = None
    if proc is None:
        return
    try:
        if proc.poll() is None:
            if proc.stdin is not None:
                try:
                    proc.stdin.write(b'{"cmd": "quit"}\n')
                    proc.stdin.flush()
                except OSError:
                    pass
            proc.wait(timeout=2)
    except Exception:  # noqa: BLE001
        pass
    if proc.poll() is None:
        try:
            proc.kill()
            proc.wait(timeout=2)
        except Exception:  # noqa: BLE001
            pass


def _stop_helper() -> None:
    with _helper_lock:
        _kill_helper_locked()


atexit.register(_stop_helper)


def _helper_call(lang_code: str, voice: str, text: str, out_path: Path, speed: float = 1.0) -> bool:
    """把合成请求发给运行库辅助进程（子进程，常驻），成功时写出 24kHz WAV。"""
    global _helper_proc
    rt = _runtime_dir()
    if rt is None:
        return False
    with _helper_lock:
        proc = _helper_proc
        if proc is not None and proc.poll() is not None:
            proc = None
            _helper_proc = None
        if proc is None:
            env = dict(os.environ)
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            try:
                proc = subprocess.Popen(
                    [str(rt / _RUNTIME_PYTHON), "-I", str(rt / _RUNTIME_HELPER), "--server"],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    cwd=str(rt),
                    env=env,
                )
            except OSError:
                log.warning("神经人声运行库启动失败", exc_info=True)
                return False
            reply = _helper_line(proc, 120.0)
            if reply is None or not reply.get("ok"):
                log.warning("神经人声运行库初始化失败：%s", reply)
                try:
                    proc.kill()
                    proc.wait(timeout=2)
                except Exception:  # noqa: BLE001
                    pass
                return False
            _helper_proc = proc
        lang = "ja" if lang_code == "j" else "en-us"
        request = json.dumps({
            "text": text, "voice": voice, "lang": lang, "speed": round(float(speed), 3), "out": str(out_path),
        })
        try:
            assert proc.stdin is not None
            proc.stdin.write(request.encode("utf-8") + b"\n")
            proc.stdin.flush()
            reply = _helper_line(proc, 120.0)
        except (OSError, ValueError):
            reply = None
        if reply is None or not reply.get("ok"):
            log.warning("神经人声运行库合成失败: voice=%s text=%r reply=%s", voice, text, reply)
            if reply is None or proc.poll() is not None:
                _kill_helper_locked()
            return False
        return out_path.is_file()


def _synth_inprocess(lang_code: str, voice: str, text: str,
                     speed: float = 1.0) -> tuple[np.ndarray | None, list[dict] | None]:
    try:
        pipe = _get_pipeline(lang_code)
        chunks = []
        tokens: list[dict] = []
        offset = 0.0
        timed = True
        for res in pipe(text, voice=voice, speed=float(speed)):
            audio = getattr(res, "audio", None)
            if audio is None and isinstance(res, (tuple, list)) and len(res) >= 3:
                audio = res[2]
            if audio is None:
                continue
            arr = audio.numpy() if hasattr(audio, "numpy") else np.asarray(audio)
            arr = np.asarray(arr, dtype=np.float64).reshape(-1)
            chunks.append(arr)
            toks = getattr(res, "tokens", None)
            if toks:
                for tk in toks:
                    s_ts = getattr(tk, "start_ts", None)
                    e_ts = getattr(tk, "end_ts", None)
                    if s_ts is None or e_ts is None:
                        timed = False
                        continue
                    tokens.append({
                        "text": str(getattr(tk, "text", "") or ""),
                        "start": float(s_ts) + offset,
                        "end": float(e_ts) + offset,
                    })
            else:
                timed = False
            offset += arr.size / float(KOKORO_SR)
    except Exception:  # noqa: BLE001
        log.warning("Kokoro 合成失败: lang=%s voice=%s text=%r", lang_code, voice, text, exc_info=True)
        return None, None
    if not chunks:
        return None, None
    return np.concatenate(chunks), (tokens if timed and tokens else None)


def _synth_runtime(lang_code: str, voice: str, text: str, speed: float = 1.0) -> np.ndarray | None:
    cache_dir = _cache_dir()
    tmp_path: Path | None = None
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix="helper-", suffix=".wav", dir=str(cache_dir))
        os.close(fd)
        tmp_path = Path(name)
        if not _helper_call(lang_code, voice, text, tmp_path, speed):
            return None
        return _read_word_cache(tmp_path)
    except OSError:
        log.warning("神经人声运行库临时文件失败", exc_info=True)
        return None
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


def _word_cache_path(lang_code: str, voice: str, text: str, speed: float = 1.0) -> Path:
    tag = f"{_CACHE_VERSION}|{REPO_ID}|{voice}|{round(float(speed), 3)}|{text}"
    return _cache_dir() / (hashlib.sha1(tag.encode("utf-8")).hexdigest() + ".wav")


def _timing_path(wav_path: Path) -> Path:
    return wav_path.with_suffix(".timing.json")


def _write_timing_cache(wav_path: Path, tokens: list[dict]) -> None:
    try:
        path = _timing_path(wav_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(tokens, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def _read_timing_cache(wav_path: Path) -> list[dict] | None:
    try:
        data = json.loads(_timing_path(wav_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, list) or not data:
        return None
    out: list[dict] = []
    for item in data:
        if not isinstance(item, dict):
            return None
        try:
            out.append({
                "text": str(item.get("text", "")),
                "start": float(item["start"]),
                "end": float(item["end"]),
            })
        except (KeyError, TypeError, ValueError):
            return None
    return out


def _kokoro_word(lang_code: str, voice: str, text: str, speed: float = 1.0) -> np.ndarray | None:
    """Kokoro 神经语音合成一个词或整句，返回 24kHz 单声道波形；结果写入磁盘缓存。"""
    cache_path = _word_cache_path(lang_code, voice, text, speed)
    cached = _read_word_cache(cache_path)
    if cached is not None:
        return cached
    tokens: list[dict] | None = None
    if _has_inprocess_kokoro():
        data, tokens = _synth_inprocess(lang_code, voice, text, speed)
    else:
        data = _synth_runtime(lang_code, voice, text, speed)
    if data is None:
        return None
    if data.size == 0 or float(np.max(np.abs(data))) < 1e-5:
        return None
    _write_word_cache(cache_path, data)
    if tokens:
        _write_timing_cache(cache_path, tokens)
    return data


def _trim_bounds(x: np.ndarray, sr: int) -> tuple[int, int]:
    if x.size == 0:
        return 0, 0
    peak = float(np.max(np.abs(x)))
    if peak < 1e-4:
        return 0, 0
    above = np.where(np.abs(x) > max(0.004, peak * 0.03))[0]
    if above.size == 0:
        return 0, 0
    pre = int(0.012 * sr)
    post = int(0.015 * sr)
    a = max(0, int(above[0]) - pre)
    b = min(len(x), int(above[-1]) + post)
    return a, b


def _trim_silence(x: np.ndarray, sr: int) -> np.ndarray:
    a, b = _trim_bounds(x, sr)
    if b <= a:
        return np.zeros(0, dtype=np.float64)
    y = x[a:b].astype(np.float64, copy=True)
    y -= float(np.mean(y))
    return y


def _norm_token(text: str) -> str:
    return "".join(ch for ch in str(text).lower() if ch.isalnum())


def _resample(x: np.ndarray, sr_from: int, sr_to: int) -> np.ndarray:
    if x.size == 0 or sr_from == sr_to:
        return x
    new_n = max(1, int(round(len(x) * sr_to / float(sr_from))))
    return np.interp(np.linspace(0.0, len(x) - 1, new_n), np.arange(len(x)), x)


def _fit_frames(values: np.ndarray, idxs: np.ndarray) -> np.ndarray:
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
    lang = "j" if (text and _has_kana(text)) else "a"
    voice = VOICE_FEMALE if gender == "f" else VOICE_MALE
    if not text:
        text = "あ" if lang == "j" else "ah"
    key = (gender, voice, pitch, round(hold_s, 4), velocity, text)
    cached = _render_cache.get(key)
    if cached is not None:
        return cached

    hold_n = max(1, int(round(hold_s * SAMPLE_RATE)))
    raw = _kokoro_word(lang, voice, text)
    if raw is None:
        return None
    active = _trim_silence(raw, KOKORO_SR)
    if active.size == 0:
        return None
    active = _resample(active, KOKORO_SR, SAMPLE_RATE)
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


def _render_female(pitch: int, duration_s: float, velocity: int, lyric: str) -> np.ndarray | None:
    return _render_voice("f", pitch, duration_s, velocity, lyric)


def _render_male(pitch: int, duration_s: float, velocity: int, lyric: str) -> np.ndarray | None:
    return _render_voice("m", pitch, duration_s, velocity, lyric)


def _render_duet(pitch: int, duration_s: float, velocity: int, lyric: str) -> np.ndarray | None:
    """神经女声主唱 + 内置女声合唱铺底（组合人声）。"""
    lead = _render_voice("f", pitch, duration_s, velocity, lyric)
    if lead is None:
        return None
    try:
        from farismc import synth as core_synth

        pad = core_synth.render_vocal_lyric(int(pitch), max(0.03, float(duration_s)), int(velocity),
                                            lyric, "vocal")
    except Exception:  # noqa: BLE001
        log.warning("合唱铺底渲染失败，仅保留神经主唱", exc_info=True)
        return lead
    pad = np.asarray(pad, dtype=np.float32)
    out = np.zeros(max(len(lead), len(pad)), dtype=np.float32)
    out[:len(lead)] += lead
    out[:len(pad)] += pad * np.float32(0.55)
    peak = float(np.max(np.abs(out))) if out.size else 0.0
    if peak > 0.93:
        out *= np.float32(0.93 / peak)
    return out


def _clean_word(lyric: str) -> str:
    text = str(lyric or "").strip()
    if len(text) >= 2 and text.startswith("(") and text.endswith(")"):
        text = text[1:-1].strip()
    return text


def _join_words(words: list[str]) -> str:
    if not words:
        return ""
    no_space = any(
        0x3040 <= ord(ch) <= 0x30FF or 0x3400 <= ord(ch) <= 0x9FFF
        or 0xAC00 <= ord(ch) <= 0xD7AF or 0xF900 <= ord(ch) <= 0xFAFF
        for word in words for ch in word
    )
    return "".join(words) if no_space else " ".join(words)


def _phrase_raw(lang: str, voice: str, text: str) -> np.ndarray | None:
    raw = _kokoro_word(lang, voice, text, PHRASE_SPEED)
    if raw is None:
        return None
    active = _trim_silence(raw, KOKORO_SR)
    if active.size == 0:
        return None
    return _resample(active, KOKORO_SR, SAMPLE_RATE).astype(np.float64)


def _phrase_raw_timed(lang: str, voice: str, text: str) -> tuple[np.ndarray | None, list[dict] | None, float]:
    """整句波形 + 模型输出的词级时间戳（若有）+ 裁剪掉的起始秒数（用于把时间戳对齐到裁剪后音频）。"""
    raw = _kokoro_word(lang, voice, text, PHRASE_SPEED)
    if raw is None:
        return None, None, 0.0
    a, b = _trim_bounds(raw, KOKORO_SR)
    if b <= a:
        return None, None, 0.0
    active = raw[a:b].astype(np.float64, copy=True)
    active -= float(np.mean(active))
    trim_start = a / float(KOKORO_SR)
    tokens = _read_timing_cache(_word_cache_path(lang, voice, text, PHRASE_SPEED))
    audio = _resample(active, KOKORO_SR, SAMPLE_RATE).astype(np.float64)
    return audio, tokens, trim_start


def _phrase_word_bounds(tokens: list[dict] | None, words: list[str], trim_start: float,
                        phrase_dur: float) -> list[tuple[float, float]] | None:
    if not tokens or len(tokens) != len(words):
        return None
    if [_norm_token(t.get("text", "")) for t in tokens] != [_norm_token(w) for w in words]:
        return None
    bounds: list[tuple[float, float]] = []
    prev = 0.0
    count = len(tokens)
    for i, item in enumerate(tokens):
        end = float(item["end"]) - trim_start
        if i == count - 1:
            end = phrase_dur
        else:
            end = max(min(end, phrase_dur), prev + 0.02)
        bounds.append((0.0 if i == 0 else prev, end))
        prev = end
    return bounds


def _render_phrase_voice(gender: str, notes: list) -> np.ndarray | None:
    """整条乐句合成：整句 TTS + 前缀对齐 + WORLD 重定时/连续音高（失败返回 None 回退逐音渲染）。"""
    if not notes:
        return None
    words = [_clean_word(getattr(n, "lyric", "")) for n in notes]
    if any(not w for w in words):
        return None
    text = _join_words(words)
    lang = "j" if _has_kana(text) else "a"
    voice = VOICE_FEMALE if gender == "f" else VOICE_MALE
    pitches = [max(24, min(96, int(n.pitch))) for n in notes]
    durations = [max(0.03, float(n.duration_s)) for n in notes]
    velocities = [max(1, min(127, int(n.velocity))) for n in notes]
    key = ("phrase", gender, voice, round(PHRASE_SPEED, 3),
           tuple((p, round(float(n.start_s), 4), round(d, 4), v, w)
                 for p, d, v, w, n in zip(pitches, durations, velocities, words, notes)))
    cached = _render_cache.get(key)
    if cached is not None:
        return cached
    try:
        from farismc import voice_packs as core_packs
    except Exception:  # noqa: BLE001
        return None
    phrase, tokens, trim_start = _phrase_raw_timed(lang, voice, text)
    if phrase is None:
        return None
    word_bounds = _phrase_word_bounds(tokens, words, trim_start, len(phrase) / float(SAMPLE_RATE))
    prefixes: list[np.ndarray] = []
    if word_bounds is None:
        for k in range(1, len(words)):
            pref = _phrase_raw(lang, voice, _join_words(words[:k]))
            if pref is None:
                return None
            prefixes.append(pref)
    out = core_packs.phrase_sing(
        phrase, prefixes, pitches, durations, velocities,
        word_bounds=word_bounds, auto_register=True,
    )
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
    """乐句级神经女声主唱 + 内置合唱铺底。"""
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
        log.warning("乐句合唱铺底渲染失败，仅保留神经主唱", exc_info=True)
        return lead


def _clear_cache() -> None:
    _render_cache.clear()


extension = Extension(
    id="neural-voice",
    name="神经人声（Kokoro + WORLD）",
    version="0.2.0",
    description="开源神经语音模型 Kokoro-82M + 乐句级 WORLD 重定时演唱，含神经+合唱组合音色",
    instruments=[
        ExtensionInstrument(key=KEY_FEMALE, label="神经女声 Vocal", vocal=True, render=_render_female,
                            phrase_render=_render_phrase_female),
        ExtensionInstrument(key=KEY_MALE, label="神经男声 Vocal", vocal=True, render=_render_male,
                            phrase_render=_render_phrase_male),
        ExtensionInstrument(key=KEY_DUET, label="神经女声 + 合唱", vocal=True, render=_render_duet,
                            phrase_render=_render_phrase_duet),
    ],
    available=_available,
    clear_cache=_clear_cache,
)
