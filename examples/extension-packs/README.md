# Extension pack examples

Two complete, ready-to-import example packs show both common uses of the declarative
`pack.json` v2 format. Every sample and demo melody here was synthesized from scratch
for this repository and is released under CC0 (public domain).

| Folder | Pack file | What it demonstrates |
| --- | --- | --- |
| `kalimba/` | `packs/example-kalimba.fmcpkg` | Non-vocal instrument with one sample (`samples/kalimba.wav`, `root_note: 60`, no loop). |
| `sample-voice/` | `packs/example-sample-voice.fmcpkg` | Vocal sample instrument with five vowel samples (`a/e/i/o/u`) and a seamless loop region, chosen by note lyrics. |

`packs/*.fmcpkg` are the zips you import or share. Each source folder contains the
same `pack.json`, `samples/` and `examples/` files in editable form.

## Try a pack

1. In FarisMC choose **File → Import Extension Pack…** and pick
   `examples/extension-packs/packs/example-kalimba.fmcpkg`.
2. The instrument **Example Kalimba** appears at the bottom of the track instrument list
   immediately (no restart needed).
3. Open the bundled demo from **File → Example Projects → Example Kalimba Melody** and press
   play to hear it.
4. Repeat with `packs/example-sample-voice.fmcpkg`: the **Example Sample Voice** instrument
   sings lyrics by picking the matching vowel sample (`a` / `e` / `i` / `o` / `u`).
   Its demo project **Example Sample Voice** contains one note per vowel.

To remove a pack, delete its folder under
`~/Library/Application Support/FarisMC/packs/<id>/` (and the matching `.fmc` file under
`~/Library/Application Support/FarisMC/examples/`) and restart FarisMC.

## Make your own

- **No JSON editing**: **File → Create Extension Pack…** walks through name, engine,
  sample files, root note and loop settings, then exports your own `.fmcpkg`.
- **Edit a copy of these examples**: copy `kalimba/` or `sample-voice/`, replace the WAVs in
  `samples/` with your own recordings, change `id` / `name` / `key` / `label` / `root_note`
  in `pack.json`, then zip `pack.json`, `samples/` and `examples/` together so `pack.json`
  sits at the zip root.
  - `root_note` is the MIDI pitch of your recording (60 = C4).
  - `vocal: true` makes notes with lyrics pick samples by vowel; set `vocal: false` for
    plain instruments.
  - For sustained vocal samples set `loop: true` and align `loop_start` / `loop_end` (seconds)
    to whole periods of the recorded pitch so the loop does not click.
- **Full format reference**: `extensions/README.md` in the repository.
- **Minimal templates**: `packaging/templates/samples-voice/` and `packaging/templates/onnx-tts/`.

## Rebuild the generated files

The WAV samples, demo `.fmc` projects and `.fmcpkg` archives are produced by a script so
they can be regenerated deterministically:

```bash
uv run python packaging/build_extension_examples.py
```

The `.fmcpkg` archive contains `pack.json`, `samples/**` and `examples/**` at the zip root.
