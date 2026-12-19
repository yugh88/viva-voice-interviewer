import { Chip, type Tone } from "@/components/ui";
import { REC_LABEL, STATUS_LABEL } from "@/lib/format";

const STATUS_TONE: Record<string, Tone> = {
  live: "listen", paused_disconnected: "warn", waiting: "warn", completed: "accent", evaluating: "accent",
  evaluated: "success", abandoned: "warn", failed: "danger", eval_failed: "danger",
};
export function StatusChip({ status }: { status: string }) {
  return <Chip tone={STATUS_TONE[status] ?? "neutral"}>{STATUS_LABEL[status] ?? status}</Chip>;
}

const REC_TONE: Record<string, Tone> = {
  advance: "success", hold: "warn", do_not_advance: "danger", do_not_advance_must_have_gap: "danger", needs_human_review: "accent",
};
export function RecChip({ rec }: { rec: string | null }) {
  if (!rec) return <span className="text-muted">—</span>;
  return <Chip tone={REC_TONE[rec] ?? "neutral"}>{REC_LABEL[rec] ?? rec}</Chip>;
}

export function DecisionChip({ d }: { d: string | null }) {
  if (!d) return <span className="text-muted">Pending</span>;
  return <Chip tone={d === "advance" ? "success" : d === "reject" ? "danger" : "warn"}>{d === "advance" ? "Advanced" : d === "reject" ? "Rejected" : "On hold"}</Chip>;
}
