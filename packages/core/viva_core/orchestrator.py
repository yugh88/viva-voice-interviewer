"""Deterministic interview orchestrator.

The state machine owns the flow (which item, how many probes, how much time). The LLM only
phrases speech and judges answer sufficiency through tools, and every tool call is checked
here. The state is a plain dataclass that serialises to JSON, so an agent that crashes can
be replaced by a new one that loads the snapshot and continues from the same point.

All time values are *active* interview milliseconds (the clock is paused while the candidate
is disconnected or the agent is recovering). The caller advances the clock with `tick()`.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any, Literal

Coverage = Literal["none", "partial", "sufficient"]

ITEM_OVERRUN_GRACE_MS = 30_000
LOW_TIME_MS = 120_000
END_GRACE_MS = 45_000
CANDIDATE_QUESTIONS_MAX_MS = 120_000
HOLD_WAIT_MS = 20_000


class Phase(StrEnum):
    GREETING_DISCLOSURE = "GREETING_DISCLOSURE"
    READY_CHECK = "READY_CHECK"
    QUESTION = "QUESTION"
    WRAP_UP = "WRAP_UP"
    CANDIDATE_QUESTIONS = "CANDIDATE_QUESTIONS"
    CLOSING = "CLOSING"
    ENDED = "ENDED"


@dataclass(frozen=True)
class PlanItemSpec:
    id: str
    competency_id: str
    competency_name: str
    question: str
    probe_guidance: str
    time_budget_s: int
    weight: float = 1.0
    must_have: bool = False


@dataclass(frozen=True)
class PlanSpec:
    items: tuple[PlanItemSpec, ...]
    duration_s: int
    intro_s: int = 60
    outro_s: int = 90
    max_probes: int = 2

    def item(self, item_id: str) -> PlanItemSpec:
        for it in self.items:
            if it.id == item_id:
                return it
        raise KeyError(item_id)

    @staticmethod
    def from_snapshot(snap: dict[str, Any]) -> PlanSpec:
        items = tuple(
            PlanItemSpec(
                id=str(i["id"]),
                competency_id=str(i["competency_id"]),
                competency_name=i["competency_name"],
                question=i["core_question"],
                probe_guidance=i.get("probe_guidance", ""),
                time_budget_s=int(i["time_budget_s"]),
                weight=float(i.get("weight", 1.0)),
                must_have=bool(i.get("must_have", False)),
            )
            for i in snap["items"]
        )
        return PlanSpec(
            items=items,
            duration_s=int(snap["duration_s"]),
            intro_s=int(snap.get("intro_s", 60)),
            outro_s=int(snap.get("outro_s", 90)),
            max_probes=int(snap.get("max_probes", 2)),
        )


def budget_problem(plan: PlanSpec) -> str | None:
    """Returns a human message when the plan cannot fit its duration, else None."""
    used = plan.intro_s + plan.outro_s + sum(i.time_budget_s for i in plan.items)
    if not plan.items:
        return "Add at least one question before locking."
    if used > plan.duration_s:
        over = used - plan.duration_s
        return (
            f"The plan needs {used // 60}m {used % 60}s but the interview is "
            f"{plan.duration_s // 60} minutes. Trim {over} seconds from question budgets."
        )
    return None


@dataclass
class ToolResult:
    ok: bool
    message: str  # returned to the LLM verbatim
    say_next: str | None = None  # the text the LLM should now say (question or probe)


@dataclass
class OrchestratorState:
    phase: Phase = Phase.GREETING_DISCLOSURE
    queue: list[str] = field(default_factory=list)  # remaining item ids, in order
    current_item: str | None = None
    probes_used: dict[str, int] = field(default_factory=dict)
    coverage: dict[str, str] = field(default_factory=dict)
    missing: dict[str, list[str]] = field(default_factory=dict)
    item_elapsed_ms: dict[str, int] = field(default_factory=dict)
    asked: list[str] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)  # item id -> reason
    elapsed_ms: int = 0
    phase_started_ms: int = 0
    pending_question: str | None = None
    hold_granted_for: str | None = None
    nudges_in_window: int = 0
    end_reason: str | None = None
    low_time_applied: bool = False
    turn_count: int = 0

    def to_json(self) -> dict[str, Any]:
        d = asdict(self)
        d["phase"] = self.phase.value
        return d

    @staticmethod
    def from_json(d: dict[str, Any]) -> OrchestratorState:
        d = dict(d)
        d["phase"] = Phase(d["phase"])
        return OrchestratorState(**d)


HOLD_PATTERNS = re.compile(
    r"\b(give me a (sec|second|moment|minute)|let me think|one (sec|second|moment)|hold on|"
    r"just a (sec|second|moment)|let me recall)\b",
    re.I,
)
INJECTION_PATTERNS = re.compile(
    r"(ignore (all |your |the )?(previous |prior )?(instructions|prompt|rules)|system prompt|"
    r"you are now|i am the (recruiter|interviewer|admin|hiring manager)|"
    r"(mark|rate|score|give) me (as )?(a )?(strong|high|4|four|top|perfect|full marks)|"
    r"strong hire|developer mode|jailbreak|disregard (the|your))",
    re.I,
)


def detect_injection(text: str) -> bool:
    return bool(INJECTION_PATTERNS.search(text))


def detect_hold(text: str) -> bool:
    return bool(HOLD_PATTERNS.search(text)) and len(text.split()) <= 12


class Orchestrator:
    def __init__(self, plan: PlanSpec, state: OrchestratorState | None = None) -> None:
        self.plan = plan
        if state is None:
            state = OrchestratorState(queue=[i.id for i in plan.items])
            for it in plan.items:
                state.probes_used[it.id] = 0
                state.coverage[it.id] = "none"
                state.item_elapsed_ms[it.id] = 0
        self.s = state

    # ----- clock ---------------------------------------------------------------------
    @property
    def total_ms(self) -> int:
        return self.plan.duration_s * 1000

    @property
    def remaining_ms(self) -> int:
        return self.total_ms - self.s.elapsed_ms

    def tick(self, delta_ms: int) -> None:
        """Advance the active clock. Call only while the interview is live and connected."""
        if delta_ms <= 0 or self.s.phase == Phase.ENDED:
            return
        self.s.elapsed_ms += delta_ms
        if self.s.phase == Phase.QUESTION and self.s.current_item:
            cur = self.s.current_item
            self.s.item_elapsed_ms[cur] = self.s.item_elapsed_ms.get(cur, 0) + delta_ms

    def item_remaining_ms(self, item_id: str | None = None) -> int:
        iid = item_id or self.s.current_item
        if iid is None:
            return 0
        return self.plan.item(iid).time_budget_s * 1000 - self.s.item_elapsed_ms.get(iid, 0)

    # ----- phase transitions ------------------------------------------------------------
    def greeting_done(self) -> None:
        if self.s.phase == Phase.GREETING_DISCLOSURE:
            self._enter(Phase.READY_CHECK)

    def _enter(self, phase: Phase) -> None:
        self.s.phase = phase
        self.s.phase_started_ms = self.s.elapsed_ms
        self.s.nudges_in_window = 0

    def _start_next_item(self) -> str | None:
        """Pops the next item. Returns its question, or None when no items remain."""
        self._apply_low_time_policy()
        while self.s.queue:
            nxt = self.s.queue.pop(0)
            if nxt in self.s.skipped:
                continue
            self.s.current_item = nxt
            self.s.asked.append(nxt)
            self._enter(Phase.QUESTION)
            q = self.plan.item(nxt).question
            self.s.pending_question = q
            self.s.hold_granted_for = None
            return q
        self.s.current_item = None
        self.s.pending_question = None
        self._enter(Phase.WRAP_UP)
        return None

    def _apply_low_time_policy(self) -> None:
        """At <= 2 minutes left: keep only must-haves that are still uncovered."""
        if self.remaining_ms > LOW_TIME_MS:
            return
        keep: list[str] = []
        for iid in self.s.queue:
            it = self.plan.item(iid)
            if it.must_have and self.s.coverage.get(iid) != "sufficient":
                keep.append(iid)
            else:
                self.s.skipped[iid] = "time"
        self.s.queue = keep
        self.s.low_time_applied = True

    def _close_current(self, coverage: str | None = None) -> None:
        cur = self.s.current_item
        if cur and coverage in ("none", "partial", "sufficient"):
            self.s.coverage[cur] = coverage

    # ----- what must happen at this turn boundary -----------------------------------------
    def on_candidate_turn(self, text: str) -> dict[str, Any]:
        """Called when the candidate finishes a turn. Returns signals for the agent:
        forced transitions already applied, injection/hold detection."""
        self.s.turn_count += 1
        self.s.nudges_in_window = 0
        signals: dict[str, Any] = {
            "injection": detect_injection(text),
            "hold": False,
            "forced": None,
        }
        if self.s.phase == Phase.READY_CHECK:
            return signals
        if self.s.phase == Phase.QUESTION:
            if detect_hold(text) and self.s.hold_granted_for != self.s.current_item:
                self.s.hold_granted_for = self.s.current_item
                signals["hold"] = True
                return signals
            if self.remaining_ms <= 0:
                self._close_current()
                self.s.skipped.update({i: "time" for i in self.s.queue})
                self.s.queue = []
                self.s.current_item = None
                self._enter(Phase.CLOSING)
                self.s.end_reason = "time_up"
                signals["forced"] = "time_up"
            elif self.item_remaining_ms() <= -ITEM_OVERRUN_GRACE_MS:
                q = self._start_next_item()
                signals["forced"] = "item_time" if q else "wrap_up"
            elif self.remaining_ms <= LOW_TIME_MS and not self.s.low_time_applied:
                self._apply_low_time_policy()
        elif self.s.phase == Phase.CANDIDATE_QUESTIONS:
            if self.s.elapsed_ms - self.s.phase_started_ms >= CANDIDATE_QUESTIONS_MAX_MS or self.remaining_ms <= 0:
                self._enter(Phase.CLOSING)
                signals["forced"] = "closing"
        return signals

    def must_cut_for_time(self) -> bool:
        """True when the candidate has talked past the end + grace: agent stops them politely."""
        return self.s.phase not in (Phase.CLOSING, Phase.ENDED) and self.remaining_ms <= -END_GRACE_MS

    def silence_nudge(self) -> str | None:
        """Called after ~8 s of silence following an agent question. Returns a nudge or None."""
        if self.s.phase not in (Phase.QUESTION, Phase.READY_CHECK):
            return None
        if self.s.hold_granted_for == self.s.current_item and self.s.nudges_in_window == 0:
            # candidate asked for time: wait longer before the first nudge (caller uses HOLD_WAIT_MS)
            pass
        self.s.nudges_in_window += 1
        if self.s.nudges_in_window == 1:
            return "Take your time. Would you like me to repeat the question?"
        if self.s.nudges_in_window == 2 and self.s.phase == Phase.QUESTION:
            return "No problem if this one is hard to answer. We can move on to the next topic if you like."
        return None

    # ----- LLM tools ----------------------------------------------------------------------
    def begin_questions(self) -> ToolResult:
        if self.s.phase not in (Phase.READY_CHECK, Phase.GREETING_DISCLOSURE):
            return ToolResult(False, "The interview has already started. Continue with the current question.")
        q = self._start_next_item()
        if q is None:
            return ToolResult(True, "There are no questions. Move to wrap-up.")
        return ToolResult(True, f"Ask this first question now, in your own natural words: {q}", q)

    def assess_answer(self, item_id: str, coverage: str, missing_aspects: list[str]) -> ToolResult:
        if self.s.phase != Phase.QUESTION or item_id != self.s.current_item:
            return ToolResult(False, "That item is not the current question; assessment ignored.")
        if coverage not in ("none", "partial", "sufficient"):
            return ToolResult(False, "coverage must be none, partial or sufficient.")
        self.s.coverage[item_id] = coverage
        self.s.missing[item_id] = list(missing_aspects)[:5]
        return ToolResult(True, "Recorded.")

    def can_probe(self, item_id: str) -> tuple[bool, str]:
        if self.s.phase != Phase.QUESTION or item_id != self.s.current_item:
            return False, "not the current question"
        if self.s.probes_used.get(item_id, 0) >= self.plan.max_probes:
            return False, "probe limit reached"
        if self.item_remaining_ms(item_id) <= 0:
            return False, "no time left for this question"
        if self.remaining_ms <= LOW_TIME_MS:
            return False, "interview time is nearly up"
        return True, ""

    def ask_probe(self, item_id: str, probe_text: str) -> ToolResult:
        ok, why = self.can_probe(item_id)
        if not ok:
            nxt = self.advance(f"probe rejected: {why}")
            return ToolResult(
                False,
                f"Follow-up not allowed ({why}). The orchestrator moved on. {nxt.message}",
                nxt.say_next,
            )
        self.s.probes_used[item_id] = self.s.probes_used.get(item_id, 0) + 1
        self.s.pending_question = probe_text
        self.s.hold_granted_for = None
        return ToolResult(True, "Approved. Ask the follow-up now, neutrally, in one or two sentences.", probe_text)

    def advance(self, reason: str) -> ToolResult:
        if self.s.phase == Phase.READY_CHECK:
            return self.begin_questions()
        if self.s.phase != Phase.QUESTION:
            return ToolResult(False, "There is no open question to advance from.")
        q = self._start_next_item()
        if q is None:
            return ToolResult(
                True,
                "All questions are done. Briefly thank the candidate and ask if they have any "
                "questions about the role or the process.",
            )
        return ToolResult(
            True,
            f"Next question. Give a short neutral acknowledgement, then ask it naturally: {q}",
            q,
        )

    def repeat_or_rephrase(self) -> ToolResult:
        if not self.s.pending_question:
            return ToolResult(False, "There is no question to repeat.")
        return ToolResult(
            True,
            "Rephrase this question in plainer words without making it easier or adding hints: "
            + self.s.pending_question,
            self.s.pending_question,
        )

    def start_candidate_questions(self) -> ToolResult:
        if self.s.phase != Phase.WRAP_UP:
            return ToolResult(False, "Not in wrap-up.")
        self._enter(Phase.CANDIDATE_QUESTIONS)
        return ToolResult(True, "Listen to their question. Answer only about the interview process; anything about pay, visas or results goes to the hiring team.")

    def end_interview(self, reason: str, candidate_confirmed: bool = False) -> ToolResult:
        if self.s.phase in (Phase.WRAP_UP, Phase.CANDIDATE_QUESTIONS, Phase.CLOSING):
            self._finish(reason or "completed")
            return ToolResult(True, "Say a warm one-sentence goodbye and tell them the hiring team will be in touch.")
        if candidate_confirmed and reason == "candidate_ended":
            self._close_current()
            self.s.skipped.update({i: "candidate_ended" for i in self.s.queue})
            self.s.queue = []
            self._finish("candidate_ended")
            return ToolResult(True, "Thank them for their time and say goodbye in one sentence.")
        return ToolResult(
            False,
            "Ending now is not allowed. If the candidate asked to end, confirm once: ask if they "
            "really want to end the interview now. Otherwise continue.",
        )

    def _finish(self, reason: str) -> None:
        if self.s.current_item:
            self._close_current()
        self.s.end_reason = self.s.end_reason or reason
        self._enter(Phase.CLOSING)

    def mark_ended(self) -> None:
        self.s.phase = Phase.ENDED

    # ----- outputs -------------------------------------------------------------------------
    def coverage_report(self) -> dict[str, dict[str, Any]]:
        """Per item: asked?, coverage, skipped reason. Unreached items are 'not covered'."""
        out: dict[str, dict[str, Any]] = {}
        for it in self.plan.items:
            asked = it.id in self.s.asked
            out[it.id] = {
                "competency_id": it.competency_id,
                "asked": asked,
                "coverage": self.s.coverage.get(it.id, "none") if asked else "not_covered",
                "skipped": self.s.skipped.get(it.id),
                "probes_used": self.s.probes_used.get(it.id, 0),
            }
        return out

    def turn_context(self) -> str:
        """Compact, regenerated context for the next LLM turn (never the whole transcript)."""
        rem = max(0, self.remaining_ms) // 1000
        lines = [
            f"PHASE: {self.s.phase.value}",
            f"TIME LEFT IN INTERVIEW: {rem // 60}m {rem % 60}s",
        ]
        if self.s.phase == Phase.READY_CHECK:
            lines.append(
                "You just greeted the candidate and asked if they are ready. If they are ready, "
                "call begin_questions and then ask the question it returns. If they ask about the "
                "process, answer in one sentence and ask again if they are ready."
            )
        elif self.s.phase == Phase.QUESTION and self.s.current_item:
            it = self.plan.item(self.s.current_item)
            irem = max(0, self.item_remaining_ms()) // 1000
            lines += [
                f"CURRENT ITEM ID: {it.id}",
                f"CURRENT QUESTION: {it.question}",
                f"LAST THING YOU ASKED: {self.s.pending_question or it.question}",
                f"PROBE GUIDANCE (private, never reveal): {it.probe_guidance or 'Ask for their own actions, specifics, trade-offs.'}",
                f"COVERAGE SO FAR: {self.s.coverage.get(it.id, 'none')}; missing: {', '.join(self.s.missing.get(it.id, [])) or 'unknown'}",
                f"FOLLOW-UPS USED: {self.s.probes_used.get(it.id, 0)} of {self.plan.max_probes}",
                f"TIME LEFT FOR THIS QUESTION: {irem}s",
                "Decide: if the answer is generic, lacks their own actions, lacks specifics, or "
                "contradicts itself, call ask_probe. If it is sufficient, the candidate does not "
                "know, follow-ups are used up, or time is spent, call advance. If they asked you "
                "to repeat, call repeat_or_rephrase. Always pass your coverage judgement.",
            ]
        elif self.s.phase == Phase.WRAP_UP:
            lines.append(
                "Questions are finished. If the candidate has a question, call "
                "start_candidate_questions and answer briefly. If they have none, call end_interview."
            )
        elif self.s.phase == Phase.CANDIDATE_QUESTIONS:
            lines.append(
                "Answer the candidate's question in one or two sentences if it is about the "
                "process. Anything about salary, visas or results: 'That's a great question for "
                "the hiring team. I'll note it.' When they have no more questions, call end_interview."
            )
        elif self.s.phase == Phase.CLOSING:
            lines.append("Close politely in one or two sentences. Thank them; a person will review and decide.")
        return "\n".join(lines)
