"""音频文件读写：内置 WAV / AIFF 解码，WAV 16/24-bit PCM 与 32-bit float 写入，重采样与波形包络。"""
from __future__ import annotations

import os
import struct
import tempfile
import threading
from collections import OrderedDict

import numpy as np

SUPPORTED_EXTENSIONS: tuple[str, ...] = (".wav", ".aif", ".aiff", ".flac", ".mp3")
BUILTIN_EXTENSIONS: tuple[str, ...] = (".wav", ".aif", ".aiff")
BIT_DEPTHS: tuple[int, ...] = (16, 24, 32)
EXPORT_SAMPLE_RATES: tuple[int, ...] = (44100, 48000, 96000)
RECORD_SAMPLE_RATES: tuple[int, ...] = (44100, 48000)

_CACHE_LOCK = threading.RLock()
_DECODE_CACHE: "OrderedDict[tuple[str, int, int], tuple[np.ndarray, int]]" = OrderedDict()
_CACHE_MAX = 12


def _fail(message_key: str, **kwargs) -> ValueError:
    from .i18n import t

    return ValueError(t(message_key, **kwargs))


def _to_stereo(samples: np.ndarray, channels: int) -> np.ndarray:
    if channels <= 0:
        return np.zeros((0, 2), dtype=np.float32)
    samples = samples.reshape(-1, channels).astype(np.float32, copy=False)
    if channels == 1:
        return np.ascontiguousarray(np.repeat(samples, 2, axis=1))
    if channels == 2:
        return np.ascontiguousarray(samples)
    return np.ascontiguousarray(samples[:, :2])


# ---------------------------------------------------------------- WAV 解码
def _decode_wav(data: bytes) -> tuple[np.ndarray, int]:
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise _fail("不是有效的 WAV 文件")
    pos = 12
    fmt = None
    raw = None
    n = len(data)
    while pos + 8 <= n:
        cid = data[pos:pos + 4]
        size = struct.unpack("<I", data[pos + 4:pos + 8])[0]
        body = data[pos + 8:pos + 8 + size]
        pos += 8 + size + (size & 1)
        if cid == b"fmt ":
            fmt = body
        elif cid == b"data":
            raw = body
            if fmt is not None:
                break
    if fmt is None or len(fmt) < 16 or raw is None:
        raise _fail("WAV 文件缺少格式或音频数据")
    tag, channels, rate, _byte_rate, _align, bits = struct.unpack("<HHIIHH", fmt[:16])
    if tag == 0xFFFE and len(fmt) >= 40:
        tag = struct.unpack("<H", fmt[24:26])[0]
    if channels < 1 or rate < 8000 or rate > 192000:
        raise _fail("WAV 文件采样率或声道数无效")
    if tag == 3 and bits in (32, 64):
        arr = np.frombuffer(raw, dtype="<f4" if bits == 32 else "<f8").astype(np.float32)
    elif tag == 1 and bits in (8, 16, 24, 32):
        if bits == 8:
            arr = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
        elif bits == 16:
            arr = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
        elif bits == 24:
            b = np.frombuffer(raw[: (len(raw) // 3) * 3], dtype=np.uint8).reshape(-1, 3).astype(np.int32)
            v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
            v = np.where(v & 0x800000, v - 0x1000000, v)
            arr = v.astype(np.float32) / 8388608.0
        else:
            arr = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
    else:
        raise _fail("不支持的 WAV 编码格式（仅支持 PCM 8/16/24/32-bit 与 32/64-bit float）")
    usable = (len(arr) // channels) * channels
    if usable <= 0:
        raise _fail("WAV 文件没有音频采样数据")
    return _to_stereo(arr[:usable], channels), int(rate)


# ---------------------------------------------------------------- AIFF 解码
def _read_extended(raw: bytes) -> float:
    if len(raw) < 10:
        return 0.0
    expon = ((raw[0] & 0x7F) << 8) | raw[1]
    mant = int.from_bytes(raw[2:10], "big")
    if expon == 0 and mant == 0:
        return 0.0
    value = float(mant) * (2.0 ** (expon - 16383 - 63))
    return -value if raw[0] & 0x80 else value


def _decode_aiff(data: bytes) -> tuple[np.ndarray, int]:
    if len(data) < 12 or data[:4] != b"FORM" or data[8:12] not in (b"AIFF", b"AIFC"):
        raise _fail("不是有效的 AIFF 文件")
    pos = 12
    n = len(data)
    comm = None
    ssnd = None
    while pos + 8 <= n:
        cid = data[pos:pos + 4]
        size = struct.unpack(">I", data[pos + 4:pos + 8])[0]
        body = data[pos + 8:pos + 8 + size]
        pos += 8 + size + (size & 1)
        if cid == b"COMM":
            comm = body
        elif cid == b"SSND":
            ssnd = body
    if comm is None or len(comm) < 18 or ssnd is None or len(ssnd) < 8:
        raise _fail("AIFF 文件缺少格式或音频数据")
    channels, _frames, bits = struct.unpack(">HIH", comm[:8])
    rate = int(round(_read_extended(comm[8:18])))
    compression = b"NONE"
    if len(comm) >= 22:
        compression = comm[18:22]
    offset = struct.unpack(">I", ssnd[:4])[0]
    raw = ssnd[8 + offset:]
    if channels < 1 or rate < 8000 or rate > 192000:
        raise _fail("AIFF 文件采样率或声道数无效")
    if compression in (b"fl32", b"FL32"):
        arr = np.frombuffer(raw, dtype=">f4").astype(np.float32)
    elif bits == 8:
        arr = np.frombuffer(raw, dtype=np.int8).astype(np.float32) / 128.0
    elif bits == 16:
        arr = np.frombuffer(raw[: len(raw) // 2 * 2], dtype="<i2" if compression == b"sowt" else ">i2").astype(np.float32) / 32768.0
    elif bits == 24:
        b = np.frombuffer(raw[: (len(raw) // 3) * 3], dtype=np.uint8).reshape(-1, 3)
        if compression == b"sowt":
            v = b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8) | (b[:, 2].astype(np.int32) << 16)
        else:
            v = (b[:, 0].astype(np.int32) << 16) | (b[:, 1].astype(np.int32) << 8) | b[:, 2].astype(np.int32)
        v = np.where(v & 0x800000, v - 0x1000000, v)
        arr = v.astype(np.float32) / 8388608.0
    elif bits == 32:
        arr = np.frombuffer(raw[: len(raw) // 4 * 4], dtype="<i4" if compression == b"sowt" else ">i4").astype(np.float32) / 2147483648.0
    else:
        raise _fail("不支持的 AIFF 位深（仅支持 8/16/24/32-bit 与 32-bit float）")
    usable = (len(arr) // channels) * channels
    if usable <= 0:
        raise _fail("AIFF 文件没有音频采样数据")
    return _to_stereo(arr[:usable], channels), int(rate)


def _decode_pedalboard(path: str) -> tuple[np.ndarray, int] | None:
    try:
        from pedalboard.io import AudioFile  # type: ignore
    except Exception:
        return None
    try:
        with AudioFile(path) as fh:
            sr = int(fh.samplerate)
            blocks = []
            while True:
                block = fh.read(65536)
                if block is None or getattr(block, "size", 0) == 0:
                    break
                blocks.append(block)
    except Exception as exc:
        raise _fail("无法解码音频文件：{error}", error=exc) from None
    if not blocks:
        raise _fail("音频文件没有采样数据")
    data = np.concatenate(blocks, axis=1).T
    arr = np.ascontiguousarray(data, dtype=np.float32)
    if arr.size == 0:
        raise _fail("音频文件没有采样数据")
    return _to_stereo(arr, arr.shape[1]), sr


def _decode_soundfile(path: str) -> tuple[np.ndarray, int] | None:
    try:
        import soundfile as sf  # type: ignore
    except Exception:
        return None
    try:
        data, sr = sf.read(path, dtype="float32", always_2d=True)
    except Exception as exc:
        raise _fail("无法解码音频文件：{error}", error=exc) from None
    if data.size == 0:
        raise _fail("音频文件没有采样数据")
    return _to_stereo(np.asarray(data, dtype=np.float32), data.shape[1]), int(sr)


def _decode_optional(path: str) -> tuple[np.ndarray, int] | None:
    """FLAC / MP3 等：优先用内置依赖 pedalboard 解码，不可用时再尝试 soundfile。"""
    result = _decode_pedalboard(path)
    if result is not None:
        return result
    return _decode_soundfile(path)


def decode_audio(path: str | os.PathLike) -> tuple[np.ndarray, int]:
    """解码音频文件为 (立体声 float32 数组 (n, 2), 采样率)。"""
    path = os.fspath(path)
    if not os.path.isfile(path):
        raise _fail("找不到音频文件：{path}", path=path)
    ext = os.path.splitext(path)[1].lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise _fail("不支持的音频格式：{ext}（支持 WAV / AIFF / FLAC / MP3）", ext=ext or "?")
    if ext not in BUILTIN_EXTENSIONS:
        result = _decode_optional(path)
        if result is None:
            raise _fail("当前环境不支持解码 {ext} 文件（WAV / AIFF 可内置解码；FLAC / MP3 需要 pedalboard 或 soundfile）", ext=ext)
        return result
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError as exc:
        raise _fail("读取音频文件失败：{error}", error=exc) from None
    if ext == ".wav":
        return _decode_wav(data)
    return _decode_aiff(data)


def load_audio(path: str | os.PathLike) -> tuple[np.ndarray, int]:
    """带缓存的解码（按绝对路径 + 修改时间 + 大小缓存）。"""
    abs_path = os.path.abspath(os.fspath(path))
    try:
        st = os.stat(abs_path)
        key = (abs_path, int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        raise _fail("找不到音频文件：{path}", path=os.fspath(path)) from None
    with _CACHE_LOCK:
        hit = _DECODE_CACHE.get(key)
        if hit is not None:
            _DECODE_CACHE.move_to_end(key)
            return hit[0], hit[1]
    audio, sr = decode_audio(abs_path)
    with _CACHE_LOCK:
        _DECODE_CACHE[key] = (audio, sr)
        while len(_DECODE_CACHE) > _CACHE_MAX:
            _DECODE_CACHE.popitem(last=False)
    return audio, sr


def clear_cache() -> None:
    with _CACHE_LOCK:
        _DECODE_CACHE.clear()


def audio_duration(path: str | os.PathLike) -> float:
    audio, sr = load_audio(path)
    return len(audio) / float(sr)


def waveform_envelope(audio: np.ndarray, buckets: int = 128) -> np.ndarray:
    """把音频（(n,) 或 (n, ch)）压缩成 buckets 个峰值（0..1），供波形显示。"""
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim > 1:
        arr = np.max(np.abs(arr), axis=1)
    else:
        arr = np.abs(arr)
    buckets = max(1, int(buckets))
    n = len(arr)
    if n == 0:
        return np.zeros(buckets, dtype=np.float32)
    edges = np.linspace(0, n, buckets + 1).astype(np.int64)
    out = np.zeros(buckets, dtype=np.float32)
    for i in range(buckets):
        lo, hi = edges[i], max(edges[i] + 1, edges[i + 1]) if i == buckets - 1 else edges[i + 1]
        lo = min(lo, n - 1)
        hi = min(max(hi, lo + 1), n)
        seg = arr[lo:hi]
        if seg.size:
            out[i] = float(seg.max())
    return out


# ---------------------------------------------------------------- WAV 写入
def write_wav(
    path: str | os.PathLike,
    audio: np.ndarray,
    *,
    sample_rate: int = 44100,
    bit_depth: int = 16,
    dither: bool = False,
) -> float:
    """写入立体声 WAV：16/24-bit PCM 或 32-bit float；可选 TPDF 抖动；原子替换。返回时长（秒）。"""
    if bit_depth not in BIT_DEPTHS:
        raise _fail("不支持的位深：{bits}（支持 16 / 24 / 32-bit float）", bits=bit_depth)
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim == 1:
        arr = np.repeat(arr[:, None], 2, axis=1)
    elif arr.ndim != 2:
        arr = arr.reshape(-1, 1)
    if arr.shape[1] == 1:
        arr = np.repeat(arr, 2, axis=1)
    elif arr.shape[1] > 2:
        arr = arr[:, :2]
    frames = len(arr)
    channels = 2
    sample_rate = int(sample_rate)
    if bit_depth == 16:
        tag, bits, width = 1, 16, 2
        scaled = np.clip(arr, -1.0, 1.0).astype(np.float64) * 32767.0
        if dither:
            rng = np.random.default_rng(20260101)
            noise = (rng.random(arr.shape) - rng.random(arr.shape)) * (np.abs(arr) > 1e-12)
            scaled = scaled + noise
        pcm = np.round(np.clip(scaled, -32768.0, 32767.0)).astype("<i2").tobytes()
    elif bit_depth == 24:
        tag, bits, width = 1, 24, 3
        scaled = np.clip(arr, -1.0, 1.0).astype(np.float64) * 8388607.0
        if dither:
            rng = np.random.default_rng(20260102)
            noise = (rng.random(arr.shape) - rng.random(arr.shape)) * (np.abs(arr) > 1e-12)
            scaled = scaled + noise
        v = np.round(np.clip(scaled, -8388608.0, 8388607.0)).astype(np.int32)
        b = np.empty((frames, channels, 3), dtype=np.uint8)
        b[:, :, 0] = v & 0xFF
        b[:, :, 1] = (v >> 8) & 0xFF
        b[:, :, 2] = (v >> 16) & 0xFF
        pcm = b.tobytes()
    else:
        tag, bits, width = 3, 32, 4
        pcm = np.ascontiguousarray(arr, dtype="<f4").tobytes()
    block_align = channels * width
    byte_rate = sample_rate * block_align
    fmt_chunk = struct.pack("<HHIIHH", tag, channels, sample_rate, byte_rate, block_align, bits)
    if tag == 3:
        fmt_chunk += struct.pack("<H", 0)  # cbSize
        fmt_id = b"fmt "
    else:
        fmt_id = b"fmt "
    data_size = len(pcm)
    riff_size = 4 + (8 + len(fmt_chunk)) + (8 + data_size)
    header = b"RIFF" + struct.pack("<I", riff_size) + b"WAVE" + fmt_id + struct.pack("<I", len(fmt_chunk)) + fmt_chunk
    data_hdr = b"data" + struct.pack("<I", data_size)
    path = os.fspath(path)
    directory = os.path.dirname(os.path.abspath(path)) or "."
    fd, tmp = tempfile.mkstemp(prefix=".farismc-wav-", suffix=".wav", dir=directory)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(header)
            fh.write(data_hdr)
            fh.write(pcm)
            fh.flush()
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return frames / float(sample_rate)


def resample_audio_hq(audio: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    """高质量频域重采样（带平滑抗混叠滚降），用于过采样导出；采样率相同返回副本。"""
    src_sr = int(src_sr)
    dst_sr = int(dst_sr)
    if src_sr == dst_sr:
        return np.asarray(audio, dtype=np.float32).copy()
    arr = np.asarray(audio, dtype=np.float32)
    squeeze = arr.ndim == 1
    if squeeze:
        arr = arr[:, None]
    n = len(arr)
    if n <= 1:
        return arr[:, 0].copy() if squeeze else arr.copy()
    out_n = max(1, int(round(n * dst_sr / float(src_sr))))
    if out_n <= 1:
        return np.zeros((out_n, arr.shape[1]), dtype=np.float32)[:, 0] if squeeze else np.zeros((out_n, arr.shape[1]), dtype=np.float32)
    out = np.empty((out_n, arr.shape[1]), dtype=np.float32)
    out_bins = out_n // 2 + 1
    for ch in range(arr.shape[1]):
        x = arr[:, ch].astype(np.float64)
        spec = np.fft.rfft(x)
        if dst_sr > src_sr:
            target = np.zeros(out_bins, dtype=np.complex128)
            k = min(len(spec), out_bins)
            target[:k] = spec[:k]
        else:
            target = spec[:out_bins].copy()
            # 降采样时对靠近新奈奎斯特频率的频段做余弦滚降，减少截断振铃
            taper = max(2, int(out_bins * 0.12))
            if out_bins > taper + 2:
                w = np.linspace(0.0, 1.0, taper)
                target[-taper:] *= (0.5 + 0.5 * np.cos(np.pi * w))
        y = np.fft.irfft(target, n=out_n) * (out_n / float(n))
        out[:, ch] = y.astype(np.float32)
    return out[:, 0] if squeeze else out


def resample_audio(audio: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    """线性插值重采样（(n, ch) 或 (n,)）；采样率相同直接返回副本。"""
    if int(src_sr) == int(dst_sr):
        return np.asarray(audio, dtype=np.float32)
    arr = np.asarray(audio, dtype=np.float32)
    squeeze = arr.ndim == 1
    if squeeze:
        arr = arr[:, None]
    n = len(arr)
    if n <= 1:
        return audio
    out_n = max(1, int(round(n * float(dst_sr) / float(src_sr))))
    x_old = np.arange(n, dtype=np.float64)
    x_new = np.arange(out_n, dtype=np.float64) * (float(src_sr) / float(dst_sr))
    out = np.empty((out_n, arr.shape[1]), dtype=np.float32)
    for ch in range(arr.shape[1]):
        out[:, ch] = np.interp(x_new, x_old, arr[:, ch].astype(np.float64)).astype(np.float32)
    return out[:, 0] if squeeze else out
