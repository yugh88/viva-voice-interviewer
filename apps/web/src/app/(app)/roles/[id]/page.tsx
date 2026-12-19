"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, ExternalLink, Link2, Lock, Plus, Sparkles, Trash2 } from "lucide-react";
import { useParams, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { StatusChip } from "@/components/recruiter/chips";
import { Button, Card, Checkbox, Chip, EmptyState, ErrorState, Input, Label, Select, Skeleton, Textarea } from "@/components/ui";
import { api, errMsg } from "@/lib/api";
import { cn } from "@/lib/cn";
import { fmtDate } from "@/lib/format";

type Comp = {
  id?: string; name: string; description: string; weight: number; must_have: boolean;
  anchors: Record<"1" | "2" | "3" | "4", string>; core_question: string; probe_guidance: string; time_budget_s: number;
};
type Draft = {
  rubric_version: number | null; rubric_status: string | null; rubric_source: string | null; plan_version: number | null;
  plan_hash: string | null; locked_at: string | null; intro_s: number; outro_s: number; duration_s: number; competencies: Comp[];
};
type Role = { id: string; title: string; level: string; description: string; target_duration_min: number; draft: Draft; locked_plan_version: number | null };
type Invite = { id: string; candidate_name: string; candidate_email: string | null; expires_at: string; used: boolean; session_status: string | null; session_id: string | null };

const blank = (): Comp => ({ name: "", description: "", weight: 1, must_have: false, anchors: { "1": "", "2": "", "3": "", "4": "" }, core_question: "", probe_guidance: "", time_budget_s: 150 });

export default function RolePage() {
  const { id } = useParams<{ id: string }>();
  const search = useSearchParams();
  const qc = useQueryClient();
  const role = useQuery({ queryKey: ["role", id], queryFn: () => api<Role>(`/api/roles/${id}`) });
  const [comps, setComps] = useState<Comp[] | null>(null);
  const [dirty, setDirty] = useState(false);
  const autoDrafted = useRef(false);

  const [seenRole, setSeenRole] = useState<Role | undefined>(undefined);
  if (role.data !== seenRole) {
    setSeenRole(role.data);
    if (role.data && !dirty) setComps(role.data.draft.competencies);
  }

  const draft = useMutation({
    mutationFn: () => api<{ draft: Draft; source: string; fallback_reason: string | null }>(`/api/roles/${id}/draft-rubric`, { method: "POST" }),
    onSuccess: (r) => {
      setDirty(false);
      qc.setQueryData<Role>(["role", id], (o) => (o ? { ...o, draft: r.draft } : o));
      setComps(r.draft.competencies);
      if (r.source === "llm") toast.success("Rubric drafted from the job description. Review and edit it before locking.");
      else toast.warning(`Loaded the rubric template instead: ${r.fallback_reason ?? "the AI draft wasn't available."}`);
    },
    onError: (e) => toast.error(errMsg(e)),
  });
  useEffect(() => {
    if (search.get("draft") && role.data && !role.data.draft.competencies.length && !autoDrafted.current) { autoDrafted.current = true; draft.mutate(); }
  }, [search, role.data, draft]);

  const save = useMutation({
    mutationFn: (c: Comp[]) => api<{ draft: Draft }>(`/api/roles/${id}/draft`, { method: "PUT", json: { competencies: c } }),
    onSuccess: (r) => { setDirty(false); qc.setQueryData<Role>(["role", id], (o) => (o ? { ...o, draft: r.draft } : o)); toast.success("Draft saved"); },
    onError: (e) => toast.error(errMsg(e)),
  });
  const lock = useMutation({
    mutationFn: async () => { if (dirty && comps) await save.mutateAsync(comps); return api<{ plan_version: number; plan_hash: string }>(`/api/roles/${id}/lock`, { method: "POST" }); },
    onSuccess: (r) => { toast.success(`Plan v${r.plan_version} locked`); qc.invalidateQueries({ queryKey: ["role", id] }); },
    onError: (e) => toast.error(errMsg(e)),
  });

  const d = role.data?.draft;
  const locked = !!d?.locked_at;
  const used = useMemo(() => (d ? d.intro_s + d.outro_s + (comps ?? []).reduce((s, c) => s + (Number(c.time_budget_s) || 0), 0) : 0), [comps, d]);
  const over = d ? used - d.duration_s : 0;
  const update = (i: number, patch: Partial<Comp>) => { setComps((cs) => cs!.map((c, j) => (j === i ? { ...c, ...patch } : c))); setDirty(true); };

  if (role.isLoading) return <div className="space-y-3"><Skeleton className="h-8 w-72" /><Skeleton className="h-96 w-full" /></div>;
  if (role.isError || !role.data || !d) return <ErrorState message={errMsg(role.error)} onRetry={() => role.refetch()} />;
  const r = role.data;

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-[32px] font-semibold tracking-tight">{r.title}</h1>
          <p className="text-muted">{r.level} · {r.target_duration_min} minutes · rubric v{d.rubric_version} {d.rubric_source === "llm" ? "(AI draft)" : d.rubric_source === "template" ? "(template)" : ""}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {locked ? (
            <>
              <Chip tone="success" className="h-8 px-3"><Lock className="size-3.5" /> Plan v{d.plan_version} locked · {d.plan_hash?.slice(0, 10)}</Chip>
              <Button variant="secondary" onClick={() => { setComps(d.competencies.map((c) => ({ ...c, id: undefined }))); setDirty(true); }}>Edit as new version</Button>
            </>
          ) : (
            <>
              <Button variant="secondary" onClick={() => draft.mutate()} loading={draft.isPending}><Sparkles /> {comps?.length ? "Redraft from JD" : "Draft rubric"}</Button>
              <Button variant="secondary" onClick={() => comps && save.mutate(comps)} loading={save.isPending} disabled={!dirty}>Save draft</Button>
              <Button onClick={() => lock.mutate()} loading={lock.isPending} disabled={!comps?.length || over > 0}><Lock /> Lock plan</Button>
            </>
          )}
        </div>
      </div>

      {/* time budget math */}
      <Card className="p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="font-medium">Time budget</p>
          <p className={cn("tabular font-mono text-[13px]", over > 0 ? "text-danger-ink" : "text-muted")}>
            intro {d.intro_s}s + questions {used - d.intro_s - d.outro_s}s + wrap-up {d.outro_s}s = {Math.floor(used / 60)}m {used % 60}s of {d.duration_s / 60}m
          </p>
        </div>
        <div className="mt-3 h-2 overflow-hidden rounded-full bg-surface-2" role="meter" aria-label="Time budget used" aria-valuemin={0} aria-valuemax={d.duration_s} aria-valuenow={used}>
          <div className={cn("h-full rounded-full", over > 0 ? "bg-danger" : "bg-accent")} style={{ width: `${Math.min(100, (used / d.duration_s) * 100)}%` }} />
        </div>
        {over > 0 && <p role="alert" className="mt-2 text-[13px] text-danger-ink">Over by {over} seconds. Trim question budgets before you can lock the plan.</p>}
      </Card>

      {draft.isPending && !comps?.length ? (
        <div className="space-y-3">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-56 w-full" />)}<p className="text-center text-muted">Drafting a rubric from the job description…</p></div>
      ) : !comps?.length ? (
        <EmptyState icon={<Sparkles className="size-8" />} title="No competencies yet" body="Draft a rubric from the job description, or add competencies by hand." action={<div className="flex gap-2"><Button onClick={() => draft.mutate()} loading={draft.isPending}>Draft rubric</Button><Button variant="secondary" onClick={() => { setComps([blank()]); setDirty(true); }}>Add manually</Button></div>} />
      ) : (
        <div className="space-y-4">
          {comps.map((c, i) => (
            <Card key={i} className="p-5">
              <fieldset disabled={locked && !dirty} className="space-y-4">
                <legend className="sr-only">Competency {i + 1}</legend>
                <div className="grid gap-4 sm:grid-cols-[1fr_100px_120px_auto]">
                  <div><Label htmlFor={`n${i}`}>Competency</Label><Input id={`n${i}`} value={c.name} onChange={(e) => update(i, { name: e.target.value })} /></div>
                  <div><Label htmlFor={`w${i}`}>Weight</Label><Input id={`w${i}`} type="number" step="0.1" min="0.1" max="3" value={c.weight} onChange={(e) => update(i, { weight: Number(e.target.value) })} /></div>
                  <div><Label htmlFor={`t${i}`}>Time (s)</Label><Input id={`t${i}`} type="number" step="10" min="30" max="600" value={c.time_budget_s} onChange={(e) => update(i, { time_budget_s: Number(e.target.value) })} /></div>
                  <div className="flex items-end gap-3 pb-2">
                    <label className="flex items-center gap-2 text-[13px]"><Checkbox checked={c.must_have} onCheckedChange={(v) => update(i, { must_have: v === true })} /> Must-have</label>
                    <button type="button" aria-label={`Remove ${c.name || "competency"}`} className="rounded-md p-1 text-muted hover:bg-surface-2 hover:text-danger" onClick={() => { setComps(comps.filter((_, j) => j !== i)); setDirty(true); }}><Trash2 className="size-4" /></button>
                  </div>
                </div>
                <div><Label htmlFor={`d${i}`}>Description</Label><Input id={`d${i}`} value={c.description} onChange={(e) => update(i, { description: e.target.value })} /></div>
                <div className="grid gap-3 sm:grid-cols-4">
                  {(["1", "2", "3", "4"] as const).map((lv) => (
                    <div key={lv}><Label htmlFor={`a${i}${lv}`}>Level {lv}</Label><Textarea id={`a${i}${lv}`} rows={3} className="text-[13px]" value={c.anchors[lv]} onChange={(e) => update(i, { anchors: { ...c.anchors, [lv]: e.target.value } })} /></div>
                  ))}
                </div>
                <div className="grid gap-4 sm:grid-cols-2">
                  <div><Label htmlFor={`q${i}`}>Core question (asked out loud)</Label><Textarea id={`q${i}`} rows={3} value={c.core_question} onChange={(e) => update(i, { core_question: e.target.value })} /></div>
                  <div><Label htmlFor={`p${i}`}>Probe guidance (private)</Label><Textarea id={`p${i}`} rows={3} value={c.probe_guidance} onChange={(e) => update(i, { probe_guidance: e.target.value })} /></div>
                </div>
              </fieldset>
            </Card>
          ))}
          {(!locked || dirty) && <Button variant="secondary" onClick={() => { setComps([...comps, blank()]); setDirty(true); }}><Plus /> Add competency</Button>}
          {locked && dirty && <div className="flex justify-end"><Button onClick={() => save.mutate(comps)} loading={save.isPending}>Save as draft v{(d.rubric_version ?? 0) + 1}</Button></div>}
        </div>
      )}

      <ShareSection roleId={id} lockedVersion={r.locked_plan_version} />
    </div>
  );
}

function ShareSection({ roleId, lockedVersion }: { roleId: string; lockedVersion: number | null }) {
  const qc = useQueryClient();
  const invites = useQuery({ queryKey: ["invites", roleId], queryFn: () => api<Invite[]>(`/api/roles/${roleId}/invites`), enabled: !!lockedVersion });
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [hours, setHours] = useState(72);
  const [link, setLink] = useState<string | null>(null);
  const create = useMutation({
    mutationFn: () => api<{ url: string; duplicate_email: boolean }>(`/api/roles/${roleId}/invites`, { method: "POST", json: { candidate_name: name, candidate_email: email || null, expires_in_hours: hours } }),
    onSuccess: (r) => {
      setLink(r.url); setName(""); setEmail("");
      if (r.duplicate_email) toast.warning("This email already has an invite for this role.");
      qc.invalidateQueries({ queryKey: ["invites", roleId] });
    },
    onError: (e) => toast.error(errMsg(e)),
  });
  const copy = async (u: string) => { await navigator.clipboard.writeText(u); toast.success("Link copied"); };

  return (
    <section aria-labelledby="share">
      <h2 id="share" className="text-[24px] font-semibold tracking-tight">Share interview links</h2>
      {!lockedVersion ? <p className="mt-2 text-muted">Lock the plan to create single-use interview links.</p> : (
        <>
          <Card className="mt-4 p-5">
            <div className="grid gap-4 sm:grid-cols-[1fr_1fr_160px_auto] sm:items-end">
              <div><Label htmlFor="cn">Candidate name (optional)</Label><Input id="cn" value={name} onChange={(e) => setName(e.target.value)} /></div>
              <div><Label htmlFor="ce">Email (optional)</Label><Input id="ce" type="email" value={email} onChange={(e) => setEmail(e.target.value)} /></div>
              <div><Label htmlFor="ex">Expires in</Label><Select id="ex" value={hours} onChange={(e) => setHours(Number(e.target.value))}><option value={24}>1 day</option><option value={72}>3 days</option><option value={168}>7 days</option><option value={336}>14 days</option></Select></div>
              <Button onClick={() => create.mutate()} loading={create.isPending}><Link2 /> Create link</Button>
            </div>
            {link && (
              <div className="mt-4 flex items-center gap-2 rounded-[10px] bg-accent-soft p-3">
                <code className="min-w-0 flex-1 truncate font-mono text-[13px] text-accent-ink">{link}</code>
                <Button size="sm" variant="secondary" onClick={() => copy(link)}><Copy /> Copy</Button>
                <a href={link} target="_blank" rel="noopener noreferrer" className="inline-flex h-8 items-center gap-1.5 rounded-[10px] border border-border bg-surface px-3 text-[13px] font-medium hover:bg-surface-2"><ExternalLink className="size-4" aria-hidden /> Open</a>
              </div>
            )}
            {link && <p className="mt-2 text-[12px] text-muted">This link is shown once and works for one interview. Plan v{lockedVersion}.</p>}
          </Card>
          <div className="mt-4">
            {invites.isLoading ? <Skeleton className="h-24 w-full" /> : invites.isError ? <ErrorState message={errMsg(invites.error)} onRetry={() => invites.refetch()} /> : !invites.data?.length ? <p className="text-muted">No links yet.</p> : (
              <ul className="divide-y divide-border rounded-[12px] border border-border bg-surface">
                {invites.data.map((v) => (
                  <li key={v.id} className="flex flex-wrap items-center gap-3 px-4 py-3 text-[13px]">
                    <span className="font-medium">{v.candidate_name || "Unnamed"}</span>
                    {v.candidate_email && <span className="text-muted">{v.candidate_email}</span>}
                    <span className="ml-auto text-muted">expires {fmtDate(v.expires_at)}</span>
                    {v.session_status ? <StatusChip status={v.session_status} /> : <Chip>Not opened</Chip>}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </>
      )}
    </section>
  );
}
