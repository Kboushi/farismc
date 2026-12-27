# Sample voice pack template (`samples` engine)

1. Put your recorded vowel WAV files in a `samples/` folder next to `pack.json` (or keep fewer files; a single file or `default` works as the fallback sample, and `a/e/i/o/u` are matched against lyrics).
2. Edit `id`, `name`, `key`, `label`, `root_note` (MIDI pitch of the recording) and `loop` in `pack.json`.
3. Zip `pack.json` and `samples/` together so `pack.json` sits at the zip root (`.zip` or `.fmcpkg`).
4. In FarisMC choose **File → Import Extension Pack…**.

You can also build the same zip without editing JSON via **File → Create Extension Pack…**.
