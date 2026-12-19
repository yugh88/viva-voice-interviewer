import { ArrowRight, FileSearch, Mic, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { JoinInterview } from "@/components/join-interview";

export default function Home() {
  return (
    <div className="min-h-[100dvh]">
      <header className="mx-auto flex max-w-[1200px] items-center px-6 py-5">
        <span className="text-[17px] font-semibold tracking-tight">Viva</span>
        <nav className="ml-auto flex items-center gap-4 text-[13px]">
          <Link href="/architecture" className="text-muted hover:text-ink">Architecture</Link>
          <Link href="/login" className="rounded-[10px] bg-accent px-4 py-2 font-medium text-on-accent hover:bg-accent-ink">Recruiter sign in</Link>
        </nav>
      </header>
      <main id="main" className="mx-auto max-w-[1200px] px-6 pb-24 pt-16">
        <h1 className="max-w-3xl text-[44px] font-semibold leading-[1.08] tracking-tight sm:text-[64px]">
          Interviews that <span className="display-accent text-accent">listen</span>.
        </h1>
        <p className="mt-6 max-w-2xl text-[20px] text-muted">
          Viva runs a natural, structured voice interview from a shareable link, then gives your team a scorecard where every score cites verified quotes from the transcript. A person makes the final decision.
        </p>
        <div className="mt-10 flex flex-wrap gap-3">
          <Link href="/login" className="inline-flex h-12 items-center gap-2 rounded-[10px] bg-accent px-6 text-[17px] font-medium text-on-accent hover:bg-accent-ink">Open the recruiter app <ArrowRight className="size-4" aria-hidden /></Link>
          <Link href="/architecture" className="inline-flex h-12 items-center rounded-[10px] border border-border bg-surface px-6 text-[17px] font-medium hover:bg-surface-2">How it works</Link>
        </div>
        <div className="mt-12 max-w-2xl"><JoinInterview /></div>
        <section className="mt-20 grid gap-4 sm:grid-cols-3" aria-label="What Viva does">
          {[
            { icon: Mic, t: "A real conversation", b: "Low-latency voice with natural turn-taking. Candidates can interrupt, think out loud, refresh or drop off and pick up where they left off." },
            { icon: FileSearch, t: "Evidence you can trust", b: "Every score links to exact quotes, checked by code against the transcript. Missing coverage shows as insufficient evidence, never a low score." },
            { icon: ShieldCheck, t: "Fair by design", b: "Same locked plan for every candidate, blinded evaluation, injection-resistant prompts, and the human decides." },
          ].map(({ icon: I, t, b }) => (
            <div key={t} className="rounded-[12px] border border-border bg-surface p-6 shadow-[var(--shadow)]">
              <I className="size-6 text-accent" aria-hidden />
              <h2 className="mt-4 text-[17px] font-semibold">{t}</h2>
              <p className="mt-2 text-muted">{b}</p>
            </div>
          ))}
        </section>
      </main>
    </div>
  );
}
