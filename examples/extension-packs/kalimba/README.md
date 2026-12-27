# Example Kalimba (non-vocal sample instrument)

A minimal one-sample instrument pack. It shows the simplest declarative `pack.json`:
one WAV at C4 (`root_note: 60`) and no looping, so each note plays the pluck sample
transposed to the note pitch.

- `pack.json` — pack metadata and one instrument (`engine: "samples"`, `vocal: false`).
- `samples/kalimba.wav` — original synthesized kalimba pluck, 44.1 kHz 16-bit.
- `examples/Example Kalimba Melody.fmc` — four-bar demo using the `example-kalimba` instrument.
- `../packs/example-kalimba.fmcpkg` — ready-to-import archive of the three items above.

Customize it by replacing `samples/kalimba.wav` with your own recording, adjusting
`root_note` to the recorded MIDI pitch, and changing `id`, `name`, `key` and `label`.
See `../README.md` and `extensions/README.md` for details.
