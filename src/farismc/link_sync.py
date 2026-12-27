"""Ableton Link 节拍同步（v1.0 FR-X4）：基于 aalink 参与 Link 会话，仅同步速度与节拍相位，不传音频。

aalink 的 Link 对象必须在运行中的 asyncio 事件循环里创建，因此放在独立后台线程运行；
主线程通过 QTimer 轮询速度 / 参与人数变化并以 Qt 信号通知界面。
"""
from __future__ import annotations

import asyncio
import logging
import threading

from PySide6.QtCore import QObject, QTimer, Signal

log = logging.getLogger("farismc.link_sync")

LINK_QUANTUM = 4.0
POLL_MS = 200


def is_available() -> bool:
    try:
        import aalink  # noqa: F401
    except Exception:
        return False
    return True


class LinkSync(QObject):
    """Ableton Link 适配器：start / shutdown 管理后台线程，set_enabled 参与会话。"""

    statusChanged = Signal()
    tempoChanged = Signal(float)

    def __init__(self, parent: QObject | None = None, enabled: bool = True) -> None:
        super().__init__(parent)
        self._supported = bool(enabled) and is_available()
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._async_stop: asyncio.Event | None = None
        self._link = None
        self._ready = threading.Event()
        self._stop_requested = threading.Event()
        self._running = False
        self._enabled = False
        self._peers = 0
        self._seen_peers = 0
        self._seen_enabled = False
        self._last_tempo = 0.0
        self._initial_tempo = 120.0
        self._error = ""
        self._poll = QTimer(self)
        self._poll.setInterval(POLL_MS)
        self._poll.timeout.connect(self._on_poll)

    # ------------------------------------------------------------------ 属性
    @property
    def supported(self) -> bool:
        return self._supported

    @property
    def running(self) -> bool:
        return self._running

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def error(self) -> str:
        return self._error

    @property
    def num_peers(self) -> int:
        link = self._link
        if link is None:
            return 0
        try:
            self._peers = int(link.num_peers)
        except Exception:
            pass
        return self._peers

    @property
    def tempo(self) -> float:
        link = self._link
        if link is None:
            return self._last_tempo
        try:
            return float(link.tempo)
        except Exception:
            return self._last_tempo

    @property
    def beat(self) -> float:
        link = self._link
        if link is None:
            return 0.0
        try:
            return float(link.beat)
        except Exception:
            return 0.0

    @property
    def phase(self) -> float:
        link = self._link
        if link is None:
            return 0.0
        try:
            return float(link.phase)
        except Exception:
            return 0.0

    @property
    def quantum(self) -> float:
        link = self._link
        if link is None:
            return LINK_QUANTUM
        try:
            q = float(link.quantum)
            return q if q > 0 else LINK_QUANTUM
        except Exception:
            return LINK_QUANTUM

    # ------------------------------------------------------------------ 生命周期
    def start(self, tempo: float = 120.0) -> bool:
        if not self._supported:
            return False
        if self._running:
            return True
        self._ready.clear()
        self._stop_requested.clear()
        self._error = ""
        self._initial_tempo = max(20.0, min(300.0, float(tempo)))
        self._last_tempo = self._initial_tempo
        self._thread = threading.Thread(target=self._thread_main, name="farismc-link", daemon=True)
        self._thread.start()
        self._ready.wait(2.0)
        if self._running:
            self._poll.start()
            return True
        return False

    def shutdown(self) -> None:
        self._stop_requested.set()
        self._poll.stop()
        loop, stop = self._loop, self._async_stop
        if loop is not None and stop is not None:
            try:
                loop.call_soon_threadsafe(stop.set)
            except Exception:
                pass
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.5)
        was = self._running or self._enabled
        self._thread = None
        self._loop = None
        self._async_stop = None
        self._link = None
        self._running = False
        self._enabled = False
        self._peers = 0
        self._seen_peers = 0
        self._seen_enabled = False
        if was:
            self.statusChanged.emit()

    def _thread_main(self) -> None:
        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._async_main())
        except Exception as exc:  # pragma: no cover - 依赖原生扩展
            log.warning("Ableton Link 线程异常", exc_info=True)
            self._error = str(exc)
        finally:
            self._ready.set()
            self._running = False
            self._link = None
            try:
                loop.close()
            except Exception:
                pass

    async def _async_main(self) -> None:
        from aalink import Link

        link = Link(self._initial_tempo)
        self._link = link
        try:
            link.quantum = LINK_QUANTUM
        except Exception:
            pass
        self._async_stop = asyncio.Event()
        if self._stop_requested.is_set():
            self._async_stop.set()
        self._running = True
        self._ready.set()
        await self._async_stop.wait()

    # ------------------------------------------------------------------ 控制
    def set_enabled(self, enabled: bool) -> bool:
        link = self._link
        if not self._supported or not self._running or link is None:
            return False
        try:
            link.enabled = bool(enabled)
        except Exception:
            log.warning("切换 Ableton Link 状态失败", exc_info=True)
            return False
        self._enabled = bool(enabled)
        self._seen_enabled = self._enabled
        self._seen_peers = self.num_peers
        self.statusChanged.emit()
        return True

    def set_tempo(self, bpm: float) -> None:
        link = self._link
        try:
            bpm = max(20.0, min(300.0, float(bpm)))
        except (TypeError, ValueError):
            return
        self._last_tempo = bpm
        if link is None or not self._running:
            self._initial_tempo = bpm
            return
        try:
            if abs(float(link.tempo) - bpm) > 0.01:
                link.tempo = bpm
        except Exception:
            log.warning("设置 Ableton Link 速度失败", exc_info=True)

    def _on_poll(self) -> None:
        link = self._link
        if link is None or not self._running:
            return
        changed = False
        if self._enabled:
            tempo = self.tempo
            if abs(tempo - self._last_tempo) > 0.05:
                self._last_tempo = tempo
                self.tempoChanged.emit(tempo)
                changed = True
            peers = self.num_peers
            if peers != self._seen_peers:
                self._seen_peers = peers
                changed = True
        if changed:
            self.statusChanged.emit()
