"""Check every external provider with the keys in .env: Gnani TTS -> Gnani STT round trip,
the LLM JSON call, and LiveKit API access. Prints measured timings. No mocks."""

from __future__ import annotations

import asyncio
import sys
import time

from pydantic import BaseModel
from viva_core.config import get_settings
from viva_core.gnani import stt_rest, tts_rest
from viva_core.llm import json_call

PHRASE = "I rewrote the retry logic with exponential backoff and cut our p95 latency from nine hundred to three hundred milliseconds."


class Pong(BaseModel):
    ok: bool
    word: str


async def main() -> int:
    s = get_settings()
    failed = 0
    if s.gnani_api_key:
        t = time.perf_counter()
        wav = await tts_rest(PHRASE)
        print(f"[gnani tts] {len(wav)} bytes in {(time.perf_counter() - t) * 1000:.0f} ms (voice {s.gnani_tts_voice}, {s.gnani_tts_model})")
        t = time.perf_counter()
        r = await stt_rest(wav)
        print(f"[gnani stt] {(time.perf_counter() - t) * 1000:.0f} ms -> {r.get('text') or r.get('transcript') or r}")
    else:
        print("[gnani] GNANI_API_KEY not set: skipped"); failed += 1
    if s.llm_api_key:
        t = time.perf_counter()
        out, model = await json_call(Pong, "You are a health check.", 'Return {"ok": true, "word": "pong"}.', temperature=0)
        print(f"[llm] {model} {(time.perf_counter() - t) * 1000:.0f} ms -> {out}")
    else:
        print("[llm] GROQ_API_KEY not set: skipped"); failed += 1
    if s.livekit_api_key and s.livekit_api_secret and "YOUR-PROJECT" not in s.livekit_url:
        from livekit import api
        async with api.LiveKitAPI(s.livekit_url.replace("wss://", "https://"), s.livekit_api_key, s.livekit_api_secret) as lk:
            rooms = await lk.room.list_rooms(api.ListRoomsRequest())
            print(f"[livekit] ok, {len(rooms.rooms)} active rooms")
    else:
        print("[livekit] LIVEKIT_* not set: skipped"); failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
