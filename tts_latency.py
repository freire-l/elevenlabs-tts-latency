#!/usr/bin/env python3
"""
tts_latency.py - Measure ElevenLabs text-to-speech latency in Spanish and English.

For every (model, language, voice) combination the script:
  1. calls the streaming TTS endpoint N times (default 3),
  2. measures time to first audio byte (TTFB) and total time,
  3. saves the audio of the last run to output/ as .mp3,
  4. prints a Markdown table with the median of each metric,
     ready to paste into the README.

Usage:
  python tts_latency.py
  python tts_latency.py --runs 5
  python tts_latency.py --models eleven_multilingual_v2
  python tts_latency.py --voices <VOICE_ID_1> <VOICE_ID_2>

Checked against elevenlabs (Python SDK) 2.85.0 and the ElevenLabs docs, Dec 2026.
"""

import argparse
import os
import re
import statistics
import sys
import time
from datetime import date
from importlib.metadata import version
from pathlib import Path

from dotenv import load_dotenv
from elevenlabs.client import ElevenLabs
from elevenlabs.core import ApiError

# The same short message in both languages. It includes an order number,
# a date and times on purpose: that is where models differ most when they
# read text aloud (text normalization).
TEXTS = {
    "es": (
        "Hola, soy tu asistente de voz. Tu pedido 4521 llegará el 23 de diciembre "
        "entre las 9 y las 11 de la mañana. ¿Quieres que te envíe un recordatorio?"
    ),
    "en": (
        "Hi, I'm your voice assistant. Your order 4521 will arrive on December 23 "
        "between 9 and 11 in the morning. Would you like me to send you a reminder?"
    ),
}

# Both models are multilingual (Spanish and English):
#   eleven_multilingual_v2 - quality-oriented; the endpoint's default model.
#   eleven_flash_v2_5      - low-latency model ElevenLabs recommends for voice agents.
DEFAULT_MODELS = ["eleven_multilingual_v2", "eleven_flash_v2_5"]

# 128 kbps MP3 at 44.1 kHz is available on the free plan.
# At a constant 128 kbps, one second of audio is 16,000 bytes,
# which lets us estimate the audio length from the file size.
OUTPUT_FORMAT = "mp3_44100_128"
MP3_BYTES_PER_SECOND = 128_000 / 8

OUTPUT_DIR = Path("output")

# When no --voices are given, prefer the account's own voices in this order:
# Default voices first, then Voice Design voices, then clones.
CATEGORY_RANK = {"premade": 0, "generated": 1, "cloned": 2, "professional": 3}

# Short explanations for the API errors people hit most often when starting out.
ERROR_HINTS = {
    401: "Check ELEVENLABS_API_KEY. If the key has restricted permissions, "
         "give it access to Text to Speech and read access to Voices and Models.",
    429: "Rate or concurrency limit reached. Wait a minute and run again.",
}
VOICE_HINT = (
    "Free accounts can't use Voice Library voices "
    "through the API, and Default voices only exist on accounts created before "
    "March 2026 (they retire on Dec 31, 2026). Create a voice with Voice Design in "
    "the ElevenLabs app, or pass --voices with an ID from My Voices."
)


def parse_args():
    parser = argparse.ArgumentParser(description="ElevenLabs TTS latency benchmark (ES/EN).")
    parser.add_argument("--runs", type=int, default=3,
                        help="calls per combination; the table reports the median (default: 3)")
    parser.add_argument("--models", nargs="+", default=DEFAULT_MODELS,
                        help=f"model IDs to compare (default: {' '.join(DEFAULT_MODELS)})")
    parser.add_argument("--voices", nargs="+", default=None,
                        help="voice IDs to use (default: the first two voices in your account)")
    return parser.parse_args()


def check_models(client, model_ids):
    """Fail early if a model ID doesn't exist or can't do TTS. This call costs no credits."""
    available = {m.model_id: m for m in client.models.list()}
    for model_id in model_ids:
        model = available.get(model_id)
        if model is None or not model.can_do_text_to_speech:
            tts_models = sorted(m for m, info in available.items() if info.can_do_text_to_speech)
            sys.exit(f"Model '{model_id}' can't be used for text to speech on this account.\n"
                     f"Available TTS models: {', '.join(tts_models)}")


def short_name(name):
    """'Talia - Warm Soft Guide' -> 'Talia' (keeps the table narrow)."""
    return name.split(" - ")[0].strip()


def pick_voices(client, wanted_ids, count=2):
    """
    Return a list of (voice_id, display_name).

    Voices are discovered at runtime instead of hardcoded, because the classic
    Default voice IDs from older docs are not available on newer accounts.
    This call costs no credits.
    """
    voices = client.voices.search(page_size=100).voices
    names = {v.voice_id: short_name(v.name) for v in voices}

    if wanted_ids:
        return [(vid, names.get(vid, vid[:8])) for vid in wanted_ids]

    ranked = sorted(voices, key=lambda v: CATEGORY_RANK.get(v.category, 99))
    picked = [(v.voice_id, short_name(v.name)) for v in ranked[:count]]
    if not picked:
        sys.exit("No voices found in this account. " + VOICE_HINT)
    if len(picked) < count:
        print(f"Warning: only {len(picked)} voice(s) found; running with what is available.\n")
    return picked


def synthesize_once(client, text, voice_id, model_id):
    """
    Make one streaming TTS call and return (ttfb_seconds, total_seconds, audio_bytes).

    The SDK sends the HTTP request when we start iterating, so the clock starts
    right before the call. TTFB is the time until the first non-empty audio chunk:
    in a voice agent, that is the silence the caller hears before speech starts.
    """
    start = time.perf_counter()
    ttfb = None
    chunks = []
    for chunk in client.text_to_speech.stream(
        voice_id=voice_id,
        text=text,
        model_id=model_id,
        output_format=OUTPUT_FORMAT,
    ):
        if chunk:
            if ttfb is None:
                ttfb = time.perf_counter() - start
            chunks.append(chunk)
    total = time.perf_counter() - start
    return ttfb, total, b"".join(chunks)


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def print_table(results, runs):
    """Print the medians as a Markdown table."""
    print(f"\nMedian of {runs} runs per row | output_format={OUTPUT_FORMAT} | "
          f"elevenlabs SDK {version('elevenlabs')} | {date.today().isoformat()}\n")
    print("| Language | Voice | Model | TTFB p50 (ms) | Total p50 (ms) | File size (KB) | Audio (s, est.) |")
    print("|---|---|---|---:|---:|---:|---:|")
    for (lang, _vid, voice_name, model_id), samples in results.items():
        ttfb_p50 = statistics.median(s[0] for s in samples) * 1000
        total_p50 = statistics.median(s[1] for s in samples) * 1000
        size = samples[-1][2]  # size of the saved file (last run)
        audio_s = size / MP3_BYTES_PER_SECOND
        print(f"| {lang} | {voice_name} | {model_id} | {ttfb_p50:.0f} | {total_p50:.0f} | "
              f"{size / 1024:.1f} | {audio_s:.1f} |")


def main():
    args = parse_args()

    load_dotenv()
    api_key = os.getenv("ELEVENLABS_API_KEY")
    if not api_key:
        sys.exit("Missing ELEVENLABS_API_KEY. Copy .env.example to .env and paste your key.")

    client = ElevenLabs(api_key=api_key)
    OUTPUT_DIR.mkdir(exist_ok=True)

    try:
        # These two calls are free. They also open the HTTPS connection, so the
        # first timed call doesn't pay for the TLS handshake. A production voice
        # agent keeps its connection open, so warm numbers are the relevant ones.
        check_models(client, args.models)
        voices = pick_voices(client, args.voices)
        print("Voices: " + ", ".join(f"{name} ({vid})" for vid, name in voices) + "\n")

        combos = [
            (lang, voice_id, voice_name, model_id)
            for model_id in args.models
            for lang in TEXTS
            for voice_id, voice_name in voices
        ]
        results = {combo: [] for combo in combos}

        # Round-robin order (run 1 of every combination, then run 2, ...) so a
        # temporary network slowdown is spread across combinations instead of
        # hitting all the runs of a single one.
        for run in range(1, args.runs + 1):
            for combo in combos:
                lang, voice_id, voice_name, model_id = combo
                ttfb, total, audio = synthesize_once(client, TEXTS[lang], voice_id, model_id)
                if ttfb is None:
                    sys.exit(f"No audio returned for {combo}.")
                results[combo].append((ttfb, total, len(audio)))

                path = OUTPUT_DIR / f"{lang}_{slug(voice_name)}_{model_id}.mp3"
                path.write_bytes(audio)
                print(f"run {run}/{args.runs}  {lang}  {voice_name:<12} {model_id:<24} "
                      f"TTFB {ttfb * 1000:6.0f} ms   total {total * 1000:6.0f} ms")

    except ApiError as err:
        hint = ERROR_HINTS.get(err.status_code, "If the error is about the voice: " + VOICE_HINT)
        sys.exit(f"\nElevenLabs API error {err.status_code}: {err.body}\n{hint}")

    print_table(results, args.runs)
    print(f"\nAudio files saved in {OUTPUT_DIR.resolve()}")


if __name__ == "__main__":
    main()
