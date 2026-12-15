"""Stage 2: transcribe with word timings, group words into sentences, and find the music.

Output (transcript.json in the video's folder):
  words      [{w, s, e}]                     every spoken word with start/end seconds
  sentences  [{i, s, e, text, w0, w1, music}] w0..w1 index into words
  music      [[start, end], ...]              stretches to keep every clip out of
"""

from __future__ import annotations

import re
import time
import wave
from pathlib import Path

import numpy as np

from . import config, progress
from .ingest import Video
from .util import StudioError, fmt_time, read_json, run, write_json

SENTENCE_END = re.compile(r"[.?!][\"')\]]*$")
MUSIC_MARKERS = re.compile(r"♪|♫|\[(music|singing|applause)\]|\((music|singing)\)", re.I)


def transcribe(video: Video, force: bool = False) -> dict:
    out_path = video.workdir / "transcript.json"
    if out_path.exists() and not force:
        print("  Using the saved transcript.")
        return read_json(out_path)

    wav = video.workdir / "audio16k.wav"
    if not wav.exists():
        print("  Extracting audio...")
        run(["ffmpeg", "-y", "-v", "error", "-i", video.path, "-vn", "-ac", "1", "-ar", "16000", str(wav)])

    skip = intro_skip(video.duration)
    if skip:
        print(f"  Skipping the first {fmt_time(skip)} (welcome, announcements and worship); "
              "the sermon starts well after that.")
    words, segments = _whisper(wav, video.duration, skip)
    if not words:
        raise StudioError("No speech was found in this video.")
    music = find_music(words, segments, _energy_per_second(wav), video.duration, skip)
    sentences = build_sentences(words, music)

    data = {"model": config.WHISPER_MODEL, "words": words, "segments": segments,
            "sentences": sentences, "music": music, "skipped": skip}
    write_json(out_path, data)
    music_total = sum(e - s for s, e in music)
    print(f"  {len(words)} words, {len(sentences)} sentences; "
          f"{len(music)} music section(s) totalling {fmt_time(music_total)} will be left out.")
    return data


def intro_skip(duration: float) -> float:
    """Seconds to leave out at the start. In a full service the sermon starts 25-40
    minutes in, so the welcome and worship set needn't be transcribed. Recordings
    shorter than a full service (an upload of just the sermon) are transcribed whole."""
    skip = config.SKIP_INTRO_MINUTES * 60
    return float(skip) if skip and duration >= config.FULL_SERVICE_MINUTES * 60 else 0.0


# --- Whisper -----------------------------------------------------------------

CHUNK_SECONDS = 600   # transcribe 10 minutes at a time, so a long service fits in memory
CUT_SEARCH = 30       # look this far back from each 10-minute mark for a quiet spot to cut at
_model = None
_model_device = None
_GPU_ERROR = re.compile(r"cublas|cudnn|cudart|cuda|nvrtc|\.dll|\.so", re.I)


def _is_gpu_error(e: Exception) -> bool:
    """A GPU library that is missing or broken. On a PC with an NVIDIA card but no
    CUDA toolkit, faster-whisper picks the GPU and then fails to load cuBLAS/cuDNN."""
    return isinstance(e, (RuntimeError, OSError)) and bool(_GPU_ERROR.search(str(e)))


def _load_model(device: str | None = None):
    """The speech model, loaded once and kept for the next video."""
    global _model, _model_device
    device = device or config.WHISPER_DEVICE
    if _model is None or (device == "cpu" and _model_device != "cpu"):
        try:
            from faster_whisper import WhisperModel
        except ImportError as e:  # pragma: no cover
            raise StudioError("faster-whisper is not installed. Run the Clipping Studio installer again.") from e
        if _model is None:
            print(f"  Loading the speech model ({config.WHISPER_MODEL}); the first run downloads it...")
        try:
            _model = WhisperModel(config.WHISPER_MODEL, device=device, compute_type="int8")
            _model_device = device
        except Exception as e:
            if device == "cpu" or not _is_gpu_error(e):
                raise
            return _use_cpu(e)
    return _model


def _use_cpu(e: Exception):
    """Swap to the CPU after the GPU failed."""
    global _model, _model_device
    print(f"  The graphics card couldn't be used ({str(e).strip()[:120]}); using the CPU instead.")
    _model, _model_device = None, None
    return _load_model("cpu")


def _transcribe_chunk(samples: np.ndarray):
    """Transcribe one chunk, yielding segments as they come, and fall back to the CPU
    if the GPU libraries fail. They load lazily, so the error comes when the first
    segment is decoded rather than when the model loads."""
    kwargs = dict(language="en", word_timestamps=True,
                  condition_on_previous_text=False)  # stops repeated-line loops during songs
    try:
        seg_iter, _info = _load_model().transcribe(samples, **kwargs)
        first = next(seg_iter, None)
    except Exception as e:
        if _model_device == "cpu" or not _is_gpu_error(e):
            raise
        seg_iter, _info = _use_cpu(e).transcribe(samples, **kwargs)
        first = next(seg_iter, None)
    if first is not None:
        yield first
        yield from seg_iter


def _read(f: wave.Wave_read, start: int, count: int) -> np.ndarray:
    f.setpos(start)
    return np.frombuffer(f.readframes(count), dtype=np.int16).astype(np.float32) / 32768


def _quiet_cut(f: wave.Wave_read, mark: int, rate: int) -> int:
    """The quietest moment in the CUT_SEARCH seconds before `mark`, so no word is split."""
    lo = max(0, mark - CUT_SEARCH * rate)
    audio = _read(f, lo, mark - lo)
    hop = rate // 10
    n = len(audio) // hop
    if n < 5:
        return mark
    rms = np.sqrt(np.mean(audio[: n * hop].reshape(n, hop) ** 2, axis=1))
    smooth = np.convolve(rms, np.ones(5) / 5, mode="same")  # a half-second quiet stretch
    return lo + int(np.argmin(smooth)) * hop + hop // 2


def _whisper(wav: Path, duration: float, skip: float = 0.0) -> tuple[list[dict], list[dict]]:
    _load_model()
    words: list[dict] = []
    segments: list[dict] = []
    started, last_pct = time.time(), -10
    with wave.open(str(wav), "rb") as f:
        rate, total = f.getframerate(), f.getnframes()
        pos = min(int(skip * rate), total)
        while pos < total:
            mark = pos + CHUNK_SECONDS * rate
            cut = total if mark >= total - 60 * rate else _quiet_cut(f, mark, rate)
            # Pass decoded samples (16 kHz mono float32) rather than a path, so Whisper
            # doesn't need its own audio decoder.
            samples = _read(f, pos, cut - pos)
            offset = pos / rate
            for seg in _transcribe_chunk(samples):
                segments.append({
                    "s": round(seg.start + offset, 2), "e": round(seg.end + offset, 2), "text": seg.text.strip(),
                    "no_speech": round(seg.no_speech_prob, 3), "logprob": round(seg.avg_logprob, 3),
                })
                if is_hallucination(segments[-1]):
                    continue  # keep the segment for music detection, but not its words
                for w in seg.words or []:
                    token = w.word.strip()
                    if token:
                        words.append({"w": token, "s": round(w.start + offset, 2), "e": round(w.end + offset, 2)})
                done = (seg.end + offset - skip) / max(duration - skip, 1)
                progress.update(min(done, 1.0))
                pct = int(100 * done)
                if pct >= last_pct + 10:
                    last_pct = pct
                    print(f"  Transcribing... {min(pct, 100)}% ({int(time.time() - started)}s)")
            del samples
            pos = cut
    return words, segments


def is_hallucination(seg: dict) -> bool:
    """Whisper invents short lines ("You", "Thank you.") over countdown music or
    silence. They come with a high no-speech score; real speech doesn't."""
    letters = re.sub(r"[^a-z ]", "", seg["text"].lower()).strip()
    if not letters:
        return True
    return seg["no_speech"] > 0.6 and len(letters.split()) <= 3


# --- Music detection ---------------------------------------------------------

def _energy_per_second(wav: Path) -> np.ndarray:
    """Loudness (dB) of each one-second slice of the 16 kHz mono audio."""
    with wave.open(str(wav), "rb") as f:
        rate = f.getframerate()
        audio = np.frombuffer(f.readframes(f.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    n = len(audio) // rate
    if n == 0:
        return np.zeros(0)
    rms = np.sqrt(np.mean(audio[: n * rate].reshape(n, rate) ** 2, axis=1))
    return 20 * np.log10(rms + 1e-6)


def _segment_sounds_sung(seg: dict, words: list[dict]) -> bool:
    if MUSIC_MARKERS.search(seg["text"]) or seg["no_speech"] > 0.6:
        return True
    inside = [w for w in words if w["s"] >= seg["s"] - 0.05 and w["e"] <= seg["e"] + 0.05]
    if len(inside) < 3:
        return False
    span = seg["e"] - seg["s"]
    mean_word = sum(w["e"] - w["s"] for w in inside) / len(inside)
    # Speech runs at ~2.5 words/s with short words; singing stretches each word.
    return mean_word > 0.55 and len(inside) / max(span, 0.1) < 1.6


def find_music(words: list[dict], segments: list[dict], energy: np.ndarray,
               duration: float, skip: float = 0.0) -> list[list[float]]:
    """Mark worship songs and band sections.

    A second counts as music if Whisper's segment there sounds sung (long, drawn-out
    words, a music marker or a high no-speech score), or if the audio is loud while
    nobody is speaking. Short blips are ignored; only stretches of 12 s or more count,
    padded by 2 s on each side to keep clips well clear of the music.
    """
    n = int(np.ceil(duration))
    if n == 0:
        return []
    raw = np.zeros(n, dtype=bool)
    has_words = np.zeros(n, dtype=bool)
    for w in words:
        has_words[int(w["s"]): min(n, int(np.ceil(w["e"])))] = True
    for seg in segments:
        if _segment_sounds_sung(seg, words):
            raw[int(seg["s"]): min(n, int(np.ceil(seg["e"])))] = True

    if len(energy):
        energy = np.pad(energy, (0, max(0, n - len(energy))), constant_values=-120)[:n]
        speech_level = np.median(energy[has_words]) if has_words.any() else -20
        raw |= (~has_words) & (energy > speech_level - 10)

    raw[: int(skip)] = False  # not transcribed, so nothing to judge there

    # Majority vote over an 11 s window smooths out stray seconds.
    smooth = np.convolve(raw.astype(float), np.ones(11) / 11, mode="same") > 0.5

    regions: list[list[float]] = []
    i = 0
    while i < n:
        if smooth[i]:
            j = i
            while j < n and smooth[j]:
                j += 1
            if regions and i - regions[-1][1] < 8:  # merge gaps under 8 s
                regions[-1][1] = j
            else:
                regions.append([i, j])
            i = j
        else:
            i += 1
    # Pad each side by up to 2 s, but only through seconds where nobody is speaking,
    # so the first and last words of the sermon aren't swallowed.
    out = []
    for s, e in regions:
        if e - s < 12:
            continue
        for _ in range(2):
            if s > 0 and not has_words[s - 1]:
                s -= 1
            if e < n and not has_words[e]:
                e += 1
        out.append([round(float(s), 2), round(min(duration, float(e)), 2)])
    return out


# --- Sentences ----------------------------------------------------------------

def build_sentences(words: list[dict], music: list[list[float]]) -> list[dict]:
    sentences: list[dict] = []
    start = 0
    for i, w in enumerate(words):
        last = i == len(words) - 1
        gap = 0 if last else words[i + 1]["s"] - w["e"]
        length = i - start + 1
        if last or SENTENCE_END.search(w["w"]) or gap > 1.2 or length >= 45:
            chunk = words[start: i + 1]
            s, e = chunk[0]["s"], chunk[-1]["e"]
            overlap = sum(max(0, min(e, me) - max(s, ms)) for ms, me in music)
            sentences.append({
                "i": len(sentences), "s": s, "e": e,
                "text": " ".join(x["w"] for x in chunk),
                "w0": start, "w1": i,
                "music": bool(overlap > 0.3 * max(e - s, 0.1)),
            })
            start = i + 1
    return sentences
