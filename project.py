"""Import audio into an isolated local lesson. Only the coach writes the review."""
import json
import math
from pathlib import Path
import re
import subprocess
import uuid

import numpy as np

import archive
from ear import RATE, ffmpeg, mp3
from settings import HOME
from voices import choices

SESSION = re.compile(r"[0-9a-f]{12}")
MARKS = {"up", "down", "strong", "soft", "hold", "breath"}
LIMIT = 900


def read(path):
    return json.loads(path.read_text("utf-8-sig"))


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_name(path.name + ".tmp")
    pending.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf-8")
    pending.replace(path)


def private_dir(sid=None):
    sid = sid or read(HOME / "current.json")
    if not isinstance(sid, str) or not SESSION.fullmatch(sid):
        raise ValueError("Invalid session")
    return HOME / "lessons" / sid


def decode(source, start=0, seconds=LIMIT+1):
    path = Path(source).expanduser().resolve(strict=True)
    if not path.is_file():
        raise ValueError("Supply a local audio file")
    args = [ffmpeg(), "-hide_banner", "-loglevel", "error", "-nostdin", "-protocol_whitelist", "file",
            "-format_whitelist", "wav,aiff,mp3,mov,flac,ogg,aac,matroska,webm,asf,caf,opus",
            "-ss", str(start), "-i", str(path), "-t", str(seconds), "-map", "0:a:0",
            "-ac", "1", "-ar", str(RATE), "-f", "f32le", "pipe:1"]
    try:
        raw = subprocess.run(args, check=True, capture_output=True, timeout=120).stdout
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
        raise ValueError("Cannot read this recording. Try local WAV, MP3, M4A or FLAC audio.") from e
    audio = np.frombuffer(raw, "<f4")
    if not len(audio) or not np.isfinite(audio).all():
        raise ValueError("Invalid or empty recording")
    return audio


def import_audio(path, dest):
    x = decode(path)
    if len(x) > RATE*LIMIT:
        raise ValueError("Choose a passage up to 15 minutes long")
    if len(x) < RATE*.4 or np.max(np.abs(x)) < 1e-5:
        raise ValueError("This recording is silent or too short")
    data = archive.trace(x)
    dest.write_bytes(mp3(x))
    return data


def drafts(track, lang, take):
    # Energy valleys suggest rough editing boundaries, not lyric or vocal recognition.
    total = track["duration"]
    step = track["hop"]
    wave = np.asarray(track["wave"])
    smoothed = np.convolve(wave, np.ones(6)/6, "same")
    result = []
    start = 0
    while start < total:
        end = total
        if total-start > 9:
            left = round((start+3.4)/step)
            right = round((start+7.5)/step)
            end = round((left + int(np.argmin(smoothed[left:right])))*step, 3)
        values = track["pitch"][round(start/step):round(end/step)]
        first = [v for v in values if 36 <= v <= 84][:5]
        item = {"text": ("Passage " if lang == "en" else "Trecho ")+str(len(result)+1),
                "start": start, "end": end, "midi": round(float(np.median(first))) if first else 60,
                "marks": {}, "note": "", "cue": "", "attempt": None}
        if take:
            item["attempt"] = [round(take["duration"]*s/total, 3) for s in (start, end)]
        result.append(item)
        start = end
    return result


def prepare(original, attempt, lang, voice, title):
    if voice not in choices(lang):
        raise ValueError("Check voice and language with the voices command")
    if attempt and Path(attempt).samefile(original):
        raise ValueError("The original and the student's performance must be different files")
    sid = uuid.uuid4().hex[:12]
    root = private_dir(sid)
    root.mkdir(parents=True, mode=0o700)
    ref = import_audio(original, root/"reference.mp3")
    take = import_audio(attempt, root/"attempt.mp3") if attempt else None
    tracks = {"reference": ref}
    if take:
        tracks["attempt"] = take
    plan = {"title": title or Path(original).stem, "review": "", "goal": "", "focus": 0,
            "lines": drafts(ref, lang, take)}
    write(root/"tracks.json", tracks)
    write(root/"draft.json", plan)
    write(root/"session.json", dict(id=sid, lang=lang, voice=voice))
    write(HOME/"current.json", sid)
    return summary(root)


def summary(root):
    tracks = read(root/"tracks.json")
    info = read(root/"session.json")
    info.update(folder=str(root), draft=str(root/"draft.json"), reviewed=(root/"review.json").is_file())
    for name, t in tracks.items():
        pitches = [v for v in t["pitch"] if v]
        info[name] = {"audio":str(root/(name+".mp3")), "seconds":t["duration"],
                      "pitched_ratio":round(len(pitches)/len(t["pitch"]), 2),
                      "approx_midi_p10_p90":np.round(np.percentile(pitches, [10,90]), 1).tolist() if pitches else []}
    return info


def window(a, b, limit):
    if (not all(type(x) in (int, float) and math.isfinite(x) for x in (a,b))
            or not 0 <= a < b <= limit+.001):
        raise ValueError(f"Check a passage boundary against {limit} s")


def validate(plan, tracks):
    if not isinstance(plan, dict):
        raise ValueError("Expected a JSON object")
    for field in ("title","review","goal"):
        if not isinstance(plan.get(field), str) or not plan[field].strip():
            raise ValueError("The agent must write the " + field + " before opening the room")
    lines = plan.get("lines")
    if not isinstance(lines, list) or not 1 <= len(lines) <= 500:
        raise ValueError("Use 1–500 passages")
    if type(plan.get("focus")) is not int or not 0 <= plan["focus"] < len(lines):
        raise ValueError("Invalid focus index")
    prev = -1
    for i, line in enumerate(lines):
        if not isinstance(line,dict) or not isinstance(line.get("text"),str) or not line["text"].strip():
            raise ValueError(f"Missing label for passage {i}")
        window(line.get("start"),line.get("end"),tracks["reference"]["duration"])
        if line["start"] < prev:
            raise ValueError("Passages must be in chronological order")
        prev = line["start"]
        if type(line.get("midi")) is not int or not 36 <= line["midi"] <= 84:
            raise ValueError(f"Check the practice key in passage {i}")
        if not all(isinstance(line.get(k,""),str) for k in ("cue","note")):
            raise ValueError("Use text for cue and note")
        marks = line.get("marks",{})
        if not isinstance(marks,dict) or any(not k.isdecimal() or int(k)>=len(line["text"].split())
                                             or not isinstance(v,str) or v not in MARKS for k,v in marks.items()):
            raise ValueError(f"Check word marks in passage {i}")
        cut = line.get("attempt")
        if cut is not None:
            if "attempt" not in tracks or not isinstance(cut,list) or len(cut)!=2:
                raise ValueError("Attempt windows require a matching student take")
            window(*cut,tracks["attempt"]["duration"])
    if not lines[plan["focus"]].get("cue","").strip():
        raise ValueError("Write an actionable cue for the first exercise")
    return plan


def accept(root, source=None):
    plan = read(Path(source) if source else root/"draft.json")
    validate(plan,read(root/"tracks.json"))
    write(root/"review.json",plan)
    return {"reviewed":True, "lines":len(plan["lines"]), "focus":plan["focus"]}


def lesson(root):
    if not (root/"review.json").is_file():
        raise ValueError("Listen first. Then write a review and run python canto.py review.")
    tracks = read(root/"tracks.json")
    return {**read(root/"session.json"),"plan":validate(read(root/"review.json"),tracks),"tracks":tracks}
