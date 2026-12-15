# CFC Clipping Studio

Turns a Sunday sermon recording into ready-to-post vertical clips with branded
captions, or cuts the full sermon out of a livestream, and makes the YouTube
thumbnail and clip covers, or mines 4–8 minute highlights, or makes a whole weekly
content pack (the full sermon, the 3–5 strongest reels, a quote graphic, a carousel
and a long YouTube clip, with captions). Phases 1–3 of the build plan are done, plus highlights and the weekly
pack. *Just add captions* and the volunteer hand-off (Phase 5) come next.

## Installing

To use Clipping Studio on a Windows PC or a Mac, follow [INSTALL.md](INSTALL.md):
paste one line into PowerShell or Terminal (or download the ZIP and run **Install on
Windows** or **Install on Mac**), and open the **Clipping Studio** shortcut. The installer (in `installer/`) sets up its own Python,
packages, ffmpeg, the CFC fonts and the speech model, for the current user only.
Running it again updates the app and keeps the library.

To release a new version, bump `VERSION` and push to `main`. Installed copies show an
**Update now** bar within the hour (or straight away with **Check for updates**); the
button downloads `main` and runs its installer. The repository must stay public for
this and for the one-line install.

## The web app (from a source checkout)

```
source .venv/bin/activate
python app.py
```

It opens http://localhost:8765 in your browser. Keep the terminal window open while
you work; close it (or press Ctrl+C) to stop. Only this computer can reach the app.

- **Add a video**: paste a YouTube link or upload a file, optionally give the sermon
  title, and pick **Clip this** (vertical clips), **Full sermon** (the sermon cut out
  of the livestream), **Mine for highlights** (wide 4–8 minute passages) or
  **Weekly pack**. *Just add captions* is shown as "Coming soon".
- **Library**: every video, newest first, with live status (Downloading,
  Transcribing, Choosing, Needs you, Rendering, Ready), a progress bar and clip
  counts. From here: open, run again (find new clips, or find the full sermon) or
  delete (removes the download, transcript and clips; it asks first).
- **Review**: live progress while it works. In paste mode a yellow box appears at the
  AI step with a **Copy the prompt** button, a choice of chat (Claude, ChatGPT, Gemini
  or another), a link to it and a box to paste the reply into (see "Two ways to ask
  Claude"). Then, for each clip:
  - watch it, see Claude's score and reason;
  - **trim** by clicking a word in the transcript (first the start, then the end) or
    dragging the handles on the timeline. Handles snap to whole words, music is
    crossed out and can't be picked, and **Preview trim** plays the new range from
    the original video before you commit;
  - edit the **hook title** and **emphasis words**;
  - **Save** (re-renders the clip if the range changed, about a minute), then
    **Approve** or **Reject**;
  - check the clip's **cover** (made automatically after it renders): change its
    words or label, pause the clip on a better moment and click **Use the frame the
    video is paused on**, and download it.

  For a full sermon: watch it, edit the YouTube title and description, move the
  start or end by clicking a word, download the video, `.srt` and `.txt`, and check
  its **YouTube thumbnail** the same way as a cover.

  **Series cover**: pick the sermon series at the top of the page (or on Add a
  video), or add a new one with its cover image. The series artwork becomes the
  background of the thumbnail and covers, so they change with each series. A new
  video starts with the series last week's video used.

  **Re-render all clips** (above the clips) renders them again with the current brand
  kit, keeping trims, titles and approvals.
- **Brand kit**: the look of every clip. Caption font, size, colours (text, the word
  being spoken, emphasis words), words per line, height, a dark box behind the words
  or not, ALL CAPS; the hook title's font, colours, how long it shows and where; and
  the logo, its size, opacity and corner. A live preview shows a frame from your
  latest clip with the settings applied, drawn by the same code that renders clips.
  Upload a font (.ttf, .otf, .woff) or a logo (a PNG with a transparent background).
  **Reset to CFC defaults** puts it back.

- **Weekly pack**: everything from one sermon. First the full sermon is found (for a
  full service; a sermon-only recording is used whole) and cut for YouTube, as in
  **Full sermon** mode. One AI call then picks the rest (never the worship music): the
  3–5 strongest 30–90 second reels (as many as the sermon has truly strong moments, no
  two overlapping), one quote in the preacher's own words, a 3–5 point carousel and the
  best 4–8 minute passage for YouTube, with a caption for each, plus the full sermon's
  YouTube title and description when the AI didn't already find the sermon. Nothing is
  tied to a day. The video page lists the posts in order: full sermon, reels, quote,
  carousel, long clip, each with Approve or Reject, its caption (edit, save, copy) and
  **Regenerate** (a different pick for just that post). The full sermon is trimmed,
  retitled and given its thumbnail in the Full sermon section below the pack. Reels and
  the long clip are trimmed and retitled like any clip and get a cover or thumbnail. The
  quote graphic (4:5) and carousel (4:5: title slide, one slide per point, closing
  slide with the church name, service times and website) are drawn from HTML with
  Playwright in the brand fonts and colours; edit the words and **Save and remake**.
  Every pick is a suggestion until approved. **Export approved posts** copies them to
  `media/weekly-packs/<date>_<passage>/` with each file numbered in that order
  (`1_full-sermon_…`, `2_reel_…`, … `_quote.png`, `_carousel_01.png` …, `_youtube_long_…`)
  and a `pack-contents.txt` with the title and caption (or YouTube description) of each;
  **Download zip** gets the folder. The closing-slide details are set once at the top of
  the pack and apply to every pack.

Work is saved as it goes. If the app is closed mid-way, anything unfinished picks up
again the next time it starts (the download and transcript are never redone).
Sermons processed earlier with `clip.py` show up in the Library automatically.

## What it does

```
python clip.py <youtube-link-or-video-file>
```

1. **Gets the video**: downloads the YouTube link with `yt-dlp` (up to 1080p) or copies a local file.
2. **Transcribes it** on this computer with `faster-whisper`, with a time for every word, and marks the music (worship songs, band) so no clip includes it.
3. **Chooses moments**: sends only the transcript text to Claude, which picks the 3–5 strongest 30–90 second moments and writes a hook title, emphasis words, a reason and a score for each.
4. **Cleans the cuts**: every clip starts and ends on a whole sentence, in the pause between words; anything touching music is trimmed out or dropped.
5. **Renders**: 9:16 at 1080×1920, with the crop following the speaker's face and the brand kit's look: captions 2–4 words at a time with the spoken word highlighted and the emphasis words in an accent colour, the hook title over the first seconds, and the logo. H.264/AAC MP4.
6. **Covers** (web app): a 1080×1920 cover for each clip and, for a full sermon, a 1280×720 YouTube thumbnail, in `media/<date>_<sermon-title>/thumbnails/`.

Clips land in `media/<date>_<sermon-title>/clips/`, named
`YYYY-MM-DD_sermon-title_01_hook-title.mp4`, with a `clips.json` listing the hook title,
reason and score of each.

**Saving space** (web app): once a video's clips, sermon, covers and thumbnails are all made, the
full YouTube download (`source.mp4`) is deleted; the transcript and everything made from it stay.
A later trim, re-render, new cover frame or Run again downloads it once more on its own. Videos
uploaded from a file keep their copy, since there is nowhere to get them back from. Videos
already in the Library are tidied the next time the app starts.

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
  "Finding the sermon" step, the app gives you a ready-made prompt (in the web app,
  a **Copy the prompt** button; on the command line it is copied for you and your chat
  opens). Paste it into a new chat in **Claude, ChatGPT or Gemini** (or any other AI
  chat), send it, click the copy button under the reply, and paste the reply back (web
  app: into the box, then **Send the reply**; command line: press Enter). If the reply
  breaks a rule, you get a short fix-up message to paste into the same chat. This uses
  your normal plan with that chat. Pick the chat in the yellow box or on the Add a
  video page; it is remembered (`CHAT_APP` in `.env` sets the starting choice). The
  reply reader copes with each chat's habits: a ```json block or bare JSON, words
  before or after it, trailing commas and curly quotes.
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
- **Web app with no build step**: the plan suggested Next.js or React + Tailwind. The screens are plain HTML, CSS and JavaScript served by FastAPI instead, so the Mac needs no Node.js, nothing to compile, and it works offline. Colours come from the CFC brand sheet.
- **Job queue**: two worker threads inside the app, no Redis or RQ. One takes each new video through the pipeline, one at a time; the other re-renders single clips after a trim, so edits don't wait behind a long transcription. Pages check for progress every 2 seconds.
- **Storage**: SQLite (`media/studio.db`) for videos, clips and review choices; the files stay in `media/<date>_<title>/` as before.
- **Paste mode in the web app**: while a video waits for the AI's reply it holds the pipeline worker, so a second video added meanwhile starts once the reply is in.
- **Trims** snap to whole words and then into the pause around them, like the automatic cuts. A trimmed clip can be 5–180 seconds (the page notes when it is outside 30–90) and may never overlap music; the server refuses it otherwise.
- **Hook title and emphasis edits** are saved and rename the clip's file (the file name carries the hook title). Click Save to re-render with the new hook title and emphasis colours.
- **Transcription**: `faster-whisper`, model `small.en`, run on the CPU with int8. On Apple Silicon this is the simplest install (no compiling) and should handle a 45-minute sermon in well under 10 minutes. Set `WHISPER_MODEL=medium.en` in `.env` for better accuracy at about twice the time.
- **Claude picks sentences, not seconds**: Claude returns the numbers of the first and last sentence of each moment; the app turns them into the required `start` / `end` times. This guarantees no clip starts or ends mid-sentence. `moments.json` still has every field the plan requires (`start`, `end`, `hook_title`, `emphasis_words`, `reason`, `score`).
- **Model**: `claude-sonnet-5-5`, as the plan's "Sonnet tier". Change with `CLAUDE_MODEL` in `.env`. The reply is checked against a schema and the plan's rules (length, hook under 8 words, 2–6 emphasis words, no music); if anything fails, Claude is asked once to fix it. The request also turns on Anthropic's server-side fallback, so if a safety check declines it, the API retries on a suitable fallback model instead of failing.
- **Music detection without an extra AI model**: a second counts as music if Whisper's text there sounds sung (long, drawn-out words, a `♪` marker, or a high no-speech score), or if the audio is loud while no one speaks. Only stretches of 12 seconds or more count, and each is padded by 2 seconds. Sentences in music are marked `[MUSIC]` for Claude and are cut out again in step 4, so the rule is enforced twice.
- **Filler words** (um, uh) are left out of the captions but kept in the audio; removing pauses and fillers from the audio belongs to "Just add captions" mode in Phase 4.
- **Brand kit defaults** (CFC brand sheet): captions in Circular Std Medium, white, with the spoken word in light blue (#AED2D3) and emphasis words in a light tint of CFC red (#F2B8B3; the full red is hard to read on video), on a navy (#013440) box at 80%; the hook title in Quincy CF Bold, white on navy, for 2.5 seconds; the white Christ Fellowship logo at the top centre. The kit is stored in the database, so a change applies to every clip rendered after it.
- **Caption safe zones**: captions sit 27% up from the bottom, with a wider right margin, to stay clear of the like, comment and share buttons on Reels and Shorts.
- **Fonts**: the CFC fonts live in `fonts/` (copied from the church's website and kept out of git because they are licensed). The subtitle renderer can't read web fonts, so `.woff` files are converted to `.ttf` automatically (with `fonttools`). If the fonts folder is missing, captions fall back to Arial Bold.
- **Thumbnails** follow Lakepointe's sermon thumbnails (agreed Dec 11) in CFC's fonts: the speaker cut out from the stage (with `rembg`; its 176 MB model downloads the first time), a short title stacked with the key words biggest in Quincy CF Bold, a small Circular Std label, a thin frame and the CFC cross. The background is the series cover image when the sermon has one, otherwise navy (or light). The app makes a first guess at the words (the hook title, or the sermon title after any "Series:" prefix) and picks the frame with the clearest, sharpest face; both can be changed.
- **Encoding**: `libx264`, CRF 20, `veryfast`, AAC 160 kbps, `+faststart` for quick playback on phones.
- **Full-sermon mode** (added at Tyler's request, beyond the original plan) re-encodes rather than copying the streams, so the cut lands on the exact word; a 45-minute sermon takes a few minutes. Captions go in a separate `.srt` instead of being burned in, so viewers can turn them off on YouTube.
- **Face tracking** uses OpenCV's built-in face detectors (front and side views) 4 times a second, falls back to following movement against the empty stage when the face is turned away, smooths the path over about 2 seconds, and jumps instead of panning at camera cuts. Set `FACE_TRACK=off` in `.env` for a plain centre crop. OpenCV is pinned below 5.0 because 5.0 dropped these detectors.
- **Made-up words**: Whisper sometimes "hears" a lone "You" or "Thank you." over the pre-service countdown. Short lines it rates as probably not speech are left out of the transcript.
- **Music padding** extends each music section by up to 2 seconds, but only through silence, so the first and last spoken words are never swallowed.

## Known limits

- Face tracking follows one speaker. On a two-person shot it follows the larger face, and on a full-screen slide it holds its last position, so a scripture slide can be cut off at the sides.
- A 1080p wide source cropped to 9:16 is upscaled from about 608×1080, so it is a little soft. A 4K source would look sharper but downloads more slowly.
- The thumbnail cut-out needs a clear view of the speaker's face; when the chosen frame has none the page says so and you pick another. Busy backgrounds (a band behind the speaker) can leave bits of stage in the cut-out.
- The end card on video clips (name, service times) isn't built yet; the carousel's closing slide carries them for now.
- The quote and carousel images need Microsoft Edge or Google Chrome installed (Playwright drives the browser already on the computer). Without either, run `playwright install chromium` once.
- Music detection is tuned on a synthetic test so far. Check it on two or three real CFC services (including one with worship before and after the message) and adjust the thresholds in `studio/transcribe.py` if it misses or over-marks.

## Files

| File | Stage |
| --- | --- |
| `app.py` | Starts the web app |
| `clip.py` | Command-line entry point |
| `studio/ingest.py` | 1. Download or import |
| `studio/transcribe.py` | 2. Transcribe, sentences, music detection |
| `studio/selection.py` | 3. Claude moment selection |
| `studio/cut.py` | 4. Clean cuts |
| `studio/render.py` | 5. Crop, captions, encode |
| `studio/sermon.py` | Full-sermon mode: find, cut, captions file |
| `studio/ai.py` | Asking the AI: Claude API, or paste into Claude, ChatGPT or Gemini, with checks and one retry |
| `studio/config.py` | Settings (read from `.env`) |
| `studio/web.py` | Web app API (FastAPI) |
| `studio/jobs.py` | Background workers, live progress, the paste step in the browser |
| `studio/db.py` | SQLite store for videos, clips and review choices |
| `studio/progress.py` | Progress reporting from the pipeline stages |
| `studio/brand.py` | Brand kit: settings, fonts, logos, live preview |
| `studio/thumbnails.py` | Sermon YouTube thumbnail and clip covers |
| `studio/pack.py` | Weekly pack: the AI call, checks, the post order, export |
| `studio/graphics.py` | Quote graphic and carousel images (HTML drawn with Playwright) |
| `fonts/`, `brand/` | CFC fonts (not in git) and logo files |
| `web/` | The screens: `index.html`, `app.css`, `app.js` |
