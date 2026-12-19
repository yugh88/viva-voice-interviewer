import base64
from datetime import UTC, datetime
from types import SimpleNamespace

from viva_api.integrity import summarize
from viva_api.routes_integrity import _valid_jpeg


def ev(type_: str, detail: dict) -> SimpleNamespace:
    return SimpleNamespace(type=type_, detail=detail, created_at=datetime(2026, 12, 20, tzinfo=UTC))


def counters(**kw: int) -> dict:
    base = {"sampled_ms": 0, "face_ms": 0, "no_face_ms": 0, "multi_ms": 0, "away_ms": 0, "phone_ms": 0, "hidden_ms": 0, "tab_hidden": 0, "window_blur": 0}
    return base | kw


def test_no_camera_data_means_unavailable() -> None:
    assert summarize([])["available"] is False


def test_clean_session_has_no_review_reasons() -> None:
    s = summarize([ev("proctor", {"camera": "on", "counters": counters(sampled_ms=60_000, face_ms=59_000, away_ms=3_000), "incidents": []})])
    assert s["pct"] == {"face_visible": 98, "looking_at_screen": 95}
    assert s["needs_review"] == []


def test_signals_add_up_across_batches_and_raise_reasons() -> None:
    batch = {"camera": "on", "counters": counters(sampled_ms=30_000, face_ms=20_000, multi_ms=4_000, phone_ms=3_000, away_ms=10_000, tab_hidden=1), "incidents": [{"kind": "phone", "at_ms": 5000, "dur_ms": 3000}]}
    s = summarize([ev("proctor", batch), ev("proctor", batch)])
    assert s["totals"]["multi_ms"] == 8_000 and s["totals"]["tab_hidden"] == 2
    joined = " ".join(s["needs_review"])
    for needle in ("Another person", "phone", "Face visible", "Looking away", "tab"):
        assert needle in joined
    assert len(s["timeline"]) == 2


def test_camera_off_is_a_reason_and_marks_are_kept() -> None:
    s = summarize([ev("proctor", {"camera": "denied", "counters": counters(), "incidents": []}), ev("integrity_mark", {"verdict": "cleared", "note": "ok", "by": "R"})])
    assert "Camera was not on for the interview." in s["needs_review"]
    assert s["marks"][0]["verdict"] == "cleared"


def test_only_real_small_jpegs_are_accepted() -> None:
    jpeg = "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff" + b"0" * 100).decode()
    assert _valid_jpeg(jpeg)
    assert not _valid_jpeg("data:image/png;base64," + base64.b64encode(b"\x89PNG").decode())
    assert not _valid_jpeg("data:image/jpeg;base64," + base64.b64encode(b"<svg>").decode())
    assert not _valid_jpeg("data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff" + b"0" * 50_000).decode())
