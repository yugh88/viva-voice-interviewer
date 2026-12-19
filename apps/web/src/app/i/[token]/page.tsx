"use client";

import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, Clock, Ear, MessageSquareQuote, ShieldCheck } from "lucide-react";
import dynamic from "next/dynamic";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { DeviceCheck } from "@/components/candidate/device-check";
import { Button, Card, Checkbox, ErrorState, Skeleton } from "@/components/ui";
import { api, errMsg } from "@/lib/api";

const LiveInterview = dynamic(() => import("@/components/candidate/live-interview").then((m) => m.LiveInterview), { ssr: false });

type InviteInfo =
  | { state: "invalid" }
  | { state: "expired" }
  | { state: "completed" }
  | {
      state: "valid"; company: string; role_title: string; role_level: string; duration_min: number;
      candidate_first_name: string | null; session_id: string | null; session_status: string | null;
      can_resume: boolean; consent_version: string; retention_days: number;
    };
type Status = { sections: { id: string; label: string }[]; status: string };
type Step = "welcome" | "check" | "consent" | "live" | "rejoin" | "done";

const KEY = (t: string) => `viva:resume:${t.slice(0, 12)}`;

export default function CandidatePage() {
  const { token } = useParams<{ token: string }>();
  const [resume, setResume] = useState<string | null>(() => (typeof window === "undefined" ? null : sessionStorage.getItem(KEY(token))));

  const info = useQuery({
    queryKey: ["invite", token, resume],
    queryFn: () => api<InviteInfo>(`/api/public/invites/${token}`, { resume }),
  });
  const [step, setStep] = useState<Step>("welcome");
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [sections, setSections] = useState<Status["sections"]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [agree, setAgree] = useState(false);

  // a refresh or reopened tab: offer to rejoin (needs a click so audio can start).
  // Derived during render from the latest invite info (React's "adjust state on prop change").
  const [seen, setSeen] = useState<InviteInfo | undefined>(undefined);
  if (info.data !== seen) {
    setSeen(info.data);
    const d = info.data;
    if (d?.state === "valid" && d.session_id && d.can_resume && !sessionId) {
      setSessionId(d.session_id);
      if (d.session_status === "live" || d.session_status === "paused_disconnected" || d.session_status === "waiting") setStep("rejoin");
      else if (d.session_status === "consented") setStep("consent");
      else setStep("check");
    }
  }

  useEffect(() => {
    if (!sessionId) return;
    api<Status>(`/api/public/sessions/${sessionId}/status`, { resume }).then((s) => setSections(s.sections)).catch(() => undefined);
  }, [sessionId, resume]);

  if (info.isLoading) return <Shell><Skeleton className="h-8 w-2/3" /><Skeleton className="mt-4 h-40 w-full" /></Shell>;
  if (info.isError) return <Shell><ErrorState message={errMsg(info.error)} onRetry={() => info.refetch()} /></Shell>;
  const d = info.data!;
  if (d.state === "invalid") return <Notice title="This link isn't valid" body="Check that you opened the full link from your invitation. If it still doesn't work, reply to the email you got it from." />;
  if (d.state === "expired") return <Notice title="This link has expired" body="Ask the hiring team for a new interview link." />;
  if (d.state === "completed") return <Done />;

  const begin = async () => {
    setBusy(true); setErr(null);
    try {
      const r = await api<{ session_id: string; resume_secret: string }>(`/api/public/invites/${token}/session`, { method: "POST", resume });
      sessionStorage.setItem(KEY(token), r.resume_secret);
      setResume(r.resume_secret);
      setSessionId(r.session_id);
      setStep("check");
    } catch (e) { setErr(errMsg(e)); } finally { setBusy(false); }
  };

  const consent = async () => {
    if (!sessionId) return;
    setBusy(true); setErr(null);
    try {
      // this click is also the user gesture that unlocks audio playback (Safari / iOS)
      const AC = window.AudioContext ?? (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      if (AC) { const c = new AC(); await c.resume(); await c.close(); }
      await api(`/api/public/sessions/${sessionId}/consent`, { method: "POST", json: { accepted: true, consent_text_version: d.consent_version }, resume });
      setStep("live");
    } catch (e) { setErr(errMsg(e)); } finally { setBusy(false); }
  };

  if (step === "live" && sessionId) {
    return <LiveInterview sessionId={sessionId} resume={resume} roleTitle={`${d.role_title} · ${d.company}`} sections={sections} onEnded={() => setStep("done")} />;
  }
  if (step === "done") return <Done />;

  return (
    <Shell>
      {step === "welcome" && (
        <>
          <p className="text-[13px] text-muted">{d.company} · {d.role_title}</p>
          <h1 className="mt-2 text-[32px] font-semibold leading-tight tracking-tight sm:text-[44px]">
            {d.candidate_first_name ? `Hi ${d.candidate_first_name}, ` : ""}let&apos;s get you <span className="display-accent text-accent">ready</span>.
          </h1>
          <p className="mt-4 text-[17px] text-muted">You&apos;ll be interviewed by an AI. A human makes the decision.</p>
          <Card className="mt-8 divide-y divide-border">
            <Item icon={<Clock />} title={`About ${d.duration_min} minutes`} body="A short conversation about your experience, one topic at a time." />
            <Item icon={<Ear />} title="Speak naturally" body="Take your time to think. You can ask the interviewer to repeat or rephrase any question." />
            <Item icon={<MessageSquareQuote />} title="Find a quiet spot" body="Headphones help. Use Chrome, Safari or Firefox on a laptop or phone." />
          </Card>
          {err && <div className="mt-4"><ErrorState message={err} /></div>}
          <div className="mt-8 flex justify-end"><Button size="lg" onClick={begin} loading={busy}>Check my mic and speakers</Button></div>
        </>
      )}

      {step === "check" && sessionId && (
        <>
          <h1 className="text-[32px] font-semibold tracking-tight">Device check</h1>
          <p className="mb-6 mt-2 text-muted">This takes under a minute and makes sure the interviewer can hear you.</p>
          <DeviceCheck sessionId={sessionId} resume={resume} onDone={() => setStep("consent")} />
        </>
      )}

      {step === "consent" && (
        <>
          <h1 className="text-[32px] font-semibold tracking-tight">Before we start</h1>
          <Card className="mt-6 space-y-4 p-6 text-[15px]">
            <div className="flex gap-3"><ShieldCheck className="mt-0.5 size-5 shrink-0 text-accent" aria-hidden /><div>
              <p><strong>What is recorded:</strong> your voice is processed live to transcribe what you say. The transcript is stored; the raw audio is not.</p>
              <p className="mt-2"><strong>Camera:</strong> a small preview of your camera stays on screen during the interview. It checks, on your device, whether your face is visible, where you&apos;re looking, and whether a phone or another person is in view. Video is not uploaded. We store those measurements and a few small still images taken when something is detected, so the hiring team can review them. They are signals, not proof, and a person decides.</p>
              <p className="mt-2"><strong>How it&apos;s used:</strong> the {d.company} hiring team reviews the transcript and an AI-generated summary that quotes your answers. <strong>A person makes the final decision.</strong></p>
              <p className="mt-2"><strong>How long we keep it:</strong> {d.retention_days} days, then it is deleted. You can ask the hiring team to delete it sooner.</p>
              <p className="mt-2"><strong>Questions or need another format?</strong> Reply to your invitation email and the team will help, including an interview with a person instead.</p>
            </div></div>
          </Card>
          <label className="mt-6 flex cursor-pointer items-start gap-3">
            <Checkbox checked={agree} onCheckedChange={(v) => setAgree(v === true)} aria-describedby="consent-text" />
            <span id="consent-text">I understand that I&apos;ll talk with an AI interviewer, and I agree to my voice being transcribed and my camera being checked on my device, as described above.</span>
          </label>
          {err && <div className="mt-4"><ErrorState message={err} /></div>}
          <div className="mt-8 flex justify-end"><Button size="lg" onClick={consent} disabled={!agree} loading={busy}>I agree and start</Button></div>
        </>
      )}

      {step === "rejoin" && (
        <div className="mt-16 text-center">
          <h1 className="text-[32px] font-semibold tracking-tight">Welcome <span className="display-accent text-accent">back</span>.</h1>
          <p className="mx-auto mt-3 max-w-md text-muted">Your interview is paused and your answers so far are saved. Rejoin to continue from where you left off.</p>
          <Button size="lg" className="mt-8" onClick={() => setStep("live")}>Rejoin interview</Button>
        </div>
      )}
    </Shell>
  );
}

function Shell({ children }: { children: React.ReactNode }) {
  return (
    <div className="min-h-[100dvh]">
      <header className="mx-auto flex max-w-[720px] items-center px-6 py-5"><span className="text-[17px] font-semibold tracking-tight">Viva</span></header>
      <main id="main" className="mx-auto max-w-[720px] px-6 pb-16 pt-4">{children}</main>
    </div>
  );
}

function Item({ icon, title, body }: { icon: React.ReactNode; title: string; body: string }) {
  return (
    <div className="flex gap-4 p-5">
      <div className="grid size-10 shrink-0 place-items-center rounded-full bg-accent-soft text-accent-ink [&_svg]:size-5" aria-hidden>{icon}</div>
      <div><p className="font-semibold">{title}</p><p className="text-muted">{body}</p></div>
    </div>
  );
}

function Notice({ title, body }: { title: string; body: string }) {
  return <Shell><div className="mt-16 text-center"><h1 className="text-[32px] font-semibold tracking-tight">{title}</h1><p className="mx-auto mt-3 max-w-md text-muted">{body}</p></div></Shell>;
}

function Done() {
  return (
    <Shell>
      <div className="mt-16 text-center">
        <CheckCircle2 className="mx-auto size-12 text-success" aria-hidden />
        <h1 className="mt-4 text-[32px] font-semibold tracking-tight sm:text-[44px]">You&apos;re all <span className="display-accent text-accent">set</span>.</h1>
        <p className="mx-auto mt-3 max-w-md text-[17px] text-muted">Thank you for your time. The hiring team will review your interview and get back to you. You can close this tab.</p>
      </div>
    </Shell>
  );
}
