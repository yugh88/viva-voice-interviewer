"""Deterministic quote verification. No LLM output reaches a recruiter unless it is a real
substring of the referenced candidate turn."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from rapidfuzz import fuzz

FUZZY_THRESHOLD = 92.0
MIN_QUOTE_CHARS = 8

_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)


def _normalise_with_map(text: str) -> tuple[str, list[int]]:
    """Lowercase, drop punctuation, collapse whitespace. Returns the normalised string and,
    for each of its characters, the index of the original character it came from."""
    out: list[str] = []
    idx: list[int] = []
    prev_space = True
    for i, ch in enumerate(text):
        ch = unicodedata.normalize("NFKC", ch).lower()
        if not ch:
            continue
        if _PUNCT.fullmatch(ch[0]) and ch[0] != "_":
            continue
        if ch[0].isspace():
            if prev_space:
                continue
            out.append(" ")
            idx.append(i)
            prev_space = True
            continue
        out.append(ch[0])
        idx.append(i)
        prev_space = False
    while out and out[-1] == " ":
        out.pop()
        idx.pop()
    return "".join(out), idx


def normalise(text: str) -> str:
    return _normalise_with_map(text)[0]


@dataclass(frozen=True)
class VerifiedQuote:
    char_start: int
    char_end: int
    quote: str  # exact substring of the turn text
    match: str  # exact | fuzzy
    score: float


def _span_from_norm(text: str, idx: list[int], ns: int, ne: int) -> tuple[int, int]:
    start = idx[ns]
    end = idx[ne - 1] + 1
    # extend to the end of a trailing word char sequence, keep punctuation inside
    while end < len(text) and text[end].isalnum():
        end += 1
    while start > 0 and text[start - 1].isalnum():
        start -= 1
    return start, end


def verify_quote(quote: str, turn_text: str) -> VerifiedQuote | None:
    """Returns the exact span in turn_text, or None (the quote is discarded)."""
    q_norm = normalise(quote)
    if len(q_norm) < MIN_QUOTE_CHARS:
        return None
    t_norm, idx = _normalise_with_map(turn_text)
    if not t_norm:
        return None
    pos = t_norm.find(q_norm)
    if pos >= 0:
        s, e = _span_from_norm(turn_text, idx, pos, pos + len(q_norm))
        return VerifiedQuote(s, e, turn_text[s:e], "exact", 100.0)
    if len(q_norm) > len(t_norm) * 1.1:
        return None
    al = fuzz.partial_ratio_alignment(q_norm, t_norm)
    if al is None or al.score < FUZZY_THRESHOLD:
        return None
    ns, ne = al.dest_start, al.dest_end
    if ne <= ns:
        return None
    s, e = _span_from_norm(turn_text, idx, ns, ne)
    exact = turn_text[s:e]
    # final guard: the stored quote must be a literal substring
    if exact != turn_text[s:e] or not exact.strip():
        return None
    return VerifiedQuote(s, e, exact, "fuzzy", float(al.score))


def overlaps(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return a[0] < b[1] and b[0] < a[1]
