import Link from "next/link";
import { Mermaid } from "@/components/mermaid";
import { MEASURED } from "./measured";

export const metadata = { title: "Architecture" };

const SECTIONS = [
  ["context", "System context"],
  ["pipeline", "Real-time voice pipeline"],
  ["state", "Interview state machine"],
  ["resilience", "Resilience flows"],
  ["evaluation", "Evaluation pipeline"],
  ["integrity", "Integrity monitoring"],
  ["data", "Data model"],
  ["scale", "Scaling to 10,000+ interviews"],
  ["hosting", "Hosting today"],
  ["roadmap", "Built vs roadmap"],
] as const;

const D = {
  context: `flowchart LR
  C[Candidate browser<br/>camera self-view + on-device checks] -- HTTPS --> W[Next.js web<br/>Vercel]
  R[Recruiter browser] -- HTTPS --> W
  W -- same-origin proxy /api --> A[FastAPI API]
  C <-- WebRTC audio + data --> LK[(LiveKit Cloud SFU<br/>TURN, rooms, dispatch)]
  A -- token + explicit dispatch --> LK
  LK -- job --> AG[Agent workers<br/>LiveKit Agents]
  AG <-- WS streaming --> STT[Gnani Prisma STT]
  AG <-- WS per sentence --> TTS[Gnani Timbre TTS]
  AG -- streaming chat + tools --> LLM[Groq LLM]
  AG -- turns, state, leases, metrics --> PG[(Postgres)]
  A --> PG
  EW[Eval worker] -- SKIP LOCKED jobs --> PG
  EW -- extraction + scoring --> LLM
  C -- integrity counters + stills --> W`,
  integrity: `flowchart LR
  CAM[Camera] --> MP[MediaPipe in the browser<br/>face landmarks + object detection]
  MP -- every 250 ms --> CNT[Counters<br/>face · gaze · person · phone · tab]
  MP -- when a signal starts --> ST[One small still<br/>192x144 JPEG]
  CNT -- every 10 s --> API[POST /proctor<br/>rate-limited, validated]
  ST --> API
  API --> PG[(session_events<br/>max 12 stills, retention)]
  PG --> REV[Review: Integrity tab<br/>signals, not proof]
  REV --> MARK[Recruiter marks<br/>suspected or cleared, audited]
  classDef code fill:#D5ECE8,stroke:#2F8F83;
  class MP,CNT,API,REV code;`,
  pipeline: `sequenceDiagram
  autonumber
  participant Cand as Candidate mic
  participant SFU as LiveKit SFU
  participant VAD as Silero VAD (agent)
  participant STT as Gnani STT (WS)
  participant TD as Turn detector
  participant O as Orchestrator
  participant LLM as Groq LLM
  participant TTS as Gnani TTS
  Cand->>SFU: Opus audio (WebRTC)
  SFU->>VAD: PCM frames
  SFU->>STT: 1024-byte PCM frames, real time
  VAD-->>TD: end of speech
  STT-->>TD: final transcript (no partials)
  TD->>O: user turn complete (after 0.7-4.5 s endpointing)
  O->>LLM: compact context + tools (current item, time left, last 6 turns)
  LLM-->>O: tool call: ask_probe / advance (validated)
  LLM-->>TTS: sentence 1 (streamed)
  TTS-->>SFU: audio chunks
  SFU-->>Cand: agent voice
  Note over Cand,VAD: Barge-in: candidate speaks > 0.55 s during playout
  Cand->>VAD: speech
  VAD-->>TTS: interrupt: close TTS socket, cancel LLM
  VAD-->>O: agent turn saved as interrupted, spoken_text = what was played`,
  state: `stateDiagram-v2
  [*] --> GREETING_DISCLOSURE
  GREETING_DISCLOSURE --> READY_CHECK: disclosure spoken
  READY_CHECK --> QUESTION: begin_questions
  QUESTION --> QUESTION: ask_probe (<= 2, time left)
  QUESTION --> QUESTION: advance / forced (item over by 30 s)
  QUESTION --> WRAP_UP: no items left / <= 2 min (uncovered must-haves first)
  QUESTION --> CLOSING: time up (45 s grace) / candidate confirmed end
  WRAP_UP --> CANDIDATE_QUESTIONS: candidate has a question
  CANDIDATE_QUESTIONS --> CLOSING: <= 2 min or done
  WRAP_UP --> CLOSING: end_interview
  CLOSING --> ENDED: goodbye played
  ENDED --> [*]`,
  refresh: `sequenceDiagram
  participant B as Browser
  participant API
  participant AG as Agent
  participant DB as Postgres
  B--xAG: tab refreshed (participant leaves)
  AG->>DB: status paused_disconnected, snapshot, clock paused
  B->>API: GET /invites/{token} (resume cookie)
  API-->>B: session live, can_resume
  B->>API: POST /token (resume secret)
  API-->>B: room token (same room iv_{id})
  B->>AG: joins as cand_{id}
  AG->>DB: status live, clock resumes
  AG-->>B: "Welcome back. We were talking about X..."`,
  crash: `sequenceDiagram
  participant B as Browser
  participant API
  participant DB as Postgres
  participant LK as LiveKit
  participant A2 as New agent
  Note over B: agent participant leaves (crash / kill)
  B->>API: POST /recover (every 4 s until agent is back)
  API->>LK: list participants: no agent
  API->>DB: SELECT lease FOR UPDATE: expired?
  DB-->>API: yes: generation+1, pending
  API->>LK: create_dispatch(room, {session_id, generation})
  Note over API,DB: concurrent /recover or sweep calls see the pending lease and do nothing
  LK->>A2: job
  A2->>DB: claim_lease(generation) (stale generations lose)
  A2->>DB: load session_state snapshot + last turns
  A2-->>B: "Thanks for waiting, I'm back. We were on this question..."`,
  drain: `sequenceDiagram
  participant P as Platform
  participant W as Agent worker
  participant LK as LiveKit
  participant DB as Postgres
  P->>W: SIGTERM (redeploy)
  W->>LK: drain: stop accepting jobs
  Note over W: running interviews continue up to drain timeout (20 min)
  alt interview ends in time
    W->>DB: completed, evaluation job
  else drain timeout
    W->>DB: final snapshot, lease left to expire
    Note over DB: recover_orphans sweep (5 s) or the client's /recover re-dispatches to a new worker
  end`,
  evaluation: `flowchart LR
  T[Transcript turns<br/>+ locked plan + coverage] --> B[PII blinding]
  B --> A[Pass A: LLM evidence extraction<br/>verbatim quotes per competency]
  A --> V{{Quote verification<br/>deterministic code}}
  V -- exact / fuzzy >= 92 snap --> E[Verified evidence<br/>char spans]
  V -- not found / injection span --> X[Discarded<br/>counted as hallucination]
  E --> S[Pass B: 3 scoring samples<br/>temp 0.4, anchors only]
  S --> M[Median + spread<br/>code]
  M --> R[Recommendation + confidence<br/>deterministic rules]
  R --> H[Recruiter decides<br/>note required]
  classDef llm fill:#E2E0FB,stroke:#5B51E0;
  classDef code fill:#D5ECE8,stroke:#2F8F83;
  class A,S llm;
  class B,V,M,R code;`,
  data: `erDiagram
  ORGS ||--o{ ROLES : has
  ROLES ||--o{ RUBRICS : versions
  RUBRICS ||--o{ COMPETENCIES : has
  ROLES ||--o{ INTERVIEW_PLANS : versions
  INTERVIEW_PLANS ||--o{ PLAN_ITEMS : has
  ROLES ||--o{ INVITES : issues
  INVITES ||--|| INTERVIEW_SESSIONS : opens
  INTERVIEW_SESSIONS ||--o{ CONSENTS : requires
  INTERVIEW_SESSIONS ||--|| SESSION_STATE : snapshot
  INTERVIEW_SESSIONS ||--o{ TURNS : transcript
  INTERVIEW_SESSIONS ||--|| AGENT_LEASES : owned_by
  INTERVIEW_SESSIONS ||--o{ TURN_METRICS : latency
  INTERVIEW_SESSIONS ||--o{ SESSION_EVENTS : audit
  INTERVIEW_SESSIONS ||--o{ EVALUATIONS : evaluated
  EVALUATIONS ||--o{ COMPETENCY_SCORES : scores
  COMPETENCY_SCORES ||--o{ EVIDENCE : cites
  EVIDENCE }o--|| TURNS : quotes
  EVALUATIONS ||--o{ FLAGS : raises
  INTERVIEW_SESSIONS ||--o{ DECISIONS : human`,
  scale: `flowchart TB
  subgraph Edge
    V[Vercel web, CDN]
  end
  subgraph India regions
    LB[API autoscaled, stateless] --> PGB[PgBouncer]
    PGB --> PGP[(Postgres primary<br/>partitioned turn_metrics, events)]
    PGP --> PGR[(Read replica for /ops)]
    LB --> RD[(Redis: distributed admission<br/>+ Gnani token buckets)]
    LKC[LiveKit SFU cluster<br/>region-pinned rooms] --> AGP[Agent worker pool<br/>N = concurrent x cpu/session / cpu/worker x 1.3]
    AGP --> RD
    AGP --> PGB
    Q[[Queue: SQS / Redis Streams]] --> EVP[Eval workers autoscaled]
  end
  AGP --> GN[Gnani regional pool<br/>enterprise concurrency]
  AGP --> LLMP[LLM providers<br/>per-provider buckets + fallback]
  EVP --> LLMP
  V --> LB`,
};

function Why({ children }: { children: React.ReactNode }) {
  return <aside className="mt-4 rounded-[12px] border-l-4 border-accent bg-accent-soft/60 p-4 text-[15px]"><p className="smallcaps mb-1 text-accent-ink">Why this way</p>{children}</aside>;
}

function Section({ id, title, children }: { id: string; title: string; children: React.ReactNode }) {
  return <section id={id} aria-labelledby={`${id}-h`} className="scroll-mt-24 space-y-4"><h2 id={`${id}-h`} className="text-[24px] font-semibold tracking-tight">{title}</h2>{children}</section>;
}

export default function ArchitecturePage() {
  const m = MEASURED;
  const workersFor10k = m.cpu_pct_per_session != null ? Math.ceil((10000 * m.cpu_pct_per_session) / (m.cpu_pct_per_worker * 0.7)) : null;
  return (
    <div className="min-h-[100dvh]">
      <header className="sticky top-0 z-20 border-b border-border bg-[rgb(238_240_246/.85)] backdrop-blur">
        <div className="mx-auto flex h-14 max-w-[1200px] items-center px-6"><Link href="/" className="text-[17px] font-semibold tracking-tight">Viva</Link><span className="ml-3 text-muted">/ architecture</span></div>
      </header>
      <div className="mx-auto grid max-w-[1200px] gap-10 px-6 py-10 lg:grid-cols-[220px_1fr]">
        <nav aria-label="On this page" className="hidden lg:block">
          <ol className="sticky top-24 space-y-1 text-[13px]">
            {SECTIONS.map(([id, t], i) => <li key={id}><a href={`#${id}`} className="block rounded-[8px] px-2 py-1 text-muted hover:bg-surface-2 hover:text-ink"><span className="tabular font-mono">{i + 1}.</span> {t}</a></li>)}
          </ol>
        </nav>
        <main id="main" className="min-w-0 max-w-[860px] space-y-14">
          <div>
            <h1 className="text-[44px] font-semibold leading-tight tracking-tight">How Viva <span className="display-accent text-accent">works</span>.</h1>
            <p className="mt-3 text-[17px] text-muted">A browser talks to a LiveKit room over WebRTC. A Python agent in that room runs Gnani speech-to-text, a deterministic interview orchestrator with an LLM for phrasing, and Gnani text-to-speech. Everything that matters is written to Postgres so any process can die without losing the interview. A separate worker turns the transcript into an evidence-backed scorecard, and an optional on-device camera check gives the recruiter integrity signals to review.</p>
          </div>

          <Section id="context" title="1. System context">
            <Mermaid chart={D.context} label="System context diagram" />
            <p>The candidate and recruiter only ever talk to one origin: Next.js proxies <code>/api</code> to FastAPI, so cookies stay httpOnly and there is no CORS surface. Audio never touches our API: it flows browser ↔ LiveKit SFU ↔ agent. The API mints short-lived room tokens only after consent, and explicitly dispatches one agent job per interview room. The agent is the only component that holds provider sockets (Gnani, LLM). The eval worker is decoupled through a Postgres job table.</p>
            <Why>WebRTC rather than raw WebSockets for audio: echo cancellation, jitter buffers, Opus, ICE restarts and TURN fallback for college and corporate networks come for free. A plain WebSocket would need all of that rebuilt, and fails behind many proxies.</Why>
          </Section>

          <Section id="pipeline" title="2. Real-time voice pipeline">
            <Mermaid chart={D.pipeline} label="Sequence diagram of one conversational turn including barge-in" />
            <p>Gnani Prisma streams finals only, with no partial transcripts. Barge-in is therefore driven by Silero VAD running in the agent, not by text. The LiveKit multilingual turn detector sits on top of the finals so a thinking pause (&ldquo;um, let me think&rdquo;) does not trigger a reply. Endpointing waits 0.7 to 4.5 s because candidates think in interviews. Interruptions need 0.55 s of speech, so backchannels like &ldquo;mm-hmm&rdquo; don&apos;t cut the interviewer off, and false interruptions resume.</p>
            <p>Gnani TTS has no cancel message, so barge-in closes the socket. Replies are synthesised sentence by sentence so the first short sentence starts playing while the LLM finishes. Every new Gnani connection takes a token from a process-wide bucket (the account allows about one request per second).</p>
            <Why>Voice-to-voice latency is the sum of end-of-turn delay, LLM time to first token, and TTS time to first byte. We measure each one per turn (<Link href="/ops" className="underline">/ops</Link>). We tune endpointing for politeness over speed, because an interviewer who jumps in feels rude.</Why>
          </Section>

          <Section id="state" title="3. Interview state machine">
            <Mermaid chart={D.state} label="State diagram of the interview orchestrator" />
            <p>A deterministic orchestrator owns the flow. The LLM phrases questions and judges answer sufficiency only through tools (<code>assess_answer</code>, <code>ask_probe</code>, <code>advance</code>, <code>repeat_or_rephrase</code>, <code>end_interview</code>), and the orchestrator validates every call. A probe beyond the limit or past the item&apos;s budget is rejected and turned into an advance. The clock counts active time only. At two minutes left, low-weight items are skipped and uncovered must-haves go first. Unreached items are recorded as &ldquo;not covered&rdquo;, which evaluation shows as insufficient evidence, never as a low score.</p>
            <Why>&ldquo;LLM does everything&rdquo; is untestable and unfair: two candidates would get different interviews. With a state machine, the same locked plan runs for everyone, the rules have unit tests, and the state serialises to JSON so another process can resume it exactly.</Why>
          </Section>

          <Section id="resilience" title="4. Resilience flows">
            <h3 className="text-[17px] font-semibold">a. Refresh or rejoin</h3>
            <Mermaid chart={D.refresh} label="Sequence diagram of a page refresh and rejoin" />
            <h3 className="text-[17px] font-semibold">b. Agent crash → lease → re-dispatch → resume</h3>
            <Mermaid chart={D.crash} label="Sequence diagram of agent crash recovery" />
            <h3 className="text-[17px] font-semibold">c. Graceful redeploy (drain)</h3>
            <Mermaid chart={D.drain} label="Sequence diagram of graceful drain on redeploy" />
            <p>Every turn is committed in the same transaction as the orchestrator snapshot, through an ordered async writer so the audio loop never waits on the database. The agent heartbeats its lease every 3 s with a 10 s TTL. Recovery is idempotent: a row lock plus a generation number guarantees at most one agent per session, even with many concurrent <code>/recover</code> calls. We test this with 20 in parallel and expect exactly one winner. The clock stays paused while the candidate or agent is away.</p>
            <Why>Agent workers hold no state that matters, so a crash, a redeploy, and a scale-in event are all the same code path: snapshot, lease expiry, re-dispatch, resume. Two triggers (the candidate&apos;s browser and a 5 s sweep) mean recovery doesn&apos;t depend on any single component staying up.</Why>
          </Section>

          <Section id="evaluation" title="5. Evaluation pipeline">
            <Mermaid chart={D.evaluation} label="Evaluation pipeline flowchart, LLM steps in indigo, deterministic steps in teal" />
            <p>Indigo boxes use an LLM; teal boxes are deterministic code. The evaluator never sees the candidate&apos;s name or email, and the transcript sits in a delimited block marked as untrusted data. Quotes must be verbatim substrings of a candidate turn: code checks this, snaps near-misses (rapidfuzz ≥ 92) to the exact span, and discards anything else. Quotes from sentences containing injection attempts are discarded too. Scoring sees only verified quotes plus the behavioural anchors, runs three samples, and takes the median. A spread of 2 or more raises <em>needs human review</em>. The recommendation and confidence are a formula, shown on the review page.</p>
            <Why>Trust is the product. An LLM summary that might invent a quote is worse than no summary. Making verification deterministic means &ldquo;100% of displayed quotes are real&rdquo; is a property of the code, not a hope.</Why>
          </Section>

          <Section id="integrity" title="6. Integrity monitoring">
            <Mermaid chart={D.integrity} label="Integrity monitoring flowchart, from the candidate's camera to the recruiter's review" />
            <p>During the live interview a small, draggable camera self-view sits in the corner. MediaPipe runs in the candidate&apos;s browser and measures face visibility, head and eye direction, a second face or person, a phone in view, and tab or window switches. Look-aways under 2 s are ignored, because people look away to think. Video is never uploaded. The browser posts time counters every 10 s, and a single small still when a signal starts. The API keeps at most 12 stills per session and deletes them with the transcript at retention.</p>
            <p>The recruiter&apos;s Integrity tab shows the totals, a timeline, the stills and a &ldquo;worth a look&rdquo; list based on fixed thresholds, then lets them mark the interview as suspected cheating or cleared, with a note. If the camera is denied, the interview still runs and the recruiter sees &ldquo;Camera off&rdquo;.</p>
            <Why>There is no &ldquo;cheating %&rdquo; or &ldquo;truth %&rdquo;. No method can measure honesty from a webcam, and a number would be invented and unfair to people who look away to think, wear glasses or have a disability. Raw measurements plus a human judgement are honest. They never change the AI score or recommendation, and they never auto-reject.</Why>
          </Section>

          <Section id="data" title="7. Data model">
            <Mermaid chart={D.data} label="Entity relationship diagram of the core tables" />
            <p>Rubrics and plans are versioned and immutable once locked. A content hash of the plan snapshot is stored on every session, so audits can prove which questions and anchors a candidate faced. Jobs, leases and events live in the same Postgres, so there is one datastore to run.</p>
          </Section>

          <Section id="scale" title="8. Scaling to 10,000+ concurrent interviews">
            <Mermaid chart={D.scale} label="Scaled deployment topology" />
            <ul className="list-disc space-y-2 pl-5">
              <li><strong>Agent workers are stateless</strong> (state is in Postgres), so they scale horizontally and LiveKit dispatch load-balances jobs. Sizing: <code className="font-mono">workers = concurrent × cpu_per_session ÷ cpu_per_worker × headroom</code>.{" "}
                {m.cpu_pct_per_session != null ? <>Measured in our deployment on {m.measured_on}: <strong className="tabular">{m.cpu_pct_per_session}%</strong> of one core per live session ({m.method}). At 70% target utilisation of {m.cpu_pct_per_worker / 100}-core workers, 10,000 interviews need about <strong className="tabular">{workersFor10k?.toLocaleString()}</strong> workers. <span className="text-muted">(measured, single sample; re-measure under load)</span></>
                  : <span className="text-muted">CPU per session has not been measured yet in our deployment, so we don&apos;t quote a number.</span>}
              </li>
              <li><strong>Gnani:</strong> each interview holds about two sockets (STT and TTS), so 10k interviews means about 20k concurrent sockets. A free or pay-as-you-go key allows 20 sockets and about 1 request per second, so this needs an enterprise concurrency agreement and a regional pool of keys. Our admission controller (capacity check plus waiting room) already exists. At scale it becomes a distributed counter in Redis, and the per-process token bucket becomes a shared one.</li>
              <li><strong>Postgres:</strong> PgBouncer in front; partition <code>turn_metrics</code> and <code>session_events</code> by day; a read replica serves /ops; move the job queue from <code>SKIP LOCKED</code> to SQS or Redis Streams past about 1k jobs per second. Turn writes are about 1 per 10 s per interview, around 1k per second at 10k interviews, which a tuned primary handles.</li>
              <li><strong>LiveKit:</strong> LiveKit Cloud, or a self-hosted multi-node SFU, with rooms pinned to India regions for latency. The free Build plan allows only 5 concurrent cloud-hosted agent sessions, which is fine for the demo, not for production.</li>
              <li><strong>Evaluation</strong> is asynchronous and horizontally scalable. LLM rate limits are handled with per-provider token buckets and a fallback model.</li>
            </ul>
          </Section>

          <Section id="hosting" title="9. Hosting today">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src="/diagrams/system-architecture.svg" alt="Hand-drawn system architecture: candidate and recruiter browsers, Vercel, Render FastAPI with the evaluation worker, Neon Postgres, LiveKit Cloud SFU and voice agent, Gnani and Groq" className="w-full rounded-[12px] border border-border" />
            <ul className="list-disc space-y-2 pl-5">
              <li><strong>Web</strong> on Vercel, built from <code>apps/web</code> on every push to <code>main</code>.</li>
              <li><strong>API</strong> on Render (Singapore), Docker, with the evaluation worker loops in the same process. It migrates and seeds on start. The free instance sleeps when idle, so the first request can take about 30 s.</li>
              <li><strong>Voice agent</strong> on LiveKit Cloud in India (<code>ap-south</code>), next to the SFU and close to candidates.</li>
              <li><strong>Postgres</strong> on Neon (Singapore), using the direct connection because asyncpg prepared statements don&apos;t work through PgBouncer.</li>
            </ul>
            <Why>Everything is managed and on free tiers for the demo, with the real-time path (SFU and agent) in India and the stateful parts in Singapore. The agent only talks to Postgres once per turn and off the audio loop, so the cross-region hop doesn&apos;t add to voice latency.</Why>
          </Section>

          <Section id="roadmap" title="10. What's built vs roadmap">
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="rounded-[12px] border border-border bg-surface p-5">
                <p className="smallcaps text-success-ink">Built</p>
                <ul className="mt-2 list-disc space-y-1 pl-5 text-[15px]">
                  <li>Consent gate (API refuses room tokens without consent)</li><li>Live voice interview with barge-in and false-interruption resume</li><li>Deterministic orchestrator: time budget, probes, must-have priority</li><li>Refresh, network drop and agent-crash recovery with leases</li><li>Admission control and waiting room</li><li>Evidence extraction with deterministic quote verification</li><li>Three-sample scoring, flags, deterministic recommendation</li><li>Review page with evidence-to-transcript highlighting</li><li>/ops with per-turn latency from real sessions</li><li>Recruiter role, rubric, plan lock and invite flow</li><li>On-device camera integrity signals with recruiter review and marking</li>
                </ul>
              </div>
              <div className="rounded-[12px] border border-border bg-surface p-5">
                <p className="smallcaps text-muted">Roadmap</p>
                <ul className="mt-2 list-disc space-y-1 pl-5 text-[15px]">
                  <li>Diarisation to detect a second voice</li><li>Audio recording egress and playback</li><li>Question-variant rotation per session</li><li>ATS webhooks and calendar scheduling</li><li>Multilingual interviews (en-IN + hi-IN code-mix is supported by the STT; demo is English)</li><li>Distributed admission control (Redis) and shared Gnani buckets</li><li>Second evaluation model for cross-model agreement</li><li>Calibrating integrity thresholds on real sessions, and a lighter model for low-end devices</li>
                </ul>
              </div>
            </div>
          </Section>
        </main>
      </div>
    </div>
  );
}
