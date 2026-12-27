# FarisMC

**English** | [简体中文](README.zh.md) | [العربية](README.ar.md) | [Deutsch](README.de.md) | [Français](README.fr.md) | [Español](README.es.md)

<img src="https://raw.githubusercontent.com/Kboushi/farismc/main/src/farismc/assets/icon.png" width="120" alt="FarisMC icon">

FarisMC is a local desktop music-making app for macOS, built with Python, PySide6 and NumPy. It runs natively on Apple Silicon Macs and includes a complete interface in six languages: 简体中文, English, العربية (right-to-left), Deutsch, Français and Español. On first launch you choose the interface language (your macOS language is preselected); you can switch it at any time from **View → Language**, and the app remembers your choice.

## Screenshots

![FarisMC main window: tracks, piano roll, lyrics, velocity lane and instrument inspector](docs/images/main-window.png)

![Arrangement view: clips, sections and markers across a 24-bar song](docs/images/arrangement-view.png)

![Mixer: channel strips, bus, reverb and delay returns, master limiter and meters](docs/images/mixer-view.png)

## Documentation

- **Online manual** (default English, switch language in the top bar): <https://kboushi.github.io/farismc/>
  - [简体中文](https://kboushi.github.io/farismc/zh/) · [العربية](https://kboushi.github.io/farismc/ar/) · [Deutsch](https://kboushi.github.io/farismc/de/) · [Français](https://kboushi.github.io/farismc/fr/) · [Español](https://kboushi.github.io/farismc/es/)
- **Downloads:** <https://github.com/Kboushi/farismc/releases>

## Download and install

Download the latest release: [FarisMC releases](https://github.com/Kboushi/farismc/releases/latest).

1. Open `FarisMC-<version>-arm64.dmg`. The installation window is in English: drag **FarisMC** onto the **Applications** folder, then eject the disk image.
2. Launch FarisMC from Launchpad or Applications.
3. On first launch, pick your interface language from the list (your macOS language is preselected). You can change it later in **View → Language**.

If macOS shows a warning such as **“Apple could not verify ‘FarisMC’ is free of malware…”**, click **Done** (do not click **Move to Trash**). This happens because the app is ad-hoc signed and not notarized by Apple, not because malware was detected. With FarisMC in Applications, run the following command in Terminal to remove the quarantine flag, then open the app again:

```bash
xattr -dr com.apple.quarantine /Applications/FarisMC.app
```

Requires a Mac with Apple Silicon (M1/M2/M3/M4, arm64) and macOS 13 or later.

## Run from source

```bash
uv sync
uv run farismc                                # open an empty project
uv run farismc path/to/project.fmc            # open a project on startup
uv run farismc path/to/song.mid               # open a MIDI file (same as File → Import MIDI…)
FARISMC_LANGUAGE=de uv run farismc            # temporary UI language: zh / en / ar / de / fr / es
```

`uv` automatically uses Python 3.15 as specified in `.python-version`.

## Build the DMG

```bash
zsh packaging/build_dmg.sh
```

The script uses PyInstaller to build a standalone `dist/FarisMC.app` (bundling Python, PySide6, NumPy, PortAudio, the choir samples, pyworld, the three voice extensions and the example projects), then uses `hdiutil` to create `dist/FarisMC-<version>-<arch>.dmg` with a drag-to-Applications installation window. Hand the DMG to others — drag to Applications and you are done: the system-voice and real-voice vocal instruments and the examples in **File → Example Projects** work out of the box.

## Features

- **Melody tracks:** piano-roll editing with 34 instruments (Electric Piano, Synth Lead, Bass, Warm Pad, Pluck, Bell, Organ, Distortion Lead, Vocal, Male Vocal, Violin, Cello, Strings, Harp, Flute, Clarinet, Saxophone, Trumpet, French Horn, Tuba, Acoustic Piano, Harpsichord, Marimba, Xylophone, Glockenspiel, Tubular Bells and more).
- **Vocals and lyrics:** the Vocal instrument sings English syllable lyrics with built-in human choir vowel samples (ah/eh/ee/oh/oo) and legato phrasing (35 ms crossfades between syllables); the Male Vocal instrument is a formant-synthesised male voice suited to rap. Both accept English syllables and Japanese kana (one kana per note, e.g. き み を お も う); lyrics appear on the notes in the piano roll.
- **Lyric editor:** gradient lyric panel under the editor showing previous / current / next lines while playing; backing vocals in parentheses such as `(ooh)` or `(ah)`; compound vocals when several notes or tracks sing in the same bar; per-bar translations; a per-bar lyrics table with syllable counts, per-bar audition and Enhanced LRC import / export.
- **Synced lyrics (LRC):** `src/farismc/lrc.py` generates standard LRC / Enhanced LRC (line timestamps, word timestamps, bilingual translation lines, `[ti:] [ar:] [length:] [offset:]` tags); the lyric editor imports and exports `.lrc` (UTF-8 / GB18030).
- **Drum tracks:** step-sequencer drum machine with right-click “Copy Bar N To…”.
- **Per-track effects:** None / Delay / Reverb, plus volume, pan, mute and solo.
- **Mixer (v0.5):** one channel strip per track (EQ / COMP toggles, M / S, pan, vertical fader with dB readout, effect selector) and a master strip with limiter.
- **Three-band EQ:** low shelf (40–500 Hz), mid peak (200–8000 Hz, Q 0.3–4.0), high shelf (2–12 kHz), ±18 dB, independently switchable.
- **Compressor:** threshold −48–0 dB, ratio 1–20:1, attack 1–200 ms, release 20–1000 ms, makeup gain 0–24 dB, 6 dB soft knee.
- **Master limiter:** on by default; smoothly limits peaks above −1.9 dBFS so the output stays below 0 dBFS.
- **Buses and returns (v0.6):** up to 8 bus tracks with their own volume, pan, EQ, compressor and effect; two return tracks (Reverb / Delay) fed by per-track sends (Pre / Post, −∞–0 dB); per-track effect mix.
- **Sidechain compression (v0.6):** choose a sidechain source track and a sidechain high-pass filter (off or 80–300 Hz); the source only drives detection and never enters the output.
- **Mix presets (v0.6):** five EQ presets and five compressor presets (Flat / Vocal / Drums / Bass / Piano).
- **Automation curves (v0.6):** automate volume, pan, EQ gains, compressor threshold, effect mix and master volume over time with linear or hold interpolation and grid snapping; exported WAV follows the automation.
- **Clips (v0.7):** tracks are organised into named, coloured clips on a bar grid; clips can be dragged to any bar, trimmed from either edge, duplicated, deleted, looped (repeat a short pattern to fill the clip), renamed and recoloured.
- **Arrangement view (v0.7):** song-wide timeline (tracks × bars) showing every clip, section marker, loop region and the playhead; drag clips to move (Alt-drag to duplicate), drag edges to trim, double-click a clip to jump into the piano roll at that point, click empty space to seek, drag on the bar ruler to select a bar range, zoom with ⌘= / ⌘- and auto-follow the playhead.
- **Sections and markers (v0.7):** add verse / chorus / bridge / interlude / outro / custom markers on any bar, shown across the top of the arrangement view; set the loop region to a section in one click.
- **Tempo and time-signature map (v0.7):** up to 8 tempo nodes (40–240 BPM) and time-signature changes (4/4, 3/4, 2/4, 5/4, 6/4); beat → seconds uses piecewise integration so playback, playhead, loop, WAV export and MIDI export all follow the map; older projects without a map behave exactly like a fixed BPM.
- **Structure operations (v0.7):** select bars on the ruler to copy / paste / insert / delete / move across all tracks, and double / halve the whole song structure — all undoable.
- **Markers window (v0.7):** a list of all sections to jump to, rename, reorder, set as loop or delete; MIDI export includes Marker meta events.
- **Channel meters (v0.6):** vertical peak + RMS meters on every channel, bus, return and master strip, with 3-second clip hold and a one-click mix reset (↺).
- **Recording (R):** plays and records virtual-keyboard notes into the current melody track (creates a “Recording N” track when a drum track is selected), with optional 1/16 quantization.
- **Multi-select and clipboard:** Shift+click, Shift+drag marquee, ⌘A / ⌘C / ⌘X / ⌘V / ⌘D, batch drag and delete.
- **Velocity editing:** velocity lane (show / hide), numeric velocity and common presets.
- **Track management:** add, duplicate, move up / down, rename, delete (up to 16 tracks).
- **MIDI:** export (SMF Type 1, one channel per track, drums on channel 10, 480 PPQ) and import (`.mid` as tracks, or drag a `.mid` onto the app icon); external MIDI keyboard input via CoreMIDI with hot-plug refresh.
- **Audio tracks and recording (v0.8):** add an audio track, choose the input device, channels and 44.1 / 48 kHz sample rate, record during playback with input monitoring and a level meter, and get a waveform clip on the timeline; macOS microphone permission is requested on first use with an explanation.
- **Audio import and editing (v0.8):** import WAV / AIFF (FLAC / MP3 with optional soundfile); waveform clips can be moved, trimmed from either edge, split, duplicated, muted, faded, gained in dB, zoomed and snapped; per-clip WSOLA time stretch (0.5×–2.0×) and pitch shift (±12 semitones) work independently or follow the project BPM.
- **Export, stems and mastering (v0.8):** export WAV at 16 / 24-bit PCM or 32-bit float and 44.1 / 48 / 96 kHz, whole song / loop / selection, with pre-export peak, true-peak and LUFS analysis; stems export writes one WAV per track plus the master mix into a project-named folder; MP3 export uses an external ffmpeg / lame when installed; the mastering chain adds master EQ, bus compressor, a brickwall limiter (ceiling −6 to −0.1 dBFS) and loudness targets (−14 / −16 / −23 LUFS), and exported true peak is always ≤ 0 dBTP.
- **Audio project files (v0.8):** `.fmc` references external audio by relative path and offers to relocate missing files when opening; autosave never copies audio; **File → Collect Files and Save As…** packages the project and its audio into one folder.
- **MIDI performance controllers (v0.9):** note-level pitch bend (±2 semitones, editable curve points), modulation (CC1), channel CCs and aftertouch; the piano roll adds bend and modulation controller lanes for drawing curves; external MIDI keyboard bend / modulation is recorded into takes; all controllers are applied in playback and export.
- **Rhythm and quantize tools (v0.9):** Swing (50–75% on 8th or 16th notes), groove templates (extract from notes or built in), quantize strength 0–100% and humanize (random timing / velocity / length offsets); apply to selected bars or the whole track, always undoable.
- **Arpeggiator (v0.9):** per-track Up / Down / UpDown / Random / As Played arpeggiator with 1/8–1/32 steps, gate and octave range; held chords expand automatically and take effect immediately in playback and export.
- **Chords and scales (v0.9):** scale lock (major, minor, pentatonic, harmonic minor, dorian, mixolydian, blues) greys out non-scale keys in the piano roll; the chord editor stores per-bar chord markers, offers common chord presets and fills a chord in one click; MIDI / audio export is never forced to follow the scale.
- **Instrument inspector and sampler (v0.9):** select a melody track to adjust its synth macros (Attack / Decay / Sustain / Release, Cutoff, Resonance, Detune, Mix) in the inspector, applied to rendering and saved with the project; the Sampler instrument loads WAV / AIFF samples mapped across a pitch range with root note, loop points and a relative path saved in the project (a missing sample keeps only that track silent).
- **Projects:** open / save `.fmc`, import project (merge tracks), recent files (8), autosave and crash recovery.
- **Appearance:** light / dark / follow-system theme; UI strings, tooltips, dialogs, menus and drum names translated into six languages (简体中文, English, العربية, Deutsch, Français, Español); Arabic switches to right-to-left layout.
- **Icons:** Lucide line icons (ISC) rendered at runtime to match the theme foreground colour.
- **Example projects:** `examples/柠檬风味_原创钢琴曲.fmc` — a complete 24-bar arrangement with English male-vocal verse, Japanese rap section, backing vocals, Chinese per-bar translations, a bilingual `.lrc` file and a lyrics / translation document; several voice variants sit alongside it. In the DMG they are built into the app — open them from **File → Example Projects**.
- **Extensions:** voice / instrument extensions live in `~/Library/Application Support/FarisMC/extensions/`, and the app's bundled `assets/extensions/` folder is loaded automatically as well (user copies take precedence). The repository's `extensions/` folder contains the three bundled extensions: `macos_voice.py` (macOS `say`), `sing_voice.py` (real voice + WORLD pitch tuning) and `neural_voice.py` (Kokoro-82M neural voice + WORLD). See [`extensions/README.md`](extensions/README.md).

## Keyboard shortcuts

| Shortcut | Action |
| --- | --- |
| Space | Play / Pause |
| R | Start / stop recording |
| Return | Go to start |
| ⌘N / ⌘O / ⌘S / ⇧⌘S | New / Open / Save / Save As |
| ⌘E | Export audio (WAV / MP3 / stems) |
| ⇧⌘I | Import project (merge tracks) |
| ⌘Z / ⇧⌘Z | Undo / Redo |
| Delete / Backspace | Delete selected notes / drum hits |
| ⌘A / ⌘C / ⌘V / ⌘X / ⌘D | Select all / Copy / Paste / Cut / Duplicate |
| L / M | Loop / Metronome |
| ⌘= / ⌘− | Zoom timeline in / out |
| A W S E D F T G Y H U J K | Virtual piano (C to high C) |
| Z / X | Virtual piano octave down / up |
| Esc | Cancel the current drag / selection |

## Projects, MIDI and extensions

- **Import project:** File → Import Project (Merge Tracks)… (⇧⌘I) merges another `.fmc` project into the current one; an empty current project adopts it entirely.
- **MIDI export:** File → Export MIDI… writes SMF Type 1, 480 PPQ, with tempo, time signature, track names and GM programs; one channel per track and drums on GM channel 10.
- **MIDI import:** File → Import MIDI… (or pick a `.mid` in the Open dialog, or pass a `.mid` path on the command line). Melody notes map to built-in instruments by GM program, the drum channel maps to 24 drum lanes, and out-of-range or unknown notes are skipped with a count. An empty project adopts the file; otherwise tracks are appended (undoable).
- **External MIDI keyboard:** macOS CoreMIDI with no driver needed. Enable it in **MIDI Input → Enable External MIDI Input**; the switch is remembered.
- **Extensions:** the DMG already bundles `macos_voice.py` and `sing_voice.py`, so the System Voice and Real Voice vocal instruments work right after installation with no extra steps; `neural_voice.py` is bundled too and works once the lightweight runtime is installed in one click via **File → Download Neural Voice Runtime…** (about 121 MB; the same zip can also be imported manually via File → Import Voice Pack…); in a source checkout with `kokoro` (PyTorch) installed it uses the in-process model instead. To add or override extensions yourself, `mkdir -p "$HOME/Library/Application Support/FarisMC/extensions"` and copy files from `extensions/` there, then restart FarisMC (user copies take precedence over bundled ones; setting `FARISMC_EXTENSIONS_DIR` scans only that directory). Extension instruments appear at the end of the instrument lists. A failed extension is logged and never breaks the app; tracks using an extension instrument fall back to Electric Piano You can also import a voice pack `.zip` directly via **File → Import Voice Pack…** (installs into the user extensions folder and reloads immediately, no restart; same-name extensions override bundled copies); `uv run python packaging/build_voice_pack.py` builds shareable packs for the three extensions (`dist/FarisMC-voice-pack-neural-<version>.zip` and `dist/FarisMC-voice-pack-bundle-<version>.zip`), and `uv run python packaging/build_neural_runtime.py` builds `dist/FarisMC-voice-pack-neural-runtime.zip` — the self-contained runtime pack with a relocatable Python 3.12 + ONNX Kokoro model (~121 MB) that installs into `~/Library/Application Support/FarisMC/runtimes/neural/`. if the extension is removed. See [`extensions/README.md`](extensions/README.md).

## Project layout

```text
src/farismc/__init__.py   Entry point (first-run language choice, startup)
src/farismc/i18n.py       UI translations for six languages
src/farismc/ui/           Main window, editors, mixer, arrangement, audio dialogs
src/farismc/audio_io.py   WAV / AIFF / FLAC / MP3 decode, WAV writer, resampling
src/farismc/stretch.py    WSOLA time stretch and pitch shifting
src/farismc/loudness.py   Peak / true-peak / LUFS analysis (BS.1770)
src/farismc/mastering.py  Brickwall limiter
src/farismc/assets/       Icons, choir samples and Lucide icon set
packaging/                DMG build scripts and installation notes
extensions/               Bundled voice extensions (built into the DMG)
examples/                 Example project, lyrics and audio exports
docs/                     Online manual source (GitHub Pages)
```

## Licenses

- **FarisMC** — Apache License 2.0.
- **Lucide icons** (v0.544.0, ISC) — SVG files in `src/farismc/assets/icons/`, see [`src/farismc/assets/icons/LICENSE.txt`](src/farismc/assets/icons/LICENSE.txt).
- **Choir samples** (CC BY 4.0) — `src/farismc/assets/choir/` contains human choir vowel samples from AgentSound **vocalset-choir**, derived from the VocalSet dataset:

  > Choir samples derived from VocalSet (Wilkins, Seetharaman, Wahl, Pardo 2018), CC BY 4.0, https://doi.org/10.5281/zenodo.1442513

  CC BY 4.0 allows commercial use, but the attribution above must be kept in public releases (including music exported with this software). FarisMC trimmed, mono-mixed and loudness-aligned the samples; see [`src/farismc/assets/choir/ATTRIBUTION.txt`](src/farismc/assets/choir/ATTRIBUTION.txt).
- **WORLD vocoder** (via [pyworld](https://github.com/JeremyCCHsu/Python-Wrapper-for-World-Vocoder), MIT; WORLD itself is modified BSD by the HTS Working Group) — pitch tuning for the real-voice and neural-voice extensions.
- **Kokoro-82M** ([hexgrad/Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M), Apache-2.0) — speech model for the neural voice extension; the optional neural voice runtime pack bundles the quantized ONNX export (`onnx-community/Kokoro-82M-v1.0-ONNX`) with ONNX Runtime (MIT), kokoro-onnx (MIT), phonemizer and espeak-ng (GPL-3.0), while the in-process source path downloads the weights on first use.
- **macOS `say` voices** — the real-voice extension calls the system speech synthesiser (no voice data is bundled); exported audio is subject to Apple's licence terms for system voices.
