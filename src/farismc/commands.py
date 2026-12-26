"""快照式撤销/重做栈。"""
from __future__ import annotations

import time

from PySide6.QtCore import QObject, Signal


class UndoStack(QObject):
    """保存工程字典快照。commit 时追加新状态；undo/redo 返回要恢复的快照。

    coalesce_key 用于合并连续同类操作（如拖动滑块），在时间窗口内只保留最后一次。
    """

    changed = Signal()

    def __init__(self, limit: int = 100, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._limit = max(2, int(limit))
        self._stack: list[dict] = []
        self._index = -1
        self._last_key: str | None = None
        self._last_time = 0.0
        self._coalesce_window = 1.5

    def reset(self, snapshot: dict) -> None:
        self._stack = [snapshot]
        self._index = 0
        self._last_key = None
        self._last_time = 0.0
        self.changed.emit()

    def commit(self, snapshot: dict, coalesce_key: str | None = None) -> None:
        if not self._stack:
            self.reset(snapshot)
            return
        now = time.monotonic()
        if (
            coalesce_key is not None
            and self._last_key == coalesce_key
            and self._index >= 0
            and now - self._last_time < self._coalesce_window
        ):
            self._stack = self._stack[: self._index + 1]
            self._stack[self._index] = snapshot
            self._last_time = now
            self.changed.emit()
            return
        del self._stack[self._index + 1:]
        self._stack.append(snapshot)
        if len(self._stack) > self._limit:
            self._stack = self._stack[-self._limit:]
        self._index = len(self._stack) - 1
        self._last_key = coalesce_key
        self._last_time = now
        self.changed.emit()

    @property
    def can_undo(self) -> bool:
        return self._index > 0

    @property
    def can_redo(self) -> bool:
        return 0 <= self._index < len(self._stack) - 1

    def undo(self) -> dict | None:
        if not self.can_undo:
            return None
        self._index -= 1
        self._last_key = None
        self._last_time = 0.0
        self.changed.emit()
        return self._stack[self._index]

    def redo(self) -> dict | None:
        if not self.can_redo:
            return None
        self._index += 1
        self._last_key = None
        self._last_time = 0.0
        self.changed.emit()
        return self._stack[self._index]
