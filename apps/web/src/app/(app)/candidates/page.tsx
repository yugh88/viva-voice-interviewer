"use client";

import { useQuery } from "@tanstack/react-query";
import { Flag, Users } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { DecisionChip, RecChip, StatusChip } from "@/components/recruiter/chips";
import { Button, Chip, EmptyState, ErrorState, Select, Skeleton } from "@/components/ui";
import { api, errMsg } from "@/lib/api";
import { fmtDate, fmtDuration, STATUS_LABEL } from "@/lib/format";

type Row = {
  session_id: string; candidate_name: string; candidate_email: string | null; is_simulated: boolean; role_title: string;
  status: string; duration_s: number; started_at: string | null; recommendation: string | null; confidence: number | null;
  flags: number; decision: string | null;
};

export default function CandidatesPage() {
  const [status, setStatus] = useState("");
  const q = useQuery({ queryKey: ["candidates", status], queryFn: () => api<Row[]>(`/api/candidates${status ? `?status=${status}` : ""}`), refetchInterval: 10_000 });
  return (
    <div>
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-[32px] font-semibold tracking-tight">Candidates</h1>
          <p className="text-muted">Every interview, its AI recommendation and your decision.</p>
        </div>
        <div className="flex items-center gap-2">
          <label htmlFor="status" className="text-[13px] text-muted">Status</label>
          <Select id="status" value={status} onChange={(e) => setStatus(e.target.value)} className="w-48">
            <option value="">All</option>
            {Object.entries(STATUS_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </Select>
        </div>
      </div>
      <div className="mt-6">
        {q.isLoading ? <TableSkeleton /> : q.isError ? <ErrorState message={errMsg(q.error)} onRetry={() => q.refetch()} /> : !q.data?.length ? (
          <EmptyState icon={<Users className="size-8" />} title={status ? "No interviews with this status" : "No interviews yet"} body="Lock a role's interview plan and share the link with a candidate." action={<Button asChild><Link href="/roles">Go to roles</Link></Button>} />
        ) : (
          <div className="overflow-x-auto rounded-[12px] border border-border bg-surface shadow-[var(--shadow)]">
            <table className="w-full text-left text-[13px]">
              <thead className="bg-surface-2 text-muted">
                <tr>{["Candidate", "Role", "Status", "Duration", "AI recommendation", "Confidence", "Flags", "Decision", "Started"].map((h) => <th key={h} scope="col" className="px-4 py-3 font-medium">{h}</th>)}</tr>
              </thead>
              <tbody className="divide-y divide-border">
                {q.data.map((r) => (
                  <tr key={r.session_id} className="hover:bg-[#F0F2F8]">
                    <td className="px-4 py-3">
                      <Link href={`/sessions/${r.session_id}`} className="font-medium text-ink hover:text-accent-ink hover:underline">{r.candidate_name}</Link>
                      {r.is_simulated && <Chip tone="neutral" className="ml-2">Simulated candidate</Chip>}
                      {r.candidate_email && <div className="text-muted">{r.candidate_email}</div>}
                    </td>
                    <td className="px-4 py-3">{r.role_title}</td>
                    <td className="px-4 py-3"><StatusChip status={r.status} /></td>
                    <td className="tabular px-4 py-3 font-mono">{fmtDuration(r.duration_s)}</td>
                    <td className="px-4 py-3"><RecChip rec={r.recommendation} /></td>
                    <td className="tabular px-4 py-3 font-mono">{r.confidence != null ? `${Math.round(r.confidence * 100)}%` : "—"}</td>
                    <td className="px-4 py-3">{r.flags ? <span className="inline-flex items-center gap-1 text-warn-ink"><Flag className="size-3.5" aria-hidden />{r.flags}</span> : <span className="text-muted">0</span>}</td>
                    <td className="px-4 py-3"><DecisionChip d={r.decision} /></td>
                    <td className="px-4 py-3 text-muted">{fmtDate(r.started_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}

function TableSkeleton() {
  return <div className="space-y-2 rounded-[12px] border border-border bg-surface p-4">{Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-10 w-full" />)}</div>;
}
