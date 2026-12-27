#!/usr/bin/env python3
"""构建「神经人声增强包（含运行库）」zip：自带 ONNX 版 Kokoro 轻量运行时，普通用户一键安装。

用法（仓库根目录）：
    uv run python packaging/build_neural_runtime.py
    uv run python packaging/build_neural_runtime.py --out-dir DIR

产物（固定文件名，应用内「文件 → 下载神经人声运行库…」按此名从最新 Release 下载）：
    dist/FarisMC-voice-pack-neural-runtime.zip

包内布局（与 build_voice_pack.py 的扩展包格式一致，另加 runtime/）：
    manifest.json
    extensions/neural_voice.py            神经人声扩展（进程内无 kokoro 时改用运行库子进程）
    examples/柠檬风味_原创钢琴曲_神经人声.fmc
    runtime/neural/
        python/                           Python 3.12 独立运行时（可搬迁）
        site-packages/                    onnxruntime + kokoro-onnx + phonemizer + espeakng
        model.onnx                        Kokoro-82M ONNX 量化模型（92MB）
        voices.bin                        af_heart / am_michael 两个音色（约 1MB）
        kokoro_helper.py                  子进程辅助脚本（JSON 行协议）
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
BUILD = ROOT / "build" / "neural_runtime"
STAGE = BUILD / "stage"
ZIP_TIME = (2026, 1, 1, 0, 0, 0)
PACK_NAME = "FarisMC-voice-pack-neural-runtime.zip"
RUNTIME_NAME = "neural"
HELPER_SOURCE = ROOT / "packaging" / "neural_runtime" / "kokoro_helper.py"

ONNXRUNTIME_VERSION = "1.32.0"
KOKORO_ONNX_VERSION = "0.7.0"

MODEL_URLS = (
    "https://hf-mirror.com/onnx-community/Kokoro-82M-v1.0-ONNX/resolve/main/onnx/model_quantized.onnx",
    "https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX/resolve/main/onnx/model_quantized.onnx",
)
MODEL_SHA256 = "fbae9257e1e05ffc727e951ef9b9c98418e6d79f1c9b6b13bd59f5c9028a1478"
VOICE_FILES = {
    "af_heart": (
        "https://hf-mirror.com/onnx-community/Kokoro-82M-v1.0-ONNX/resolve/main/voices/af_heart.bin",
        "https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX/resolve/main/voices/af_heart.bin",
        "d583ccff3cdca2f7fae535cb998ac07e9fcb90f09737b9a41fa2734ec44a8f0b",
    ),
    "am_michael": (
        "https://hf-mirror.com/onnx-community/Kokoro-82M-v1.0-ONNX/resolve/main/voices/am_michael.bin",
        "https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX/resolve/main/voices/am_michael.bin",
        "1d1f21dd8da39c30705cd4c75d039d265e9bc4a2a93ed09bc9e1b1225eb95ba1",
    ),
}
VOICE_SHAPE = (510, 1, 256)


def app_version() -> str:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    return match.group(1) if match else "0.0.0"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(urls: tuple[str, ...], dest: Path, expected_sha256: str) -> Path:
    if dest.is_file() and sha256_file(dest) == expected_sha256:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    errors: list[str] = []
    for url in urls:
        try:
            print(f"  下载 {url}")
            request = urllib.request.Request(url, headers={"User-Agent": "FarisMC-build"})
            with urllib.request.urlopen(request, timeout=60) as resp, open(tmp, "wb") as out:
                total = int(resp.headers.get("Content-Length") or 0)
                received = 0
                last = -1
                while True:
                    chunk = resp.read(1024 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
                    received += len(chunk)
                    pct = int(received * 100 / total) if total else 0
                    if pct != last and pct % 10 == 0:
                        print(f"    {received / 1048576:.1f} MB ({pct}%)")
                        last = pct
            got = sha256_file(tmp)
            if got != expected_sha256:
                errors.append(f"{url}: sha256 不匹配（{got}）")
                continue
            os.replace(tmp, dest)
            return dest
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{url}: {exc}")
    tmp.unlink(missing_ok=True)
    raise SystemExit("下载失败：\n  " + "\n  ".join(errors))


def find_python312() -> Path:
    env = os.environ.get("FARISMC_RUNTIME_PYTHON", "").strip()
    candidates: list[Path] = []
    if env:
        candidates.append(Path(env))
    try:
        proc = subprocess.run(["uv", "python", "find", "3.12"], capture_output=True, text=True, check=False)
        for line in proc.stdout.splitlines():
            if line.strip():
                candidates.append(Path(line.strip()))
    except OSError:
        pass
    for base in sorted((Path.home() / ".local" / "share" / "uv" / "python").glob("cpython-3.12*")):
        candidates.append(base / "bin" / "python3.12")
    for exe in candidates:
        if exe.is_file():
            return exe.resolve()
    raise SystemExit("找不到 Python 3.12（可用 uv python install 3.12 安装，或设置 FARISMC_RUNTIME_PYTHON）")


def copy_python_runtime(src_root: Path, dest: Path) -> None:
    """复制可搬迁的独立 Python：只复制常规文件（跳过符号链接），保留可执行权限。"""
    for path in sorted(src_root.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        rel = path.relative_to(src_root)
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        mode = stat.S_IMODE(path.stat().st_mode)
        os.chmod(target, 0o755 if mode & 0o111 else 0o644)


def install_site_packages(python312: Path, target: Path) -> None:
    if target.is_dir():
        shutil.rmtree(target)
    target.mkdir(parents=True, exist_ok=True)
    cmd = [
        "uv", "pip", "install",
        "--python", str(python312),
        "--target", str(target),
        f"onnxruntime=={ONNXRUNTIME_VERSION}",
        f"kokoro-onnx=={KOKORO_ONNX_VERSION}",
    ]
    print("  安装运行库依赖：", " ".join(cmd[2:]))
    subprocess.run(cmd, check=True)
    for junk in ("test", "tests", "docs", "bin", ".lock"):
        path = target / junk
        if path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()
    for path in sorted(target.rglob("*"), reverse=True):
        if path.is_dir() and path.name in ("tests", "__pycache__"):
            shutil.rmtree(path, ignore_errors=True)
        elif path.is_file() and path.suffix in (".pyc", ".pyo"):
            path.unlink(missing_ok=True)


def build_voices(cache_dir: Path, dest: Path) -> None:
    import numpy as np

    arrays = {}
    for name, (mirror, official, sha) in VOICE_FILES.items():
        raw = download((mirror, official), cache_dir / f"{name}.bin", sha)
        data = np.fromfile(raw, dtype=np.float32)
        expect = int(np.prod(VOICE_SHAPE))
        if data.size != expect:
            raise SystemExit(f"音色文件 {name}.bin 大小异常：{data.size} != {expect}")
        arrays[name] = data.reshape(VOICE_SHAPE)
    with open(dest, "wb") as fh:
        np.savez(fh, **arrays)


def _add_file(zf: zipfile.ZipFile, arcname: str, src: Path) -> None:
    info = zipfile.ZipInfo(arcname, date_time=ZIP_TIME)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = 3
    executable = bool(stat.S_IMODE(src.stat().st_mode) & 0o111)
    info.external_attr = (0o755 if executable else 0o644) << 16
    info.file_size = src.stat().st_size
    with open(src, "rb") as fh, zf.open(info, "w") as out:
        shutil.copyfileobj(fh, out, 1024 * 1024)


def _add_bytes(zf: zipfile.ZipFile, arcname: str, data: bytes) -> None:
    info = zipfile.ZipInfo(arcname, date_time=ZIP_TIME)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = 3
    info.external_attr = 0o644 << 16
    zf.writestr(info, data)


def stage_runtime(python312: Path) -> Path:
    runtime = STAGE / "runtime" / RUNTIME_NAME
    cache_dir = BUILD / "cache"
    print("==> 准备运行库目录")
    if STAGE.exists():
        shutil.rmtree(STAGE)
    runtime.mkdir(parents=True)
    print("  Python 3.12：", python312.parent.parent)
    copy_python_runtime(python312.parent.parent, runtime / "python")
    install_site_packages(python312, runtime / "site-packages")
    download(MODEL_URLS, cache_dir / "model_quantized.onnx", MODEL_SHA256)
    shutil.copyfile(cache_dir / "model_quantized.onnx", runtime / "model.onnx")
    build_voices(cache_dir, runtime / "voices.bin")
    shutil.copyfile(HELPER_SOURCE, runtime / "kokoro_helper.py")
    os.chmod(runtime / "kokoro_helper.py", 0o644)
    return runtime


def build_pack(out_dir: Path) -> Path:
    python312 = find_python312()
    stage_runtime(python312)
    version = app_version()
    manifest = {
        "id": "neural-voice-runtime-pack",
        "name": "神经人声增强包（含运行库）",
        "version": version,
        "description": "神经人声（Kokoro-82M ONNX + WORLD）：神经女声 / 神经男声 / 神经女声 + 合唱，自带轻量运行库，无需安装 Python 或 PyTorch",
        "requires": [],
    }
    out = out_dir / PACK_NAME
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".part")
    count = 0
    print("==> 打包：", out)
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        _add_bytes(zf, "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"))
        _add_file(zf, "extensions/neural_voice.py", ROOT / "extensions" / "neural_voice.py")
        _add_file(zf, "examples/柠檬风味_原创钢琴曲_神经人声.fmc",
                  ROOT / "examples" / "柠檬风味_原创钢琴曲_神经人声.fmc")
        count += 3
        for path in sorted(STAGE.rglob("*")):
            if not path.is_file():
                continue
            arc = path.relative_to(STAGE).as_posix()
            _add_file(zf, arc, path)
            count += 1
    os.replace(tmp, out)
    print(f"已生成扩展包：{out}（{out.stat().st_size / 1048576:.1f} MB，{count} 个文件）")
    print(f"SHA-256：{sha256_file(out)}")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="构建 FarisMC 神经人声增强包（含 ONNX 运行库）")
    parser.add_argument("--out-dir", default=str(DIST), help="输出目录（默认 dist/）")
    args = parser.parse_args()
    build_pack(Path(args.out_dir))


if __name__ == "__main__":
    main()
