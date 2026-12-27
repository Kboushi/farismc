"""macOS Audio Unit 宿主（ctypes 调用 AudioToolbox，无需额外依赖）。

负责：扫描已注册的 AU（效果 aufx / 乐器 aumu）、实例化、读取/设置参数、
离线处理效果（分块 AudioUnitRender）与离线渲染乐器 MIDI。
实际加载与渲染在独立的 plugin_worker 子进程中执行，避免插件崩溃拖垮主程序。
"""
from __future__ import annotations

import ctypes
import logging
import platform
import struct
import threading
from ctypes import POINTER, byref

import numpy as np

log = logging.getLogger("farismc.au")

_IS_MAC = platform.system() == "Darwin"

_AT = None
_CF = None

AUDIO_UNIT_TYPES = ("aufx", "aumu")
CHUNK_FRAMES = 512

_K_AUDIO_UNIT_PROPERTY_PARAMETER_LIST = 3
_K_AUDIO_UNIT_PROPERTY_PARAMETER_INFO = 4
_K_AUDIO_UNIT_PROPERTY_STREAM_FORMAT = 8
_K_AUDIO_UNIT_PROPERTY_LATENCY = 15
_K_AUDIO_UNIT_PROPERTY_SET_RENDER_CALLBACK = 23
_K_MUSIC_DEVICE_PROPERTY_SOUND_BANK_URL = 1100

_K_SCOPE_GLOBAL = 0
_K_SCOPE_INPUT = 1
_K_SCOPE_OUTPUT = 2

_PARAM_FLAG_HAS_CF_NAME = 1 << 27
_PARAM_FLAG_HAS_CLUMP = 1 << 20


class AUError(RuntimeError):
    """Audio Unit 相关错误。"""


def is_supported() -> bool:
    return _IS_MAC and _AT is not None and _CF is not None


def _fourcc(text: str) -> int:
    return struct.unpack(">I", text.ljust(4)[:4].encode("latin1"))[0]


def _fourcc_str(value: int) -> str:
    return struct.pack(">I", int(value) & 0xFFFFFFFF).decode("latin1").strip()


class _ComponentDescription(ctypes.Structure):
    _fields_ = [
        ("componentType", ctypes.c_uint32),
        ("componentSubType", ctypes.c_uint32),
        ("componentManufacturer", ctypes.c_uint32),
        ("componentFlags", ctypes.c_uint32),
        ("componentFlagsMask", ctypes.c_uint32),
    ]


class _ASBD(ctypes.Structure):
    _fields_ = [
        ("mSampleRate", ctypes.c_double),
        ("mFormatID", ctypes.c_uint32),
        ("mFormatFlags", ctypes.c_uint32),
        ("mBytesPerPacket", ctypes.c_uint32),
        ("mFramesPerPacket", ctypes.c_uint32),
        ("mBytesPerFrame", ctypes.c_uint32),
        ("mChannelsPerFrame", ctypes.c_uint32),
        ("mBitsPerChannel", ctypes.c_uint32),
        ("mReserved", ctypes.c_uint32),
    ]


class _AudioBuffer(ctypes.Structure):
    _fields_ = [
        ("mNumberChannels", ctypes.c_uint32),
        ("mDataByteSize", ctypes.c_uint32),
        ("mData", ctypes.c_void_p),
    ]


class _AudioBufferList(ctypes.Structure):
    _fields_ = [("mNumberBuffers", ctypes.c_uint32), ("mBuffers", _AudioBuffer * 4)]


class _SMPTETime(ctypes.Structure):
    _fields_ = [
        ("mSubframes", ctypes.c_int16),
        ("mSubframeDivisor", ctypes.c_int16),
        ("mCounter", ctypes.c_uint32),
        ("mType", ctypes.c_uint32),
        ("mFlags", ctypes.c_uint32),
        ("mHours", ctypes.c_int16),
        ("mMinutes", ctypes.c_int16),
        ("mSeconds", ctypes.c_int16),
        ("mFrames", ctypes.c_int16),
    ]


class _TimeStamp(ctypes.Structure):
    _fields_ = [
        ("mSampleTime", ctypes.c_double),
        ("mHostTime", ctypes.c_uint64),
        ("mRateScalar", ctypes.c_double),
        ("mWordClockTime", ctypes.c_uint64),
        ("mSMPTETime", _SMPTETime),
        ("mFlags", ctypes.c_uint32),
        ("mReserved", ctypes.c_uint32),
    ]


class _RenderCallbackStruct(ctypes.Structure):
    _fields_ = [("inputProc", ctypes.c_void_p), ("inputProcRefCon", ctypes.c_void_p)]


_RENDER_CALLBACK = ctypes.CFUNCTYPE(
    ctypes.c_int32,
    ctypes.c_void_p,
    POINTER(ctypes.c_uint32),
    POINTER(_TimeStamp),
    ctypes.c_uint32,
    ctypes.c_uint32,
    POINTER(_AudioBufferList),
)

if _IS_MAC:
    try:
        _AT = ctypes.CDLL("/System/Library/Frameworks/AudioToolbox.framework/AudioToolbox")
        _CF = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")

        _AT.AudioComponentFindNext.argtypes = [ctypes.c_void_p, POINTER(_ComponentDescription)]
        _AT.AudioComponentFindNext.restype = ctypes.c_void_p
        _AT.AudioComponentGetDescription.argtypes = [ctypes.c_void_p, POINTER(_ComponentDescription)]
        _AT.AudioComponentGetDescription.restype = ctypes.c_int32
        _AT.AudioComponentCopyName.argtypes = [ctypes.c_void_p, POINTER(ctypes.c_void_p)]
        _AT.AudioComponentCopyName.restype = ctypes.c_int32
        _AT.AudioComponentInstanceNew.argtypes = [ctypes.c_void_p, POINTER(ctypes.c_void_p)]
        _AT.AudioComponentInstanceNew.restype = ctypes.c_int32
        _AT.AudioComponentInstanceDispose.argtypes = [ctypes.c_void_p]
        _AT.AudioComponentInstanceDispose.restype = ctypes.c_int32
        _AT.AudioUnitSetProperty.argtypes = [
            ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32
        ]
        _AT.AudioUnitSetProperty.restype = ctypes.c_int32
        _AT.AudioUnitGetProperty.argtypes = [
            ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, POINTER(ctypes.c_uint32)
        ]
        _AT.AudioUnitGetProperty.restype = ctypes.c_int32
        _AT.AudioUnitGetPropertyInfo.argtypes = [
            ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32,
            POINTER(ctypes.c_uint32), POINTER(ctypes.c_uint8),
        ]
        _AT.AudioUnitGetPropertyInfo.restype = ctypes.c_int32
        _AT.AudioUnitInitialize.argtypes = [ctypes.c_void_p]
        _AT.AudioUnitInitialize.restype = ctypes.c_int32
        _AT.AudioUnitUninitialize.argtypes = [ctypes.c_void_p]
        _AT.AudioUnitUninitialize.restype = ctypes.c_int32
        _AT.AudioUnitReset.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32]
        _AT.AudioUnitReset.restype = ctypes.c_int32
        _AT.AudioUnitRender.argtypes = [
            ctypes.c_void_p, POINTER(ctypes.c_uint32), POINTER(_TimeStamp), ctypes.c_uint32,
            ctypes.c_uint32, POINTER(_AudioBufferList),
        ]
        _AT.AudioUnitRender.restype = ctypes.c_int32
        _AT.AudioUnitGetParameter.argtypes = [
            ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, POINTER(ctypes.c_float)
        ]
        _AT.AudioUnitGetParameter.restype = ctypes.c_int32
        _AT.AudioUnitSetParameter.argtypes = [
            ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_float, ctypes.c_uint32
        ]
        _AT.AudioUnitSetParameter.restype = ctypes.c_int32
        _AT.MusicDeviceMIDIEvent.argtypes = [
            ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32
        ]
        _AT.MusicDeviceMIDIEvent.restype = ctypes.c_int32

        _CF.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
        _CF.CFStringGetCString.restype = ctypes.c_uint8
        _CF.CFRelease.argtypes = [ctypes.c_void_p]
        _CF.CFRelease.restype = None
        _CF.CFURLCreateFromFileSystemRepresentation.argtypes = [
            ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint8
        ]
        _CF.CFURLCreateFromFileSystemRepresentation.restype = ctypes.c_void_p
    except Exception:  # pragma: no cover - 非 macOS 或框架缺失
        log.warning("加载 AudioToolbox 失败，AU 宿主不可用", exc_info=True)
        _AT = None
        _CF = None


def _cfstring_to_str(ptr) -> str:
    if not ptr:
        return ""
    buf = ctypes.create_string_buffer(1024)
    if _CF.CFStringGetCString(ptr, buf, len(buf), 0x08000100):
        return buf.value.decode("utf-8", errors="replace")
    return ""


def _component_copy_name(comp) -> str:
    name_ptr = ctypes.c_void_p(0)
    if _AT.AudioComponentCopyName(comp, byref(name_ptr)) != 0 or not name_ptr.value:
        return ""
    name = _cfstring_to_str(name_ptr.value)
    _CF.CFRelease(name_ptr.value)
    return name


def _find_component(component_type: str, subtype: str, manufacturer: str):
    desc = _ComponentDescription(
        _fourcc(component_type), _fourcc(subtype), _fourcc(manufacturer), 0, 0
    )
    return _AT.AudioComponentFindNext(None, byref(desc))


def make_plugin_id(component_type: str, subtype: str, manufacturer: str) -> str:
    return f"au:{component_type.strip()}:{subtype.strip()}:{manufacturer.strip()}"


def parse_plugin_id(plugin_id: str) -> tuple[str, str, str] | None:
    """解析 `au:<type>:<subtype>:<manufacturer>`；无效返回 None。"""
    parts = str(plugin_id or "").split(":")
    if len(parts) != 4 or parts[0] != "au":
        return None
    if parts[1] not in AUDIO_UNIT_TYPES or not parts[2] or len(parts[2]) > 4 or len(parts[3]) > 4:
        return None
    return parts[1], parts[2], parts[3]


def scan_audio_units() -> list[dict]:
    """枚举系统注册的 AU 效果 / 乐器，返回插件描述列表（不实例化插件）。"""
    if not is_supported():
        return []
    results: list[dict] = []
    seen: set[str] = set()
    zero = _ComponentDescription()
    comp = None
    guard = 0
    while guard < 4096:
        guard += 1
        try:
            comp = _AT.AudioComponentFindNext(comp, byref(zero))
        except Exception:
            break
        if not comp:
            break
        desc = _ComponentDescription()
        if _AT.AudioComponentGetDescription(comp, byref(desc)) != 0:
            continue
        ctype = _fourcc_str(desc.componentType)
        if ctype not in AUDIO_UNIT_TYPES:
            continue
        subtype = _fourcc_str(desc.componentSubType)
        manufacturer = _fourcc_str(desc.componentManufacturer)
        pid = make_plugin_id(ctype, subtype, manufacturer)
        if pid in seen:
            continue
        seen.add(pid)
        raw_name = _component_copy_name(comp)
        name = raw_name
        if raw_name.startswith("Apple: "):
            name = raw_name[len("Apple: "):]
        if not name:
            name = subtype
        results.append({
            "id": pid,
            "format": "au",
            "kind": "effect" if ctype == "aufx" else "instrument",
            "name": name,
            "manufacturer": "Apple" if manufacturer == "appl" else manufacturer,
            "component_type": ctype,
            "subtype": subtype,
            "component_manufacturer": manufacturer,
            "path": "",
        })
    results.sort(key=lambda p: (p["kind"], p["name"].lower()))
    return results


def _parse_parameter_info(raw: bytes) -> dict | None:
    size = len(raw)
    if size < 88:
        return None
    name = raw[:52].split(b"\x00", 1)[0].decode("utf-8", errors="replace").strip()
    if size >= 104:
        # macOS 14+ 结构：name[52] + unitName(8) + clumpID(4) + cfNameString(8) + unit(4) + min/max/default + flags(4)
        clump_id = struct.unpack_from("<I", raw, 64)[0]
        cf_name_ptr = struct.unpack_from("<Q", raw, 72)[0]
        unit = struct.unpack_from("<I", raw, 80)[0]
        min_v, max_v, default_v = struct.unpack_from("<fff", raw, 84)
        flags = struct.unpack_from("<I", raw, 96)[0]
    else:
        # 旧版布局（无 cfNameString）：name[52] + pad(4) + unitName(8) + clumpID(4) + unit(4) + min/max/default(12) + flags(4)
        clump_id = struct.unpack_from("<I", raw, 64)[0]
        cf_name_ptr = 0
        unit = struct.unpack_from("<I", raw, 68)[0]
        min_v, max_v, default_v = struct.unpack_from("<fff", raw, 72)
        flags = struct.unpack_from("<I", raw, 84)[0]
    if (flags & _PARAM_FLAG_HAS_CF_NAME) and cf_name_ptr:
        cf_name = _cfstring_to_str(cf_name_ptr).strip()
        if cf_name:
            name = cf_name
    if not name:
        name = "Param"
    if not (np.isfinite(min_v) and np.isfinite(max_v) and np.isfinite(default_v)):
        return None
    if max_v < min_v:
        min_v, max_v = max_v, min_v
    if max_v - min_v < 1e-12:
        max_v = min_v + 1.0
    default_v = float(min(max(default_v, min_v), max_v))
    return {
        "name": name,
        "clumpID": clump_id,
        "unit": int(unit),
        "min": float(min_v),
        "max": float(max_v),
        "default": default_v,
        "flags": int(flags) if size >= 104 else (int(flags) | (1 << 20) if clump_id else int(flags)),
    }


def _make_asbd(sample_rate: float, channels: int = 2) -> _ASBD:
    # float32 非交错：IsFloat(1) | IsPacked(8) | IsNonInterleaved(32)
    return _ASBD(float(sample_rate), _fourcc("lpcm"), 1 | 8 | 32, 4, 1, 4, int(channels), 32, 0)


class AUInstance:
    """单个 AU 实例的离线宿主（仅在工作子进程中使用）。"""

    def __init__(self, component_type: str, subtype: str, component_manufacturer: str,
                 sample_rate: int = 44100, *, sound_bank: str = "") -> None:
        if not is_supported():
            raise AUError("Audio Unit 仅支持 macOS")
        self.component_type = component_type.ljust(4)[:4]
        self.subtype = subtype.ljust(4)[:4]
        self.manufacturer = component_manufacturer.ljust(4)[:4]
        self.kind = "effect" if self.component_type == "aufx" else "instrument"
        self.sample_rate = int(sample_rate)
        self._unit = ctypes.c_void_p()
        self._closed = False
        self._initialized = False
        self._mono_mode = False
        self._lock = threading.RLock()
        self._src_l: np.ndarray | None = None
        self._src_r: np.ndarray | None = None
        self._src_pos = 0
        self._cb_ref = None

        comp = _find_component(self.component_type, self.subtype, self.manufacturer)
        if not comp:
            raise AUError(
                f"找不到 Audio Unit: {self.component_type}/{self.subtype}/{self.manufacturer}"
            )
        err = _AT.AudioComponentInstanceNew(comp, byref(self._unit))
        if err != 0 or not self._unit.value:
            raise AUError(f"AudioComponentInstanceNew 失败（{err}）")
        try:
            if sound_bank:
                self._set_sound_bank(sound_bank)
            self._configure()
        except Exception:
            self.close()
            raise

    # ------------------------------------------------------------------ 配置
    @property
    def opened(self) -> bool:
        return not self._closed and bool(self._unit.value)

    def _ensure_open(self) -> None:
        if self._closed or not self._unit.value:
            raise AUError("插件实例已关闭")

    def _set_sound_bank(self, path: str) -> None:
        data = path.encode("utf-8")
        url = _CF.CFURLCreateFromFileSystemRepresentation(None, data, len(data), 0)
        if not url:
            return
        try:
            ptr = ctypes.c_void_p(url)
            _AT.AudioUnitSetProperty(
                self._unit, _K_MUSIC_DEVICE_PROPERTY_SOUND_BANK_URL, _K_SCOPE_GLOBAL, 0,
                byref(ptr), ctypes.sizeof(ptr),
            )
        finally:
            _CF.CFRelease(url)

    def _current_output_format(self) -> _ASBD | None:
        fmt = _ASBD()
        size = ctypes.c_uint32(ctypes.sizeof(fmt))
        err = _AT.AudioUnitGetProperty(
            self._unit, _K_AUDIO_UNIT_PROPERTY_STREAM_FORMAT, _K_SCOPE_OUTPUT, 0,
            byref(fmt), byref(size),
        )
        return fmt if err == 0 else None

    @staticmethod
    def _format_matches(fmt: _ASBD | None, sample_rate: int, channels: int) -> bool:
        if fmt is None:
            return False
        return (
            abs(float(fmt.mSampleRate) - float(sample_rate)) < 1.0
            and fmt.mFormatID == _fourcc("lpcm")
            and bool(fmt.mFormatFlags & 1)  # IsFloat
            and bool(fmt.mFormatFlags & 32)  # NonInterleaved
            and int(fmt.mChannelsPerFrame) == int(channels)
            and int(fmt.mBitsPerChannel) == 32
        )

    def _configure(self) -> None:
        if self.kind == "effect":
            self._cb_ref = _RENDER_CALLBACK(self._render_callback)
            cb_struct = _RenderCallbackStruct(
                ctypes.cast(self._cb_ref, ctypes.c_void_p).value, None
            )
            err = _AT.AudioUnitSetProperty(
                self._unit, _K_AUDIO_UNIT_PROPERTY_SET_RENDER_CALLBACK, _K_SCOPE_INPUT, 0,
                byref(cb_struct), ctypes.sizeof(cb_struct),
            )
            if err != 0:
                raise AUError(f"设置渲染回调失败（{err}）")
            in_fmt = self._current_format(_K_SCOPE_INPUT)
            out_fmt = self._current_output_format()
            fmt = _make_asbd(self.sample_rate, 2)
            if not self._format_matches(in_fmt, self.sample_rate, 2):
                err = _AT.AudioUnitSetProperty(
                    self._unit, _K_AUDIO_UNIT_PROPERTY_STREAM_FORMAT, _K_SCOPE_INPUT, 0,
                    byref(fmt), ctypes.sizeof(fmt),
                )
                if err != 0:
                    raise AUError(f"设置输入流格式失败（{err}）")
            if not self._format_matches(out_fmt, self.sample_rate, 2):
                err = _AT.AudioUnitSetProperty(
                    self._unit, _K_AUDIO_UNIT_PROPERTY_STREAM_FORMAT, _K_SCOPE_OUTPUT, 0,
                    byref(fmt), ctypes.sizeof(fmt),
                )
                if err != 0:
                    raise AUError(f"设置输出流格式失败（{err}）")
        err = _AT.AudioUnitInitialize(self._unit)
        if err != 0:
            raise AUError(f"AudioUnitInitialize 失败（{err}）")
        self._initialized = True

    def _current_format(self, scope: int) -> _ASBD | None:
        fmt = _ASBD()
        size = ctypes.c_uint32(ctypes.sizeof(fmt))
        err = _AT.AudioUnitGetProperty(
            self._unit, _K_AUDIO_UNIT_PROPERTY_STREAM_FORMAT, scope, 0, byref(fmt), byref(size)
        )
        return fmt if err == 0 else None

    def _switch_to_mono(self) -> None:
        if self._initialized:
            _AT.AudioUnitUninitialize(self._unit)
            self._initialized = False
        fmt = _make_asbd(self.sample_rate, 1)
        err = _AT.AudioUnitSetProperty(
            self._unit, _K_AUDIO_UNIT_PROPERTY_STREAM_FORMAT, _K_SCOPE_OUTPUT, 0,
            byref(fmt), ctypes.sizeof(fmt),
        )
        if err != 0:
            raise AUError(f"设置单声道流格式失败（{err}）")
        err = _AT.AudioUnitInitialize(self._unit)
        if err != 0:
            raise AUError(f"重新初始化失败（{err}）")
        self._initialized = True
        self._mono_mode = True

    # ------------------------------------------------------------------ 参数
    def _parameter_ids(self) -> list[int]:
        size = ctypes.c_uint32(0)
        err = _AT.AudioUnitGetPropertyInfo(
            self._unit, _K_AUDIO_UNIT_PROPERTY_PARAMETER_LIST, _K_SCOPE_GLOBAL, 0, byref(size), None
        )
        if err != 0 or size.value < 4:
            return []
        count = int(size.value) // 4
        arr = (ctypes.c_uint32 * count)()
        size2 = ctypes.c_uint32(size.value)
        err = _AT.AudioUnitGetProperty(
            self._unit, _K_AUDIO_UNIT_PROPERTY_PARAMETER_LIST, _K_SCOPE_GLOBAL, 0, arr, byref(size2)
        )
        if err != 0:
            return []
        return [int(arr[i]) for i in range(min(count, int(size2.value) // 4))]

    def _parameter_info(self, param_id: int) -> dict | None:
        size = ctypes.c_uint32(0)
        err = _AT.AudioUnitGetPropertyInfo(
            self._unit, _K_AUDIO_UNIT_PROPERTY_PARAMETER_INFO, _K_SCOPE_GLOBAL, param_id, byref(size), None
        )
        if err != 0 or size.value < 88:
            return None
        raw = ctypes.create_string_buffer(int(size.value))
        size2 = ctypes.c_uint32(int(size.value))
        err = _AT.AudioUnitGetProperty(
            self._unit, _K_AUDIO_UNIT_PROPERTY_PARAMETER_INFO, _K_SCOPE_GLOBAL, param_id, raw, byref(size2)
        )
        if err != 0:
            return None
        info = _parse_parameter_info(raw.raw[:int(size2.value)])
        if info is None:
            return None
        info["id"] = int(param_id)
        return info

    def parameters(self) -> list[dict]:
        with self._lock:
            self._ensure_open()
            out: list[dict] = []
            for pid in self._parameter_ids():
                info = self._parameter_info(pid)
                if info is None:
                    continue
                info["value"] = float(self.get_parameter(pid, info["default"]))
                out.append(info)
            return out

    def get_parameter(self, param_id: int, default: float = 0.0) -> float:
        with self._lock:
            self._ensure_open()
            value = ctypes.c_float(0.0)
            err = _AT.AudioUnitGetParameter(
                self._unit, int(param_id), _K_SCOPE_GLOBAL, 0, byref(value)
            )
            return float(value.value) if err == 0 else float(default)

    def set_parameter(self, param_id: int, value: float) -> int:
        with self._lock:
            self._ensure_open()
            return int(_AT.AudioUnitSetParameter(
                self._unit, int(param_id), _K_SCOPE_GLOBAL, 0, ctypes.c_float(float(value)), 0
            ))

    def set_parameters(self, params: dict | None) -> None:
        if not params:
            return
        for key, value in params.items():
            try:
                pid = int(key)
                val = float(value)
            except (TypeError, ValueError):
                continue
            if not np.isfinite(val):
                continue
            self.set_parameter(pid, val)

    # ------------------------------------------------------------------ 效果
    def _render_callback(self, _ref, _flags, _ts, _bus, nframes, io_data) -> int:
        try:
            abl = io_data.contents
            pos = self._src_pos
            for i in range(min(int(abl.mNumberBuffers), 4)):
                buf = abl.mBuffers[i]
                if not buf.mData:
                    continue
                src = self._src_r if i == 1 else self._src_l
                if src is None:
                    ctypes.memset(buf.mData, 0, int(nframes) * 4)
                    continue
                avail = max(0, min(int(nframes), len(src) - pos))
                if avail:
                    ctypes.memmove(buf.mData, int(src.ctypes.data) + pos * 4, avail * 4)
                if avail < int(nframes):
                    ctypes.memset(int(buf.mData) + avail * 4, 0, (int(nframes) - avail) * 4)
            self._src_pos = pos + int(nframes)
        except Exception:
            log.warning("AU 输入回调异常", exc_info=True)
            return 1
        return 0

    def latency_samples(self) -> int:
        """查询 AU 报告的处理延迟（秒 -> 采样点），用于插件延迟补偿（PDC）。"""
        with self._lock:
            self._ensure_open()
            value = ctypes.c_double(0.0)
            size = ctypes.c_uint32(ctypes.sizeof(value))
            try:
                err = _AT.AudioUnitGetProperty(
                    self._unit, _K_AUDIO_UNIT_PROPERTY_LATENCY, _K_SCOPE_GLOBAL, 0,
                    byref(value), byref(size),
                )
            except Exception:
                return 0
            if err != 0 or not float(value.value) > 0.0 or not __import__("math").isfinite(float(value.value)):
                return 0
            return max(0, int(round(float(value.value) * self.sample_rate)))

    def process_effect(self, audio: np.ndarray) -> np.ndarray:
        with self._lock:
            self._ensure_open()
            src = np.asarray(audio, dtype=np.float32)
            if src.ndim == 1:
                src = np.stack([src, src], axis=1)
            if src.shape[1] == 1:
                src = np.repeat(src, 2, axis=1)
            frames = int(src.shape[0])
            if frames <= 0:
                return np.zeros((0, 2), dtype=np.float32)
            self._src_l = np.ascontiguousarray(src[:, 0], dtype=np.float32)
            self._src_r = np.ascontiguousarray(src[:, 1], dtype=np.float32)
            out = np.zeros((frames, 2), dtype=np.float32)
            _AT.AudioUnitReset(self._unit, _K_SCOPE_GLOBAL, 0)
            pos = 0
            while pos < frames:
                n = min(CHUNK_FRAMES, frames - pos)
                self._src_pos = pos
                chunk_l = np.zeros(n, dtype=np.float32)
                chunk_r = np.zeros(n, dtype=np.float32)
                abl = _AudioBufferList()
                abl.mNumberBuffers = 2
                abl.mBuffers[0].mNumberChannels = 1
                abl.mBuffers[0].mDataByteSize = n * 4
                abl.mBuffers[0].mData = chunk_l.ctypes.data
                abl.mBuffers[1].mNumberChannels = 1
                abl.mBuffers[1].mDataByteSize = n * 4
                abl.mBuffers[1].mData = chunk_r.ctypes.data
                ts = _TimeStamp()
                ts.mSampleTime = float(pos)
                ts.mFlags = 1  # kAudioTimeStampSampleTimeValid
                flags = ctypes.c_uint32(0)
                err = _AT.AudioUnitRender(self._unit, byref(flags), byref(ts), 0, n, byref(abl))
                if err != 0:
                    raise AUError(f"AudioUnitRender 失败（{err}）")
                out[pos:pos + n, 0] = chunk_l
                out[pos:pos + n, 1] = chunk_r
                pos += n
            self._src_l = None
            self._src_r = None
            return out

    # ------------------------------------------------------------------ 乐器
    def _render_instrument_once(self, events: list[tuple[int, int, int, int]],
                                total_frames: int, mono: bool) -> tuple[int, np.ndarray | None]:
        out = np.zeros((total_frames, 2), dtype=np.float32)
        idx = 0
        count = len(events)
        for pos in range(0, total_frames, CHUNK_FRAMES):
            n = min(CHUNK_FRAMES, total_frames - pos)
            while idx < count and events[idx][0] < pos + n:
                frame, status, d1, d2 = events[idx]
                idx += 1
                offset = max(0, min(n - 1, int(frame) - pos))
                _AT.MusicDeviceMIDIEvent(self._unit, int(status), int(d1), int(d2), offset)
            ts = _TimeStamp()
            ts.mSampleTime = float(pos)
            ts.mFlags = 1
            flags = ctypes.c_uint32(0)
            if mono:
                buf = np.zeros(n, dtype=np.float32)
                abl = _AudioBufferList()
                abl.mNumberBuffers = 1
                abl.mBuffers[0].mNumberChannels = 1
                abl.mBuffers[0].mDataByteSize = n * 4
                abl.mBuffers[0].mData = buf.ctypes.data
                err = _AT.AudioUnitRender(self._unit, byref(flags), byref(ts), 0, n, byref(abl))
                if err != 0:
                    return int(err), None
                out[pos:pos + n, 0] = buf
                out[pos:pos + n, 1] = buf
            else:
                chunk_l = np.zeros(n, dtype=np.float32)
                chunk_r = np.zeros(n, dtype=np.float32)
                abl = _AudioBufferList()
                abl.mNumberBuffers = 2
                abl.mBuffers[0].mNumberChannels = 1
                abl.mBuffers[0].mDataByteSize = n * 4
                abl.mBuffers[0].mData = chunk_l.ctypes.data
                abl.mBuffers[1].mNumberChannels = 1
                abl.mBuffers[1].mDataByteSize = n * 4
                abl.mBuffers[1].mData = chunk_r.ctypes.data
                err = _AT.AudioUnitRender(self._unit, byref(flags), byref(ts), 0, n, byref(abl))
                if err != 0:
                    return int(err), None
                out[pos:pos + n, 0] = chunk_l
                out[pos:pos + n, 1] = chunk_r
        return 0, out

    def render_instrument(self, events, total_frames: int) -> np.ndarray:
        total_frames = int(total_frames)
        if total_frames <= 0:
            return np.zeros((0, 2), dtype=np.float32)
        normalized: list[tuple[int, int, int, int]] = []
        for ev in events or []:
            try:
                frame, status, d1, d2 = int(ev[0]), int(ev[1]), int(ev[2]), int(ev[3])
            except (TypeError, ValueError, IndexError):
                continue
            if frame < 0 or frame >= total_frames:
                continue
            normalized.append((frame, status & 0xFF, d1 & 0x7F, d2 & 0x7F))
        normalized.sort(key=lambda e: (e[0], 1 if (e[1] & 0xF0) == 0x90 else 0))
        with self._lock:
            self._ensure_open()
            _AT.AudioUnitReset(self._unit, _K_SCOPE_GLOBAL, 0)
            if not self._mono_mode:
                err, out = self._render_instrument_once(normalized, total_frames, False)
                if err == 0 and out is not None:
                    return out
                log.info("AU 乐器双声道渲染失败（%s），回退单声道模式", err)
                self._switch_to_mono()
                _AT.AudioUnitReset(self._unit, _K_SCOPE_GLOBAL, 0)
            err, out = self._render_instrument_once(normalized, total_frames, True)
            if err != 0 or out is None:
                raise AUError(f"乐器渲染失败（{err}）")
            return out

    # ------------------------------------------------------------------ 关闭
    def reset(self) -> None:
        with self._lock:
            if not self._closed and self._unit.value:
                _AT.AudioUnitReset(self._unit, _K_SCOPE_GLOBAL, 0)

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            unit = self._unit.value
            if unit:
                try:
                    if self._initialized:
                        _AT.AudioUnitUninitialize(unit)
                except Exception:
                    pass
                try:
                    _AT.AudioComponentInstanceDispose(unit)
                except Exception:
                    pass
            self._unit = ctypes.c_void_p()
            self._initialized = False
            self._cb_ref = None


def open_plugin(plugin_id: str, sample_rate: int = 44100, *, sound_bank: str = "") -> AUInstance:
    parsed = parse_plugin_id(plugin_id)
    if parsed is None:
        raise AUError(f"无效的 AU 插件标识：{plugin_id}")
    ctype, subtype, manufacturer = parsed
    return AUInstance(ctype, subtype, manufacturer, sample_rate, sound_bank=sound_bank)
