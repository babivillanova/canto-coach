"""Command-line surface for a local singing coach."""
import argparse
import asyncio
import base64
import http.client
import json
import os
from pathlib import Path
import sys

from settings import HOME, HOST, PORT


def show(value):
    print(json.dumps(value, ensure_ascii=False, allow_nan=False), flush=True)


def request(data):
    conn = http.client.HTTPConnection(HOST, PORT+1, timeout=32)
    try:
        conn.request("POST", "/control", json.dumps(data), {"Content-Type":"application/json","X-Lesson":"control"})
        response = conn.getresponse()
        payload = response.read()
        if response.status != 200:
            raise ValueError(f"Room control returned {response.status}. Keep just one listener running.")
        return json.loads(payload)
    finally:
        conn.close()


def cli():
    os.umask(0o077)
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Canto · local, agent-guided singing lessons")
    commands = parser.add_subparsers(dest="cmd", required=True)
    for key in ("voices", "preview", "prepare", "info", "clip", "review", "serve", "ctl", "pipe", "doctor"):
        sub = commands.add_parser(key)
        if key in ("voices", "preview", "prepare"):
            sub.add_argument("--lang", choices=("en", "pt"), required=True)
        if key in ("preview", "prepare"):
            sub.add_argument("--voice", required=True)
        if key in ("info", "clip", "review", "serve"):
            sub.add_argument("--session")
        if key == "prepare":
            sub.add_argument("--original", type=Path, required=True)
            sub.add_argument("--attempt", type=Path)
            sub.add_argument("--title")
        if key == "clip":
            sub.add_argument("track", choices=("reference","attempt"))
            sub.add_argument("--start", type=float, default=0)
            sub.add_argument("--seconds", type=float, default=20)
        if key == "review":
            sub.add_argument("--file")
        if key == "serve":
            sub.add_argument("--open", action="store_true")
            sub.add_argument("--voice", help="Override the lesson voice for this run.")
        if key == "ctl":
            sub.add_argument("op", nargs="?", default="state", choices=("state","metrics","ready","listen","reply","away","end"))
            sub.add_argument("--timeout", type=int, default=20)
            sub.add_argument("--text")
            sub.add_argument("--num", type=int)
            group = sub.add_mutually_exclusive_group()
            group.add_argument("--file")
            group.add_argument("--b64")
    a = parser.parse_args()
    if a.cmd == "pipe":
        for line in sys.stdin:
            if line.strip():
                show(request(json.loads(line)))
        return
    if a.cmd == "ctl":
        if a.file:
            data = json.loads(Path(a.file).read_text("utf-8-sig"))
        elif a.b64:
            data = json.loads(base64.b64decode(a.b64))
        else:
            data = {k:v for k,v in {"op":a.op, "text":a.text, "num":a.num, "timeout":a.timeout}.items() if v is not None}
        show(request(data))
        return
    import project
    import voices
    if a.cmd == "doctor":
        import aiohttp
        from ear import ffmpeg
        show(dict(python=sys.version.split()[0], home=str(HOME), aiohttp=aiohttp.__version__, ffmpeg=ffmpeg(), port=PORT))
    elif a.cmd == "voices":
        show(voices.choices(a.lang))
    elif a.cmd == "preview":
        show(dict(preview=str(voices.preview(a.voice,a.lang))))
    elif a.cmd == "prepare":
        show(project.prepare(a.original,a.attempt,a.lang,a.voice,a.title))
    else:
        root = project.private_dir(a.session)
        if a.cmd == "info":
            show(project.summary(root))
        elif a.cmd == "review":
            show(project.accept(root,a.file))
        elif a.cmd == "clip":
            from ear import mp3, describe
            if not (0 <= a.start < project.LIMIT and .2 <= a.seconds <= 30):
                raise ValueError("Choose 0.2–30 seconds and a valid starting point.")
            x = project.decode(root/(a.track+".mp3"),a.start,a.seconds)
            show(dict(track=describe(x), audio=base64.b64encode(mp3(x)).decode()))
        elif a.cmd == "serve":
            import server
            data = project.lesson(root)
            if a.voice:
                if a.voice not in voices.choices(data["lang"]):
                    raise ValueError("Unsupported voice for this language")
                data["voice"] = a.voice
            try:
                asyncio.run(server.main(root,data,a.open))
            except KeyboardInterrupt:
                pass
