# Runbook

## Deploy
1. **Database (Neon):** create a project; put its URL in `DATABASE_URL` (the app converts `sslmode=require` for asyncpg).
2. **API, worker, agent (Render):** `infra/render.yaml` blueprint; one Docker image (`infra/Dockerfile.python`) with three start commands. Set the `sync: false` env vars in the dashboard. The API pre-deploy runs `alembic upgrade head` and the seed.
3. **Web (Vercel):** project root `apps/web`; set `API_ORIGIN` to the Render API URL. Set `PUBLIC_WEB_URL` on the API to the Vercel URL.
4. **LiveKit Cloud:** create a project; set `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` on the API and the agent. The agent registers as `VIVA_AGENT_NAME` (explicit dispatch).
5. Verify: `/readyz` shows db, livekit, gnani and llm all true; then `python scripts/smoke_providers.py` with the production env.

## Operate
- `/ops`: live capacity, workers, leases, latency percentiles, quality counters.
- Logs are JSON with `session_id`, `turn_seq`, `worker_id`. Set `VIVA_PLAIN_LOGS=1` locally.
- Redeploying the agent drains: running interviews continue for up to `VIVA_DRAIN_TIMEOUT_S`, then the lease expires and another worker resumes.

## Debug
| Symptom | Check |
|---|---|
| Candidate stuck on "Connecting" | `/readyz` livekit; the agent worker is running and registered with LiveKit (agent logs); admission capacity on /ops |
| Agent never speaks | Gnani key and 429 counter on /ops; `GNANI_CONNECTS_PER_SEC` |
| Agent left, not coming back | `agent_leases` row (generation, heartbeat); worker logs `recover_orphans`; `session_events` for `agent_dispatch` and `agent_restart` |
| Evaluation failed | `jobs` row `last_error`; re-run from the review page (Re-evaluate) |
| High latency | /ops breakdown: end-of-turn vs LLM TTFT vs TTS TTFB |

## Chaos
`python scripts/chaos_agent_kill.py <api_base> <session_id>` during a live interview (needs `ENABLE_CHAOS=true`): removes the agent and reports the time until `agent_resumed`.

## Data
Retention job deletes interview data after `VIVA_RETENTION_DAYS`; recruiters can delete a candidate's data from the review page (audited).
