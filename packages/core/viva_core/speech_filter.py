"""Cleans streamed LLM text before it reaches TTS.

Seen in production on 2026-12-20: mid-reply, the live LLM sometimes degenerates into runs of
non-breaking spaces, zero-width spaces, ellipses and blank lines ("Okay, thanks. What\\xa0\\u200b…").
Gnani TTS returns no audio for those, the agent goes silent mid-sentence, and the captions
show dashes. This filter strips invisible characters, releases text one whole sentence at a
time (TTS speaks per sentence anyway, so this adds no latency), and reports degeneration so
the caller can stop the stream and speak the orchestrator's approved text instead.
"""

from __future__ import annotations

import re

_INVISIBLE = re.compile("[\u200b\u200c\u200d\u2060\ufeff\u00ad]")
_SPACES = re.compile("[ \t\u00a0\u202f\u2007\u2009\u3000]+")
_DOTS = re.compile(r"(?:\.\s*){4,}|…{2,}|(?:…\s*){2,}")
_SENTENCE_END = re.compile(r"(?<=[.?!])\s+(?=\S)")
_HAS_WORD = re.compile(r"[A-Za-z0-9]")

JUNK_RUN_LIMIT = 24  # consecutive characters without a letter or digit


class SpeechFilter:
    def __init__(self) -> None:
        self.pending = ""
        self.junk_run = 0
        self.degenerate = False
        self.emitted: list[str] = []

    @staticmethod
    def clean(text: str) -> str:
        t = _INVISIBLE.sub("", text)
        t = t.replace("\r", " ").replace("\n", " ")
        t = _DOTS.sub("... ", t)
        t = re.sub(r"-{3,}|_{3,}|={3,}", " ", t)
        return _SPACES.sub(" ", t)

    def feed(self, raw: str) -> list[str]:
        """Takes a raw streamed chunk; returns whole sentences that are safe to speak."""
        if self.degenerate:
            return []
        for ch in raw:
            self.junk_run = 0 if _HAS_WORD.match(ch) else self.junk_run + 1
        if self.junk_run >= JUNK_RUN_LIMIT:
            self.degenerate = True
            self.pending = ""  # the half-sentence before the junk is unreliable; drop it
            return []
        self.pending += self.clean(raw)
        parts = _SENTENCE_END.split(self.pending)
        self.pending = parts.pop()
        return self._accept(parts)

    def flush(self) -> list[str]:
        if self.degenerate:
            return []
        rest, self.pending = self.pending, ""
        return self._accept([rest])

    def _accept(self, parts: list[str]) -> list[str]:
        out = []
        for p in parts:
            p = p.strip()
            if p and _HAS_WORD.search(p):
                out.append(p + " ")
        self.emitted.extend(out)
        return out

    @property
    def spoken(self) -> str:
        return "".join(self.emitted).strip()


def tidy(text: str | None) -> str | None:
    """Display-safe version of a stored agent line: no invisible characters, no dot or dash runs."""
    if text is None:
        return None
    t = SpeechFilter.clean(text)
    t = re.sub(r"(?:\.\.\.|…|-{2,}|\s)+$", "", t)  # trailing junk
    t = re.sub(r"(?:\s*(?:\.\.\.|…)\s*){2,}", " ", t)  # dot runs inside
    return re.sub(r"\s{2,}", " ", t).strip()
