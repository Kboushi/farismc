"""MIDI 时钟主输出与虚拟 MIDI 端口（v1.0 FR-X3，macOS CoreMIDI，通过 ctypes 调用）。

作为 MIDI Clock Master 向所有可用的 MIDI 输出目标发送：
  Start (0xFA) / Continue (0xFB) / Stop (0xFC) / Song Position (0xF2) 与 24 PPQ 时钟 (0xF8)。
可选创建系统可见的虚拟 MIDI 输出源（默认名 "FarisMC Out"），其他软件可连接它接收同步。
时钟相位来自播放位置（beat provider），因此与音频播放严格一致。
"""
from __future__ import annotations

import ctypes
import logging
import os
import struct
import threading

from PySide6.QtCore import QObject, QTimer, Signal, Qt

from . import midi_input

log = logging.getLogger("farismc.midi_clock")

PPQ = 24
CLOCK = 0xF8
START = 0xFA
CONTINUE = 0xFB
STOP = 0xFC
SONG_POSITION = 0xF2
VIRTUAL_PORT_NAME = "FarisMC Out"

_CLIENT_NAME = "FarisMC MIDI Clock"
_PORT_NAME = "FarisMC Output Port"
_TIMER_MS = 4
_MAX_BURST = 24


def is_supported() -> bool:
    return midi_input.is_supported() and os.environ.get("FARISMC_DISABLE_MIDI") != "1"


def spp_bytes(beat: float) -> bytes:
    """Song Position Pointer：单位 1/16 音符（= 1/4 拍），14 位数值。"""
    units = max(0, min(0x3FFF, int(round(float(beat) * 4.0))))
    return bytes((SONG_POSITION, units & 0x7F, (units >> 7) & 0x7F))


def build_packet_list(messages: list[bytes], timestamp: int = 0) -> ctypes.Array:
    """把若干条短 MIDI 消息打包成 CoreMIDI MIDIPacketList（包头 4 字节，包内 4 字节对齐）。

    每个 MIDIPacket 布局：timeStamp(u64) + length(u16) + data；首包位于偏移 4。
    """
    size = 4
    for msg in messages:
        size += (10 + len(msg) + 3) & ~3
    buf = ctypes.create_string_buffer(size)
    struct.pack_into("<I", buf, 0, len(messages))
    off = 4
    for msg in messages:
        struct.pack_into("<QH", buf, off, int(timestamp) & 0xFFFFFFFFFFFFFFFF, len(msg))
        buf[off + 10: off + 10 + len(msg)] = msg
        off += (10 + len(msg) + 3) & ~3
    return buf


def _bind_output_functions() -> bool:
    midi = midi_input._MIDI
    if midi is None:
        return False
    try:
        midi.MIDIOutputPortCreate.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        midi.MIDIOutputPortCreate.restype = ctypes.c_int32
        midi.MIDIGetNumberOfDestinations.argtypes = []
        midi.MIDIGetNumberOfDestinations.restype = ctypes.c_size_t
        midi.MIDIGetDestination.argtypes = [ctypes.c_size_t]
        midi.MIDIGetDestination.restype = ctypes.c_uint32
        midi.MIDISourceCreate.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        midi.MIDISourceCreate.restype = ctypes.c_int32
        midi.MIDIEndpointDispose.argtypes = [ctypes.c_uint32]
        midi.MIDIEndpointDispose.restype = ctypes.c_int32
        midi.MIDISend.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
        midi.MIDISend.restype = ctypes.c_int32
        midi.MIDIReceived.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
        midi.MIDIReceived.restype = ctypes.c_int32
        midi.MIDIObjectGetStringProperty.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        midi.MIDIObjectGetStringProperty.restype = ctypes.c_int32
        return True
    except Exception:  # pragma: no cover - 依赖系统框架
        log.warning("绑定 CoreMIDI 输出函数失败", exc_info=True)
        return False


_OUTPUT_OK = is_supported() and _bind_output_functions()


class MidiClockOut(QObject):
    """MIDI 时钟输出：transport_start / advance_to / transport_stop 驱动 24 PPQ 时钟。"""

    destinationsChanged = Signal(list)
    stateChanged = Signal()

    def __init__(self, parent: QObject | None = None, enabled: bool = True) -> None:
        super().__init__(parent)
        self._supported = bool(enabled) and _OUTPUT_OK
        self._lock = threading.Lock()
        self._client = ctypes.c_uint32(0)
        self._port = ctypes.c_uint32(0)
        self._source = ctypes.c_uint32(0)
        self._running = False
        self._error = ""
        self._destinations: list[tuple[int, str]] = []
        self._want_virtual = False
        self._virtual_name = VIRTUAL_PORT_NAME
        self._beat_provider = None
        self._clock_running = False
        self._last_beat = 0.0
        self._next_clock = 0
        self._clock_count = 0
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(_TIMER_MS)
        self._timer.timeout.connect(self._on_timer)

    # ------------------------------------------------------------------ 属性
    @property
    def supported(self) -> bool:
        return self._supported

    @property
    def running(self) -> bool:
        return self._running

    @property
    def error(self) -> str:
        return self._error

    @property
    def clock_running(self) -> bool:
        return self._clock_running

    @property
    def clock_count(self) -> int:
        return self._clock_count

    @property
    def virtual_name(self) -> str:
        return self._virtual_name

    @property
    def virtual_enabled(self) -> bool:
        return bool(self._source.value)

    def destination_names(self) -> list[str]:
        names = [name for _ep, name in self._destinations]
        # 部分系统环境下 MIDIGetDestination 不列出本进程创建的虚拟源，但仍可直接发送到它
        if self._source.value and self._virtual_name not in names:
            names.append(self._virtual_name)
        return names

    def set_beat_provider(self, provider) -> None:
        self._beat_provider = provider

    def _beat(self) -> float:
        if self._beat_provider is None:
            return self._last_beat
        try:
            value = float(self._beat_provider())
        except Exception:
            return self._last_beat
        return max(0.0, value) if value == value else self._last_beat

    # ------------------------------------------------------------------ 生命周期
    def start(self) -> bool:
        if not self._supported:
            return False
        if self._running:
            return True
        try:
            client_name = midi_input._cfstring(_CLIENT_NAME)
            status = midi_input._MIDI.MIDIClientCreate(client_name, None, None, ctypes.byref(self._client))
            midi_input._CF.CFRelease(client_name)
            if status != 0:
                self._error = f"MIDIClientCreate failed ({status})"
                return False
            port_name = midi_input._cfstring(_PORT_NAME)
            status = midi_input._MIDI.MIDIOutputPortCreate(self._client.value, port_name, ctypes.byref(self._port))
            midi_input._CF.CFRelease(port_name)
            if status != 0:
                self._error = f"MIDIOutputPortCreate failed ({status})"
                self._dispose()
                return False
            self._running = True
            self._error = ""
            if self._want_virtual:
                self._create_source()
            self.refresh_destinations()
            self.stateChanged.emit()
            return True
        except Exception as exc:  # pragma: no cover - 依赖系统框架
            self._error = str(exc)
            log.exception("创建 MIDI 输出客户端失败")
            self._dispose()
            return False

    def shutdown(self) -> None:
        was_clock = self._clock_running
        self._timer.stop()
        self._clock_running = False
        if was_clock:
            self._send_messages([bytes((STOP,))])
        self._dispose()

    def _dispose(self) -> None:
        self._dispose_source()
        self._timer.stop()
        try:
            if self._port.value:
                midi_input._MIDI.MIDIPortDispose(self._port.value)
        except Exception:
            log.warning("释放 MIDI 输出端口失败", exc_info=True)
        self._port.value = 0
        try:
            if self._client.value:
                midi_input._MIDI.MIDIClientDispose(self._client.value)
        except Exception:
            log.warning("释放 MIDI 客户端失败", exc_info=True)
        self._client.value = 0
        changed = self._running or bool(self._destinations)
        self._running = False
        self._destinations = []
        if changed:
            self.destinationsChanged.emit([])

    # ------------------------------------------------------------------ 目标 / 虚拟端口
    def refresh_destinations(self) -> list[str]:
        if not self._running:
            return []
        try:
            dests: list[tuple[int, str]] = []
            name_prop = midi_input._cfstring("displayName")
            try:
                count = int(midi_input._MIDI.MIDIGetNumberOfDestinations())
                for index in range(min(count, 64)):
                    endpoint = int(midi_input._MIDI.MIDIGetDestination(index))
                    if not endpoint:
                        continue
                    name = self._endpoint_name(endpoint, name_prop) or f"MIDI Out {index + 1}"
                    dests.append((endpoint, name))
            finally:
                midi_input._CF.CFRelease(name_prop)
        except Exception:
            log.warning("枚举 MIDI 输出目标失败", exc_info=True)
            return self.destination_names()
        if dests != self._destinations:
            self._destinations = dests
            self.destinationsChanged.emit(self.destination_names())
        self._update_timer()
        return self.destination_names()

    @staticmethod
    def _endpoint_name(endpoint: int, name_prop) -> str:
        cf_name = ctypes.c_void_p(0)
        status = midi_input._MIDI.MIDIObjectGetStringProperty(endpoint, name_prop, ctypes.byref(cf_name))
        name = midi_input._cfstring_to_str(cf_name.value) if status == 0 else ""
        if cf_name.value:
            midi_input._CF.CFRelease(cf_name.value)
        return name.strip()

    def set_virtual_port(self, enabled: bool) -> bool:
        """创建 / 销毁虚拟 MIDI 输出源；未启动时只记录期望状态。"""
        self._want_virtual = bool(enabled)
        if not self._running:
            return True
        if self._want_virtual:
            return self._create_source()
        if self._source.value:
            self._dispose_source()
            self.refresh_destinations()
            self.destinationsChanged.emit(self.destination_names())
        return True

    def _create_source(self) -> bool:
        if self._source.value:
            return True
        try:
            name = midi_input._cfstring(self._virtual_name)
            try:
                status = midi_input._MIDI.MIDISourceCreate(self._client.value, name, ctypes.byref(self._source))
            finally:
                midi_input._CF.CFRelease(name)
        except Exception:
            log.warning("创建虚拟 MIDI 输出端口失败", exc_info=True)
            status = -1
        if status != 0:
            self._source.value = 0
            self._error = f"MIDISourceCreate failed ({status})"
            self.refresh_destinations()
            return False
        self.refresh_destinations()
        return True

    def _dispose_source(self) -> None:
        if not self._source.value:
            return
        try:
            midi_input._MIDI.MIDIEndpointDispose(self._source.value)
        except Exception:
            log.warning("释放虚拟 MIDI 输出端口失败", exc_info=True)
        self._source.value = 0
        self._update_timer()

    # ------------------------------------------------------------------ 传输
    def _update_timer(self) -> None:
        # 时钟运行中若输出目标稍后才出现（虚拟端口创建完成 / 设备热插拔），需重新启动计时器
        active = bool(self._running and self._clock_running and (self._destinations or self._source.value))
        if active:
            if not self._timer.isActive():
                self._timer.start()
        elif self._timer.isActive():
            self._timer.stop()

    def transport_start(self, *, from_start: bool = True) -> None:
        if not self._clock_running:
            self._clock_count = 0
        beat = self._beat()
        self._last_beat = beat
        self._next_clock = int(beat * PPQ + 1e-6) + 1
        self._clock_running = True
        self._send_messages([spp_bytes(beat), bytes((START if from_start else CONTINUE,))])
        self._update_timer()

    def transport_stop(self) -> None:
        if not self._clock_running:
            return
        self._clock_running = False
        self._timer.stop()
        self._send_messages([bytes((STOP,))])

    def advance_to(self, beat: float) -> None:
        """按播放位置补发到期的 24 PPQ 时钟；检测到跳转 / 循环回绕时重发 SPP + Continue。"""
        if not self._clock_running:
            return
        try:
            beat = float(beat)
        except (TypeError, ValueError):
            return
        if beat != beat:
            return
        beat = max(0.0, beat)
        if beat + 0.5 < self._last_beat or beat > self._last_beat + 1.0:
            self._resync(beat)
            return
        self._last_beat = beat
        target = int(beat * PPQ + 1e-6)
        if target < self._next_clock:
            return
        due = target - self._next_clock + 1
        if due > _MAX_BURST:
            self._next_clock = target - _MAX_BURST + 1
            due = _MAX_BURST
        self._next_clock += due
        self._clock_count += due
        self._send_messages([bytes((CLOCK,))] * due)

    def _resync(self, beat: float) -> None:
        self._last_beat = beat
        self._next_clock = int(beat * PPQ + 1e-6) + 1
        self._send_messages([spp_bytes(beat), bytes((CONTINUE,))])

    def _on_timer(self) -> None:
        if self._clock_running:
            self.advance_to(self._beat())

    # ------------------------------------------------------------------ 发送
    def _send_messages(self, messages: list[bytes]) -> None:
        if not messages or not self._running:
            return
        buf = build_packet_list(messages)
        addr = ctypes.addressof(buf)
        with self._lock:
            midi = midi_input._MIDI
            port = self._port.value
            source = self._source.value
            if port:
                for endpoint, _name in self._destinations:
                    if endpoint == source:
                        continue
                    status = midi.MIDISend(port, endpoint, addr)
                    if status != 0:
                        log.debug("MIDISend 失败 (%s): %s", endpoint, status)
            # 虚拟源是通过 MIDIReceived 把数据投递给所有连接它的客户端（MIDISend 不会路由到自己的源）
            if source:
                status = midi.MIDIReceived(source, addr)
                if status != 0:
                    log.debug("MIDIReceived 失败: %s", status)

    def close(self) -> None:
        self.shutdown()
