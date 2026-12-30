"""Offline speech choices. Optional weights are fetched only after selection."""
import hashlib
import importlib.util
import threading
import urllib.request
import numpy as np

from settings import HOME
from ear import RATE

REV = "b35e8d70c72a6e090b48d2886a80bce91d8a9593"
PIPER = {
    "amy": ("en_US", "cf9ccdec59f05adee47173f6fb4d89e8b0c5f30c178748d2572fe4efd1d2724c",
            "27490c2197e3e7b566b051fc0b1dae21200e72b44c209731419effdbbe0789e5"),
    "lessac": ("en_US", "5efe09e69902187827af646e1a6e9d269dee769f9877d17b16b1b46eeaaf019f",
               "efe19c417bed055f2d69908248c6ba650fa135bc868b0e6abb3da181dab690a0"),
    "faber": ("pt_BR", "75e913eb463db0b6ac7ddf68d3e4c9ac19ace36dc3b710a81039b448352b8ffc",
              "6b6801319e5a70aa4d75c63343515f55d1cd671ecd1ac511586bc16216812261"),
}
SAMPLE = {"en": "Let's try that line again. Keep the first note light and let the last vowel ring.",
          "pt": "Vamos repetir a frase. Entre de leve e sustente a última vogal."}
LOCK = threading.Lock()
_loaded = {}


def choices(lang):
    options = {"system": "Local browser voices, if available", "text": "Captions only"}
    for name in (("amy", "lessac") if lang == "en" else ("erinome", "faber")):
        extra = "erinome" if name == "erinome" else "piper"
        ready = (all(importlib.util.find_spec(k) for k in ("tokenizers", "onnxruntime", "google"))
                 if name == "erinome" else bool(importlib.util.find_spec("piper")))
        options[name] = {"runtime": "installed" if ready else "setup " + extra,
                         "download_MB": 403 if name == "erinome" else 63}
    return options


def piper_model(name):
    from piper import PiperVoice
    region, graph, config = PIPER[name]
    folder = HOME / "models" / name
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{region}-{name}-medium.onnx"
    url = f"https://huggingface.co/rhasspy/piper-voices/resolve/{REV}/{region[:2]}/{region}/{name}/medium/"
    for key, sha in [(stem, graph), (stem+".json", config)]:
        file = folder / key
        if file.is_file():
            buf = file.read_bytes()
        else:
            with urllib.request.urlopen(url+key, timeout=90) as res:
                buf = res.read(66_000_000)
        if hashlib.sha256(buf).hexdigest() != sha:
            raise ValueError("Voice data failed verification: " + key)
        if not file.is_file():
            file.write_bytes(buf)
    return PiperVoice.load(str(folder / stem))


def model(name):
    with LOCK:
        if name not in _loaded:
            if name == "erinome":
                from erinome import Erinome
                _loaded[name] = Erinome()
            elif name in PIPER:
                _loaded[name] = piper_model(name)
            else:
                raise ValueError("Unknown neural voice")
        return _loaded[name]


def stream(name, text):
    """Produce 24 kHz mono floats for one voice. The caller serializes streaming."""
    engine = model(name)
    if name == "erinome":
        from textwrap import wrap
        for phrase in wrap(text, 145):
            yield from engine.stream(phrase, step=4)
    else:
        for chunk in engine.synthesize(text):
            x = np.frombuffer(chunk.audio_int16_bytes, dtype="<i2").astype(float) / 32768
            if x.size:
                yield np.interp(np.arange(0, len(x), chunk.sample_rate/RATE), np.arange(len(x)), x)


def preview(voice, lang):
    from ear import mp3
    if voice not in choices(lang) or voice in ("system", "text"):
        raise ValueError("Choose a neural voice for a preview. System voices are auditioned inside the room.")
    out = HOME / "previews" / (voice + ".mp3")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(mp3(np.concatenate(list(stream(voice, SAMPLE[lang])))))
    return out
