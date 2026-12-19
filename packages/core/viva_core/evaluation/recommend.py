"""Deterministic recommendation and confidence. The LLM never decides these."""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field

ADVANCE_AT = 3.0
HOLD_AT = 2.4
FORMULA = (
    "Weighted mean of scored competencies (score x weight / sum of weights). "
    f">= {ADVANCE_AT} -> Advance, >= {HOLD_AT} -> Hold for review, else Do not advance. "
    "Overrides: any must-have scored 1 -> Do not advance (must-have gap); any must-have with "
    "insufficient evidence -> Needs human review (must-have not assessed). Unscored "
    "competencies are excluded from the mean, never counted as low."
)

REC_ADVANCE = "advance"
REC_HOLD = "hold"
REC_REJECT = "do_not_advance"
REC_MUST_HAVE_GAP = "do_not_advance_must_have_gap"
REC_REVIEW = "needs_human_review"


@dataclass
class CompetencyResult:
    competency_id: str
    name: str
    weight: float
    must_have: bool
    score: int | None
    samples: list[int | None] = field(default_factory=list)
    evidence_count: int = 0
    coverage: str = "none"  # none | partial | sufficient | not_covered


def median_score(samples: list[int | None]) -> int | None:
    vals = [s for s in samples if s is not None]
    # majority says insufficient evidence -> null
    if len(vals) * 2 < len(samples) or not vals:
        return None
    return int(round(statistics.median(vals)))


def spread(samples: list[int | None]) -> int:
    vals = [s for s in samples if s is not None]
    return (max(vals) - min(vals)) if len(vals) >= 2 else 0


def competency_confidence(c: CompetencyResult) -> float:
    if c.score is None:
        return 0.0
    agree = {0: 1.0, 1: 0.75}.get(spread(c.samples), 0.35)
    ev = min(1.0, c.evidence_count / 3)
    cov = {"sufficient": 1.0, "partial": 0.7}.get(c.coverage, 0.45)
    return round(0.45 * agree + 0.35 * ev + 0.2 * cov, 3)


def recommend(results: list[CompetencyResult]) -> dict[str, object]:
    scored = [c for c in results if c.score is not None]
    must = [c for c in results if c.must_have]
    reasons: list[str] = []
    weighted = None
    if scored:
        tw = sum(c.weight for c in scored)
        weighted = round(sum(c.score * c.weight for c in scored if c.score is not None) / tw, 2) if tw else None

    if any(c.score is not None and c.score <= 1 for c in must):
        rec = REC_MUST_HAVE_GAP
        reasons.append("A must-have competency was scored 1.")
    elif any(c.score is None for c in must):
        rec = REC_REVIEW
        reasons.append("A must-have competency had insufficient evidence.")
    elif weighted is None:
        rec = REC_REVIEW
        reasons.append("No competency had enough evidence to score.")
    elif weighted >= ADVANCE_AT:
        rec = REC_ADVANCE
    elif weighted >= HOLD_AT:
        rec = REC_HOLD
    else:
        rec = REC_REJECT

    confs = [competency_confidence(c) for c in results]
    covered = len(scored) / len(results) if results else 0.0
    overall_conf = round((sum(confs) / len(confs) if confs else 0.0) * (0.5 + 0.5 * covered), 3)
    needs_review = [c.name for c in results if spread(c.samples) >= 2]
    return {
        "recommendation": rec,
        "weighted_mean": weighted,
        "confidence": overall_conf,
        "reasons": reasons,
        "needs_review": needs_review,
        "formula": FORMULA,
    }
