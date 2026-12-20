# Status

Last updated: 2026-12-20.

## Verified locally (ran, passed)
- `pytest -m "not live"`: 38 passed (orchestrator rules, quote verification, recommendation, blinding, injection-span rejection, stub-LLM pipeline, lease concurrency on real Postgres, integrity summaries and still validation, the speech filter on the exact junk text from the first real session).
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

- First real interview, 20 Dec 2026 (the recorded demo): 4:27, ended by the candidate, evaluated. Scorecard with verified quotes (0 of 3 proposed quotes discarded), two competencies correctly marked insufficient evidence, the prompt-injection attempt flagged and ignored. Measured on `/ops` over 8 agent turns: voice-to-voice p50 2.19 s / p95 4.87 s (above the 1.2 s target), end-of-turn 998 ms p50, STT final 770 ms, LLM first token 323 ms, TTS first byte 185 ms. Camera: face visible 100%, looking at the screen 99%, no phone, no second person.
- That session found a bug: in four turns the LLM's text degenerated into runs of invisible characters and ellipses, Gnani TTS returned no audio for it, and Groq hit its token-per-minute limit (seven 429s). Fixed with a speech filter before TTS and a fallback LLM (see DECISIONS); unit-tested on the exact text, deployed to LiveKit Cloud, not yet re-run in a live interview.

## Not yet verified
- The speech-filter and fallback-LLM fix in a second live interview.
- Recovery timings and CPU per session under load.
- Live injection test set (marked `live`).

## Known gaps / roadmap
Diarisation (second voice), audio recording, question-variant rotation, ATS webhooks, multilingual interviews, distributed admission control and shared Gnani buckets, Playwright end-to-end tests, a scripted simulated candidate.
