#!/usr/bin/env python3
"""Generate the example extension packs: original WAV samples, demo projects and .fmcpkg archives.

Usage (repository root):
    uv run python packaging/build_extension_examples.py
"""
from __future__ import annotations

import json
import math
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import numpy as np  # noqa: E402

from farismc import audio_io  # noqa: E402
from farismc.model import Note, Project, Track  # noqa: E402

EXAMPLES_DIR = ROOT / "examples" / "extension-packs"
PACKS_DIR = EXAMPLES_DIR / "packs"
SR = 44100
ROOT_NOTE = 60
ROOT_FREQ = 440.0 * 2.0 ** ((ROOT_NOTE - 69) / 12.0)
ZIP_TIME = (2026, 1, 1, 0, 0, 0)


def _normalize(x: np.ndarray, peak: float = 0.85) -> np.ndarray:
    m = float(np.max(np.abs(x))) if x.size else 0.0
    return x * (peak / m) if m > 0 else x


def _kalimba_sample() -> np.ndarray:
    duration = 1.8
    n = int(duration * SR)
    t = np.arange(n, dtype=np.float64) / SR
    partials = [
        (1.0, 1.00, 0.65),
        (2.0, 0.36, 0.42),
        (3.0, 0.16, 0.28),
        (4.0, 0.07, 0.17),
        (5.43, 0.11, 0.10),
        (6.20, 0.06, 0.075),
        (8.10, 0.035, 0.045),
    ]
    wave = np.zeros(n, dtype=np.float64)
    for ratio, amp, tau in partials:
        wave += amp * np.sin(2.0 * np.pi * ROOT_FREQ * ratio * t) * np.exp(-t / tau)
    rng = np.random.default_rng(20260101)
    click = np.sin(2.0 * np.pi * 1450.0 * t) * np.exp(-t / 0.006) * 0.16
    pluck = rng.standard_normal(n)
    pluck = np.diff(pluck, prepend=0.0) * np.exp(-t / 0.0035) * 0.10
    attack = 1.0 - np.exp(-t / 0.0018)
    wave = (wave + click + pluck) * attack
    fade = min(n, int(0.10 * SR))
    wave[-fade:] *= np.linspace(1.0, 0.0, fade) ** 2
    return _normalize(wave, 0.88).astype(np.float32)


VOWEL_FORMANTS: dict[str, list[tuple[float, float, float]]] = {
    "a": [(800.0, 80.0, 1.0), (1200.0, 90.0, 0.60), (2500.0, 130.0, 0.30), (3500.0, 150.0, 0.15)],
    "e": [(500.0, 70.0, 1.0), (1800.0, 100.0, 0.55), (2500.0, 130.0, 0.30), (3500.0, 150.0, 0.12)],
    "i": [(300.0, 60.0, 1.0), (2300.0, 110.0, 0.55), (3000.0, 140.0, 0.35), (3700.0, 160.0, 0.15)],
    "o": [(500.0, 70.0, 1.0), (900.0, 80.0, 0.65), (2400.0, 130.0, 0.25), (3300.0, 150.0, 0.10)],
    "u": [(320.0, 60.0, 1.0), (800.0, 80.0, 0.60), (2300.0, 130.0, 0.20), (3200.0, 150.0, 0.08)],
}


def _vowel_sample(vowel: str) -> np.ndarray:
    duration = 0.5
    n = int(duration * SR)
    t = np.arange(n, dtype=np.float64) / SR
    formants = VOWEL_FORMANTS[vowel]
    wave = np.zeros(n, dtype=np.float64)
    for k in range(1, 70):
        freq = k * ROOT_FREQ
        if freq > SR * 0.45:
            break
        amp = 0.04 / math.sqrt(k)
        for center, bw, gain in formants:
            amp += gain / (1.0 + ((freq - center) / (bw * 0.5)) ** 2) / math.sqrt(k)
        phase = 2.0 * np.pi * freq * t + (0.7 * k if k % 2 else 0.0)
        wave += amp * np.sin(phase)
    attack = np.clip(t / 0.02, 0.0, 1.0)
    release = np.clip((duration - t) / 0.08, 0.0, 1.0)
    wave *= np.minimum(attack, release) ** 0.7
    return _normalize(wave, 0.82).astype(np.float32)


def _write_kalimba() -> None:
    pack_dir = EXAMPLES_DIR / "kalimba"
    audio_io.write_wav(pack_dir / "samples" / "kalimba.wav", _kalimba_sample(), sample_rate=SR, bit_depth=16)
    melody = [
        (60, 0.5, 96), (64, 0.5, 92), (67, 0.5, 100), (72, 1.0, 110), (67, 0.5, 94), (64, 0.5, 90), (62, 0.5, 92),
        (64, 0.5, 94), (67, 0.5, 100), (69, 1.0, 108), (67, 0.5, 96), (64, 0.5, 92), (60, 0.5, 90), (62, 0.5, 94),
        (60, 0.5, 92), (65, 0.5, 96), (69, 0.5, 102), (72, 1.0, 112), (69, 0.5, 98), (65, 0.5, 92), (67, 0.5, 96),
        (64, 0.5, 94), (67, 0.5, 98), (62, 1.0, 96), (60, 2.0, 104),
    ]
    track = Track(
        id="kalimba",
        name="Kalimba",
        kind="melody",
        instrument="example-kalimba",
        volume=0.8,
        effect="reverb",
        effect_mix=0.35,
        notes=[Note(pitch=p, start=start, length=length, velocity=vel)
               for p, start, length, vel in _sequence(melody)],
    )
    project = Project(title="Example Kalimba Melody", bpm=100.0, bars=4, tracks=[track])
    project.save(pack_dir / "examples" / "Example Kalimba Melody.fmc")


def _write_sample_voice() -> None:
    pack_dir = EXAMPLES_DIR / "sample-voice"
    for vowel in "aeiou":
        audio_io.write_wav(pack_dir / "samples" / f"{vowel}.wav", _vowel_sample(vowel), sample_rate=SR, bit_depth=16)
    melody = [
        (60, 1.0, "a", 96), (64, 1.0, "e", 98), (67, 1.0, "i", 102), (67, 1.0, "o", 100),
        (69, 1.0, "u", 104), (67, 1.0, "a", 98), (64, 2.0, "o", 100),
        (65, 1.0, "e", 96), (69, 1.0, "i", 102), (67, 1.0, "u", 100), (64, 1.0, "a", 96),
        (62, 1.0, "e", 94), (64, 1.0, "o", 98), (60, 2.0, "u", 102),
    ]
    start = 0.0
    notes: list[Note] = []
    for pitch, length, lyric, vel in melody:
        notes.append(Note(pitch=pitch, start=start, length=length, velocity=vel, lyric=lyric))
        start += length
    track = Track(
        id="voice",
        name="Sample Voice",
        kind="melody",
        instrument="example-sample-voice-voice",
        volume=0.8,
        effect="reverb",
        effect_mix=0.25,
        notes=notes,
    )
    project = Project(title="Example Sample Voice", bpm=92.0, bars=4, tracks=[track])
    project.save(pack_dir / "examples" / "Example Sample Voice.fmc")


def _sequence(items: list[tuple[int, float, int]]) -> list[tuple[int, float, float, int]]:
    start = 0.0
    result: list[tuple[int, float, float, int]] = []
    for pitch, length, vel in items:
        result.append((pitch, start, length, vel))
        start += length
    return result


def _pack_zip(name: str, source_dir: Path) -> Path:
    PACKS_DIR.mkdir(parents=True, exist_ok=True)
    dest = PACKS_DIR / name
    files: list[tuple[str, Path]] = [("pack.json", source_dir / "pack.json")]
    for folder in ("samples", "examples"):
        base = source_dir / folder
        for path in sorted(base.rglob("*")):
            if path.is_file():
                files.append((path.relative_to(source_dir).as_posix(), path))
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for arcname, path in files:
            info = zipfile.ZipInfo(arcname, date_time=ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, path.read_bytes())
    return dest


def main() -> None:
    _write_kalimba()
    _write_sample_voice()
    out = [
        _pack_zip("example-kalimba.fmcpkg", EXAMPLES_DIR / "kalimba"),
        _pack_zip("example-sample-voice.fmcpkg", EXAMPLES_DIR / "sample-voice"),
    ]
    for path in out:
        print(f"built {path.relative_to(ROOT)} ({path.stat().st_size} bytes)")
    kalimba_wav = EXAMPLES_DIR / "kalimba" / "samples" / "kalimba.wav"
    voice_wav = EXAMPLES_DIR / "sample-voice" / "samples" / "a.wav"
    for wav in (kalimba_wav, voice_wav):
        print(f"wrote {wav.relative_to(ROOT)} ({wav.stat().st_size} bytes)")
    print(json.dumps({"packs": [p.name for p in out]}))


if __name__ == "__main__":
    main()
