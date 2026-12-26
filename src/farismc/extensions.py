"""FarisMC 扩展机制：外接音色 / 人声扩展包。

扩展模块只需导出一个 `Extension`（或 `extensions` 列表），其中每个 `ExtensionInstrument`
提供 `key`、`label`、`vocal`（是否按歌词演唱）和 `render(pitch, duration_s, velocity, lyric)`。

发现位置（启动时自动加载）：
1. 目录：环境变量 `FARISMC_EXTENSIONS_DIR`，否则 `~/Library/Application Support/FarisMC/extensions`。
   `*.py` 文件或含 `__init__.py` 的包目录均可。
2. 已安装 Python 包注册的 entry point（组 `farismc.extensions`），返回值同上。

注册后扩展音色会出现在乐器下拉框里，并参与渲染 / 试听 / 歌词面板；卸载或删除扩展文件后，
工程里引用的扩展音色自动回退为内置音色。
"""
from __future__ import annotations

import importlib.util
import logging
import os
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

from . import model

log = logging.getLogger(__name__)

ENTRY_POINT_GROUP = "farismc.extensions"
_CORE_MELODIC_KEYS = frozenset(key for key, _ in model.MELODIC_INSTRUMENTS)


@dataclass
class ExtensionInstrument:
    """扩展提供的一个音色。render 返回单声道波形（float 数组），返回 None 表示无法渲染（回退内置音色）。"""

    key: str
    label: str
    vocal: bool = False
    render: Callable[[int, float, int, str], np.ndarray | None] | None = None


@dataclass
class Extension:
    id: str
    name: str
    version: str = ""
    description: str = ""
    instruments: list[ExtensionInstrument] = field(default_factory=list)
    available: Callable[[], bool] | None = None
    clear_cache: Callable[[], None] | None = None


_extensions: dict[str, Extension] = {}
_instruments: dict[str, tuple[Extension, ExtensionInstrument]] = {}
_errors: list[tuple[str, str]] = []
_loaded = False


def extensions_dir() -> Path:
    override = os.environ.get("FARISMC_EXTENSIONS_DIR")
    if override:
        return Path(override).expanduser()
    return Path.home() / "Library" / "Application Support" / "FarisMC" / "extensions"


def register_extension(ext: Extension) -> bool:
    """注册一个扩展；可用性检查失败、id 重复、音色 key 冲突时拒绝并返回 False。"""
    if not isinstance(ext, Extension) or not ext.id:
        _errors.append((getattr(ext, "id", "?"), "不是有效的 Extension"))
        return False
    if ext.id in _extensions:
        return False
    if ext.available is not None:
        try:
            if not ext.available():
                log.info("扩展 %s 当前不可用，已跳过", ext.id)
                return False
        except Exception as exc:  # noqa: BLE001
            _errors.append((ext.id, f"可用性检查失败: {exc}"))
            log.warning("扩展 %s 可用性检查失败: %s", ext.id, exc)
            return False
    accepted: list[ExtensionInstrument] = []
    for inst in ext.instruments:
        if not isinstance(inst, ExtensionInstrument) or not isinstance(inst.key, str) or not inst.key.strip():
            _errors.append((ext.id, "音色定义无效"))
            continue
        if inst.key in _CORE_MELODIC_KEYS or inst.key in _instruments:
            _errors.append((ext.id, f"音色 key 冲突: {inst.key}"))
            log.warning("扩展 %s 的音色 key %s 与已有音色冲突，已忽略", ext.id, inst.key)
            continue
        if not inst.label:
            inst.label = inst.key
        accepted.append(inst)
    if not accepted:
        return False
    ext.instruments = accepted
    _extensions[ext.id] = ext
    for inst in accepted:
        _instruments[inst.key] = (ext, inst)
        model.MELODIC_INSTRUMENTS.append((inst.key, inst.label))
        model._MELODIC_KEYS.add(inst.key)
        if inst.vocal:
            model.VOCAL_INSTRUMENTS.add(inst.key)
    log.info("已加载扩展 %s（%s）：%s", ext.id, ext.name, ", ".join(i.key for i in accepted))
    return True


def reset_extensions() -> None:
    """卸载所有已注册扩展（音色表恢复为内置），主要供测试与重新加载使用。"""
    global _loaded
    for key, _entry in list(_instruments.items()):
        model.MELODIC_INSTRUMENTS[:] = [(k, l) for k, l in model.MELODIC_INSTRUMENTS if k != key]
        model._MELODIC_KEYS.discard(key)
        model.VOCAL_INSTRUMENTS.discard(key)
    _instruments.clear()
    _extensions.clear()
    _errors.clear()
    _loaded = False


def _register_loaded(obj: object, source: str) -> None:
    if isinstance(obj, Extension):
        register_extension(obj)
        return
    if callable(obj) and not isinstance(obj, (list, tuple)):
        try:
            obj = obj()
        except Exception as exc:  # noqa: BLE001
            _errors.append((source, f"扩展工厂调用失败: {exc}"))
            log.warning("扩展 %s 工厂调用失败: %s", source, exc)
            return
    if isinstance(obj, Extension):
        register_extension(obj)
        return
    if isinstance(obj, (list, tuple)):
        if not obj:
            _errors.append((source, "扩展列表为空"))
        for item in obj:
            if isinstance(item, Extension):
                register_extension(item)
            else:
                _errors.append((source, "扩展列表中有非 Extension 对象"))
        return
    _errors.append((source, "未导出 Extension（需要模块级 extension 或 extensions）"))


def _module_name(path: Path) -> str:
    raw = str(path.parent) if path.name == "__init__.py" else str(path)
    return "_farismc_ext_" + "".join(ch if ch.isalnum() else "_" for ch in raw)


def _load_path(path: Path) -> None:
    is_pkg = path.name == "__init__.py"
    name = _module_name(path)
    sys.modules.pop(name, None)
    try:
        spec = importlib.util.spec_from_file_location(
            name, path, submodule_search_locations=[str(path.parent)] if is_pkg else None
        )
        if spec is None or spec.loader is None:
            _errors.append((path.name, "无法创建模块 spec"))
            return
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    except Exception as exc:  # noqa: BLE001
        sys.modules.pop(name, None)
        _errors.append((path.name, f"{type(exc).__name__}: {exc}"))
        log.warning("加载扩展 %s 失败: %s", path, exc)
        return
    if hasattr(module, "extension"):
        _register_loaded(module.extension, path.name)
    elif hasattr(module, "extensions"):
        _register_loaded(module.extensions, path.name)
    else:
        _errors.append((path.name, "未导出 extension / extensions"))


def load_extensions(force: bool = False) -> None:
    """扫描扩展目录与 entry points 并注册；重复调用无副作用（force=True 先卸载再重扫）。"""
    global _loaded
    if force:
        reset_extensions()
    if _loaded:
        return
    _loaded = True
    directory = extensions_dir()
    if directory.is_dir():
        for entry in sorted(directory.iterdir()):
            if entry.name.startswith((".", "_")):
                continue
            if entry.is_file() and entry.suffix == ".py":
                _load_path(entry)
            elif entry.is_dir() and (entry / "__init__.py").is_file():
                _load_path(entry / "__init__.py")
    try:
        from importlib.metadata import entry_points

        eps = entry_points()
        selected = eps.select(group=ENTRY_POINT_GROUP) if hasattr(eps, "select") else eps.get(ENTRY_POINT_GROUP, [])
        for ep in selected:
            try:
                obj = ep.load()
            except Exception as exc:  # noqa: BLE001
                _errors.append((ep.name, f"加载失败: {exc}"))
                log.warning("加载扩展 entry point %s 失败: %s", ep.name, exc)
                continue
            _register_loaded(obj, f"entry point {ep.name}")
    except Exception as exc:  # noqa: BLE001
        log.warning("枚举扩展 entry points 失败: %s", exc)


def extension_instrument(key: str) -> ExtensionInstrument | None:
    entry = _instruments.get(key)
    return entry[1] if entry is not None else None


def loaded_extensions() -> list[Extension]:
    return list(_extensions.values())


def load_errors() -> list[tuple[str, str]]:
    return list(_errors)


def clear_extension_caches() -> None:
    for ext in _extensions.values():
        if ext.clear_cache is not None:
            try:
                ext.clear_cache()
            except Exception:  # noqa: BLE001
                log.warning("扩展 %s 清理缓存失败", ext.id, exc_info=True)


_render_lock = threading.RLock()  # 后台渲染线程与主线程试听可能同时调用扩展，串行化单音渲染


def render_extension(key: str, pitch: int, duration_s: float, velocity: int, lyric: str = "") -> np.ndarray | None:
    """调用扩展音色渲染一个音；返回校验过的单声道 float32 波形，不可用或失败返回 None。"""
    entry = _instruments.get(key)
    if entry is None:
        return None
    ext, inst = entry
    if inst.render is None:
        return None
    try:
        with _render_lock:
            wave = inst.render(int(pitch), float(duration_s), int(velocity), lyric or "")
    except Exception:  # noqa: BLE001
        log.warning("扩展音色 %s 渲染失败", key, exc_info=True)
        return None
    if wave is None:
        return None
    arr = np.asarray(wave, dtype=np.float32)
    if arr.ndim != 1 or arr.size < 16:
        return None
    if not np.all(np.isfinite(arr)):
        arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
    peak = float(np.max(np.abs(arr)))
    if peak > 0.95:
        arr = (arr * (0.95 / peak)).astype(np.float32)
    return np.ascontiguousarray(arr, dtype=np.float32)


load_extensions()
