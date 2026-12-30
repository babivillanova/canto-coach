# Canto

**An English or Brazilian Portuguese singing lesson with your own recording and a live Codex coach.** Start with a song, choose a speaking voice and work on one phrase at a time. No bundled songs, music service or separate API key.

[Português](#em-português) · [Instructor instructions](AGENTS.md) · [Room protocol](docs/PROTOCOL.md) · [Voice credits](docs/VOICES.md)

## Start a lesson

Open a **local Codex session** on the computer where you will sing. Send this link with the short instruction below. Codex should take care of setup, ask for your preferences and stay with you during practice.

> https://github.com/babivillanova/canto-coach
>
> Start a new singing lesson with me. Read AGENTS.md, set up Canto locally and guide me through the lesson.

**For an agent opening this link** — start with [AGENTS.md](AGENTS.md). Ask the student to choose English or Portuguese. If they have already chosen, offer voices next. Keep the first listening assessment in chat. Open the browser room after that assessment.

1. Choose the language of the lesson. The song can be in another language.
2. Listen to voice previews and choose a coach voice. Captions are available.
3. Attach a reference audio file or give the agent a local path. A short excerpt works well. Supply lyrics if you want exact words on the board.
4. Optionally add your own attempt. Without a take, your first live performance sets the baseline.
5. Read the coach's first assessment in the chat. Open the room, put on headphones, click **Start lesson** and allow microphone access. Wait for calibration. Sing the selected line or speak to the coach.

A link by itself may open the project without starting a lesson. The short instruction above makes your intent explicit. This is a local application. To use the live coach you need a Codex environment able to run local commands, keep the room open, receive audio through tools and continue polling during the lesson. The app does not create a second assistant or charge a separate model API. Your normal Codex usage applies.

## In the room

- **Lesson board** — pick a lyric, mark a word for more weight, a lighter attack, a sustained vowel, a pitch adjustment or a breath. Edit the phrase, cue and starting note with the pencil.
- **First listen** — the coach's assessment and the current exercise remain next to the lyrics. The coach can change the board while you work.
- **Listen side by side** — compare the reference with an initial take, a live attempt or a take you saved. Loop a phrase, slow down playback and hear the recordings in sequence.
- **Pitch and piano** — compare estimated contours, hear a key and practice your entrance. Background instruments and noise can confuse pitch tracking. The chart aligns detected beginnings. It does not time-stretch the performance or assess vocal health.
- **Quick responses** — shorter pauses for individual phrases. Longer pauses give more time for breaths. The optional single-note and phrase-entry drills deliver local feedback when the signal is clear. Timing history separates local responses from the coach.
- **Pause** or press **Esc** to turn off capture. Save an attempt before pausing if you want it to survive. The **Practice** button means the live coach is offline. Ask the agent to reconnect, then pause and restart to join.

## Em português

Abra uma sessão local do Codex no computador onde você vai cantar. Envie a mensagem abaixo.

> https://github.com/babivillanova/canto-coach
>
> Comece uma aula de canto comigo. Leia o AGENTS.md, prepare o Canto neste computador e conduza a aula em português.

Escolha a voz, envie o áudio original e, se quiser, uma tentativa sua. Você pode incluir a letra para marcar as palavras com precisão. O professor faz a primeira análise no chat e prepara a lousa. Sem tentativa anterior, a primeira gravação ao vivo vira a referência para acompanhar seu progresso.

Use fones. Quando o professor estiver conectado, clique em **Começar aula** e permita o microfone. Espere a medição do ruído antes de cantar. Você pode conversar, ouvir o original, comparar tentativas, tocar notas no piano e repetir a frase com um ajuste por vez. **Praticar** indica que o professor está desconectado. **Esc** pausa o microfone. Guarde a tentativa antes de pausar para não perdê-la.

## Local setup for the agent

Use Python 3.10 or newer with venv and pip. Python 3.11–3.12 and a recent desktop Chrome or Edge are good starting points. Replace `python` with `python3` or `py -3` where appropriate. The first run needs internet for packages and any chosen voice. No Node build, Docker, GPU, external FFmpeg installation or hosted app is required.

```sh
git clone https://github.com/babivillanova/canto-coach.git
cd canto-coach
python canto.py setup
python canto.py doctor
python canto.py voices --lang en
```

The launcher manages a project-local virtual environment. Use `python canto.py setup piper` for Amy, Lessac or Faber, or `python canto.py setup erinome` for Portuguese voice A. Weights are fetched on first preview or use. For a lightweight setup choose `system` (local browser voices when available) or `text`. See [voice options and downloads](docs/VOICES.md).

The agent prepares the media, listens, writes the plan as described in the [protocol](docs/PROTOCOL.md), then runs the room. Use actual local paths and omit `--attempt` when there is no take. Each prepare creates a separate lesson. Use `info` and `--session ID` to resume an existing one.

```sh
python canto.py prepare --lang en --voice system --original "/path/to/reference.wav" --attempt "/path/to/take.mp3"
python canto.py info
# The coach now listens, shares an assessment and edits the private draft.
python canto.py review
python canto.py serve --open
```

Use local WAV, MP3, FLAC or M4A audio up to 15 minutes. The app makes mono working copies at 24 kHz. Imported recordings are never modified. Lesson ports default to 19546 (student) and 19547 (private control). If busy, set `CANTO_PORT` to a free adjacent pair's first port for all commands. Do not expose either port to the internet.

### Privacy and storage

- Local data lives in `~/.canto-coach/` outside the checkout. Set `CANTO_HOME` to another private folder **outside** the checkout if needed. Each `lessons/<id>/` contains the imported audio copies, draft, pitch traces, review and explicitly saved takes. Models and previews are separate.
- In guided mode the student consents by starting the lesson. Spoken and sung clips after pauses and active board context reach the current Codex session. Local shortcuts and confidently resolved local drills stay in the room. In individual practice no mic audio goes to the instructor. The app never pushes student data to GitHub.
- Mic forwarding pauses during playback. A maximum of 18 transient clips remain in room memory. Pause, stop or disconnect clears them. Browser edits and recent latency numbers use local storage. Imported material and saved takes persist until you remove them. The app cannot erase content already shared with Codex. Do not use this on a shared, untrusted computer.
- The instructor contact timeout is 75 seconds. A session is limited to 30 minutes. Stop on discomfort and avoid pushing the voice.

### Verification

From the repository root after setup, run `.venv/bin/python -B test_room.py` on macOS/Linux or `.venv\Scripts\python.exe -B test_room.py` on Windows. The suite uses generated tones and a temporary profile. It checks both language branches, with and without a take, review validation, A/B media access, pitch, guided and private sessions, recording, timing and shutdown. No microphone, real songs or remote inference are used.

## How it works

The active Codex session conducts the lesson and decides what to work on. A loopback Python server and browser handle the editable board, mic, piano and playback. The server analyzes 40 ms frames, identifies pauses and delivers guided audio to the agent through a private controller. The agent can reply with speech, an annotation, a playback request or a combination. The coach voice is synthesized locally. See [AGENTS.md](AGENTS.md) for the teaching workflow and [docs/PROTOCOL.md](docs/PROTOCOL.md) for the full contract.
