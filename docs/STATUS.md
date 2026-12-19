# Status

Last updated: 2026-12-20.

## Verified locally (ran, passed)
- `pytest -m "not live"`: 32 passed (orchestrator rules, quote verification, recommendation, blinding, injection-span rejection, stub-LLM pipeline, lease concurrency on real Postgres, integrity summaries and still validation).
- `ruff`, `mypy --strict` (orchestrator + evaluation), ESLint, `tsc`, `next build` (12 routes): clean.
- Alembic migration applies (26 tables); seed is idempotent.
- API smoke (`scripts/smoke_api.sh`): login, invite info, token refused before consent (403), second browser refused (409), auth required (401), ops summary.
- Web pages render in Chrome: landing, login, candidates (empty state), role editor, /architecture with all 9 diagrams.
- WCAG contrast check: all token pairs pass.
- Client bundle scanned: no secrets.

- Provider round trips with real keys (`scripts/smoke_providers.py`): Gnani TTS ~0.9–1.1 s for a 20-word sentence, Gnani STT ~0.5 s with an exact transcript, Groq `gpt-oss-120b` JSON call ~0.5–0.9 s, LiveKit API reachable.
- Simulated candidate (`scripts/sim_candidate.py`) against the local stack: invite → session → consent → token → LiveKit room → agent joined, spoke the greeting with the AI disclosure, and Gnani STT transcribed the candidate's speech. This run found and fixed the turn-detector weights bug (see DECISIONS).
- Camera integrity monitoring in headless Chrome with a fake camera: MediaPipe WASM and models load under the production CSP, sampling runs, the self-view reports "We can't see your face" for the test pattern, and counters post every 10 s. Face, gaze, phone and person detection on a real face are not verified yet; the first real session will show them.
- Deployed: web on Vercel, API on Render, agent on LiveKit Cloud (`ap-south`), database on Neon (migrated and seeded).

## Not yet verified
- A complete interview through to the scorecard. The simulated candidate did not wait for the agent's replies, so the reply path was not exercised; testing was stopped there to save provider quota. The first full real session will be the recorded demo.
- Latency percentiles, barge-in feel, recovery timings, CPU per session: not measured yet, so not quoted. They will come from `/ops` after real sessions.
- Live injection test set (marked `live`).

## Known gaps / roadmap
Diarisation (second voice), audio recording, question-variant rotation, ATS webhooks, multilingual interviews, distributed admission control and shared Gnani buckets, Playwright end-to-end tests, a scripted simulated candidate.
