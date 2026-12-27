# FarisMC

**English** | [简体中文](README.zh.md) | [العربية](README.ar.md) | [Deutsch](README.de.md) | [Français](README.fr.md) | [Español](README.es.md)

<img src="https://kboushi.github.io/farismc/images/icon.png" width="120" alt="FarisMC icon">

FarisMC is a local desktop music-making app for macOS, built with Python, PySide6 and NumPy. It runs natively on Apple Silicon Macs and includes a complete interface in six languages: 简体中文, English, العربية (right-to-left), Deutsch, Français and Español. On first launch you choose the interface language (your macOS language is preselected); you can switch it at any time from **View → Language**, and the app remembers your choice.

## Screenshots

![FarisMC main window: tracks, piano roll, lyrics, velocity lane and instrument inspector](https://kboushi.github.io/farismc/images/main-window.png)

![Arrangement view: clips, sections and markers across a 24-bar song](https://kboushi.github.io/farismc/images/arrangement-view.png)

![Mixer: channel strips, bus, reverb and delay returns, master limiter and meters](https://kboushi.github.io/farismc/images/mixer-view.png)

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

The script uses PyInstaller to build a standalone `dist/FarisMC.app` (bundling Python, PySide6, NumPy, PortAudio, the choir samples, pyworld, the three voice extensions, the Ableton Link binding (`aalink`), the VST3 host binding (`pedalboard`), the plugin worker and the example projects), then uses `hdiutil` to create `dist/FarisMC-<version>-<arch>.dmg` with a drag-to-Applications installation window. Hand the DMG to others — drag to Applications and you are done: the system-voice and real-voice vocal instruments and the examples in **File → Example Projects** work out of the box.

## Features

- **Melody tracks:** piano-roll editing with 62 instruments organized into collapsible categories (Keyboard, Synth, Strings, Woodwinds, Brass, Percussion, World and Vocal — from electric piano and pipe organ to acoustic guitar, guzheng, erhu, sitar, duduk and more).
- **Vocals and lyrics:** the Vocal instrument sings English syllable lyrics with built-in human choir vowel samples (ah/eh/ee/oh/oo) and legato phrasing (35 ms crossfades between syllables); the Male Vocal instrument is a formant-synthesised male voice suited to rap. Both accept English syllables and Japanese kana (one kana per note, e.g. き み を お も う); lyrics appear on the notes in the piano roll.
- **Lyric editor:** gradient lyric panel under the editor showing previous / current / next lines while playing; backing vocals in parentheses such as `(ooh)` or `(ah)`; compound vocals when several notes or tracks sing in the same bar; per-bar translations; a per-bar lyrics table with syllable counts, per-bar audition and Enhanced LRC import / export.
- **Synced lyrics (LRC):** `src/farismc/lrc.py` generates standard LRC / Enhanced LRC (line timestamps, word timestamps, bilingual translation lines, `[ti:] [ar:] [length:] [offset:]` tags); the lyric editor imports and exports `.lrc` (UTF-8 / GB18030).
- **Drum tracks:** step-sequencer drum machine with right-click “Copy Bar N To…”; Shift+drag or Shift+click selects hits, Delete / Backspace removes the selected hits and Esc clears the selection.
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
- **Tempo and time-signature map (v0.7):** up to 8 tempo nodes (40–240 BPM, placed at any beat inside a bar with bar + beat and 0.01-beat precision) and time-signature changes (presets from 4/4 and 3/4 to 6/8, 7/8, 9/8, 12/8 and 2/2, plus any custom signature — see v1.3.7 below); beat → seconds uses piecewise integration so playback, playhead, loop, WAV export and MIDI export all follow the map; older projects without a map behave exactly like a fixed BPM.
- **Structure operations (v0.7):** select bars on the ruler to copy / paste / insert / delete / move across all tracks, and double / halve the whole song structure — all undoable.
- **Markers window (v0.7):** a list of all sections to jump to, rename, reorder, set as loop or delete; MIDI export includes Marker meta events.
- **Channel meters (v0.6):** vertical peak + RMS meters on every channel, bus, return and master strip, with 3-second clip hold and a one-click mix reset (↺).
- **Recording (R):** plays and records virtual-keyboard notes into the current melody track (creates a “Recording N” track when a drum track is selected), with optional 1/16 quantization.
- **Multi-select and clipboard:** Shift+click, Shift+drag marquee, ⌘A / ⌘C / ⌘X / ⌘V / ⌘D, batch drag and delete.
- **Velocity editing:** velocity lane (show / hide), numeric velocity and common presets.
- **Track management:** add, duplicate, move up / down, rename, delete (up to 16 tracks).
- **MIDI:** export (SMF Type 1, one channel per track, drums on channel 10, 480 PPQ) and import (`.mid` as tracks, or drag a `.mid` onto the app icon); external MIDI keyboard input via CoreMIDI with hot-plug refresh.
- **Audio tracks and recording (v0.8):** add an audio track, choose the input device, channels and 44.1 / 48 kHz sample rate, record during playback with input monitoring and a level meter, and get a waveform clip on the timeline; macOS microphone permission is requested on first use with an explanation.
- **Audio import and editing (v0.8):** import WAV / AIFF / FLAC / MP3 (compressed formats decoded by bundled pedalboard); waveform clips can be moved, trimmed from either edge, split, duplicated, muted, faded, gained in dB, zoomed and snapped; per-clip WSOLA time stretch (0.5×–2.0×) and pitch shift (±12 semitones) work independently or follow the project BPM.
- **Audio waveform editing (v1.2.4):** audio clips can be reversed, phase-inverted (both undoable toggles) and normalized to a −1 dB peak from the clip context menu or **Clip processing** in the clip dialog; drag the white fade handles on the top edge of a waveform clip to set fade in / fade out (snapped to 1/4 beat), with a gain / fade envelope overlay while gain or fades are active.
- **Minimalist recording panel (v1.2.4):** the toolbar **Record Audio…** button opens a compact panel: choose the target track and range, Start / Stop, a live 12-second waveform, input meter and elapsed clock; under More options set count-in (Off / 1 bar / 2 bars, default 1 bar), stop automatically at the end of the project, input device / channel / sample rate, monitoring, reference playback and optional **Clean up noise after recording** (Vocal preset by default). It warns on input overload and applies soft limiting; playback, reference and count-in finish before recording starts.
- **Export, stems and mastering (v0.8):** export WAV at 16 / 24-bit PCM or 32-bit float and 44.1 / 48 / 96 kHz, whole song / loop / selection, with pre-export peak, true-peak and LUFS analysis; stems export writes one WAV per track plus the master mix into a project-named folder; MP3 export uses an external ffmpeg / lame when installed; the mastering chain adds master EQ, bus compressor, a brickwall limiter (ceiling −6 to −0.1 dBFS) and loudness targets (−14 / −16 / −23 LUFS), and exported true peak is always ≤ 0 dBTP.
- **Audio project files (v0.8):** `.fmc` references external audio by relative path and offers to relocate missing files when opening; autosave never copies audio; **File → Collect Files and Save As…** packages the project and its audio into one folder.
- **MIDI performance controllers (v0.9):** note-level pitch bend (±2 semitones, editable curve points), modulation (CC1), channel CCs and aftertouch; the piano roll adds bend and modulation controller lanes for drawing curves; external MIDI keyboard bend / modulation is recorded into takes; all controllers are applied in playback and export.
- **Rhythm and quantize tools (v0.9):** Swing (50–75% on 8th or 16th notes), groove templates (extract from notes or built in), quantize strength 0–100% and humanize (random timing / velocity / length offsets); apply to selected bars or the whole track, always undoable.
- **Arpeggiator (v0.9):** per-track Up / Down / UpDown / Random / As Played arpeggiator with 1/8–1/32 steps, gate and octave range; held chords expand automatically and take effect immediately in playback and export.
- **Chords and scales (v0.9):** scale lock (major, minor, pentatonic, harmonic minor, dorian, mixolydian, blues) greys out non-scale keys in the piano roll; the chord editor stores per-bar chord markers, offers common chord presets and fills a chord in one click; MIDI / audio export is never forced to follow the scale.
- **Instrument inspector and sampler (v0.9):** select a melody track to adjust its synth macros (Attack / Decay / Sustain / Release, Cutoff, Resonance, Detune, Tone, Vibrato, Vibrato Rate, Mix — Tone, Vibrato and Vibrato Rate added in v1.2.4) in the inspector, applied to rendering and saved with the project; the Sampler instrument loads WAV / AIFF samples mapped across a pitch range with root note, loop points and a relative path saved in the project (a missing sample keeps only that track silent).
- **Plugin host (v1.0):** macOS Audio Units (system-native instruments and effects) are scanned, loaded and edited from **Plugins → Plugin Manager…** (enable / disable, uninstall from FarisMC's list only, recover, rescan); VST3 plugins are scanned and loaded through the bundled `pedalboard` package. Instrument plugins replace a melody track's built-in synth from the inspector; up to two insert effect plugins per track via **Plugins → Add effect plugin…** / **Edit effect plugin…** or the inspector's Add… / Parameters… / Remove buttons. Plugin editors expose every parameter and save, recall or delete presets per plugin. Plugins run in an isolated worker subprocess: with no plugins the app runs normally, and when a plugin crashes, is missing or is disabled only that plugin is bypassed while the status bar says what happened — the project keeps editing and saving.
- **Asset library (v1.0):** the **Library** tab in the left panel ships original built-in content in four categories — 9 drum loops, 6 chord progressions, 7 MIDI clips and 4 project templates. Audition any item, click Insert (or double-click) to place it in the current track, or drag it onto the piano roll, drum grid, arrangement view or track list (drops snap to the grid; dropping onto a mismatched track kind creates a suitable new track). Template items (and your own `.fmc` files) start a new project via **New from template** or double-click. **Import assets** copies your own WAV / AIFF / FLAC / MP3 / MIDI / `.fmc` files into the user library at `~/Library/Application Support/FarisMC/library/` (shown under **My Library**), and the folder button opens it in Finder.
- **MIDI clock and virtual port (v1.0):** **MIDI → MIDI clock output (24 PPQ)** makes FarisMC a MIDI Clock Master sending Start / Continue / Stop / Song Position Pointer and 24 PPQ pulses to all MIDI outputs, following playback and tempo changes; **MIDI → Virtual MIDI output port (FarisMC Out)** creates a CoreMIDI source that other software can connect to. An external MIDI keyboard can record live into the current track with the normal recording command (R), without using the on-screen piano.
- **Ableton Link (v1.0):** **MIDI → Enable Ableton Link (beat sync)** joins a Link session through the bundled `aalink` binding and synchronizes tempo and beat phase only (no audio is transferred); the MIDI menu shows whether Link is connected, the tempo and the number of other peers.
- **Interoperability (v1.0):** **File → Batch Export Multitrack MIDI…** writes the full-project MIDI plus one MIDI file per track into a folder; **File → Batch Import MIDI Files…** merges several `.mid` files as tracks; **File → Export DAWproject…** exports a DAWproject 1.0 package (`project.xml`, `metadata.xml`, audio embedded under `audio/`) that DAWproject-aware software can open.
- **Declarative extension packs (v1.1):** modern extension packs need no Python — a `pack.json` (format 2) plus WAV samples or an ONNX runtime folder is enough. Two engines are built in: `samples` (WAV samples with vowel or name mapping, root-note transposition, velocity scaling, loop and pitch-range limits) and `onnx-tts` (Kokoro ONNX runtime + WORLD pitch retuning, cached per lyric). **File → Create Extension Pack…** walks through engine, metadata and content and exports a shareable `.fmcpkg` / `.zip`; **File → Import Extension Pack…** installs v2, legacy Python and mixed packs immediately (no restart) — declarative packs go to `~/Library/Application Support/FarisMC/packs/<id>/`, unsafe entries and paths are rejected or skipped, and packs containing `extensions/*.py` warn about executable scripts. The format is documented in `extensions/README.md`, copyable templates live in `packaging/templates/`, two complete ready-to-import example packs (a non-vocal kalimba and a vowel sample voice, with generated WAVs, demo projects and `.fmcpkg` archives) live in `examples/extension-packs/`, and legacy Python extensions keep working unchanged.
- **Audio analysis (v1.2):** **File → Audio Analysis…** opens a fully offline three-tab window (NumPy + pyworld; nothing is uploaded) that works on a project audio clip or a WAV / AIFF / FLAC / MP3 file, computes in the background and applies results undoably: **Audio Separation** splits a mix into 2 stems (vocals + accompaniment) or 4 stems (vocals / drums / bass / other) and adds them as aligned audio tracks and/or exports 24-bit WAVs; **Auto Transcription** turns a melody into a melody track (optional vocal separation, sensitivity, quantize 1/16–1/4 or off, pitch range, target instrument and key estimate) or drums into a drum track (optional drum separation → kick / snare / hat / other lanes); **Lyric Recognition** detects sung syllables and classifies their vowels (a / e / i / o / u) to fill a vocal track or the selected melody track and export an Enhanced LRC file.
- **Recording noise cleanup (v1.2):** the recording dialog includes a **Noise Processing (Recording Device)** section: on Stop the take is cleaned automatically with a scene preset — Off, Vocals, Speech, Instrument, Ambient or Strong — plus a noise-reduction amount; **Auto-Optimize** measures the noise floor, dynamic range and mains hum and tunes the settings; **Capture Room Noise** captures 1.5 s of room noise; **Pro mode** opens dry/wet mix, adaptive noise floor, FFT size (1024–4096), stereo link, high-pass filter (0–300 Hz, order 2–6), 50/60 Hz hum notch with harmonic count, noise gate (threshold / ratio / attack / hold / release / range), de-click and de-ess. The compare view stacks Raw and Processed waveforms and auditions Raw, Processed and (in Pro mode) the removed noise; the processed take is saved as 24-bit WAV while live monitoring stays raw for low latency.
- **Natural singing for vocal extensions (v1.2):** the neural voice and real-voice extensions now render whole phrases instead of stitching note by note: continuous lyrics are synthesised once per phrase with word boundaries from exact token timestamps (Kokoro) or prefix DTW (ONNX runtime), then retimed to the note durations by frame salience (more time on vowels, compressed closures and gaps between words), with ~60 ms Gaussian pitch glides, a soft onset fall, vibrato that fades in and out on long notes, smoothed loudness between notes, tamed high-frequency breathiness and a natural release at phrase ends; automatic register selection keeps the voice in its comfortable range, duet timbres layer a soft choir bedding, and `pack.json` gains `speed` / `phrase_speed`. A new phrase-level `phrase_render` extension API (`PhraseNote`) lets dedicated singing models plug in. The original multi-vocal demo `examples/星光回声_原创多人声.fmc` (neural female / male, real voice and choir, 96 BPM, 16 bars, with a WAV export) is bundled under **File → Example Projects**.
- **Projects:** open / save `.fmc`, import project (merge tracks), recent files (8), autosave and crash recovery.
- **Appearance:** light / dark / follow-system theme; UI strings, tooltips, dialogs, menus and drum names translated into six languages (简体中文, English, العربية, Deutsch, Français, Español); Arabic switches to right-to-left layout.
- **Icons:** Lucide line icons (ISC) rendered at runtime to match the theme foreground colour.
- **Example projects:** `examples/柠檬风味_原创钢琴曲.fmc` — a complete 24-bar arrangement with English male-vocal verse, Japanese rap section, backing vocals, Chinese per-bar translations, a bilingual `.lrc` file and a lyrics / translation document; several voice variants sit alongside it. The original multi-vocal demo `examples/星光回声_原创多人声.fmc` — 16 bars at 96 BPM with neural female / male, real-voice and choir vocals and a WAV export — is included too. In the DMG they are built into the app — open them from **File → Example Projects**.
- **Extensions:** voice / instrument extensions live in `~/Library/Application Support/FarisMC/extensions/`, and the app's bundled `assets/extensions/` folder is loaded automatically as well (user copies take precedence). The repository's `extensions/` folder contains the three bundled extensions: `macos_voice.py` (macOS `say`), `sing_voice.py` (real voice + WORLD pitch tuning) and `neural_voice.py` (Kokoro-82M neural voice + WORLD). See [`extensions/README.md`](extensions/README.md).
- **Visual tempo ramps:** in **Arrange → Tempo & time-signature map…**, place each tempo node by bar and beat within the bar (any beat in the song, not just bar lines), choose **Hold**, **Linear** or **Ease in-out** and watch a live BPM curve over the bar grid; playback, playhead, loop, WAV and MIDI export follow the smooth ramp, and MIDI export writes dense tempo events across ramps.
- **Beat-accurate tempo node positions (v1.3.2):** the tempo map's **Start position** combines a bar box and a beat box (0.01-beat precision, 0.25-beat step, clamped to the bar length), so tempo changes can begin at any beat of the song instead of only on bar lines; the curve, playback, loop, WAV / MIDI export and bar edits follow the fractional beat position.
- **More export formats & progress dialog (v1.3.3):** **Export Audio** now offers **WAV**, **FLAC**, **AIFF**, **OGG Vorbis** and **MP3** with selectable 128 / 192 / 256 / 320 kbps bitrate for MP3 and OGG, 16/24-bit FLAC and AIFF with TPDF dither, and a modal **progress dialog** with live percentage, current stage text and a **Cancel** button / Esc for both audio and stem exports; cancelling stops the render and cleans up temporary files, and exports still replace the destination atomically.
- **Basic / Pro recording tabs & rotary knobs (v1.3.4):** **Record Audio…** now separates everyday settings on the **Basic** tab from all fine noise-reduction parameters and residual audition on the **Pro** tab (no more **More options** expander or **Pro mode** checkbox); every noise parameter is a rotary knob with an editable value box (drag, Shift for fine steps, wheel, Ctrl+wheel for larger steps, arrow keys, type directly, double-click to reset), preset / toggle / reduction stay in sync across tabs, and the **Natural** macro's per-note pitch drift is capped at ±3 cents so piano and guitar stay natural.
- **Automation ease in-out:** the **Automation** editor's **Interpolation** combo adds **Ease in-out**, drawing smooth S-curves between control points; playback and export use the same smoothstep values.
- **Plugin delay compensation & dither:** plugin latency is measured automatically (AU reported latency, VST3 impulse response) and compensated across insert chains and instrument plugins; 16/24-bit WAV export applies deterministic TPDF dither by default (toggleable in the export dialog, disabled for 32-bit float and MP3).
- **Convolution reverb & smoother sampler:** the built-in reverb is a stereo two-band convolution impulse response with sparse early reflections; the Sampler resamples with Catmull-Rom cubic interpolation for cleaner transpositions.
- **Mastering reference match:** in **File → Mastering…**, load a reference WAV / AIFF / FLAC / MP3 under **Reference match**, compare the current mix and reference spectra on the built-in graph after background analysis, and apply the suggested low / mid / high EQ gains and loudness target in one click.
- **Take comping & multiple takes:** right-click an audio clip → **Record New Take (from clip start)…** to record another pass, then open **Take Comping / Manage…** and drag on each take row to choose which recording plays in each range (snap 1/16, 1/8, 1/4 beat, one bar or off); right-click a comp section to restore the original audio, and see take waveforms and used ranges in gold on the timeline. Takes and comp ranges stay aligned across split / trim / copy / delete bars and save with the project (missing take files can be relocated; Collect Files includes them); cancelling bounces the new take.
- **Bezier automation:** the **Automation** editor's **Interpolation** combo adds **Bezier** with two draggable control handles per segment; playback and export follow the same cubic curve, and handles stay attached when points are added, moved or deleted.
- **Low-latency monitoring:** enable **Input monitoring** in **Record Audio…** and choose a **Monitor buffer** of **Low latency (16 ms)** (default), **Standard (32 ms)** or **Stable (64 ms)**; input runs in 128-frame blocks through a bounded jitter buffer with a click-free 64-frame fade-in and live resampling when device and project sample rates differ.
- **Oversampled export:** the export dialog adds **Oversampling** (Off / 2× / 4×) for WAV, stems and pre-export analysis — the mix is upsampled for true-peak limiting and returned with an anti-aliased FFT resampler for cleaner highs; disabled for MP3.
- **Natural per-note variation (v1.3.1):** the Inspector's **Instrument Parameters** group adds **Natural** (0–100 %, default 0 % = off) — a deterministic per-note variation of pitch (up to ±3 cents since v1.3.4), level (±1–3 dB), brightness, ring length and a touch of pluck / attack noise, so repeated notes on guzheng, pipa, piano, guitar and other instruments no longer sound identical; stored per track with the project.
- **Add bars before or after any bar (v1.3.5–v1.3.6):** the Arrangement toolbar has a highlighted **＋ Add bar** button that always opens a dialog — pick any reference bar, choose **Before this bar** or **After this bar**, and set the count (or append at the end). All melody, drum and audio tracks shift together, inserted bars start empty, the bar selection is cleared, and insertion is undoable. Click an already-selected bar on the ruler again (or press Esc) to clear a bar-range selection. Maximum song length is 256 bars (default 8). Drum-grid names and #1–#24 numbers fit every language, and active Mute (M, solid red) / Solo (S, solid gold) buttons are clearly visible in light and dark themes.
- **Bar & section deletion (v1.3.5):** select a bar range and press Delete / Backspace (or right-click the ruler → Delete selected bars); Esc or clicking an already-selected bar clears the range. Delete a section marker from the edit dialog's Delete section button, the ruler's right-click menu or the Markers window; sections, chords, tempo/meter nodes and the loop shift with inserted or deleted bars. The main toolbar also has project-wide Undo / Redo buttons.
- **Clearer drum-grid Shift selection (v1.3.6):** hits selected with Shift+click or Shift+drag show a filled accent highlight with a checkmark (blue in light mode, periwinkle in dark mode) and a stronger dashed marquee.

- **Free time signatures (v1.3.7):** the toolbar time-signature selector and the tempo & meter map now offer **6/8, 7/8, 9/8, 12/8 and 2/2** in addition to 4/4, 3/4, 2/4, 5/4 and 6/4, plus **Custom…** with any numerator 1–32 and denominator 1, 2, 4, 8 or 16. Bar length is calculated from the denominator, and grids, ruler, metronome accents, recording count-in, position readout, automation lanes, MIDI import / export and structure operations all follow the active signature; compound meters such as 6/8, 9/8 and 12/8 accent every three eighth-note beats, and the map's time-signature combo is editable so you can type a signature directly.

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
- **Extensions:** the DMG already bundles `macos_voice.py` and `sing_voice.py`, so the System Voice and Real Voice vocal instruments work right after installation with no extra steps; `neural_voice.py` is bundled too and works once the lightweight runtime is installed in one click via **File → Download Neural Voice Runtime…** (about 121 MB; the same zip can also be imported manually via File → Import Extension Pack…); in a source checkout with `kokoro` (PyTorch) installed it uses the in-process model instead. To add or override extensions yourself, `mkdir -p "$HOME/Library/Application Support/FarisMC/extensions"` and copy files from `extensions/` there, then restart FarisMC (user copies take precedence over bundled ones; setting `FARISMC_EXTENSIONS_DIR` scans only that directory). Extension instruments appear at the end of the instrument lists. A failed extension is logged and never breaks the app; tracks using an extension instrument fall back to Electric Piano You can also import a voice pack `.zip` directly via **File → Import Extension Pack…** (installs into the user extensions folder and reloads immediately, no restart; same-name extensions override bundled copies); `uv run python packaging/build_voice_pack.py` builds shareable packs for the three extensions (`dist/FarisMC-voice-pack-neural-<version>.zip` and `dist/FarisMC-voice-pack-bundle-<version>.zip`), and `uv run python packaging/build_neural_runtime.py` builds `dist/FarisMC-voice-pack-neural-runtime.zip` — the self-contained runtime pack with a relocatable Python 3.12 + ONNX Kokoro model (~121 MB) that installs into `~/Library/Application Support/FarisMC/runtimes/neural/`. if the extension is removed. See [`extensions/README.md`](extensions/README.md).

## Project layout

```text
src/farismc/__init__.py   Entry point (first-run language choice, startup)
src/farismc/i18n.py       UI translations for six languages
src/farismc/ui/           Main window, editors, mixer, arrangement, audio dialogs, library, pack wizard and plugin windows
src/farismc/plugins.py    AU / VST3 plugin scan, registry, presets and host client
src/farismc/au.py         macOS Audio Unit hosting (AudioToolbox)
src/farismc/plugin_worker.py Isolated plugin worker subprocess
src/farismc/library.py    Built-in asset library and user library
src/farismc/midi_clock.py MIDI clock output and virtual MIDI port
src/farismc/link_sync.py  Ableton Link beat sync
src/farismc/dawproject.py DAWproject 1.0 export
src/farismc/voice_packs.py Declarative extension packs (pack.json v2) and built-in samples / ONNX-TTS engines
src/farismc/audio_analysis.py Offline stem separation, melody / drum transcription, lyric vowel recognition
src/farismc/audio_cleanup.py Recording noise cleanup (spectral reduction, noise gate, hum notch, de-click, de-ess)
src/farismc/audio_io.py   WAV / AIFF / FLAC / MP3 decode, WAV writer, resampling
src/farismc/stretch.py    WSOLA time stretch and pitch shifting
src/farismc/loudness.py   Peak / true-peak / LUFS analysis (BS.1770)
src/farismc/mastering.py  Brickwall limiter
src/farismc/assets/       Icons, choir samples and Lucide icon set
packaging/                DMG build scripts, extension pack templates and installation notes
extensions/               Bundled voice extensions (built into the DMG)
examples/                 Example projects, lyrics and audio exports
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
- **aalink** ([aalink](https://pypi.org/project/aalink/), GPL-3.0-or-later) — Python binding for Ableton Link used for tempo and beat-phase sync.
- **pedalboard** ([pedalboard](https://pypi.org/project/pedalboard/), GPL-3.0) — VST3 plugin hosting used by the plugin worker.
