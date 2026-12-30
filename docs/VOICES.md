# Speech and audio components

Canto ships code and documentation. It does not redistribute model weights, recordings, datasets or a student's lyrics. Download a voice only if its terms fit your use. Check the model card and upstream license before redistribution or any commercial use.

| Option | Language | How it works |
| --- | --- | --- |
| [Amy](https://huggingface.co/rhasspy/piper-voices/tree/b35e8d70c72a6e090b48d2886a80bce91d8a9593/en/en_US/amy/medium) and [Lessac](https://huggingface.co/rhasspy/piper-voices/tree/b35e8d70c72a6e090b48d2886a80bce91d8a9593/en/en_US/lessac/medium) | US English | Optional [Piper](https://github.com/OHF-Voice/piper1-gpl) runtime, ~63 MB per voice |
| [Faber](https://huggingface.co/rhasspy/piper-voices/tree/b35e8d70c72a6e090b48d2886a80bce91d8a9593/pt/pt_BR/faber/medium) | Brazilian Portuguese | Optional Piper runtime, ~63 MB |
| [Erinome](https://huggingface.co/marcosremar2/pocket-tts-erinome-pt) | Brazilian Portuguese | Optional Pocket TTS ONNX runtime, ~403 MB |
| System | Language-matched | Voices marked local by the browser. Availability varies by device |
| Captions | Either | Text on the board without speech synthesis |

The Piper models are by their respective authors in the [Piper voice collection](https://huggingface.co/rhasspy/piper-voices). Canto uses the Python API of Piper, distributed under its own [GPL license](https://github.com/OHF-Voice/piper1-gpl/blob/main/LICENSE.md). The runtime and individual voices have separate terms. The supported version handles vowel clusters in recent voice exports.

Portuguese voice A uses [Pocket TTS Erinome by marcosremar2](https://huggingface.co/marcosremar2/pocket-tts-erinome-pt), based on [Kyutai Pocket TTS](https://github.com/kyutai-labs/pocket-tts), made available under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The local adapter streams the split ONNX export in groups of four latent frames, splits long prompts and plays audio at 1.1×. It does not retrain the model or change its weights.

Downloads are pinned to model revisions. Canto verifies weight and configuration hashes before loading. Only model files are requested from Hugging Face. No student audio, lyrics or feedback text is submitted for speech synthesis.

The base app uses [NumPy](https://numpy.org/), [aiohttp](https://docs.aiohttp.org/) and the [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg) package. Its FFmpeg binaries have their own terms. The local speech engines use [ONNX Runtime](https://onnxruntime.ai/). Review dependency licenses if packaging a distribution.

## Optional spoken shortcuts

The guided quick mode can use a locally cached [faster-whisper base](https://huggingface.co/Systran/faster-whisper-base) model for explicit playback commands. This is independent of the main instructor. It is optional. Use `python canto.py setup commands` and, only if desired, fetch the model with the installed faster-whisper library's `download_model("base")` in the project environment. The detector looks for the standard Hugging Face hub cache in the user profile. If unavailable or unsure, it leaves the audio for the coach. It never downloads weights on its own. The single-note and entrance drills need no speech recognition.

English examples include “give me the note” and “play the original”. Portuguese examples include “me dá a nota” and “toca o original”. These immediate commands apply to single phrases in guided mode. Ordinary practice and the longer-pause mode do not use the recognizer.
