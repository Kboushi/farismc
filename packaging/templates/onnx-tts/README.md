# ONNX TTS voice pack template (`onnx-tts` engine)

The `onnx-tts` engine drives a Kokoro helper runtime (`kokoro_helper.py --server`, JSON lines) and retunes each note with WORLD.

- `runtime` names a folder in `~/Library/Application Support/FarisMC/runtimes/<runtime>/` (the template uses `neural`, installed by **File → Download Neural Voice Runtime…**), or a folder bundled inside the pack at `runtime/<runtime>/`.
- A runtime folder contains `kokoro_helper.py`, `model.onnx` and `voices.bin` (or place `model.onnx` / `voices.bin` elsewhere and point `model` / `voices` at pack-relative paths).
- `voice`, `lang` and `sample_rate` select the Kokoro voice and synthesis settings.
- To ship the runtime with the pack, copy `kokoro_helper.py`, `model.onnx`, `voices.bin` (and the portable Python folder if needed) into `runtime/<runtime>/` inside the zip.
- In FarisMC choose **File → Import Extension Pack…**.

The easiest way to create this pack is **File → Create Extension Pack…**, choosing the ONNX voice model engine and the runtime folder.
