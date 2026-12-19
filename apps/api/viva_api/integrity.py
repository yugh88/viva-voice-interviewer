"""Summarises the integrity signals recorded for a session. Signals, not proof."""

from __future__ import annotations

from typing import Any

from viva_core.db import SessionEvent

INCIDENT_KINDS = ("no_face", "multiple_people", "phone", "looking_away", "tab_hidden", "window_blur", "camera_off")
COUNTER_KEYS = ("sampled_ms", "face_ms", "no_face_ms", "multi_ms", "away_ms", "phone_ms", "hidden_ms")
PROCTOR_EVENT_TYPES = ("proctor", "proctor_snapshot", "integrity_mark")


def summarize(events: list[SessionEvent]) -> dict[str, Any]:
    """Totals, timeline, stills, review reasons and the recruiter's latest mark."""
    tot = dict.fromkeys(COUNTER_KEYS, 0) | {"tab_hidden": 0, "window_blur": 0}
    camera = None
    timeline: list[dict[str, Any]] = []
    snapshots: list[dict[str, Any]] = []
    marks: list[dict[str, Any]] = []
    for e in events:
        if e.type == "proctor":
            for k, v in e.detail.get("counters", {}).items():
                if k in tot:
                    tot[k] += int(v)
            camera = e.detail.get("camera") or camera
            timeline.extend(e.detail.get("incidents", []))
        elif e.type == "proctor_snapshot":
            snapshots.append({"kind": e.detail.get("kind"), "at_ms": e.detail.get("at_ms"), "image": e.detail.get("image")})
        elif e.type == "integrity_mark":
            marks.append({**e.detail, "at": e.created_at.isoformat()})
    if camera is None:
        return {"available": False, "marks": marks}
    seen = max(1, tot["sampled_ms"])
    pct = {
        "face_visible": round(100 * tot["face_ms"] / seen),
        "looking_at_screen": round(100 * max(0, tot["face_ms"] - tot["away_ms"]) / max(1, tot["face_ms"])) if tot["face_ms"] else 0,
    }
    reasons = []
    if camera != "on":
        reasons.append("Camera was not on for the interview.")
    if tot["multi_ms"] >= 3000:
        reasons.append(f"Another person was in view for {tot['multi_ms'] // 1000}s.")
    if tot["phone_ms"] >= 2000:
        reasons.append(f"A phone was in view for {tot['phone_ms'] // 1000}s.")
    if tot["sampled_ms"] >= 30_000 and pct["face_visible"] < 80:
        reasons.append(f"Face visible only {pct['face_visible']}% of the time.")
    if tot["face_ms"] >= 30_000 and pct["looking_at_screen"] < 65:
        reasons.append(f"Looking away from the screen {100 - pct['looking_at_screen']}% of the time.")
    if tot["tab_hidden"] >= 2:
        reasons.append(f"Left the interview tab {tot['tab_hidden']} times.")
    timeline.sort(key=lambda x: x.get("at_ms", 0))
    snapshots.sort(key=lambda x: x.get("at_ms") or 0)
    return {
        "available": True, "camera": camera, "totals": tot, "pct": pct, "needs_review": reasons,
        "timeline": timeline[-200:], "snapshots": snapshots, "marks": marks,
    }
