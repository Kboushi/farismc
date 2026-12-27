#!/usr/bin/env python3
"""FarisMC 神经人声运行库辅助进程（Kokoro-82M ONNX，24kHz 单声道语音合成）。

随「神经人声增强包」安装到 ~/Library/Application Support/FarisMC/runtimes/neural/，
由 neural_voice 扩展通过子进程启动，协议为 stdin / stdout 上的 JSON 行：

    请求：{"text": "hello", "voice": "af_heart", "lang": "en-us", "speed": 1.0, "out": "/path/out.wav"}
    响应：{"ok": true, "samples": 18432, "sr": 24000}
          {"ok": false, "error": "..."}
    退出：{"cmd": "quit"}（或关闭 stdin）

首次就绪后输出 {"ok": true, "ready": true}。库代码的 stdout 被重定向到 stderr，
避免污染协议输出。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def _write_wav(path: Path, samples, sample_rate: int) -> None:
    import numpy as np

    arr = np.asarray(samples, dtype=np.float32).reshape(-1)
    pcm = np.clip(arr, -1.0, 1.0)
    pcm = (pcm * 32767.0).astype("<i2")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with wave.open(str(tmp), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm.tobytes())
    os.replace(tmp, path)


def _serve(kokoro, proto) -> int:
    import numpy as np

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError as exc:
            proto.write(json.dumps({"ok": False, "error": f"bad request: {exc}"}) + "\n")
            proto.flush()
            continue
        if not isinstance(req, dict):
            proto.write(json.dumps({"ok": False, "error": "bad request"}) + "\n")
            proto.flush()
            continue
        if req.get("cmd") == "quit":
            break
        try:
            text = str(req.get("text", "")).strip()
            if not text:
                raise ValueError("empty text")
            voice = str(req.get("voice", "af_heart"))
            lang = str(req.get("lang", "en-us"))
            try:
                speed = float(req.get("speed", 1.0))
            except (TypeError, ValueError):
                speed = 1.0
            speed = max(0.5, min(2.0, speed))
            out = Path(req["out"])
            samples, sr = kokoro.create(text, voice=voice, speed=speed, lang=lang)
            arr = np.asarray(samples, dtype=np.float32).reshape(-1)
            if arr.size == 0 or float(np.max(np.abs(arr))) < 1e-5:
                raise ValueError("empty audio")
            _write_wav(out, arr, int(sr))
            reply = {"ok": True, "samples": int(arr.size), "sr": int(sr)}
        except Exception as exc:  # noqa: BLE001
            reply = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        proto.write(json.dumps(reply) + "\n")
        proto.flush()
    return 0


def main(argv: list[str] | None = None) -> int:
    proto = sys.stdout
    sys.stdout = sys.stderr  # 库输出不能污染 JSON 协议
    parser = argparse.ArgumentParser(description="FarisMC neural voice runtime helper (Kokoro ONNX)")
    parser.add_argument("--model", default=str(ROOT / "model.onnx"))
    parser.add_argument("--voices", default=str(ROOT / "voices.bin"))
    parser.add_argument("--server", action="store_true", help="从 stdin 读取 JSON 行请求")
    args = parser.parse_args(argv)

    site = ROOT / "site-packages"
    if site.is_dir():
        sys.path.insert(0, str(site))
    try:
        from kokoro_onnx import Kokoro

        kokoro = Kokoro(args.model, args.voices)
    except Exception as exc:  # noqa: BLE001
        proto.write(json.dumps({"ok": False, "error": f"init: {type(exc).__name__}: {exc}"}) + "\n")
        proto.flush()
        return 1
    proto.write(json.dumps({"ok": True, "ready": True}) + "\n")
    proto.flush()
    if not args.server:
        return 0
    return _serve(kokoro, proto)


if __name__ == "__main__":
    raise SystemExit(main())
