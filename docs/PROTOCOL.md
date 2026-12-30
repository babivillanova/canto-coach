# Room protocol

Use this with [AGENTS.md](../AGENTS.md). Commands run from the repository root. The student uses the browser. The coach uses the local control interface in a separate terminal or tool call.

## Private lesson plan

`prepare` returns a private folder, a draft path and a 12-character session ID. `info`, `clip`, `review` and `serve` accept `--session ID`. By default they use the most recently prepared lesson. Each new session has its own source copies, pitch traces and takes.

The coach edits the private `draft.json` directly. Here is a shape example for an invented vowel exercise. The example numbers make sense only for a matching recording.

```json
{
  "title": "Vowel exercise",
  "review": "The reference holds the second vowel for an extra beat. We will check your entrance on the first live take.",
  "goal": "Keep the opening vowel on the piano note.",
  "focus": 0,
  "lines": [
    {
      "start": 0.15,
      "end": 2.7,
      "attempt": null,
      "text": "Ah oh",
      "note": "Carry the second vowel",
      "cue": "Listen once, then sing the two vowels softly.",
      "midi": 60,
      "marks": {"0": "soft", "1": "hold"}
    }
  ]
}
```

- Times are in seconds on each file's own clock. Use `attempt: [0.82, 3.9]` for a matching student interval or null when unavailable. Avoid assuming the recording starts at the same time. Keep passages chronologically ordered. Drop suggested lines for intros or gaps if appropriate. The full track stays accessible.
- `focus` and word numbers start at zero. The UI displays phrase numbers from one. Tokens are split on whitespace. Use one of `up`, `down`, `strong`, `soft`, `hold` or `breath` per marked word. Preserve the student's lyrics and language.
- `midi` is the exercise's starting key, 36–84 inclusive. Middle C is 60. Check against the recording or agree on an exercise note. A default is only a draft.
- `python canto.py review` validates and snapshots the plan. A separate file may be specified with `--file`. `serve` requires a reviewed plan. If changing the plan, revalidate and restart the appropriate server with the mic off.
- The board keeps edits in the browser by lesson ID. The private reviewed plan is the baseline. A changed baseline invalidates the browser's working copy. Preserve current edits when revising the plan.

## Hearing the student

Use an audio-capable host. A received audio event is JSON with `audio` (base64 MP3), `num`, `seconds`, `index`, `scope`, `board` and `track`. The last field contains approximate [Hz, dBFS] pairs at 120 ms intervals. Zero Hz means no reliable estimate. Decode the MP3 and listen. The same decoding works with `clip` during the initial analysis. Keep command output intact, never display a large base64 string. Use shorter clips if the tool truncates it.

In a Codex host that provides JavaScript orchestration with `tools.exec_command`, `audio` and `text`, the following is a **tool example**, not a browser script. Set the command's working directory to your local checkout and use the local Python executable. Use fixed commands with numeric times. Do not interpolate arbitrary media, text or user data into shell syntax.

```js
async function receive(command, workdir) {
  const p = await tools.exec_command({
    cmd: command, workdir, yield_time_ms: 30000, max_output_tokens: 550000
  })
  if (p.exit_code !== 0) throw Error("Check room status and the command exit code")
  const event = JSON.parse(p.output)
  if (event.audio) {
    audio("data:audio/mpeg;base64," + event.audio)
    delete event.audio
  }
  text(event)
  return event
}
// Example call with an absolute workdir
// await receive("python canto.py clip reference --start 0 --seconds 12", workdir)
// await receive("python canto.py ctl listen --timeout 18", workdir)
```

If your host uses an audio attachment API instead, turn the returned bytes into an in-memory `audio/mpeg` attachment. Avoid logging, saving or pasting the raw payload. Do not claim full listening if the host can only process text. In that case give an explicitly limited measurement-based assessment and offer local drills.

## Instructor loop

The student and controller ports default to 19546 and 19547. Only the student page belongs in a browser. Both bind to loopback. Set `CANTO_PORT` consistently across commands to change the pair. The CLI sets the control header. Check the session ID returned by `python canto.py ctl state` against the prepared session. Do this before joining an existing room.

One request at a time. A single control request can reply and wait for the next event. Use a tool timeout over 25 seconds. `listen` waits up to 24 seconds. The room considers the instructor absent after 75 seconds without contact. The server also stops after 30 minutes or on loss of student signal.

| Command | Effect |
| --- | --- |
| `python canto.py ctl state` | Inspect the room without announcing presence |
| `python canto.py ctl ready` | Make the instructor available before the student starts |
| `python canto.py ctl listen --timeout 18` | Wait for one event |
| `python canto.py ctl listen --num 7 --text "Hold the vowel a little longer."` | Reply to a matching take and wait again |
| `python canto.py ctl reply --text "Try once more."` | Speak without polling. Follow with listen promptly |
| `python canto.py ctl metrics` | Read up to 100 guided timing rows in milliseconds |
| `python canto.py ctl end` | End a guided session and turn off capture |
| `python canto.py ctl away` | Mark the instructor absent while idle or in individual practice |

For richer messages, send a UTF-8 JSON object as one line to `python -u canto.py pipe`. Keep this one process alive for the lowest overhead. Read one complete line per request. For hosts without persistent stdin, use `python canto.py ctl --b64 BASE64_OF_UTF8_JSON` or `python canto.py ctl --file PATH` with a private file outside the checkout. For audio events, decode each response as above. Do not send a second listen while one is pending.

Follow this state machine.

1. After ready, start listening immediately. On `idle`, keep listening if you are still in the lesson. When the student is silent, give them space. If they do not join, check in once and go away after a reasonable wait. `practice` means private mode. Explain how to pause and restart in guided mode. Do not attempt to intercept it.
2. On `start`, use the plan's starting phrase. Confirm the student has had about 1.2 seconds of quiet calibration before speaking. Send the first prompt and resume listening in the same operation. Do not manufacture a take ID.
3. On `audio`, listen to the actual sound. Respond to the student's spoken intent. If it is a purposeful sung attempt, mark it with `board.take`. A single correction and a single next action usually work best. If it is background noise, ignore it or advise on the mic. Leave the board intact. Continue the loop without requiring file uploads or chat messages.
4. On `discarded` read the state. Drop stale replies. On `inactive`, `stop`, `pause` or `closed`, stop listening. If the mic is already off, send away. Otherwise end a guided session. If a student asks to stop, send end immediately. On any failure, check state and shut down guided capture before finishing. Do not interfere with private practice.
5. On exit, close the instructor pipe and check that the room is offline. Close your own server when the learner has finished with the interface. Keep it available if they requested individual practice. Give them the session ID for resuming later.

### Example combined reply and listen

Replace both the take ID and phrase index with real values. Only send the fields you need.

```json
{"op":"listen","timeout":18,"num":7,"text":"The opening is steadier. Keep the second vowel at that height.","board":{"index":0,"note":"Keep the pitch level","marks":{"0":"soft","1":"hold"},"midi":60,"take":true},"play":{"midi":60}}
```

- The top-level `text` is spoken and shown in the room, up to 600 characters. `board.text` replaces lyrics, so leave it out unless the student requests an edit. The optional fields `board.cue`, `note`, `midi` and `marks` edit the exercise. Sending marks replaces the map. Merge prior marks first. Set `board.scope` to `line` or `all`.
- `board.take` makes an intentional performance visible in the A/B selector. The student chooses whether to save. The server retains at most 18 recent clips in memory. Saving works before pausing. Repeated saves of a clip are idempotent for that session.
- Choose at most one playback object per reply. Use `{"track":"reference","index":0}`, `{"track":"attempt","index":0}` when supplied, `{"num":7}` for a recent take, `{"midi":60}` for a single key or `{"notes":[60,62,60]}` for a short exercise. Use isolated cues or material actually provided. Never reconstruct missing music. The room pauses mic forwarding during playback.
- If available, set top-level `turnMs` to integer elapsed milliseconds from receiving the last audio event to issuing the matching reply. This includes tool overhead. The server reports queue, preparation, roundtrip and residual communication. Browser latency starts at the last detected active frame and ends at the first scheduled audio buffer or playback event. It excludes physical speaker delay. Local drills, local commands and teacher turns have separate medians.

### Recovery

If a second tab owns the mic, have the student pause there first. A practice-only page means the controller is absent. Run ready, verify state and wait for the student's click. If the selected voice cannot load, switch in Audio settings or relaunch with `serve --voice system` or `serve --voice text`. When a song has backing instruments, treat pitch as a guide. Request a short unaccompanied retry before issuing a precise correction.
