export function fmtDuration(s: number | null | undefined): string {
  if (s == null) return "—";
  const m = Math.floor(s / 60);
  const r = Math.round(s % 60);
  return `${m}:${String(r).padStart(2, "0")}`;
}

export function fmtMs(ms: number | null | undefined): string {
  if (ms == null) return "—";
  return ms >= 1000 ? `${(ms / 1000).toFixed(2)} s` : `${Math.round(ms)} ms`;
}

export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export const REC_LABEL: Record<string, string> = {
  advance: "Advance",
  hold: "Hold for review",
  do_not_advance: "Do not advance",
  do_not_advance_must_have_gap: "Do not advance (must-have gap)",
  needs_human_review: "Needs human review",
};

export const STATUS_LABEL: Record<string, string> = {
  created: "Invited",
  consented: "Consented",
  checking: "Device check",
  waiting: "Waiting room",
  live: "Live",
  paused_disconnected: "Reconnecting",
  completed: "Completed",
  abandoned: "Abandoned",
  failed: "Failed",
  evaluating: "Evaluating",
  evaluated: "Evaluated",
  eval_failed: "Evaluation failed",
};
