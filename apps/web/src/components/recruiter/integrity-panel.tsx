"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Camera, CheckCircle2, ShieldAlert } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button, Card, Chip, Dialog, DialogClose, DialogContent, Textarea } from "@/components/ui";
import { api, errMsg } from "@/lib/api";
import { fmtDate } from "@/lib/format";

export type Integrity = {
  available: boolean;
  camera?: string;
  totals?: Record<string, number>;
  pct?: { face_visible: number; looking_at_screen: number };
  needs_review?: string[];
  timeline?: { kind: string; at_ms: number; dur_ms: number }[];
  snapshots?: { kind: string; at_ms: number; image: string }[];
  marks: { verdict: string; note: string; by: string; at: string }[];
};

const KIND: Record<string, string> = {
  no_face: "Face not visible", multiple_people: "Another person in view", phone: "Phone in view", looking_away: "Looking away",
  tab_hidden: "Left the interview tab", window_blur: "Switched to another window", camera_off: "Camera off",
};
const secs = (ms = 0) => `${Math.round(ms / 1000)}s`;
const clock = (ms: number) => new Date(ms).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });

export function integrityChip(i: Integrity | undefined) {
  const mark = i?.marks[i.marks.length - 1];
  if (mark?.verdict === "suspected") return <Chip tone="danger"><ShieldAlert className="size-3" /> Suspected cheating</Chip>;
  if (mark?.verdict === "cleared") return <Chip tone="success"><CheckCircle2 className="size-3" /> Integrity cleared</Chip>;
  if (i?.needs_review?.length) return <Chip tone="warn"><AlertTriangle className="size-3" /> Integrity: needs review</Chip>;
  return null;
}

export function IntegrityPanel({ sessionId, data }: { sessionId: string; data: Integrity | undefined }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState<null | "suspected" | "cleared">(null);
  const [note, setNote] = useState("");
  const m = useMutation({
    mutationFn: (verdict: string) => api(`/api/sessions/${sessionId}/integrity`, { method: "POST", json: { verdict, note } }),
    onSuccess: () => { toast.success("Integrity review saved"); setOpen(null); setNote(""); qc.invalidateQueries({ queryKey: ["review", sessionId] }); },
    onError: (e) => toast.error(errMsg(e)),
  });

  if (!data?.available) {
    return <Card className="p-6 text-muted">No camera data for this interview. It was recorded before integrity monitoring was added, or the candidate never reached the live interview.</Card>;
  }
  const t = data.totals ?? {};
  const pct = data.pct ?? { face_visible: 0, looking_at_screen: 0 };
  const latest = data.marks[data.marks.length - 1];
  const stats: [string, string, boolean][] = [
    ["Camera", data.camera === "on" ? "On" : "Off", data.camera !== "on"],
    ["Face visible", `${pct.face_visible}%`, pct.face_visible < 80],
    ["Looking at the screen", `${pct.looking_at_screen}%`, pct.looking_at_screen < 65],
    ["Another person in view", secs(t.multi_ms), (t.multi_ms ?? 0) >= 3000],
    ["Phone in view", secs(t.phone_ms), (t.phone_ms ?? 0) >= 2000],
    ["Left the tab", `${t.tab_hidden ?? 0}× · ${secs(t.hidden_ms)}`, (t.tab_hidden ?? 0) >= 2],
  ];

  return (
    <div className="space-y-4">
      <Card className="p-5">
        <div className="flex flex-wrap items-start gap-3">
          <div className="min-w-0 flex-1">
            <h2 className="flex items-center gap-2 font-semibold"><Camera className="size-4" aria-hidden /> Integrity signals</h2>
            <p className="mt-1 text-[13px] text-muted">Measured on the candidate&apos;s device during the interview. <strong>Signals, not proof.</strong> Looking away is often just thinking. These never change the AI score or recommendation.</p>
          </div>
          <div className="flex gap-2">
            <Button size="sm" variant="secondary" onClick={() => setOpen("cleared")}><CheckCircle2 /> Mark as cleared</Button>
            <Button size="sm" variant="danger" onClick={() => setOpen("suspected")}><ShieldAlert /> Mark suspected cheating</Button>
          </div>
        </div>
        {latest && (
          <p className="mt-3 rounded-[10px] bg-surface-2 p-3 text-[13px]">
            {latest.verdict === "suspected" ? "Marked as suspected cheating" : "Marked as cleared"} by {latest.by}, {fmtDate(latest.at)}: “{latest.note}”
          </p>
        )}
        {!!data.needs_review?.length && (
          <div className="mt-3 rounded-[10px] bg-warn-soft p-3 text-[13px] text-warn-ink">
            <p className="font-medium">Worth a look</p>
            <ul className="mt-1 list-disc pl-5">{data.needs_review.map((r) => <li key={r}>{r}</li>)}</ul>
          </div>
        )}
        <dl className="mt-4 grid gap-3 sm:grid-cols-3">
          {stats.map(([k, v, warn]) => (
            <div key={k} className="rounded-[10px] border border-border p-3">
              <dt className="text-[12px] text-muted">{k}</dt>
              <dd className={warn ? "tabular font-mono text-[20px] text-warn-ink" : "tabular font-mono text-[20px]"}>{v}</dd>
            </div>
          ))}
        </dl>
      </Card>

      {!!data.snapshots?.length && (
        <Card className="p-5">
          <h3 className="font-semibold">Stills taken when a signal started</h3>
          <ul className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
            {data.snapshots.map((s, i) => (
              <li key={i} className="overflow-hidden rounded-[10px] border border-border">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={s.image} alt={`${KIND[s.kind] ?? s.kind} at ${clock(s.at_ms)}`} className="aspect-[4/3] w-full -scale-x-100 object-cover" />
                <p className="px-2 py-1 text-[12px]">{KIND[s.kind] ?? s.kind} · <span className="tabular text-muted">{clock(s.at_ms)}</span></p>
              </li>
            ))}
          </ul>
        </Card>
      )}

      <Card className="p-5">
        <h3 className="font-semibold">Timeline</h3>
        {!data.timeline?.length ? <p className="mt-2 text-muted">Nothing was detected.</p> : (
          <ul className="mt-3 space-y-1 text-[13px]">
            {data.timeline.map((e, i) => (
              <li key={i} className="flex gap-3"><span className="tabular w-20 font-mono text-muted">{clock(e.at_ms)}</span><span className="flex-1">{KIND[e.kind] ?? e.kind}</span>{e.dur_ms > 0 && <span className="tabular font-mono text-muted">{secs(e.dur_ms)}</span>}</li>
            ))}
          </ul>
        )}
      </Card>

      <Dialog open={!!open} onOpenChange={(o) => !o && setOpen(null)}>
        <DialogContent title={open === "suspected" ? "Mark as suspected cheating" : "Mark integrity as cleared"} description="Add a note saying what you saw. It's saved with your name in the audit log.">
          <Textarea autoFocus value={note} onChange={(e) => setNote(e.target.value)} placeholder="What did you see?" aria-label="Integrity note" />
          <div className="mt-4 flex justify-end gap-2">
            <DialogClose asChild><Button variant="secondary">Cancel</Button></DialogClose>
            <Button variant={open === "suspected" ? "danger" : "primary"} disabled={note.trim().length < 3} loading={m.isPending} onClick={() => open && m.mutate(open)}>Save</Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
