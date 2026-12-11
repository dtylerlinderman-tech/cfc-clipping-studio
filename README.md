# CFC Clipping Studio

Turns a Sunday sermon recording into ready-to-post vertical clips with captions.
This is **Phase 1** of the build plan: the core pipeline, run from the command line.
The web app (Phase 2), brand kit (Phase 3), other modes and export (Phase 4) and the
volunteer hand-off (Phase 5) come next.

## What it does

```
python clip.py <youtube-link-or-video-file>
```

1. **Gets the video**: downloads the YouTube link with `yt-dlp` (up to 1080p) or copies a local file.
2. **Transcribes it** on this computer with `faster-whisper`, with a time for every word, and marks the music (worship songs, band) so no clip includes it.
3. **Chooses moments**: sends only the transcript text to Claude, which picks the 3–5 strongest 30–90 second moments and writes a hook title, emphasis words, a reason and a score for each.
4. **Cleans the cuts**: every clip starts and ends on a whole sentence, in the pause between words; anything touching music is trimmed out or dropped.
5. **Renders**: 9:16 at 1080×1920, with the crop following the speaker's face, white captions 2–3 words at a time, H.264/AAC MP4.

Clips land in `media/<date>_<sermon-title>/clips/`, named
`YYYY-MM-DD_sermon-title_01_hook-title.mp4`, with a `clips.json` listing the hook title,
reason and score of each.

## Set up (once)

Needs Python 3.10+ and ffmpeg. On the Apple Silicon Mac:

```
brew install python ffmpeg
cd clipping-studio
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # optional: put a Claude API key in .env (see below)
```

The first run downloads the speech model (about 500 MB for `small.en`).

## Two ways to ask Claude

The app needs Claude for two judgement calls: which moments make good clips, and
where the sermon starts and ends. Everything else runs free on this computer.

- **Paste (no key; the default until a key is set up).** At the "Choosing moments" or
  "Finding the sermon" step, the app copies a ready-made prompt and opens claude.ai.
  Paste it into a new chat, send it, click the copy button under Claude's reply, and
  press Enter in the terminal. If the reply breaks a rule, the app copies a short
  fix-up message to paste into the same chat. This uses your normal Claude plan.
- **API (no extra steps).** Put `ANTHROPIC_API_KEY` in `.env`, or run `ant auth login`
  once. The app then asks Claude by itself. It costs a few cents per sermon on a
  separate, pay-as-you-go Claude Console account.

Set `AI_MODE=paste` or `AI_MODE=api` in `.env` to force one. Either way the reply is
saved (`moments.json`, `sermon.json`), so re-running never asks twice unless you pass
`--reselect`. You can also save Claude's reply as `moments-reply.txt` or
`sermon-reply.txt` in the sermon's media folder, and the next run picks it up.

## Run it

```
source .venv/bin/activate
python clip.py "https://www.youtube.com/watch?v=..."
python clip.py ~/Movies/sermon.mp4 --title "Bloom Where You're Planted"
```

### Full sermon from a livestream

Cuts just the sermon out of the full uploaded service, so it can be re-uploaded on its own:

```
python clip.py "https://www.youtube.com/watch?v=..." --mode sermon
python clip.py "https://www.youtube.com/watch?v=..." --mode sermon --start 32:10 --end 1:14:05
```

Claude reads the whole service transcript and picks the first and last sentence of the
message, leaving out worship, the welcome, announcements, offering and the dismissal
(the preacher's closing prayer stays in). Check the "Starts" and "Ends" lines it prints;
if they are off, re-run with `--start` / `--end` to set the times by hand (no Claude
call). The result keeps the original 16:9 frame, cut on sentence boundaries with short
audio fades, in `media/<date>_<title>/sermon/`:

- `..._full-sermon.mp4`: the video to upload
- `..._full-sermon.srt`: captions to add on YouTube (Subtitles > Upload file)
- `..._full-sermon.txt`: suggested title and description

It warns if music shows up inside the sermon or if the sermon is under 8 minutes.

Useful options:

| Option | What it does |
| --- | --- |
| `--count 3` | Ask for 3 clips instead of 5 |
| `--reselect` | Ask Claude for new choices (otherwise the saved `moments.json` is re-used) |
| `--moments file.json` | Use your own clip choices instead of asking Claude |
| `--retranscribe` | Transcribe again (e.g. after changing `WHISPER_MODEL`) |
| `--no-render` | Stop after listing the clips |

Each stage saves its result (`video.json`, `transcript.json`, `moments.json`) in the
sermon's media folder, so re-running only redoes what is missing. To fix a clip by
hand, edit its `start_sentence` / `end_sentence` or `hook_title` in `moments.json` and
run the same command again.

## Choices made where the plan left them open

- **Python CLI first, no UI**: Phase 1 per the plan.
- **Transcription**: `faster-whisper`, model `small.en`, run on the CPU with int8. On Apple Silicon this is the simplest install (no compiling) and should handle a 45-minute sermon in well under 10 minutes. Set `WHISPER_MODEL=medium.en` in `.env` for better accuracy at about twice the time.
- **Claude picks sentences, not seconds**: Claude returns the numbers of the first and last sentence of each moment; the app turns them into the required `start` / `end` times. This guarantees no clip starts or ends mid-sentence. `moments.json` still has every field the plan requires (`start`, `end`, `hook_title`, `emphasis_words`, `reason`, `score`).
- **Model**: `claude-sonnet-5-5`, as the plan's "Sonnet tier". Change with `CLAUDE_MODEL` in `.env`. The reply is checked against a schema and the plan's rules (length, hook under 8 words, 2–6 emphasis words, no music); if anything fails, Claude is asked once to fix it. The request also turns on Anthropic's server-side fallback, so if a safety check declines it, the API retries on a suitable fallback model instead of failing.
- **Music detection without an extra AI model**: a second counts as music if Whisper's text there sounds sung (long, drawn-out words, a `♪` marker, or a high no-speech score), or if the audio is loud while no one speaks. Only stretches of 12 seconds or more count, and each is padded by 2 seconds. Sentences in music are marked `[MUSIC]` for Claude and are cut out again in step 4, so the rule is enforced twice.
- **Filler words** (um, uh) are left out of the captions but kept in the audio; removing pauses and fillers from the audio belongs to "Just add captions" mode in Phase 4.
- **Caption font**: Arial Bold for now (installed on every Mac). The brand kit in Phase 3 adds CFC's fonts and colours.
- **Encoding**: `libx264`, CRF 20, `veryfast`, AAC 160 kbps, `+faststart` for quick playback on phones.
- **Full-sermon mode** (added at Tyler's request, beyond the original plan) re-encodes rather than copying the streams, so the cut lands on the exact word; a 45-minute sermon takes a few minutes. Captions go in a separate `.srt` instead of being burned in, so viewers can turn them off on YouTube.
- **Face tracking** uses OpenCV's built-in face detectors (front and side views) 4 times a second, falls back to following movement against the empty stage when the face is turned away, smooths the path over about 2 seconds, and jumps instead of panning at camera cuts. Set `FACE_TRACK=off` in `.env` for a plain centre crop. OpenCV is pinned below 5.0 because 5.0 dropped these detectors.
- **Made-up words**: Whisper sometimes "hears" a lone "You" or "Thank you." over the pre-service countdown. Short lines it rates as probably not speech are left out of the transcript.
- **Music padding** extends each music section by up to 2 seconds, but only through silence, so the first and last spoken words are never swallowed.

## Known limits in Phase 1

- Face tracking (pulled forward from Phase 3) follows one speaker. On a two-person shot it follows the larger face, and on a full-screen slide it holds its last position, so a scripture slide can be cut off at the sides.
- A 1080p wide source cropped to 9:16 is upscaled from about 608×1080, so it is a little soft. A 4K source would look sharper but downloads more slowly.
- Music detection is tuned on a synthetic test so far. Check it on two or three real CFC services (including one with worship before and after the message) and adjust the thresholds in `studio/transcribe.py` if it misses or over-marks.

## Files

| File | Stage |
| --- | --- |
| `clip.py` | Command-line entry point |
| `studio/ingest.py` | 1. Download or import |
| `studio/transcribe.py` | 2. Transcribe, sentences, music detection |
| `studio/selection.py` | 3. Claude moment selection |
| `studio/cut.py` | 4. Clean cuts |
| `studio/render.py` | 5. Crop, captions, encode |
| `studio/sermon.py` | Full-sermon mode: find, cut, captions file |
| `studio/ai.py` | Asking Claude: API or paste, with checks and one retry |
| `studio/config.py` | Settings (read from `.env`) |
