"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Bot, Calculator, Info, RefreshCw, Scissors, Trash2, User, Zap } from "lucide-react";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { DecisionChip, RecChip, StatusChip } from "@/components/recruiter/chips";
import { type Integrity, IntegrityPanel, integrityChip } from "@/components/recruiter/integrity-panel";
import { LatencyChart } from "@/components/recruiter/latency-chart";
import { Button, Card, Chip, Dialog, DialogClose, DialogContent, DialogTrigger, ErrorState, Skeleton, Tabs, TabsContent, TabsList, TabsTrigger, Textarea, Tip } from "@/components/ui";
import { api, errMsg } from "@/lib/api";
import { cn } from "@/lib/cn";
import { fmtDate, fmtDuration, fmtMs, REC_LABEL } from "@/lib/format";

type Ev = { id: string; turn_id: string; char_start: number; char_end: number; quote: string; supports: string; match: string };
type Score = { competency_id: string; name: string; weight: number; must_have: boolean; anchors: Record<string, string>; score: number | null; confidence: number; rationale: string; sample_scores: (number | null)[]; coverage: string; evidence: Ev[] };
type Turn = { id: string; seq: number; speaker: string; text: string; spoken_text: string | null; interrupted: boolean; kind: string; started_at: string | null; elapsed_ms: number; latency: null | { voice_to_voice_ms: number | null; llm_ttft_ms: number | null; tts_ttfb_ms: number | null; eou_delay_ms: number | null } };
type Review = {
  session: { id: string; status: string; started_at: string | null; ended_at: string | null; duration_s: number; end_reason: string | null; plan_hash: string; is_partial: boolean };
  candidate: { name: string; email: string | null; is_simulated: boolean };
  role: { id: string; title: string; level: string };
  plan: { version: number | null; rubric_version: number | null };
  evaluation: null | { status: string; recommendation: string | null; confidence: number | null; detail: { weighted_mean?: number | null; reasons?: string[]; needs_review?: string[] }; model_ids: string[]; prompt_version: string; rubric_version: number; plan_hash: string; quotes_proposed: number; quotes_rejected: number; error: string | null; formula: string; finished_at: string | null };
  scores: Score[];
  flags: { type: string; severity: string; detail: string; turn_id: string | null }[];
  turns: Turn[];
  metrics: { turn_seq: number; voice_to_voice_ms: number | null; llm_ttft_ms: number | null; tts_ttfb_ms: number | null; eou_delay_ms: number | null; stt_latency_ms: number | null; interrupted: boolean; at: string }[];
  events: { type: string; detail: Record<string, unknown>; at: string }[];
  decisions: { decision: string; note: string; by: string; overridden: boolean; ai_recommendation: string | null; at: string }[];
  integrity?: Integrity;
};

const FLAG_LABEL: Record<string, string> = {
  injection_attempt: "Prompt-injection attempt", needs_human_review: "Scorers disagreed", must_have_not_assessed: "Must-have not assessed",
  asr_quality_low: "Speech recognition quality low", integrity_long_pause_fluent: "Long pause, then fluent answer", integrity_written_style: "Written-style answer",
  integrity_repeat_requests: "Many repeat requests", partial_session: "Partial interview", evidence_hallucination: "Quotes failed verification",
};

export default function ReviewPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["review", id],
    queryFn: () => api<Review>(`/api/sessions/${id}/review`),
    refetchInterval: (query) => {
      const d = query.state.data;
      return d && (["live", "paused_disconnected", "evaluating", "completed", "abandoned"].includes(d.session.status) || d.evaluation?.status === "running") ? 4000 : false;
    },
  });
  const cfg = useQuery({ queryKey: ["config"], queryFn: () => api<{ chaos_enabled: boolean }>("/api/config") });
  const [hl, setHl] = useState<Ev | null>(null);
  const prevEval = useRef("");
  useEffect(() => {
    const s = q.data?.evaluation?.status ?? "";
    if (prevEval.current === "running" && s === "done") toast.success("Evaluation ready");
    prevEval.current = s;
  }, [q.data?.evaluation?.status]);

  const reeval = useMutation({ mutationFn: () => api(`/api/sessions/${id}/reevaluate`, { method: "POST" }), onSuccess: () => { toast("Evaluation queued"); qc.invalidateQueries({ queryKey: ["review", id] }); }, onError: (e) => toast.error(errMsg(e)) });
  const chaos = useMutation({ mutationFn: () => api<{ removed: number }>(`/api/sessions/${id}/chaos/kill-agent`, { method: "POST" }), onSuccess: (r) => toast(`Removed ${r.removed} agent(s). Recovery should start within seconds.`), onError: (e) => toast.error(errMsg(e)) });
  const del = useMutation({ mutationFn: () => api(`/api/sessions/${id}/data`, { method: "DELETE" }), onSuccess: () => { toast.success("Candidate data deleted"); router.push("/candidates"); }, onError: (e) => toast.error(errMsg(e)) });

  const jump = (e: Ev) => {
    setHl(e);
    document.getElementById(`turn-${e.turn_id}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
  };

  if (q.isLoading) return <div className="space-y-4"><Skeleton className="h-24 w-full" /><div className="grid gap-6 lg:grid-cols-2"><Skeleton className="h-96" /><Skeleton className="h-96" /></div></div>;
  if (q.isError || !q.data) return <ErrorState message={errMsg(q.error)} onRetry={() => q.refetch()} />;
  const r = q.data;
  const ev = r.evaluation;
  const live = ["live", "paused_disconnected"].includes(r.session.status);

  return (
    <div className="space-y-6">
      {/* header */}
      <Card className="p-5">
        <div className="flex flex-wrap items-start gap-4">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-[24px] font-semibold tracking-tight">{r.candidate.name}</h1>
              {r.candidate.is_simulated && <Chip>Simulated candidate</Chip>}
              <StatusChip status={r.session.status} />
              {r.session.is_partial && <Chip tone="warn">Partial transcript</Chip>}
              {integrityChip(r.integrity)}
            </div>
            <p className="mt-1 text-muted">{r.role.title} · plan v{r.plan.version} · <span className="tabular font-mono">{fmtDuration(r.session.duration_s)}</span> · {r.session.end_reason ? `ended: ${r.session.end_reason.replaceAll("_", " ")}` : fmtDate(r.session.started_at)}</p>
          </div>
          <div className="flex flex-col items-end gap-2">
            <div className="flex items-center gap-2">
              <span className="text-[13px] text-muted">AI recommendation</span>
              {ev?.status === "done" ? <RecChip rec={ev.recommendation} /> : ev?.status === "failed" ? <Chip tone="danger">Evaluation failed</Chip> : ev ? <Chip tone="accent">Evaluating…</Chip> : <span className="text-muted">—</span>}
              {ev?.confidence != null && <Chip tone="neutral" className="tabular">{Math.round(ev.confidence * 100)}% confidence</Chip>}
            </div>
            <p className="text-[12px] text-muted">A recommendation, not a decision. You decide.</p>
          </div>
        </div>
        <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-border pt-4">
          <DecisionButtons sessionId={id} aiRec={ev?.recommendation ?? null} disabled={live} />
          {r.decisions[0] && <span className="text-[13px] text-muted">Latest: <DecisionChip d={r.decisions[0].decision} /> by {r.decisions[0].by}{r.decisions[0].overridden ? " (overrode AI)" : ""}</span>}
          <div className="ml-auto flex gap-2">
            {cfg.data?.chaos_enabled && live && <Button variant="secondary" size="sm" onClick={() => chaos.mutate()} loading={chaos.isPending}><Zap /> Restart agent (chaos)</Button>}
            {!live && <Button variant="ghost" size="sm" onClick={() => reeval.mutate()} loading={reeval.isPending}><RefreshCw /> Re-run evaluation</Button>}
            <Dialog>
              <DialogTrigger asChild><Button variant="ghost" size="sm"><Trash2 /> Delete data</Button></DialogTrigger>
              <DialogContent title="Delete this candidate's data?" description="This permanently deletes the transcript, evaluation and metrics for this interview. It can't be undone.">
                <div className="flex justify-end gap-2"><DialogClose asChild><Button variant="secondary">Cancel</Button></DialogClose><Button variant="danger" onClick={() => del.mutate()} loading={del.isPending}>Delete permanently</Button></div>
              </DialogContent>
            </Dialog>
          </div>
        </div>
        {r.flags.length > 0 && (
          <ul className="mt-4 flex flex-wrap gap-2" aria-label="Flags">
            {r.flags.map((f, i) => (
              <li key={i}><Tip content={<>{f.detail}{f.type.startsWith("integrity") && " Signals, not proof."}</>}>
                <button onClick={() => f.turn_id && document.getElementById(`turn-${f.turn_id}`)?.scrollIntoView({ behavior: "smooth", block: "center" })}>
                  <Chip tone={f.severity === "high" ? "danger" : f.severity === "warn" ? "warn" : "neutral"}><AlertTriangle className="size-3" /> {FLAG_LABEL[f.type] ?? f.type}</Chip>
                </button>
              </Tip></li>
            ))}
          </ul>
        )}
      </Card>

      <Tabs defaultValue="score">
        <TabsList><TabsTrigger value="score">Scorecard</TabsTrigger><TabsTrigger value="integrity">Integrity</TabsTrigger><TabsTrigger value="quality">Session quality</TabsTrigger><TabsTrigger value="audit">Audit</TabsTrigger></TabsList>

        <TabsContent value="score" className="mt-4">
          <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
            <section aria-label="Scorecard" className="space-y-4">
              {!ev ? <Card className="p-6 text-muted">{live ? "The interview is in progress. The evaluation starts when it ends." : "No evaluation yet."}</Card>
                : ev.status === "running" ? <Card className="space-y-3 p-6"><p className="font-medium">Evaluating the transcript…</p><Skeleton className="h-20 w-full" /><Skeleton className="h-20 w-full" /></Card>
                : ev.status === "failed" ? <ErrorState message={`The evaluation failed: ${ev.error ?? "unknown error"}`} onRetry={() => reeval.mutate()} />
                : (
                  <>
                    {r.scores.map((s) => <ScoreCard key={s.competency_id} s={s} onJump={jump} active={hl} />)}
                    <Card className="p-5 text-[13px]">
                      <p className="flex items-center gap-2 font-medium"><Calculator className="size-4" aria-hidden /> How this was computed</p>
                      <p className="mt-2 text-muted">{ev.formula}</p>
                      {ev.detail.weighted_mean != null && <p className="mt-2">Weighted mean: <span className="tabular font-mono">{ev.detail.weighted_mean}</span> → {REC_LABEL[ev.recommendation ?? ""]}</p>}
                      {ev.detail.reasons?.map((x) => <p key={x} className="mt-1 text-warn-ink">{x}</p>)}
                      <p className="mt-2 text-muted">Every quote shown was checked by code to be a verbatim substring of the candidate&apos;s transcript. {ev.quotes_rejected} of {ev.quotes_proposed} AI-proposed quotes failed that check and were discarded.</p>
                    </Card>
                  </>
                )}
            </section>
            <Transcript turns={r.turns} hl={hl} />
          </div>
        </TabsContent>

        <TabsContent value="integrity" className="mt-4">
          <IntegrityPanel sessionId={id} data={r.integrity} />
        </TabsContent>

        <TabsContent value="quality" className="mt-4 space-y-4">
          <Card className="p-5">
            <h2 className="font-semibold">Voice-to-voice latency per turn</h2>
            <p className="mb-3 text-[13px] text-muted">Candidate end of speech → first agent audio. Dashed lines are targets, not claims.</p>
            <LatencyChart points={r.metrics} />
          </Card>
          <div className="grid gap-4 sm:grid-cols-4">
            {[
              ["Interruptions", r.metrics.filter((m) => m.interrupted).length],
              ["Disconnects", r.events.filter((e) => e.type === "disconnect").length],
              ["Agent recoveries", r.events.filter((e) => e.type === "agent_resumed").length],
              ["Injection attempts", r.events.filter((e) => e.type === "injection_attempt").length],
            ].map(([k, v]) => <Card key={k as string} className="p-4"><p className="text-[13px] text-muted">{k}</p><p className="tabular font-mono text-[24px]">{v}</p></Card>)}
          </div>
          <Card className="p-5">
            <h2 className="font-semibold">Session events</h2>
            <ul className="mt-3 space-y-1 font-mono text-[12px]">
              {r.events.map((e, i) => <li key={i}><span className="text-muted">{new Date(e.at).toLocaleTimeString()}</span> {e.type} <span className="text-muted">{Object.keys(e.detail).length ? JSON.stringify(e.detail) : ""}</span></li>)}
            </ul>
          </Card>
        </TabsContent>

        <TabsContent value="audit" className="mt-4">
          <Card className="p-5">
            <dl className="grid gap-x-6 gap-y-3 text-[13px] sm:grid-cols-[200px_1fr]">
              <dt className="text-muted">Plan hash</dt><dd className="break-all font-mono">{r.session.plan_hash}</dd>
              <dt className="text-muted">Plan / rubric version</dt><dd>v{r.plan.version} / v{r.plan.rubric_version}</dd>
              <dt className="text-muted">Evaluation models</dt><dd className="font-mono">{ev?.model_ids.join(", ") || "—"}</dd>
              <dt className="text-muted">Prompt version</dt><dd className="font-mono">{ev?.prompt_version ?? "—"}</dd>
              <dt className="text-muted">Sample scores</dt><dd className="font-mono">{r.scores.map((s) => `${s.name}: [${s.sample_scores.map((x) => x ?? "∅").join(", ")}]`).join(" · ") || "—"}</dd>
              <dt className="text-muted">Quotes rejected (hallucinations)</dt><dd className="tabular font-mono">{ev ? `${ev.quotes_rejected} / ${ev.quotes_proposed}` : "—"}</dd>
              <dt className="text-muted">Evaluated at</dt><dd>{fmtDate(ev?.finished_at)}</dd>
              <dt className="text-muted">Decisions</dt><dd>{r.decisions.length ? r.decisions.map((d, i) => <p key={i}><DecisionChip d={d.decision} /> {d.by}, {fmtDate(d.at)}{d.overridden ? " (overrode AI)" : ""}: “{d.note}”</p>) : "—"}</dd>
            </dl>
          </Card>
        </TabsContent>
      </Tabs>
    </div>
  );
}

function ScoreCard({ s, onJump, active }: { s: Score; onJump: (e: Ev) => void; active: Ev | null }) {
  const insufficient = s.score == null;
  return (
    <Card className={cn("p-5", insufficient && "border-dashed bg-surface-2/40 shadow-none")}>
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="font-semibold">{s.name}</h3>
        {s.must_have && <Chip tone="accent">Must-have</Chip>}
        <span className="text-[12px] text-muted">weight {s.weight}</span>
        <div className="ml-auto flex items-center gap-1.5" aria-label={insufficient ? "Insufficient evidence" : `Score ${s.score} of 4`}>
          {insufficient ? <Chip tone="neutral"><Info className="size-3" /> Insufficient evidence</Chip> : [1, 2, 3, 4].map((n) => (
            <span key={n} className={cn("size-3 rounded-full border", n <= s.score! ? "border-accent bg-accent" : "border-border-strong bg-transparent")} />
          ))}
          {!insufficient && <span className="tabular ml-1 font-mono text-[13px]">{s.score}/4</span>}
        </div>
      </div>
      {!insufficient && <p className="mt-2 rounded-[10px] bg-surface-2 px-3 py-2 text-[13px]"><span className="text-muted">Level {s.score}: </span>{s.anchors[String(s.score)]}</p>}
      <p className="mt-2 text-[15px]">{s.rationale}</p>
      {s.evidence.length > 0 && (
        <div className="mt-3 flex flex-wrap gap-2">
          {s.evidence.map((e) => (
            <button key={e.id} onClick={() => onJump(e)} className={cn("max-w-full rounded-[10px] border px-2.5 py-1.5 text-left text-[13px] transition-colors", active?.id === e.id ? "border-warn bg-warn-soft" : "border-border bg-surface hover:border-border-strong", e.supports === "negative" && "border-l-4 border-l-danger", e.supports === "positive" && "border-l-4 border-l-success")}
              aria-label={`Evidence: ${e.quote}. Show in transcript`}>
              <span className="line-clamp-2">“{e.quote}”</span>
            </button>
          ))}
        </div>
      )}
      <p className="mt-3 text-[12px] text-muted">Confidence {Math.round(s.confidence * 100)}% · coverage {s.coverage.replaceAll("_", " ")} · {s.evidence.length} verified quote{s.evidence.length === 1 ? "" : "s"}</p>
    </Card>
  );
}

function Transcript({ turns, hl }: { turns: Turn[]; hl: Ev | null }) {
  return (
    <section aria-label="Transcript" className="lg:sticky lg:top-20 lg:max-h-[calc(100dvh-7rem)] lg:overflow-y-auto">
      <Card className="divide-y divide-border">
        {turns.length === 0 && <p className="p-6 text-muted">No transcript yet.</p>}
        {turns.map((t) => {
          const isHl = hl?.turn_id === t.id;
          const shown = t.spoken_text ?? t.text;
          return (
            <div key={t.id} id={`turn-${t.id}`} className={cn("flex gap-3 p-4 transition-colors duration-200", isHl && "bg-warn-soft/40")}>
              <div className={cn("grid size-7 shrink-0 place-items-center rounded-full", t.speaker === "agent" ? "bg-accent-soft text-accent-ink" : "bg-listen-soft text-listen-ink")} aria-hidden>
                {t.speaker === "agent" ? <Bot className="size-4" /> : <User className="size-4" />}
              </div>
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2 text-[12px] text-muted">
                  <span className="font-medium text-ink">{t.speaker === "agent" ? "Viva" : "Candidate"}</span>
                  <span className="tabular font-mono">{fmtDuration(Math.floor(t.elapsed_ms / 1000))}</span>
                  {t.kind === "probe" && <Chip tone="accent">Follow-up</Chip>}
                  {t.interrupted && <Chip tone="warn"><Scissors className="size-3" /> Interrupted</Chip>}
                  {t.latency?.voice_to_voice_ms != null && (
                    <Tip content={<span className="font-mono">voice-to-voice {fmtMs(t.latency.voice_to_voice_ms)} · end-of-turn {fmtMs(t.latency.eou_delay_ms)} · LLM TTFT {fmtMs(t.latency.llm_ttft_ms)} · TTS TTFB {fmtMs(t.latency.tts_ttfb_ms)}</span>}>
                      <button className="tabular font-mono underline decoration-dotted">{fmtMs(t.latency.voice_to_voice_ms)}</button>
                    </Tip>
                  )}
                </div>
                <p className="mt-1 whitespace-pre-wrap text-[15px]">
                  {isHl && hl ? (<>{t.text.slice(0, hl.char_start)}<mark className="evidence-hl">{t.text.slice(hl.char_start, hl.char_end)}</mark>{t.text.slice(hl.char_end)}</>) : shown}
                </p>
                {t.interrupted && t.spoken_text && t.spoken_text !== t.text && <p className="mt-1 text-[12px] text-muted">Planned: {t.text}</p>}
              </div>
            </div>
          );
        })}
      </Card>
    </section>
  );
}

function DecisionButtons({ sessionId, aiRec, disabled }: { sessionId: string; aiRec: string | null; disabled: boolean }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState<null | "advance" | "hold" | "reject">(null);
  const [note, setNote] = useState("");
  const m = useMutation({
    mutationFn: (d: string) => api<{ overridden: boolean }>(`/api/sessions/${sessionId}/decision`, { method: "POST", json: { decision: d, note } }),
    onMutate: async (d) => {
      await qc.cancelQueries({ queryKey: ["review", sessionId] });
      const prev = qc.getQueryData<Review>(["review", sessionId]);
      qc.setQueryData<Review>(["review", sessionId], (o) => o && { ...o, decisions: [{ decision: d, note, by: "You", overridden: false, ai_recommendation: aiRec, at: new Date().toISOString() }, ...o.decisions] });
      return { prev };
    },
    onError: (e, _d, ctx) => { if (ctx?.prev) qc.setQueryData(["review", sessionId], ctx.prev); toast.error(errMsg(e)); },
    onSuccess: (r) => { toast.success(r.overridden ? "Decision saved. It differs from the AI recommendation and is marked as an override." : "Decision saved"); setOpen(null); setNote(""); },
    onSettled: () => { qc.invalidateQueries({ queryKey: ["review", sessionId] }); qc.invalidateQueries({ queryKey: ["candidates"] }); },
  });
  const label = { advance: "Advance", hold: "Hold", reject: "Reject" } as const;
  return (
    <>
      {(["advance", "hold", "reject"] as const).map((d) => (
        <Button key={d} variant={d === "advance" ? "primary" : d === "reject" ? "secondary" : "secondary"} size="sm" disabled={disabled} onClick={() => setOpen(d)}>{label[d]}</Button>
      ))}
      <Dialog open={!!open} onOpenChange={(o) => !o && setOpen(null)}>
        <DialogContent title={`${open ? label[open] : ""} this candidate`} description="Add a note explaining your decision. It's stored with the AI recommendation for calibration.">
          <Textarea autoFocus value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why this decision?" aria-label="Decision note" />
          <div className="mt-4 flex justify-end gap-2">
            <DialogClose asChild><Button variant="secondary">Cancel</Button></DialogClose>
            <Button disabled={note.trim().length < 3} loading={m.isPending} onClick={() => open && m.mutate(open)}>Save decision</Button>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
