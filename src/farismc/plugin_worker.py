"""插件宿主子进程：在独立进程中加载并运行 AU / VST3 插件，避免插件崩溃影响主程序。

协议：stdin/stdout 二进制帧
    4 字节大端 JSON 长度 + JSON（UTF-8，含可选 `_blen`）+ 二进制负载（float32 音频）。
请求命令：ping / load / params / set_params / process_effect / render_instrument / close / crash / shutdown。
"""
from __future__ import annotations

import json
import os
import struct
import sys
import traceback

import numpy as np

MAX_JSON = 64 * 1024 * 1024
MAX_BIN = 512 * 1024 * 1024


def _read_exact(stream, n: int) -> bytes | None:
    if n <= 0:
        return b""
    chunks = []
    remaining = n
    while remaining > 0:
        data = stream.read(remaining)
        if not data:
            return None
        chunks.append(data)
        remaining -= len(data)
    return b"".join(chunks)


def _read_frame(stream):
    header = _read_exact(stream, 4)
    if header is None:
        return None
    (jlen,) = struct.unpack(">I", header)
    if jlen > MAX_JSON:
        raise ValueError("消息过大")
    raw = _read_exact(stream, jlen)
    if raw is None:
        return None
    msg = json.loads(raw.decode("utf-8"))
    blen = int(msg.pop("_blen", 0) or 0)
    payload = b""
    if blen:
        if blen > MAX_BIN:
            raise ValueError("负载过大")
        payload = _read_exact(stream, blen)
        if payload is None:
            return None
    return msg, payload


def _write_frame(stream, msg: dict, payload: bytes = b"") -> None:
    msg = dict(msg)
    msg["_blen"] = len(payload)
    raw = json.dumps(msg, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    stream.write(struct.pack(">I", len(raw)))
    stream.write(raw)
    if payload:
        stream.write(payload)
    stream.flush()


# ---------------------------------------------------------------------- VST3 包装
class _Vst3Instance:
    def __init__(self, path: str, plugin_name: str | None, sample_rate: int) -> None:
        from pedalboard import load_plugin

        if plugin_name:
            try:
                self._plugin = load_plugin(path, plugin_name=plugin_name)
            except TypeError:
                self._plugin = load_plugin(path)
        else:
            self._plugin = load_plugin(path)
        self._sr = int(sample_rate)
        self.kind = "instrument" if bool(getattr(self._plugin, "is_instrument", False)) else "effect"

    def _param_objects(self):
        return list(getattr(self._plugin, "_parameters", []) or [])

    def parameters(self) -> list[dict]:
        out: list[dict] = []
        for index, param in enumerate(self._param_objects()):
            try:
                default = float(getattr(param, "default_raw_value", 0.0))
                value = float(getattr(param, "raw_value", default))
                name = str(getattr(param, "name", f"Param {index + 1}"))
            except Exception:
                continue
            out.append({
                "id": index,
                "name": name,
                "min": 0.0,
                "max": 1.0,
                "default": default,
                "value": value,
                "unit": 0,
                "flags": 0,
            })
        return out

    def set_parameters(self, params: dict | None) -> None:
        if not params:
            return
        objects = self._param_objects()
        for key, value in params.items():
            try:
                index = int(key)
                val = float(value)
            except (TypeError, ValueError):
                continue
            if 0 <= index < len(objects) and np.isfinite(val):
                try:
                    objects[index].raw_value = float(max(0.0, min(1.0, val)))
                except Exception:
                    pass

    def process_effect(self, audio: np.ndarray) -> np.ndarray:
        frames = int(audio.shape[0])
        if frames <= 0:
            return np.zeros((0, 2), dtype=np.float32)
        # pedalboard 期望 (channels, samples)
        data = np.ascontiguousarray(audio.T, dtype=np.float32)
        out = self._plugin.process(data, float(self._sr), buffer_size=8192, reset=True)
        arr = np.asarray(out, dtype=np.float32)
        if arr.ndim == 1:
            arr = arr[None, :]
        if arr.shape[0] != 2 and arr.shape[1] == 2:
            arr = arr.T
        if arr.shape[0] == 1:
            arr = np.repeat(arr, 2, axis=0)
        if arr.shape[1] < frames:
            arr = np.concatenate([arr, np.zeros((arr.shape[0], frames - arr.shape[1]), dtype=np.float32)], axis=1)
        return np.ascontiguousarray(arr[:2, :frames].T, dtype=np.float32)

    def render_instrument(self, events, total_frames: int) -> np.ndarray:
        frames = int(total_frames)
        if frames <= 0:
            return np.zeros((0, 2), dtype=np.float32)
        sr = float(self._sr)
        midi = []
        for frame, status, d1, d2 in events:
            kind = status & 0xF0
            if kind in (0xC0, 0xD0):
                msg = bytes([status & 0xFF, d1 & 0x7F])
            else:
                msg = bytes([status & 0xFF, d1 & 0x7F, d2 & 0x7F])
            midi.append((msg, float(frame) / sr))
        out = self._plugin(midi, duration=frames / sr, sample_rate=sr, num_channels=2, reset=True)
        arr = np.asarray(out, dtype=np.float32)
        if arr.ndim == 1:
            arr = arr[None, :]
        if arr.shape[0] != 2 and arr.shape[1] == 2:
            arr = arr.T
        if arr.shape[0] == 1:
            arr = np.repeat(arr, 2, axis=0)
        if arr.shape[1] < frames:
            arr = np.concatenate([arr, np.zeros((arr.shape[0], frames - arr.shape[1]), dtype=np.float32)], axis=1)
        return np.ascontiguousarray(arr[:2, :frames].T, dtype=np.float32)

    def latency_samples(self) -> int:
        """用脉冲响应估计 VST3 效果的延迟采样点，用于插件延迟补偿（PDC）。"""
        if self.kind != "effect":
            return 0
        try:
            frames = max(2048, int(self._sr))
            probe = np.zeros((2, frames), dtype=np.float32)
            probe[:, 0] = 1.0
            out = self._plugin.process(probe, float(self._sr), buffer_size=8192, reset=True)
            arr = np.asarray(out, dtype=np.float32)
            if arr.ndim == 1:
                arr = arr[None, :]
            if arr.shape[0] != 2 and arr.shape[1] == 2:
                arr = arr.T
            if arr.size == 0:
                return 0
            env = np.max(np.abs(arr[: min(2, arr.shape[0])]), axis=0)
            peak = float(env.max()) if env.size else 0.0
            if peak <= 1e-9:
                return 0
            idx = int(np.argmax(env > max(1e-6, peak * 0.02)))
            if idx <= 32 or idx >= frames // 2:
                return 0
            return idx
        except Exception:
            return 0

    def close(self) -> None:
        try:
            self._plugin.reset()
        except Exception:
            pass
        self._plugin = None


# ---------------------------------------------------------------------- AU 包装
class _AUInstanceWrap:
    def __init__(self, spec: dict, sample_rate: int) -> None:
        from farismc import au

        plugin_id = str(spec.get("id") or "")
        parsed = au.parse_plugin_id(plugin_id)
        if parsed is None:
            raise ValueError(f"无效的 AU 插件标识：{plugin_id}")
        ctype, subtype, manufacturer = parsed
        self._au = au.AUInstance(
            ctype, subtype, manufacturer, sample_rate,
            sound_bank=str(spec.get("sound_bank") or ""),
        )
        self.kind = "effect" if self._au.kind == "effect" else "instrument"

    def parameters(self) -> list[dict]:
        return self._au.parameters()

    def set_parameters(self, params: dict | None) -> None:
        self._au.set_parameters(params)

    def process_effect(self, audio: np.ndarray) -> np.ndarray:
        return self._au.process_effect(audio)

    def render_instrument(self, events, total_frames: int) -> np.ndarray:
        return self._au.render_instrument(events, total_frames)

    def latency_samples(self) -> int:
        try:
            return int(self._au.latency_samples())
        except Exception:
            return 0

    def close(self) -> None:
        self._au.close()


# ---------------------------------------------------------------------- 服务循环
def _load_instance(spec: dict, sample_rate: int):
    fmt = str(spec.get("format") or "au").lower()
    if fmt == "au":
        return _AUInstanceWrap(spec, sample_rate)
    if fmt == "vst3":
        path = str(spec.get("path") or "")
        if not path or not os.path.exists(path):
            raise RuntimeError(f"找不到 VST3 插件文件：{path}")
        return _Vst3Instance(path, spec.get("plugin_name") or None, sample_rate)
    raise ValueError(f"不支持的插件格式：{fmt}")


def _parse_audio(payload: bytes, frames: int) -> np.ndarray:
    arr = np.frombuffer(payload, dtype=np.float32)
    if arr.size != frames * 2:
        raise ValueError("音频负载尺寸不符")
    return np.ascontiguousarray(arr.reshape(frames, 2))


def serve(reader, writer) -> int:
    instances: dict[int, object] = {}
    next_handle = 1
    while True:
        try:
            frame = _read_frame(reader)
        except Exception:
            return 1
        if frame is None:
            return 0
        msg, payload = frame
        cmd = str(msg.get("cmd") or "")
        handle = 0
        try:
            if cmd == "ping":
                _write_frame(writer, {"ok": True, "pid": os.getpid()})
            elif cmd == "load":
                inst = _load_instance(msg.get("plugin") or {}, int(msg.get("sample_rate") or 44100))
                handle = next_handle
                next_handle += 1
                instances[handle] = inst
                try:
                    latency = max(0, int(inst.latency_samples()))
                except Exception:
                    latency = 0
                _write_frame(writer, {
                    "ok": True, "handle": handle, "kind": getattr(inst, "kind", "effect"),
                    "params": inst.parameters(), "latency": latency,
                })
            elif cmd == "params":
                handle = int(msg.get("handle") or 0)
                inst = instances.get(handle)
                if inst is None:
                    raise KeyError("插件实例不存在")
                _write_frame(writer, {"ok": True, "params": inst.parameters()})
            elif cmd == "set_params":
                handle = int(msg.get("handle") or 0)
                inst = instances.get(handle)
                if inst is None:
                    raise KeyError("插件实例不存在")
                inst.set_parameters(msg.get("params") or {})
                _write_frame(writer, {"ok": True})
            elif cmd == "process_effect":
                handle = int(msg.get("handle") or 0)
                inst = instances.get(handle)
                if inst is None:
                    raise KeyError("插件实例不存在")
                frames = int(msg.get("frames") or 0)
                audio = _parse_audio(payload, frames)
                if getattr(inst, "kind", "effect") != "effect":
                    raise RuntimeError("该插件是乐器，不能作为插入效果使用")
                out = inst.process_effect(audio)
                out = np.ascontiguousarray(out, dtype=np.float32)
                _write_frame(writer, {"ok": True, "frames": int(len(out))}, out.tobytes())
            elif cmd == "render_instrument":
                handle = int(msg.get("handle") or 0)
                inst = instances.get(handle)
                if inst is None:
                    raise KeyError("插件实例不存在")
                frames = int(msg.get("frames") or 0)
                events = msg.get("events") or []
                if getattr(inst, "kind", "effect") != "instrument":
                    raise RuntimeError("该插件是效果器，不能作为乐器使用")
                out = inst.render_instrument(events, frames)
                out = np.ascontiguousarray(out, dtype=np.float32)
                _write_frame(writer, {"ok": True, "frames": int(len(out))}, out.tobytes())
            elif cmd == "close":
                handle = int(msg.get("handle") or 0)
                inst = instances.pop(handle, None)
                if inst is not None:
                    try:
                        inst.close()
                    except Exception:
                        pass
                _write_frame(writer, {"ok": True})
            elif cmd == "crash":
                os._exit(7)
            elif cmd == "shutdown":
                _write_frame(writer, {"ok": True})
                return 0
            else:
                raise ValueError(f"未知命令：{cmd}")
        except Exception as exc:  # noqa: BLE001
            _write_frame(writer, {"ok": False, "error": f"{type(exc).__name__}: {exc}"})
    return 0


def main() -> None:
    code = serve(sys.stdin.buffer, sys.stdout.buffer)
    raise SystemExit(code)


if __name__ == "__main__":
    main()
