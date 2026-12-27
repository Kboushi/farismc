"""外接 MIDI 键盘输入（macOS CoreMIDI，通过 ctypes 调用，无需额外依赖）。

CoreMIDI 的客户端 / 端口在一个独立后台线程的 RunLoop 上创建与运行，
收到的原始字节在回调线程里解析为 note on / off 事件并放入线程安全队列，
由主线程的 QTimer 取出后发出 Qt 信号（noteOn / noteOff / devicesChanged）。
设置环境变量 FARISMC_DISABLE_MIDI=1 可完全关闭该功能（测试用）。
"""
from __future__ import annotations

import ctypes
import logging
import os
import platform
import queue
import threading

from PySide6.QtCore import QObject, QTimer, Signal

log = logging.getLogger("farismc.midi_input")

_IS_MAC = platform.system() == "Darwin"
_K_CF_STRING_ENCODING_UTF8 = 0x08000100


def is_supported() -> bool:
    return _IS_MAC and _CF is not None and _MIDI is not None


def parse_midi_stream(data: bytes, state: dict | None = None, *, include_controllers: bool = False) -> list[tuple[str, int, int]]:
    """把一段 MIDI 字节流解析为 [("on", pitch, velocity) | ("off", pitch, 0)]。

    include_controllers=True 时额外解析并返回：
      ("bend", 有符号弯音 -8192..8191, 0)
      ("cc", 控制器号 0..127, 值 0..127)
      ("aftertouch", 压力 0..127, 0)
    默认（False）保持旧行为：忽略控制变化、弯音、音色切换、系统与 SysEx 消息。
    支持 running status；state 可以是调用方持有的 dict，用于跨数据包保留 running status。
    """
    events: list[tuple[str, int, int]] = []
    running = int(state.get("running", 0)) if state is not None else 0
    i = 0
    n = len(data)
    while i < n:
        byte = data[i]
        if byte & 0x80:
            status = byte
            i += 1
            if status < 0xF0:
                running = status
            elif status in (0xF0, 0xF7):
                running = 0
            else:
                # 系统实时消息（0xF8–0xFE）：单字节，不改变 running status
                continue
        else:
            if not running:
                i += 1
                continue
            status = running
        if status >= 0xF0:
            if status in (0xF0, 0xF7):
                end = data.find(b"\xF7", i)
                i = n if end < 0 else end + 1
            continue
        kind = status & 0xF0
        if kind == 0xC0:
            i += 1
            continue
        if kind == 0xD0:
            if i >= n:
                break
            d1 = data[i] & 0x7F
            i += 1
            if include_controllers:
                events.append(("aftertouch", d1, 0))
            continue
        if i + 1 >= n:
            break
        d1 = data[i] & 0x7F
        d2 = data[i + 1] & 0x7F
        i += 2
        if kind == 0x90 and d2 > 0:
            events.append(("on", d1, d2))
        elif kind == 0x80 or (kind == 0x90 and d2 == 0):
            events.append(("off", d1, 0))
        elif include_controllers and kind == 0xB0:
            events.append(("cc", d1, d2))
        elif include_controllers and kind == 0xE0:
            events.append(("bend", ((d2 << 7) | d1) - 8192, 0))
    if state is not None:
        state["running"] = running
    return events


# ---------------------------------------------------------------------- CoreMIDI 绑定
_CF = None
_MIDI = None
_READPROC = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)

if _IS_MAC:
    try:
        _CF = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        _MIDI = ctypes.CDLL("/System/Library/Frameworks/CoreMIDI.framework/CoreMIDI")

        _CF.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        _CF.CFStringCreateWithCString.restype = ctypes.c_void_p
        _CF.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
        _CF.CFStringGetCString.restype = ctypes.c_uint8
        _CF.CFRelease.argtypes = [ctypes.c_void_p]
        _CF.CFRelease.restype = None
        _CF.CFRunLoopGetCurrent.argtypes = []
        _CF.CFRunLoopGetCurrent.restype = ctypes.c_void_p
        _CF.CFRunLoopRunInMode.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_uint8]
        _CF.CFRunLoopRunInMode.restype = ctypes.c_int32
        _CF.kCFRunLoopDefaultMode = ctypes.c_void_p.in_dll(_CF, "kCFRunLoopDefaultMode")

        _MIDI.MIDIClientCreate.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        _MIDI.MIDIClientCreate.restype = ctypes.c_int32
        _MIDI.MIDIClientDispose.argtypes = [ctypes.c_uint32]
        _MIDI.MIDIClientDispose.restype = ctypes.c_int32
        _MIDI.MIDIInputPortCreate.argtypes = [
            ctypes.c_uint32, ctypes.c_void_p, _READPROC, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)
        ]
        _MIDI.MIDIInputPortCreate.restype = ctypes.c_int32
        _MIDI.MIDIPortDispose.argtypes = [ctypes.c_uint32]
        _MIDI.MIDIPortDispose.restype = ctypes.c_int32
        _MIDI.MIDIPortConnectSource.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
        _MIDI.MIDIPortConnectSource.restype = ctypes.c_int32
        _MIDI.MIDIGetNumberOfSources.argtypes = []
        _MIDI.MIDIGetNumberOfSources.restype = ctypes.c_size_t
        _MIDI.MIDIGetSource.argtypes = [ctypes.c_size_t]
        _MIDI.MIDIGetSource.restype = ctypes.c_uint32
        _MIDI.MIDIObjectGetStringProperty.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        _MIDI.MIDIObjectGetStringProperty.restype = ctypes.c_int32
    except Exception:  # pragma: no cover - 非 macOS 或框架缺失
        log.warning("加载 CoreMIDI 失败，外接 MIDI 输入不可用", exc_info=True)
        _CF = None
        _MIDI = None


def _cfstring(text: str):
    return _CF.CFStringCreateWithCString(None, text.encode("utf-8"), _K_CF_STRING_ENCODING_UTF8)


def _cfstring_to_str(cfstr) -> str:
    if not cfstr:
        return ""
    buf = ctypes.create_string_buffer(512)
    if _CF.CFStringGetCString(cfstr, buf, len(buf), _K_CF_STRING_ENCODING_UTF8):
        return buf.value.decode("utf-8", errors="replace")
    return ""


def _parse_packet_list(pktlist_ptr: int, state: dict) -> list[tuple[str, int, int]]:
    """解析 CoreMIDI 传入的 MIDIPacketList（MIDIPacket 数据区偏移 10，ARM 上按 4 字节对齐）。"""
    if not pktlist_ptr:
        return []
    num_packets = ctypes.c_uint32.from_address(pktlist_ptr).value
    ptr = pktlist_ptr + 4
    events: list[tuple[str, int, int]] = []
    for _ in range(min(int(num_packets), 4096)):
        length = ctypes.c_uint16.from_address(ptr + 8).value
        if length > 0:
            raw = ctypes.string_at(ptr + 10, length)
            events.extend(parse_midi_stream(raw, state, include_controllers=True))
        ptr = (ptr + 10 + length + 3) & ~3
    return events


class MidiInput(QObject):
    """外接 MIDI 输入：发出 noteOn(midi, velocity) / noteOff(midi) / devicesChanged(names)。"""

    noteOn = Signal(int, int)
    noteOff = Signal(int)
    pitchBend = Signal(int)
    controlChange = Signal(int, int)
    aftertouch = Signal(int)
    devicesChanged = Signal(list)
    started = Signal(bool)

    def __init__(self, parent: QObject | None = None, enabled: bool = True) -> None:
        super().__init__(parent)
        self._supported = bool(enabled) and is_supported() and os.environ.get("FARISMC_DISABLE_MIDI") != "1"
        self._client = ctypes.c_uint32(0)
        self._port = ctypes.c_uint32(0)
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._stop_flag = False
        self._running = False
        self._error = ""
        self._devices: list[str] = []
        self._requests: queue.SimpleQueue = queue.SimpleQueue()
        self._events: queue.SimpleQueue = queue.SimpleQueue()
        self._stream_states: dict[int, dict] = {}
        self._connected: set[int] = set()
        self._state_lock = threading.Lock()
        self._read_cb = _READPROC(self._on_read) if _CF is not None else None
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(10)
        self._poll_timer.timeout.connect(self._drain)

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

    def devices(self) -> list[str]:
        return list(self._devices)

    # ------------------------------------------------------------------ 生命周期
    def start(self) -> bool:
        if not self._supported:
            return False
        if self._running or (self._thread is not None and self._thread.is_alive()):
            return self._running
        self._stop_flag = False
        self._ready.clear()
        self._requests = queue.SimpleQueue()
        self._stream_states = {}
        self._connected = set()
        self._thread = threading.Thread(target=self._thread_main, name="farismc-midi", daemon=True)
        self._thread.start()
        # 首次创建 CoreMIDI 客户端偶尔较慢：先短暂同步等待，超时则继续在后台初始化（完成后发出 started 信号）
        self._ready.wait(0.8)
        self._poll_timer.start()
        if self._running:
            self.refresh_devices()
            return True
        if self._thread is not None and self._thread.is_alive() and not self._error:
            return True
        return False

    def stop(self) -> None:
        self._poll_timer.stop()
        self._requests.put("stop")
        self._stop_flag = True
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.5)
        self._thread = None
        self._running = False
        self._devices = []
        self._drain_events_only()

    def close(self) -> None:
        self.stop()

    def refresh_devices(self) -> None:
        if self._running:
            self._requests.put("refresh")

    # ------------------------------------------------------------------ 线程侧
    def _thread_main(self) -> None:
        ready_sent = False
        try:
            client_name = _cfstring("FarisMC MIDI Input")
            status = _MIDI.MIDIClientCreate(client_name, None, None, ctypes.byref(self._client))
            _CF.CFRelease(client_name)
            if status != 0:
                self._error = f"MIDIClientCreate failed ({status})"
                return
            port_name = _cfstring("FarisMC Input Port")
            status = _MIDI.MIDIInputPortCreate(
                self._client, port_name, self._read_cb, None, ctypes.byref(self._port)
            )
            _CF.CFRelease(port_name)
            if status != 0:
                self._error = f"MIDIInputPortCreate failed ({status})"
                return
            run_loop = _CF.CFRunLoopGetCurrent()
            mode = _CF.kCFRunLoopDefaultMode
            self._running = True
            self._ready.set()
            self._events.put(("started", True))
            ready_sent = True
            self._refresh_in_thread()
            while not self._stop_flag:
                _CF.CFRunLoopRunInMode(mode, 0.05, 0)
                while True:
                    try:
                        request = self._requests.get_nowait()
                    except queue.Empty:
                        break
                    if request == "refresh":
                        self._refresh_in_thread()
                    elif request == "stop":
                        self._stop_flag = True
        except Exception as exc:  # pragma: no cover - 依赖系统框架
            self._error = str(exc)
            log.exception("MIDI 输入线程异常")
        finally:
            self._ready.set()
            self._running = False
            if not ready_sent:
                self._events.put(("started", False))
            try:
                if self._port.value:
                    _MIDI.MIDIPortDispose(self._port.value)
                    self._port.value = 0
                if self._client.value:
                    _MIDI.MIDIClientDispose(self._client.value)
                    self._client.value = 0
            except Exception:
                log.warning("释放 MIDI 客户端失败", exc_info=True)

    def _refresh_in_thread(self) -> None:
        try:
            connected: dict[int, str] = {}
            name_prop = _cfstring("displayName")
            count = int(_MIDI.MIDIGetNumberOfSources())
            for index in range(min(count, 64)):
                source = int(_MIDI.MIDIGetSource(index))
                if not source:
                    continue
                cf_name = ctypes.c_void_p(0)
                status = _MIDI.MIDIObjectGetStringProperty(source, name_prop, ctypes.byref(cf_name))
                name = _cfstring_to_str(cf_name.value) if status == 0 else ""
                if cf_name.value:
                    _CF.CFRelease(cf_name.value)
                name = name.strip() or f"MIDI {index + 1}"
                if source not in self._connected:
                    self._MIDI_CONNECT(self._port.value, source)
                    self._connected.add(source)
                connected[source] = name
            _CF.CFRelease(name_prop)
            self._connected = set(connected)
            with self._state_lock:
                self._stream_states = {0: self._stream_states.get(0, {"running": 0})}
            names = list(connected.values())
            self._events.put(("devices", names))
        except Exception:
            log.warning("刷新 MIDI 设备失败", exc_info=True)

    @staticmethod
    def _MIDI_CONNECT(port: int, source: int) -> None:
        status = _MIDI.MIDIPortConnectSource(port, source, None)
        if status != 0:
            log.warning("连接 MIDI 输入源失败: %s", status)

    def _on_read(self, pktlist_ptr, ref_con, src_con) -> None:
        # 由 CoreMIDI 线程调用：只做字节解析与入队，不触碰 Qt 对象
        try:
            with self._state_lock:
                state = self._stream_states.setdefault(0, {"running": 0})
                events = _parse_packet_list(int(pktlist_ptr), state)
            for event in events:
                self._events.put(event)
        except Exception:
            log.warning("解析 MIDI 输入失败", exc_info=True)

    # ------------------------------------------------------------------ 主线程侧
    def _drain_events_only(self) -> None:
        while True:
            try:
                self._events.get_nowait()
            except queue.Empty:
                break

    def _drain(self) -> None:
        while True:
            try:
                item = self._events.get_nowait()
            except queue.Empty:
                break
            tag = item[0]
            if tag == "on":
                self.noteOn.emit(int(item[1]), int(item[2]))
            elif tag == "off":
                self.noteOff.emit(int(item[1]))
            elif tag == "bend":
                self.pitchBend.emit(int(item[1]))
            elif tag == "cc":
                self.controlChange.emit(int(item[1]), int(item[2]))
            elif tag == "aftertouch":
                self.aftertouch.emit(int(item[1]))
            elif tag == "devices":
                names = [str(x) for x in item[1]]
                if names != self._devices:
                    self._devices = names
                    self.devicesChanged.emit(list(names))
            elif tag == "started":
                self.started.emit(bool(item[1]))
