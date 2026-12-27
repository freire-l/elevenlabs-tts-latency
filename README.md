# ElevenLabs TTS latency check (Spanish / English)

A small terminal script that measures how fast the ElevenLabs text-to-speech API starts speaking, in Spanish and English, with two voices and two multilingual models.

I built it the way I would evaluate an API for a customer building a voice agent: pick the metric that matters for the use case, measure it more than once, listen to the result, and write down which model I would recommend and why.

## Recommendation

- **Live voice agent: Flash v2.5**, with numbers written out as words before they reach the model.
- **Recorded prompts and voiceovers: Multilingual v2**, because nobody is waiting on the line and it sounds better.

## Results

Measured on 2026-12-26 from Ecuador, elevenlabs SDK 2.85.0, `mp3_44100_128`. Median of 3 runs per row. "Ana" and "Diego" are two voices I created with Voice Design, asking for Latin American Spanish accents.

| Language | Voice | Model | TTFB p50 (ms) | Total p50 (ms) | File size (KB) | Audio (s, est.) |
|---|---|---|---:|---:|---:|---:|
| es | Ana | eleven_multilingual_v2 | 661 | 757 | 176.4 | 11.3 |
| es | Diego | eleven_multilingual_v2 | 565 | 682 | 146.6 | 9.4 |
| en | Ana | eleven_multilingual_v2 | 476 | 557 | 148.6 | 9.5 |
| en | Diego | eleven_multilingual_v2 | 428 | 491 | 139.2 | 8.9 |
| es | Ana | eleven_flash_v2_5 | 235 | 375 | 151.5 | 9.7 |
| es | Diego | eleven_flash_v2_5 | 237 | 392 | 149.4 | 9.6 |
| en | Ana | eleven_flash_v2_5 | 221 | 340 | 134.3 | 8.6 |
| en | Diego | eleven_flash_v2_5 | 233 | 368 | 144.9 | 9.3 |

## Observations

1. **Flash starts speaking more than twice as fast.** Across all 12 calls per model, the median time to first byte was 232 ms with Flash v2.5 and 526 ms with Multilingual v2. In a call, that is silence the customer hears on top of speech recognition and the LLM.
2. **Flash was also more consistent between runs.** An earlier run the same day, with the stock voices Bella and Roger, gave medians of 265 ms and 936 ms. Flash won both times, but the Multilingual number moved a lot, so I would measure again from the region where the agent will actually run. Flash is not immune to slow calls either: one of them took 1.4 s, which is why the table uses medians.
3. **Multilingual v2 sounds better.** To my ear it was clearly more natural, made fewer pronunciation mistakes, and had a more neutral Spanish accent.
4. **Numbers need care in Spanish.** The English samples read order number 4521 digit by digit. The Spanish samples, on both models, split it into pairs ("cuarenta y cinco, veintiuno") and mispronounced the first one. A caller could write down the wrong order number. The date sounded natural in both languages. For an agent I would have the LLM write the number out before sending it ("cuatro, cinco, dos, uno"), which is also what the [ElevenLabs docs](https://elevenlabs.io/docs/overview/models) recommend for low-latency use.

**Limitations:** 3 runs per combination, one location, one network, HTTP streaming only (no WebSocket), and audio quality judged by one native Spanish speaker.

## What it measures

For each combination of model, language and voice, the script calls the streaming endpoint (`client.text_to_speech.stream`) and records:

- **TTFB (time to first byte):** time from sending the request to receiving the first audio chunk. In a real-time voice agent, this is the silence the caller hears before speech starts.
- **Total time:** time until the last audio chunk arrives. It matters less in a conversation, because the caller is already listening.
- **File size** of the saved `.mp3`, and the audio length estimated from it.

The table reports the median, so one slow call doesn't distort the result. Runs are interleaved (run 1 of everything, then run 2, and so on) so a temporary network slowdown doesn't land on a single combination. Two free API calls open the connection before timing starts, so the first timed call doesn't pay for the TLS handshake.

## Run it

Requires Python 3.8+ and an ElevenLabs API key.

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # then paste your key into .env
python tts_latency.py
```

Options:

```bash
python tts_latency.py --voices VOICE_ID_1 VOICE_ID_2    # specific voices
python tts_latency.py --models eleven_flash_v2_5        # a single model
python tts_latency.py --runs 5                          # more runs per combination
```

By default it uses the first two voices in the account. Audio files are saved to `output/` (not committed). One full run makes 24 calls on ~150-character texts, which fits in the free plan.
