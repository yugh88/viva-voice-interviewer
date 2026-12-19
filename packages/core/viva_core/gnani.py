"""Small direct Gnani (Vachana) clients used outside the live agent loop (device check,
speaker test, voice audition), plus the process-wide connection-open token bucket.

Wire formats mirror livekit-plugins-gnani 1.9.6 (read from the installed source):
  STT REST: POST https://api.vachana.ai/stt/v3  multipart audio_file + language_code, format, model
  TTS REST: POST https://api.vachana.ai/api/v1/tts/inference  JSON {text, voice, model, audio_config}
  Auth header: X-API-Key-ID
"""

from __future__ import annotations

import asyncio
import random
import time

import httpx

from .config import get_settings

BASE = "https://api.vachana.ai"


class TokenBucket:
    """Gnani allows ~1 request/s per key. Every new STT/TTS socket and REST call takes a token.
    Waiting callers get jittered sleeps so they don't stampede."""

    def __init__(self, rate_per_s: float, burst: int = 1) -> None:
        self.rate = rate_per_s
        self.capacity = burst
        self.tokens = float(burst)
        self.updated = time.monotonic()
        self._lock = asyncio.Lock()
        self.waited_ms_total = 0.0

    async def acquire(self) -> float:
        """Returns ms waited."""
        start = time.monotonic()
        async with self._lock:
            while True:
                now = time.monotonic()
                self.tokens = min(self.capacity, self.tokens + (now - self.updated) * self.rate)
                self.updated = now
                if self.tokens >= 1:
                    self.tokens -= 1
                    break
                need = (1 - self.tokens) / self.rate
                await asyncio.sleep(need + random.uniform(0, 0.05))
        waited = (time.monotonic() - start) * 1000
        self.waited_ms_total += waited
        return waited


_bucket: TokenBucket | None = None


def gnani_bucket() -> TokenBucket:
    global _bucket
    if _bucket is None:
        _bucket = TokenBucket(get_settings().gnani_connects_per_sec, burst=2)
    return _bucket


class GnaniError(RuntimeError):
    def __init__(self, status: int, body: str) -> None:
        super().__init__(f"Gnani {status}: {body[:300]}")
        self.status = status
        self.body = body


async def _with_429_retry(fn, attempts: int = 4):  # type: ignore[no-untyped-def]
    for i in range(attempts):
        await gnani_bucket().acquire()
        r = await fn()
        if r.status_code != 429:
            return r
        await asyncio.sleep(min(4.0, 0.6 * 2**i) + random.uniform(0, 0.4))
    return r


async def stt_rest(wav: bytes, language: str | None = None, model: str | None = None) -> dict:
    s = get_settings()
    t0 = time.monotonic()
    async with httpx.AsyncClient(timeout=30) as c:
        async def call():  # type: ignore[no-untyped-def]
            return await c.post(
                f"{BASE}/stt/v3",
                headers={"X-API-Key-ID": s.gnani_api_key, "X-Source": "viva"},
                files={"audio_file": ("audio.wav", wav, "audio/wav")},
                data={"language_code": language or s.gnani_language, "format": "transcribe", "model": model or s.gnani_stt_model},
            )
        r = await _with_429_retry(call)
    if r.status_code != 200:
        raise GnaniError(r.status_code, r.text)
    j = r.json()
    return {"text": j.get("transcript", ""), "latency_ms": round((time.monotonic() - t0) * 1000), "raw": j}


async def tts_rest(text: str, voice: str | None = None, model: str | None = None, sample_rate: int = 16000) -> bytes:
    s = get_settings()
    payload = {
        "text": text,
        "voice": voice or s.gnani_tts_voice,
        "model": model or s.gnani_tts_model,
        "language": s.gnani_language,
        "audio_config": {"sample_rate": sample_rate, "encoding": "linear_pcm", "num_channels": 1, "sample_width": 2, "container": "wav"},
    }
    async with httpx.AsyncClient(timeout=30) as c:
        async def call():  # type: ignore[no-untyped-def]
            return await c.post(
                f"{BASE}/api/v1/tts/inference",
                headers={"X-API-Key-ID": s.gnani_api_key, "X-Source": "viva", "Content-Type": "application/json"},
                json=payload,
            )
        r = await _with_429_retry(call)
    if r.status_code != 200:
        raise GnaniError(r.status_code, r.text)
    return r.content
