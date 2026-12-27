# Example Sample Voice (vowel sample vocal instrument)

A vocal pack built from five short synthesized vowel samples. It shows how the `samples`
engine handles lyrics and sustained notes:

- `samples/a.wav`, `e.wav`, `i.wav`, `o.wav`, `u.wav` — one recording per vowel at C4.
- Notes with lyric `a`, `ah`, `e`, `i`, `o`, `u` (or any word containing one of those
  letters) pick the matching vowel sample; unmatched lyrics fall back to the first sample.
- `loop: true` with `loop_start: 0.030578` and `loop_end: 0.214046` (seconds) repeats a
  region aligned to 48 whole periods of C4, so long notes sustain without a click.
- `examples/Example Sample Voice.fmc` — demo melody with one note per vowel.
- `../packs/example-sample-voice.fmcpkg` — ready-to-import archive.

To use your own voice, record five steady vowels at a fixed pitch, set `root_note` to that
MIDI pitch, trim the WAVs, and place `loop_start` / `loop_end` inside the steady part at a
distance of an integer number of periods (`period = 1 / frequency`). See `../README.md` and
`extensions/README.md` for the full field reference.
