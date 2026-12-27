"""插件管理（扫描 / 启用 / 移除 / 预设）与插件宿主客户端。

- AU：通过 farismc.au 直接扫描系统注册的 Audio Unit（不实例化）。
- VST3：扫描标准 VST3 目录（pedalboard 可选，扫描/加载均在工作子进程中执行）。
- 实际加载与离线渲染在 plugin_worker 子进程中完成；子进程崩溃时只影响当前插件，
  主程序继续运行（对应需求 NFR-3）。
"""
from __future__ import annotations

import json
import logging
import os
import platform
import select
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np

from . import au

log = logging.getLogger("farismc.plugins")

DEFAULT_TIMEOUT = 120.0
PROBE_TIMEOUT = 10.0
CRASH_COOLDOWN = 60.0

_VST3_STD_DIRS = (
    "/Library/Audio/Plug-Ins/VST3",
    "~/Library/Audio/Plug-Ins/VST3",
)


class PluginError(RuntimeError):
    """插件加载 / 处理错误（worker_died=True 表示子进程异常退出）。"""

    def __init__(self, message: str, *, worker_died: bool = False) -> None:
        super().__init__(message)
        self.worker_died = bool(worker_died)


# ---------------------------------------------------------------------- 路径与注册表
def user_data_dir() -> Path:
    override = os.environ.get("FARISMC_DATA_DIR")
    if override:
        return Path(override).expanduser()
    return Path.home() / "Library" / "Application Support" / "FarisMC"


def registry_path() -> Path:
    override = os.environ.get("FARISMC_PLUGINS_FILE")
    if override:
        return Path(override).expanduser()
    return user_data_dir() / "plugins.json"


def _default_registry() -> dict:
    return {"version": 1, "disabled": [], "removed": [], "presets": {}}


def load_registry() -> dict:
    data = _default_registry()
    path = registry_path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return data
    if not isinstance(raw, dict):
        return data
    for key in ("disabled", "removed"):
        items = raw.get(key)
        if isinstance(items, list):
            data[key] = [str(x) for x in items if isinstance(x, str) and x]
    presets = raw.get("presets")
    if isinstance(presets, dict):
        clean: dict[str, dict[str, dict[str, float]]] = {}
        for pid, plist in presets.items():
            if not isinstance(pid, str) or not isinstance(plist, dict):
                continue
            out: dict[str, dict[str, float]] = {}
            for name, values in plist.items():
                if not isinstance(name, str) or not name.strip() or not isinstance(values, dict):
                    continue
                parsed: dict[str, float] = {}
                for k, v in values.items():
                    try:
                        fv = float(v)
                    except (TypeError, ValueError):
                        continue
                    if np.isfinite(fv):
                        parsed[str(k)] = fv
                if parsed:
                    out[name.strip()[:60]] = parsed
            if out:
                clean[pid] = out
        data["presets"] = clean
    return data


def save_registry(data: dict) -> None:
    path = registry_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        log.warning("保存插件注册表失败", exc_info=True)


def set_plugin_enabled(plugin_id: str, enabled: bool) -> None:
    data = load_registry()
    disabled = set(data.get("disabled", []))
    if enabled:
        disabled.discard(plugin_id)
    else:
        disabled.add(plugin_id)
    data["disabled"] = sorted(disabled)
    save_registry(data)


def remove_plugin(plugin_id: str) -> None:
    """从 FarisMC 插件列表移除（记录到 removed；不删除系统文件）。"""
    data = load_registry()
    removed = set(data.get("removed", []))
    removed.add(plugin_id)
    data["removed"] = sorted(removed)
    save_registry(data)


def restore_plugin(plugin_id: str) -> None:
    data = load_registry()
    data["removed"] = sorted(x for x in data.get("removed", []) if x != plugin_id)
    save_registry(data)


def list_presets(plugin_id: str) -> dict[str, dict[str, float]]:
    data = load_registry()
    return dict(data.get("presets", {}).get(plugin_id, {}))


def save_preset(plugin_id: str, name: str, params: dict) -> bool:
    clean_name = " ".join(str(name or "").split())[:60]
    if not plugin_id or not clean_name:
        return False
    parsed: dict[str, float] = {}
    for k, v in (params or {}).items():
        try:
            fv = float(v)
        except (TypeError, ValueError):
            continue
        if np.isfinite(fv):
            parsed[str(k)] = fv
    if not parsed:
        return False
    data = load_registry()
    presets = data.setdefault("presets", {})
    presets.setdefault(plugin_id, {})[clean_name] = parsed
    save_registry(data)
    return True


def delete_preset(plugin_id: str, name: str) -> bool:
    data = load_registry()
    presets = data.get("presets", {})
    if plugin_id not in presets or name not in presets[plugin_id]:
        return False
    del presets[plugin_id][name]
    if not presets[plugin_id]:
        del presets[plugin_id]
    save_registry(data)
    return True


_ACTIVE_CACHE: dict[str, tuple[float, str]] = {}


def is_plugin_active(plugin_id: str) -> bool:
    """插件是否处于启用且未被移除状态（未登记过的插件默认启用）。"""
    path = str(registry_path())
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return True
    cached = _ACTIVE_CACHE.get(path)
    if cached is None or cached[0] != mtime:
        data = load_registry()
        _ACTIVE_CACHE[path] = (mtime, json.dumps([data.get("disabled", []), data.get("removed", [])]))
        cached = _ACTIVE_CACHE[path]
    try:
        disabled, removed = json.loads(cached[1])
    except ValueError:
        return True
    return plugin_id not in disabled and plugin_id not in removed


_PROBE_CACHE_NAME = "plugin_probes.json"
_PROBE_FAIL_TTL = 300.0  # 探测失败结果的缓存时间（秒），过期后下次扫描重试


def _probe_cache_path() -> Path:
    return user_data_dir() / _PROBE_CACHE_NAME


def _load_probe_cache() -> dict[str, dict]:
    try:
        raw = json.loads(_probe_cache_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, dict] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not isinstance(value, dict):
            continue
        try:
            mtime = float(value.get("mtime", 0.0))
            size = int(value.get("size", 0))
            at = float(value.get("at", 0.0))
        except (TypeError, ValueError):
            continue
        kind = str(value.get("kind") or "effect")
        if kind not in ("instrument", "effect"):
            kind = "effect"
        out[key] = {
            "mtime": mtime,
            "size": size,
            "kind": kind,
            "error": str(value.get("error") or ""),
            "at": at,
        }
    return out


def _save_probe_cache(cache: dict[str, dict]) -> None:
    path = _probe_cache_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        log.warning("保存 VST3 探测缓存失败", exc_info=True)


# ---------------------------------------------------------------------- 扫描
def vst3_search_dirs() -> list[Path]:
    dirs: list[Path] = []
    env = os.environ.get("FARISMC_VST3_DIRS", "")
    if env:
        for item in env.split(os.pathsep):
            if item.strip():
                dirs.append(Path(item.strip()).expanduser())
    else:
        for item in _VST3_STD_DIRS:
            dirs.append(Path(item).expanduser())
    return dirs


def _vst3_candidates() -> list[Path]:
    found: list[Path] = []
    seen: set[str] = set()
    for directory in vst3_search_dirs():
        try:
            if not directory.is_dir():
                continue
            for entry in sorted(directory.iterdir(), key=lambda p: p.name.lower()):
                if not entry.name.lower().endswith(".vst3"):
                    continue
                key = str(entry.resolve())
                if key in seen:
                    continue
                seen.add(key)
                found.append(entry)
        except OSError:
            continue
    return found


_host_singleton: "PluginHost | None" = None
_host_lock = threading.Lock()


def get_host() -> "PluginHost":
    global _host_singleton
    with _host_lock:
        if _host_singleton is None:
            _host_singleton = PluginHost()
        return _host_singleton


def reset_host() -> None:
    global _host_singleton
    with _host_lock:
        host = _host_singleton
        _host_singleton = None
    if host is not None:
        host.shutdown()


def _worker_command() -> tuple[list[str], dict[str, str]]:
    env = os.environ.copy()
    if getattr(sys, "frozen", False):
        env["FARISMC_PLUGIN_WORKER"] = "1"
        return [sys.executable], env
    env.pop("FARISMC_PLUGIN_WORKER", None)
    return [sys.executable, "-m", "farismc.plugin_worker"], env


def _read_exact(stream, n: int) -> bytes | None:
    chunks: list[bytes] = []
    remaining = n
    while remaining > 0:
        data = stream.read(remaining)
        if not data:
            return None
        chunks.append(data)
        remaining -= len(data)
    return b"".join(chunks)


def _write_frame(stream, msg: dict, payload: bytes = b"") -> None:
    msg = dict(msg)
    msg["_blen"] = len(payload)
    raw = json.dumps(msg, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    stream.write(len(raw).to_bytes(4, "big") + raw + payload)
    stream.flush()


def _read_frame(stream, timeout: float) -> tuple[dict, bytes] | None:
    try:
        ready, _, _ = select.select([stream], [], [], max(0.01, float(timeout)))
    except (OSError, ValueError):
        return None
    if not ready:
        raise TimeoutError("插件子进程响应超时")
    header = _read_exact(stream, 4)
    if header is None:
        return None
    jlen = int.from_bytes(header, "big")
    if jlen <= 0 or jlen > 64 * 1024 * 1024:
        raise ValueError("插件子进程返回了无效消息")
    raw = _read_exact(stream, jlen)
    if raw is None:
        return None
    msg = json.loads(raw.decode("utf-8"))
    blen = int(msg.pop("_blen", 0) or 0)
    payload = _read_exact(stream, blen) if blen > 0 else b""
    if payload is None:
        return None
    return msg, payload


class PluginHost:
    """插件工作子进程客户端（线程安全；每个插件实例按 plugin_id + 采样率缓存）。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._proc: subprocess.Popen | None = None
        self._instances: dict[tuple[str, int], dict] = {}
        self._crashed: dict[str, tuple[float, str]] = {}
        self._last_error = ""
        self._pid = 0

    @property
    def enabled(self) -> bool:
        return platform.system() == "Darwin" and os.environ.get("FARISMC_DISABLE_PLUGINS") != "1"

    @property
    def last_error(self) -> str:
        return self._last_error

    @property
    def worker_pid(self) -> int:
        proc = self._proc
        return int(proc.pid) if proc is not None and proc.poll() is None else 0

    def _ensure_worker(self) -> subprocess.Popen:
        proc = self._proc
        if proc is not None and proc.poll() is None:
            return proc
        if proc is not None:
            self._cleanup_worker()
        cmd, env = _worker_command()
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=env,
                bufsize=0,
            )
        except OSError as exc:
            self._last_error = f"无法启动插件子进程：{exc}"
            raise PluginError(self._last_error) from None
        self._proc = proc
        self._instances.clear()
        self._pid = proc.pid
        return proc

    def _cleanup_worker(self) -> None:
        proc = self._proc
        self._proc = None
        self._instances.clear()
        self._pid = 0
        if proc is None:
            return
        try:
            if proc.stdin is not None:
                proc.stdin.close()
        except Exception:
            pass
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=1.0)
        except Exception:
            pass
        for stream in (proc.stdout,):
            try:
                if stream is not None:
                    stream.close()
            except Exception:
                pass

    def _call(self, msg: dict, payload: bytes = b"", *, timeout: float = DEFAULT_TIMEOUT,
              worker_died_hint: bool = False) -> tuple[dict, bytes]:
        with self._lock:
            if not self.enabled:
                raise PluginError("插件宿主已禁用")
            proc = self._ensure_worker()
            try:
                _write_frame(proc.stdin, msg, payload)
                frame = _read_frame(proc.stdout, timeout)
            except TimeoutError as exc:
                self._cleanup_worker()
                self._last_error = str(exc)
                raise PluginError(str(exc), worker_died=True) from None
            except Exception as exc:
                self._cleanup_worker()
                self._last_error = f"插件子进程通信失败：{exc}"
                raise PluginError(self._last_error, worker_died=True) from None
            if frame is None:
                try:
                    code = proc.wait(timeout=0.5)
                except Exception:
                    code = proc.poll()
                self._cleanup_worker()
                self._last_error = f"插件子进程异常退出（code={code}）"
                raise PluginError(self._last_error, worker_died=True)
            resp, resp_payload = frame
            if not resp.get("ok"):
                error = str(resp.get("error") or "插件错误")
                self._last_error = error
                raise PluginError(error, worker_died=worker_died_hint)
            return resp, resp_payload

    def _mark_crashed(self, plugin_id: str, error: str) -> None:
        self._crashed[plugin_id] = (time.monotonic(), error)
        self._last_error = error

    def _check_crashed(self, plugin_id: str) -> None:
        entry = self._crashed.get(plugin_id)
        if entry is None:
            return
        when, error = entry
        if time.monotonic() - when > CRASH_COOLDOWN:
            self._crashed.pop(plugin_id, None)
            return
        raise PluginError(error, worker_died=True)

    def clear_failures(self) -> None:
        with self._lock:
            self._crashed.clear()
            self._last_error = ""

    def _get_instance_locked(self, spec: dict, sample_rate: int) -> tuple[tuple[str, int], dict]:
        plugin_id = str(spec.get("id") or "")
        if not plugin_id:
            raise PluginError("插件标识为空")
        key = (plugin_id, int(sample_rate))
        inst = self._instances.get(key)
        if inst is not None:
            return key, inst
        self._check_crashed(plugin_id)
        msg = {
            "cmd": "load",
            "plugin": {
                "id": plugin_id,
                "format": str(spec.get("format") or "au"),
                "kind": str(spec.get("kind") or "effect"),
                "path": str(spec.get("path") or ""),
                "plugin_name": str(spec.get("plugin_name") or ""),
                "sound_bank": str(spec.get("sound_bank") or ""),
            },
            "sample_rate": int(sample_rate),
        }
        try:
            resp, _payload = self._call(msg)
        except PluginError as exc:
            if exc.worker_died:
                self._mark_crashed(plugin_id, str(exc))
            raise
        inst = {
            "handle": int(resp.get("handle") or 0),
            "kind": str(resp.get("kind") or "effect"),
            "params": None,
            "latency": max(0, int(resp.get("latency") or 0)),
        }
        self._instances[key] = inst
        return key, inst

    def _set_params_locked(self, key: tuple[str, int], inst: dict, params: dict | None) -> None:
        normalized = {str(k): float(v) for k, v in (params or {}).items() if isinstance(v, (int, float)) and np.isfinite(float(v))}
        if normalized == inst.get("params"):
            return
        self._call({"cmd": "set_params", "handle": inst["handle"], "params": normalized}, timeout=30.0)
        inst["params"] = normalized

    def latency_samples(self, spec: dict, *, sample_rate: int = 44100) -> int:
        """已加载插件报告的延迟采样点（加载时测定，用于延迟补偿）。"""
        with self._lock:
            try:
                _key, inst = self._get_instance_locked(spec, sample_rate)
            except Exception:
                return 0
            return max(0, int(inst.get("latency") or 0))

    def load_instance(self, spec: dict, *, sample_rate: int = 44100, params: dict | None = None) -> list[dict]:
        """加载插件并返回参数列表（用于参数编辑界面）。"""
        with self._lock:
            key, inst = self._get_instance_locked(spec, sample_rate)
            if params:
                self._set_params_locked(key, inst, params)
            resp, _payload = self._call({"cmd": "params", "handle": inst["handle"]}, timeout=30.0)
            params_list = resp.get("params") or []
            if params:
                for item in params_list:
                    pid = str(item.get("id"))
                    if pid in (params or {}):
                        try:
                            item["value"] = float(params[pid])
                        except (TypeError, ValueError):
                            pass
            return params_list

    def set_parameters(self, spec: dict, params: dict, *, sample_rate: int = 44100) -> None:
        with self._lock:
            key, inst = self._get_instance_locked(spec, sample_rate)
            self._set_params_locked(key, inst, params)

    def process_effect(self, spec: dict, audio: np.ndarray, params: dict | None = None,
                       *, sample_rate: int = 44100) -> np.ndarray:
        arr = np.ascontiguousarray(audio, dtype=np.float32)
        if arr.ndim == 1:
            arr = np.stack([arr, arr], axis=1)
        frames = int(arr.shape[0])
        if frames <= 0:
            return np.zeros((0, 2), dtype=np.float32)
        with self._lock:
            plugin_id = str(spec.get("id") or "")
            try:
                key, inst = self._get_instance_locked(spec, sample_rate)
                self._set_params_locked(key, inst, params)
                _resp, payload = self._call(
                    {"cmd": "process_effect", "handle": inst["handle"], "frames": frames},
                    arr.tobytes(),
                )
            except PluginError as exc:
                if exc.worker_died:
                    self._mark_crashed(plugin_id, str(exc))
                raise
            out = np.frombuffer(payload, dtype=np.float32)
            if out.size != frames * 2:
                raise PluginError("插件返回的音频尺寸不符")
            return out.reshape(frames, 2).copy()

    def render_instrument(self, spec: dict, events: list[tuple[int, int, int, int]], total_frames: int,
                          params: dict | None = None, *, sample_rate: int = 44100) -> np.ndarray:
        frames = int(total_frames)
        if frames <= 0:
            return np.zeros((0, 2), dtype=np.float32)
        event_list = [[int(e[0]), int(e[1]), int(e[2]), int(e[3])] for e in events]
        with self._lock:
            plugin_id = str(spec.get("id") or "")
            try:
                key, inst = self._get_instance_locked(spec, sample_rate)
                self._set_params_locked(key, inst, params)
                _resp, payload = self._call(
                    {"cmd": "render_instrument", "handle": inst["handle"], "frames": frames, "events": event_list}
                )
            except PluginError as exc:
                if exc.worker_died:
                    self._mark_crashed(plugin_id, str(exc))
                raise
            out = np.frombuffer(payload, dtype=np.float32)
            if out.size != frames * 2:
                raise PluginError("插件返回的音频尺寸不符")
            return out.reshape(frames, 2).copy()

    def probe_vst3(self, path: str, *, sample_rate: int = 44100, timeout: float = PROBE_TIMEOUT) -> dict:
        """在子进程中尝试加载 VST3 以判断类型（效果 / 乐器）；返回 resolved 路径，与扫描/加载的 id 一致。"""
        resolved = str(Path(path).resolve())
        plugin_id = f"vst3:{resolved}"
        spec = {"id": plugin_id, "format": "vst3", "kind": "effect", "path": resolved, "plugin_name": ""}
        with self._lock:
            self._check_crashed(plugin_id)
            try:
                resp, _ = self._call(
                    {"cmd": "load", "plugin": spec, "sample_rate": int(sample_rate)}, timeout=timeout
                )
            except PluginError as exc:
                if exc.worker_died:
                    self._mark_crashed(plugin_id, str(exc))
                raise
            handle = int(resp.get("handle") or 0)
            kind = str(resp.get("kind") or "effect")
            try:
                self._call({"cmd": "close", "handle": handle}, timeout=10.0)
            except PluginError:
                pass
            return {"kind": kind}

    def simulate_crash(self) -> None:
        """测试用：让子进程立即异常退出。"""
        try:
            self._call({"cmd": "crash"}, timeout=5.0)
        except PluginError:
            pass

    def shutdown(self) -> None:
        with self._lock:
            proc = self._proc
            if proc is not None and proc.poll() is None:
                try:
                    _write_frame(proc.stdin, {"cmd": "shutdown"})
                    _read_frame(proc.stdout, 1.5)
                except Exception:
                    pass
            self._cleanup_worker()
            self._crashed.clear()


# ---------------------------------------------------------------------- 插件列表
def scan_plugins(*, refresh: bool = False, probe_vst3: bool = True) -> list[dict]:
    """扫描 AU 与 VST3 插件，合并启用 / 移除状态后返回列表。

    VST3 的探测结果按 (mtime, size) 缓存在 plugin_probes.json 中：probe_vst3=True 只探测
    未缓存或文件已变化的插件；refresh=True 时清空崩溃记录与探测缓存并重新探测全部插件。
    """
    registry = load_registry()
    disabled = set(registry.get("disabled", []))
    removed = set(registry.get("removed", []))
    host = get_host()
    if refresh:
        host.clear_failures()
    probe_cache: dict[str, dict] = {} if refresh else _load_probe_cache()
    cache_dirty = bool(refresh)
    entries: list[dict] = []
    for item in au.scan_audio_units():
        entry = dict(item)
        entries.append(entry)
    candidates = _vst3_candidates()
    if candidates:
        pedalboard_ok = False
        try:
            import pedalboard  # noqa: F401
            pedalboard_ok = True
        except Exception:
            pedalboard_ok = False
        now = time.time()
        for path in candidates:
            resolved = path.resolve()
            key = str(resolved)
            plugin_id = f"vst3:{key}"
            kind = "effect"
            error = ""
            if not pedalboard_ok:
                error = "VST3 支持需要安装 pedalboard"
            elif host.enabled:
                try:
                    st = resolved.stat()
                    mtime, size = float(st.st_mtime), int(st.st_size)
                except OSError:
                    mtime, size = 0.0, 0
                cached = probe_cache.get(key)
                cached_match = (
                    cached is not None
                    and cached.get("mtime") == mtime
                    and cached.get("size") == size
                )
                fresh = cached_match and (
                    not cached.get("error") or now - float(cached.get("at") or 0.0) < _PROBE_FAIL_TTL
                )
                if fresh or (cached_match and not probe_vst3):
                    kind = str(cached.get("kind") or "effect")
                    error = str(cached.get("error") or "")
                elif probe_vst3:
                    try:
                        info = host.probe_vst3(key)
                        kind = str(info.get("kind") or "effect")
                        error = ""
                    except PluginError as exc:
                        error = str(exc)
                    probe_cache[key] = {
                        "mtime": mtime,
                        "size": size,
                        "kind": kind,
                        "error": error,
                        "at": now,
                    }
                    cache_dirty = True
            entries.append({
                "id": plugin_id,
                "format": "vst3",
                "kind": kind,
                "name": path.name[:-5] if path.name.lower().endswith(".vst3") else path.name,
                "manufacturer": "",
                "path": key,
                "error": error,
            })
    if cache_dirty:
        _save_probe_cache(probe_cache)
    for entry in entries:
        pid = entry["id"]
        entry["disabled"] = pid in disabled
        entry["removed"] = pid in removed
        entry["enabled"] = (pid not in disabled) and (pid not in removed)
    entries.sort(key=lambda p: (p.get("kind", ""), p.get("name", "").lower()))
    return entries


def enabled_plugins(*, kind: str | None = None, refresh: bool = False) -> list[dict]:
    items = [e for e in scan_plugins(refresh=refresh) if e.get("enabled")]
    if kind:
        items = [e for e in items if e.get("kind") == kind]
    return items


def find_plugin(plugin_id: str) -> dict | None:
    for entry in scan_plugins(probe_vst3=False):
        if entry["id"] == plugin_id:
            return entry
    return None
