# Status

Last updated: 2026-12-19.

## Verified locally (ran, passed)
- `pytest -m "not live"`: 27 passed (orchestrator rules, quote verification, recommendation, blinding, injection-span rejection, stub-LLM pipeline, lease concurrency on real Postgres).
- `ruff`, `mypy --strict` (orchestrator + evaluation), ESLint, `tsc`, `next build` (12 routes): clean.
- Alembic migration applies (26 tables); seed is idempotent.
- API smoke (`scripts/smoke_api.sh`): login, invite info, token refused before consent (403), second browser refused (409), auth required (401), ops summary.
- Web pages render in Chrome: landing, login, candidates (empty state), role editor, /architecture with all 9 diagrams.
- WCAG contrast check: all token pairs pass.
- Client bundle scanned: no secrets.

## Not yet verified (needs provider keys)
- The live voice path end to end (Gnani STT/TTS, LiveKit room, Groq LLM). `scripts/smoke_providers.py` reports all three as not configured.
- Latency numbers, barge-in feel, recovery timings, CPU per session: none measured, so none are quoted anywhere.
- Live injection test set (marked `live`).
- Deployment to Vercel / Render / LiveKit Cloud / Neon.

## Known gaps / roadmap
Diarisation (second voice), audio recording, question-variant rotation, ATS webhooks, multilingual interviews, distributed admission control and shared Gnani buckets, Playwright end-to-end tests, a scripted simulated candidate.
