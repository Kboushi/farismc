#!/usr/bin/env python3
"""构建可导入的人声扩展包（zip）：在 FarisMC 里通过「文件 → 导入人声扩展包…」导入。

用法（仓库根目录）：
    uv run python packaging/build_voice_pack.py              # 构建全部扩展包（neural + bundle）
    uv run python packaging/build_voice_pack.py neural       # 只构建神经人声增强包
    uv run python packaging/build_voice_pack.py bundle       # 只构建人声扩展合集包
    uv run python packaging/build_voice_pack.py --out-dir DIR

包内布局：
    manifest.json          元信息（id / name / version / description / requires）
    extensions/*.py        人声扩展（导入时安装到 ~/Library/Application Support/FarisMC/extensions）
    examples/*.fmc         示例工程（导入时安装到 ~/Library/Application Support/FarisMC/examples）
"""
from __future__ import annotations

import argparse
import json
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
ZIP_TIME = (2026, 1, 1, 0, 0, 0)

PACKS: dict[str, dict] = {
    "neural": {
        "file": "FarisMC-voice-pack-neural",
        "id": "neural-voice-pack",
        "name": "神经人声增强包",
        "description": "神经人声（Kokoro-82M + WORLD）：神经女声 / 神经男声 / 神经女声 + 合唱 Vocal 音色",
        "requires": ["kokoro", "torch", "pyworld", "transformers", "misaki", "spacy"],
        "extensions": ["neural_voice.py"],
        "examples": ["柠檬风味_原创钢琴曲_神经人声.fmc"],
    },
    "bundle": {
        "file": "FarisMC-voice-pack-bundle",
        "id": "voice-extensions-pack",
        "name": "人声扩展合集（系统人声 + 真人语音 + 神经人声）",
        "description": "全部外接人声音色：系统人声、真人语音调音演唱、神经人声（同名扩展优先于应用内置副本）",
        "requires": ["kokoro", "torch"],
        "extensions": ["macos_voice.py", "sing_voice.py", "neural_voice.py"],
        "examples": [
            "柠檬风味_原创钢琴曲_系统人声.fmc",
            "柠檬风味_原创钢琴曲_真人语音.fmc",
            "柠檬风味_原创钢琴曲_组合人声.fmc",
            "柠檬风味_原创钢琴曲_神经人声.fmc",
        ],
    },
}


def app_version() -> str:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    return match.group(1) if match else "0.0.0"


def _add(zf: zipfile.ZipFile, arcname: str, data: bytes) -> None:
    info = zipfile.ZipInfo(arcname, date_time=ZIP_TIME)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    zf.writestr(info, data)


def build_pack(key: str, out_dir: Path, version: str) -> Path:
    spec = PACKS[key]
    for name in spec["extensions"]:
        if not (ROOT / "extensions" / name).is_file():
            raise SystemExit(f"缺少扩展文件：extensions/{name}")
    for name in spec["examples"]:
        if not (ROOT / "examples" / name).is_file():
            raise SystemExit(f"缺少示例工程：examples/{name}")
    manifest = {
        "id": spec["id"],
        "name": spec["name"],
        "version": version,
        "description": spec["description"],
        "requires": spec["requires"],
    }
    out = out_dir / f"{spec['file']}-{version}.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w") as zf:
        _add(zf, "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"))
        for name in spec["extensions"]:
            _add(zf, f"extensions/{name}", (ROOT / "extensions" / name).read_bytes())
        for name in spec["examples"]:
            _add(zf, f"examples/{name}", (ROOT / "examples" / name).read_bytes())
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="构建 FarisMC 人声扩展包（zip）")
    parser.add_argument("packs", nargs="*", choices=[*PACKS, "all"], default=None,
                        help="要构建的扩展包：neural（神经人声）/ bundle（合集）/ all（默认全部）")
    parser.add_argument("--out-dir", default=str(DIST), help="输出目录（默认 dist/）")
    args = parser.parse_args()
    keys = list(PACKS) if not args.packs or "all" in args.packs else args.packs
    version = app_version()
    out_dir = Path(args.out_dir)
    for key in keys:
        path = build_pack(key, out_dir, version)
        print(f"已生成扩展包：{path}（{path.stat().st_size / 1024:.1f} KB）")


if __name__ == "__main__":
    main()
