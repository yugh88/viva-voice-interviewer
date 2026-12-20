# Decisions

Each entry: the decision, why, and what it costs.

## Voice transport: LiveKit (WebRTC) rather than raw WebSockets
Echo cancellation, jitter buffers, Opus, ICE restarts and TURN fallback come built in; LiveKit Agents provides VAD, turn detection, interruption handling and explicit dispatch. Cost: a dependency on LiveKit Cloud (free Build plan allows 5 concurrent cloud agent sessions).

## Deterministic orchestrator; the LLM only phrases and judges through tools
`packages/core/viva_core/orchestrator.py` owns phases, the clock, the item queue, probe limits and time cuts. The LLM calls `assess_answer`, `ask_probe`, `advance`, `repeat_or_rephrase`, `end_interview`; every call is validated (a third probe, or a probe past the item budget, becomes an advance). Coverage arguments were merged into `ask_probe`/`advance` so one tool call per turn does both. Why: fairness (same plan for everyone), testability (15 unit tests), and resumability (state is JSON). Cost: less conversational freedom than a free-form agent.

## Active-time clock
The clock pauses while the candidate is disconnected or the agent is away, so a crash does not eat the candidate's time. Low-time rule at ≤ 2 min keeps only uncovered must-haves; 45 s grace after time is up; an item over budget by 30 s is force-advanced.

## Gnani plugin behaviour (verified in installed source, livekit-plugins-gnani 1.9.6)
- STT: WebSocket `wss://api.vachana.ai/stt/v3/stream`; finals only; reconnects transparently when the server closes the socket (15-minute / idle). Model set explicitly to `prisma-v3.0` (the plugin default is v2.5).
- TTS: `SynthesizeStream` waits for the full flushed text before opening one socket per segment, which would add the whole LLM generation time to latency. We wrap the TTS in `tts.StreamAdapter` so each sentence is synthesised as soon as it is complete. Model `timbre-v3.0`, voice `Avinash` (plugin defaults are v2.5 / Pranav).
- There is no cancel message; interruption closes the socket.
- Rate limit: a process-wide token bucket (burst 2, 1/s) gates every new Gnani connection; REST calls retry 429 with jittered backoff.

## Turn-taking parameters
Multilingual turn detector over STT finals; endpointing min 0.7 s / max 4.5 s (candidates think); VAD interruptions need 0.55 s of speech; false interruptions resume after 1.5 s; preemptive generation off (it would speak over a thinking pause). STT latency on /ops is the end-of-utterance `transcription_delay`, since Gnani gives no partials.

## Persistence: one transaction per turn, written off the audio path
The agent's ordered async write queue commits each turn together with the orchestrator snapshot, so any crash leaves a consistent resume point and the audio loop never blocks on the database.

## Recovery: lease + generation, two triggers
`agent_leases` holds owner, heartbeat (3 s) and TTL (10 s). `request_recovery` takes a row lock, bumps the generation and marks it pending, so concurrent callers do nothing; the dispatched agent must claim with that generation, so a late stale agent loses. Triggers: the candidate browser polls `/recover` when the agent leaves; the worker sweeps every 5 s. Tested: 20 parallel recover calls produce exactly one dispatch.

## Job queue in Postgres (`SKIP LOCKED`)
One datastore to run; dedupe keys make evaluation enqueue idempotent; retries with backoff (max 3). At scale this moves to SQS or Redis Streams (see /architecture).

## Evaluation: verify quotes in code, score only on verified evidence
Pass A extracts verbatim quotes per competency; code verifies each (exact substring after normalisation, else rapidfuzz `partial_ratio_alignment` ≥ 92 snapped to the exact span; minimum 8 characters; never from interviewer turns or injection sentences). Pass B scores with 3 samples at temperature 0.4 using only verified quotes and anchors; median; a score without verified evidence is forced to null. Recommendation is a formula (weighted mean; advance ≥ 3.0, hold ≥ 2.4; a must-have at 1 → do not advance; a must-have null → needs human review). Cost: two LLM passes and four calls per evaluation.

## Blinding and untrusted data
The evaluator sees no name or email; the transcript is in a delimited block declared as untrusted. A 9-case injection test set runs against the live model in CI when the key is present.

## Model: Groq `openai/gpt-oss-120b`
Fast time to first token through an OpenAI-compatible API, with good tool calling. Reasoning effort is `low` in the live loop and `medium` for evaluation. An `EVAL_LLM_SECOND_MODEL` can add a cross-model sample.

## Web: same-origin proxy, httpOnly cookies
Next.js rewrites `/api/*` to the API, so there is no CORS surface and cookies stay httpOnly and SameSite=Lax. The resume secret is a cookie scoped to `/api/public` with a header fallback from sessionStorage.

## Next.js: `cacheComponents` / partial prefetching disabled
With them on, Activity keeps hidden routes mounted, which could keep a live microphone and LiveKit room alive after navigating away from the interview. Correctness wins over prefetch speed here.

## Brand colour and contrast
Gnani's primary `#6C62ED` is 4.26:1 against white text, which fails WCAG AA for button labels. `--accent` is `#5B51E0` (5.30:1); `#6C62ED` is kept as `--accent-brand` for the voice orb. `scripts/contrast_check.py` checks all token pairs in CI.

## Local ports
API on 8070 (8000 was taken on the build machine), Postgres on 54329, web on 3000.

## Hosting for the demo
- **Agent on LiveKit Cloud (`ap-south`)**, built from the root `Dockerfile`; model weights are baked into the image. The free Build plan allows one deployed agent and 5 concurrent agent sessions.
- **API on Render free plan with the eval worker embedded** (`VIVA_EMBED_WORKER=1` runs the worker loops in the API process). Free background workers don't exist on Render; at scale the worker runs as its own service (`python -m viva_worker.main`). Trade-off: the free instance sleeps after inactivity, so the first request after a pause takes longer.
- **Neon direct (unpooled) connection**: asyncpg's prepared statements don't work through PgBouncer in transaction mode.
- Local development registers the agent as `viva-interviewer-local` so jobs dispatched by the deployed API never land on a laptop agent with a different database.

## Turn detector import
The multilingual turn detector is imported at module level. Imported lazily, its plugin was not registered when `download-files` ran, so its weights were never cached and every job crashed on start. Found by the end-to-end simulated run.

## Demo login is prefilled on /login (public)
The sign-in form prefills the demo recruiter account from `NEXT_PUBLIC_DEMO_EMAIL` / `NEXT_PUBLIC_DEMO_PASSWORD` so reviewers get in with one click. This is deliberate and public: anyone who opens /login can use the demo org. Leave both empty to turn it off. Real recruiters sign up for their own org, which the demo account cannot see.

## Camera integrity monitoring (added after the brief)
The brief lists video as a non-goal. We added an optional integrity layer, not video interviews. A draggable self-view runs MediaPipe face landmarks and object detection in the candidate's browser and reports time counters: face visible, looking at the screen (look-aways under 2 s are ignored as thinking), another person, a phone, leaving the tab. Video is never uploaded. A small still is stored when a signal starts (12 per session at most, deleted with the transcript at retention). Consent text moved to v2 to say this. There is no "cheating %" or "truth %". No method can measure honesty from a webcam, and a number would be invented. The recruiter sees the measurements as "signals, not proof", plus a "worth a look" list from fixed thresholds, and can mark the interview as suspected or cleared with a note (audited). None of it touches the AI score or recommendation. If the camera is denied the interview still runs, and the recruiter sees "Camera off".

## Clean LLM text before TTS, and a fallback LLM (fix from the first real session, 2026-12-20)
In the first recorded interview, three agent replies stopped after two or three words ("Okay, thanks. What…"). The transcript showed why: mid-reply, `gpt-oss-120b` degenerated into long runs of non-breaking spaces, zero-width spaces, ellipses and blank lines. Gnani TTS returned "no audio frames" for those segments, the agent fell silent, and the captions filled with dashes. Separately, Groq returned 429 (tokens per minute) seven times, which caused one 6 s gap. Fixes: `viva_core.speech_filter.SpeechFilter` strips invisible characters, releases text a whole sentence at a time (TTS is per sentence anyway, so no added latency) and never sends punctuation-only text to TTS. If 24+ characters in a row have no letter or digit, it stops the stream, drops the half sentence and speaks the orchestrator's approved question instead (event `llm_degenerate`). The live LLM is now a `FallbackAdapter` of `gpt-oss-120b` → `gpt-oss-20b` (separate rate limit). Tests use the exact junk from that session.
