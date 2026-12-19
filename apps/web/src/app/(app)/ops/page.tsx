"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { Card, Chip, ErrorState, Skeleton, Tabs, TabsList, TabsTrigger } from "@/components/ui";
import { api, errMsg } from "@/lib/api";
import { cn } from "@/lib/cn";
import { fmtDate, fmtMs } from "@/lib/format";

type PQ = { p50: number | null; p95: number | null };
type Summary = {
  targets: { voice_to_voice_p50_ms: number; voice_to_voice_p95_ms: number };
  live: { active_interviews: number; capacity: number; waiting: number; workers: { id: string; kind: string; heartbeat_age_s: number; active_jobs: number; cpu_pct: number | null }[]; leases: { session_id: string; worker_id: string; heartbeat_age_s: number }[] };
  quality: {
    turns: number; voice_to_voice_ms: PQ; stt_latency_ms: PQ; llm_ttft_ms: PQ; tts_ttfb_ms: PQ; eou_delay_ms: PQ; interruptions: number; sessions: number;
    interruptions_per_interview: number | null; reconnects: number; disconnects: number; agent_recoveries: number; gnani_429: number; stt_rotations: number; injection_attempts: number;
    evaluations: { done: number; failed: number; success_rate: number | null }; quotes: { proposed: number; rejected: number; hallucination_rate: number | null };
  };
};
type SessionRow = { session_id: string; status: string; started_at: string | null; role: string; turns: number; v2v_p50: number | null; v2v_p95: number | null; interruptions: number };

export default function OpsPage() {
  const [win, setWin] = useState("24h");
  const s = useQuery({ queryKey: ["ops", win], queryFn: () => api<Summary>(`/api/ops/summary?window=${win}`), refetchInterval: 5000 });
  const rows = useQuery({ queryKey: ["ops-sessions"], queryFn: () => api<SessionRow[]>("/api/ops/sessions"), refetchInterval: 10000 });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div><h1 className="text-[32px] font-semibold tracking-tight">Operations</h1><p className="text-muted">Real measurements from real interviews. Targets are shown for reference, not as claims.</p></div>
        <Tabs value={win} onValueChange={setWin}><TabsList><TabsTrigger value="24h">Last 24 h</TabsTrigger><TabsTrigger value="7d">Last 7 days</TabsTrigger></TabsList></Tabs>
      </div>
      {s.isLoading ? <div className="grid gap-4 sm:grid-cols-4">{Array.from({ length: 8 }).map((_, i) => <Skeleton key={i} className="h-24" />)}</div>
        : s.isError || !s.data ? <ErrorState message={errMsg(s.error)} onRetry={() => s.refetch()} /> : (() => {
          const { live, quality: q, targets } = s.data;
          return (
            <>
              <section aria-label="Live" className="grid gap-4 sm:grid-cols-4">
                <Stat label="Active interviews" value={`${live.active_interviews}`} sub={`of ${live.capacity} admission capacity`} />
                <Stat label="Waiting room" value={`${live.waiting}`} />
                <Stat label="Workers reporting" value={`${live.workers.length}`} sub={live.workers.map((w) => `${w.kind} ${w.heartbeat_age_s}s ago`).join(" · ") || "none in the last 10 min"} />
                <Stat label="Agent leases held" value={`${live.leases.length}`} sub={live.leases.map((l) => `heartbeat ${l.heartbeat_age_s}s`).join(" · ")} />
              </section>
              <section aria-label="Latency" className="grid gap-4 sm:grid-cols-5">
                <LatStat label="Voice-to-voice" v={q.voice_to_voice_ms} t50={targets.voice_to_voice_p50_ms} t95={targets.voice_to_voice_p95_ms} />
                <LatStat label="End-of-turn delay" v={q.eou_delay_ms} />
                <LatStat label="STT final delay" v={q.stt_latency_ms} />
                <LatStat label="LLM time to first token" v={q.llm_ttft_ms} />
                <LatStat label="TTS time to first byte" v={q.tts_ttfb_ms} />
              </section>
              <p className="text-[12px] text-muted">{q.turns} measured agent turns across {q.sessions} interviews in this window.</p>
              <section aria-label="Conversation quality" className="grid gap-4 sm:grid-cols-4">
                <Stat label="Interruptions per interview" value={q.interruptions_per_interview != null ? `${q.interruptions_per_interview}` : "—"} sub={`${q.interruptions} total`} />
                <Stat label="Reconnects / disconnects" value={`${q.reconnects} / ${q.disconnects}`} />
                <Stat label="Agent recoveries" value={`${q.agent_recoveries}`} />
                <Stat label="Gnani 429s" value={`${q.gnani_429}`} sub={`${q.stt_rotations} STT socket rotations`} />
                <Stat label="Evaluation success" value={q.evaluations.success_rate != null ? `${Math.round(q.evaluations.success_rate * 100)}%` : "—"} sub={`${q.evaluations.done} done · ${q.evaluations.failed} failed`} />
                <Stat label="Quote hallucination rate" value={q.quotes.hallucination_rate != null ? `${(q.quotes.hallucination_rate * 100).toFixed(1)}%` : "—"} sub={`${q.quotes.rejected} of ${q.quotes.proposed} proposed quotes discarded`} />
                <Stat label="Injection attempts" value={`${q.injection_attempts}`} />
              </section>
            </>
          );
        })()}

      <Card className="overflow-x-auto">
        <div className="p-5 pb-0"><h2 className="font-semibold">Per-session drill-down</h2><p className="text-[13px] text-muted">Open a session for its latency timeline with interruption and reconnect markers.</p></div>
        {rows.isLoading ? <div className="p-5"><Skeleton className="h-32" /></div> : rows.isError ? <div className="p-5"><ErrorState message={errMsg(rows.error)} /></div> : !rows.data?.length ? <p className="p-5 text-muted">No interviews yet.</p> : (
          <table className="mt-4 w-full text-left text-[13px]">
            <thead className="bg-surface-2 text-muted"><tr>{["Session", "Role", "Status", "Turns", "V2V p50", "V2V p95", "Interruptions", "Started"].map((h) => <th key={h} scope="col" className="px-4 py-2.5 font-medium">{h}</th>)}</tr></thead>
            <tbody className="divide-y divide-border">
              {rows.data.map((r) => (
                <tr key={r.session_id}>
                  <td className="px-4 py-2.5"><Link className="font-mono text-accent-ink hover:underline" href={`/sessions/${r.session_id}`}>{r.session_id.slice(0, 8)}</Link></td>
                  <td className="px-4 py-2.5">{r.role}</td><td className="px-4 py-2.5"><Chip>{r.status}</Chip></td>
                  <td className="tabular px-4 py-2.5 font-mono">{r.turns}</td>
                  <td className={cn("tabular px-4 py-2.5 font-mono", r.v2v_p50 && r.v2v_p50 > 1200 && "text-warn-ink")}>{fmtMs(r.v2v_p50)}</td>
                  <td className={cn("tabular px-4 py-2.5 font-mono", r.v2v_p95 && r.v2v_p95 > 2000 && "text-warn-ink")}>{fmtMs(r.v2v_p95)}</td>
                  <td className="tabular px-4 py-2.5 font-mono">{r.interruptions}</td>
                  <td className="px-4 py-2.5 text-muted">{fmtDate(r.started_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}

function Stat({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return <Card className="p-4"><p className="text-[13px] text-muted">{label}</p><p className="tabular mt-1 font-mono text-[24px]">{value}</p>{sub && <p className="mt-1 text-[12px] text-muted">{sub}</p>}</Card>;
}

function LatStat({ label, v, t50, t95 }: { label: string; v: PQ; t50?: number; t95?: number }) {
  const miss50 = t50 && v.p50 != null && v.p50 > t50;
  const miss95 = t95 && v.p95 != null && v.p95 > t95;
  return (
    <Card className="p-4">
      <p className="text-[13px] text-muted">{label}</p>
      <p className="tabular mt-1 font-mono text-[20px]"><span className={cn(miss50 && "text-warn-ink")}>{fmtMs(v.p50)}</span> <span className="text-[13px] text-muted">p50</span></p>
      <p className="tabular font-mono text-[15px]"><span className={cn(miss95 && "text-warn-ink")}>{fmtMs(v.p95)}</span> <span className="text-[13px] text-muted">p95</span></p>
      {t50 && <p className="mt-1 text-[12px] text-muted">target p50 &lt; {t50} ms, p95 &lt; {t95} ms</p>}
    </Card>
  );
}
