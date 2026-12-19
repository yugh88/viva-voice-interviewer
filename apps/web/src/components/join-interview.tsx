"use client";

import { ArrowRight } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

/** Lets a candidate paste the interview link (or just its code) they were sent. */
export function JoinInterview() {
  const router = useRouter();
  const [value, setValue] = useState("");
  const [error, setError] = useState("");

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const raw = value.trim();
    const m = raw.match(/\/i\/([A-Za-z0-9_-]{20,})/) ?? raw.match(/^([A-Za-z0-9_-]{20,})$/);
    if (!m) {
      setError("That doesn't look like an interview link. Paste the full link from your invitation.");
      return;
    }
    router.push(`/i/${m[1]}`);
  }

  return (
    <form onSubmit={submit} className="rounded-[12px] border border-border bg-surface p-6 shadow-[var(--shadow)]" aria-labelledby="join-h">
      <h2 id="join-h" className="text-[17px] font-semibold">Here for an interview?</h2>
      <p className="mt-1 text-muted">No account needed. Paste the interview link from your invitation.</p>
      <div className="mt-4 flex flex-col gap-2 sm:flex-row">
        <label htmlFor="join-link" className="sr-only">Interview link</label>
        <input
          id="join-link"
          value={value}
          onChange={(e) => { setValue(e.target.value); setError(""); }}
          placeholder="https://…/i/your-interview-code"
          aria-invalid={!!error}
          aria-describedby={error ? "join-err" : undefined}
          className="h-12 min-w-0 flex-1 rounded-[10px] border border-border bg-bg px-4 text-[15px] outline-none focus-visible:ring-2 focus-visible:ring-accent"
        />
        <button type="submit" className="inline-flex h-12 items-center justify-center gap-2 rounded-[10px] bg-accent px-6 text-[15px] font-medium text-on-accent hover:bg-accent-ink">
          Join interview <ArrowRight className="size-4" aria-hidden />
        </button>
      </div>
      {error && <p id="join-err" role="alert" className="mt-2 text-[13px] text-danger-ink">{error}</p>}
    </form>
  );
}
