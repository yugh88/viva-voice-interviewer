"use client";

import { Room } from "livekit-client";
import { Check, Headphones, Mic, Wifi, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Button, Card, Chip } from "@/components/ui";
import { api, errMsg } from "@/lib/api";
import { cn } from "@/lib/cn";

type Status = "idle" | "running" | "ok" | "fail";

function browserHelp(): string {
  const ua = typeof navigator !== "undefined" ? navigator.userAgent : "";
  if (/Firefox/i.test(ua)) return "In Firefox, click the microphone icon in the address bar, choose Allow, then reload this page.";
  if (/Safari/i.test(ua) && !/Chrome/i.test(ua)) return "In Safari, open Safari › Settings for This Website › Microphone, choose Allow, then reload.";
  return "In Chrome, click the lock or tune icon next to the address, set Microphone to Allow, then reload this page.";
}

function encodeWav(samples: Float32Array, rate: number): Blob {
  const buf = new ArrayBuffer(44 + samples.length * 2);
  const v = new DataView(buf);
  const w = (o: number, s: string) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
  w(0, "RIFF"); v.setUint32(4, 36 + samples.length * 2, true); w(8, "WAVE"); w(12, "fmt ");
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, rate, true);
  v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true); w(36, "data"); v.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) { const s = Math.max(-1, Math.min(1, samples[i])); v.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true); }
  return new Blob([buf], { type: "audio/wav" });
}

function downsample(input: Float32Array, from: number, to: number): Float32Array {
  if (from === to) return input;
  const ratio = from / to;
  const out = new Float32Array(Math.floor(input.length / ratio));
  for (let i = 0; i < out.length; i++) {
    const s = Math.floor(i * ratio), e = Math.min(input.length, Math.floor((i + 1) * ratio));
    let sum = 0; for (let j = s; j < e; j++) sum += input[j];
    out[i] = sum / Math.max(1, e - s);
  }
  return out;
}

export function DeviceCheck({ sessionId, resume, onDone }: { sessionId: string; resume: string | null; onDone: () => void }) {
  const [mic, setMic] = useState<Status>("idle");
  const [micErr, setMicErr] = useState<string | null>(null);
  const [level, setLevel] = useState(0);
  const [stt, setStt] = useState<Status>("idle");
  const [heard, setHeard] = useState<string | null>(null);
  const [sttErr, setSttErr] = useState<string | null>(null);
  const [spk, setSpk] = useState<Status>("idle");
  const [net, setNet] = useState<Status>("idle");
  const [netMs, setNetMs] = useState<number | null>(null);
  const [netErr, setNetErr] = useState<string | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const ctxRef = useRef<AudioContext | null>(null);
  const silentSince = useRef<number>(0);
  const sawSignal = useRef(false);

  const startMic = useCallback(async () => {
    setMic("running"); setMicErr(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
      streamRef.current = stream;
      const ctx = new AudioContext();
      ctxRef.current = ctx;
      const an = ctx.createAnalyser();
      an.fftSize = 1024;
      ctx.createMediaStreamSource(stream).connect(an);
      const data = new Float32Array(an.fftSize);
      silentSince.current = Date.now();
      const loop = () => {
        if (!ctxRef.current) return;
        an.getFloatTimeDomainData(data);
        let sum = 0; for (const x of data) sum += x * x;
        const rms = Math.sqrt(sum / data.length);
        setLevel(rms);
        if (rms > 0.01) { sawSignal.current = true; setMic("ok"); }
        else if (!sawSignal.current && Date.now() - silentSince.current > 5000) {
          setMic("fail"); setMicErr("We can't hear anything from your microphone. Check it isn't muted, or pick another input in your system settings.");
        }
        requestAnimationFrame(loop);
      };
      loop();
    } catch (e) {
      setMic("fail");
      const name = e instanceof DOMException ? e.name : "";
      setMicErr(name === "NotAllowedError" ? `Microphone access is blocked. ${browserHelp()}` : name === "NotFoundError" ? "We couldn't find a microphone. Plug one in, then try again." : `We couldn't start your microphone. ${browserHelp()}`);
    }
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- starts an external subscription (getUserMedia)
    startMic();
    return () => { ctxRef.current?.close(); ctxRef.current = null; streamRef.current?.getTracks().forEach((t) => t.stop()); };
  }, [startMic]);

  const runStt = async () => {
    if (!streamRef.current) return;
    setStt("running"); setHeard(null); setSttErr(null);
    try {
      const ctx = new AudioContext();
      const src = ctx.createMediaStreamSource(streamRef.current);
      const proc = ctx.createScriptProcessor(4096, 1, 1);
      const chunks: Float32Array[] = [];
      proc.onaudioprocess = (ev) => chunks.push(new Float32Array(ev.inputBuffer.getChannelData(0)));
      src.connect(proc); proc.connect(ctx.destination);
      await new Promise((r) => setTimeout(r, 3500));
      proc.disconnect(); src.disconnect();
      const all = new Float32Array(chunks.reduce((n, c) => n + c.length, 0));
      let o = 0; for (const c of chunks) { all.set(c, o); o += c.length; }
      const wav = encodeWav(downsample(all, ctx.sampleRate, 16000), 16000);
      await ctx.close();
      const fd = new FormData();
      fd.append("audio", wav, "check.wav");
      const r = await api<{ text: string; latency_ms: number }>(`/api/public/sessions/${sessionId}/stt-test`, { method: "POST", body: fd, resume });
      if (!r.text.trim()) { setStt("fail"); setSttErr("We didn't catch any words. Try again, a little closer to the mic."); return; }
      setHeard(r.text); setStt("ok");
    } catch (e) {
      setStt("fail"); setSttErr(errMsg(e));
    }
  };

  const runSpeaker = async () => {
    setSpk("running");
    try {
      const a = new Audio(`/api/public/tts-sample`);
      await a.play();
      a.onended = () => setSpk((s) => (s === "running" ? "idle" : s));
    } catch {
      setSpk("fail");
    }
  };

  const runNet = async () => {
    setNet("running"); setNetErr(null);
    const room = new Room();
    try {
      const t = await api<{ token: string; url: string }>(`/api/public/sessions/${sessionId}/net-test`, { method: "POST", resume });
      const t0 = performance.now();
      await room.connect(t.url, t.token);
      setNetMs(Math.round(performance.now() - t0));
      setNet("ok");
    } catch (e) {
      setNet("fail"); setNetErr(e instanceof Error && e.message.includes("configured") ? e.message : "We couldn't open a real-time connection. If you're on a corporate or college network, try a different network or a phone hotspot.");
    } finally {
      room.disconnect();
    }
  };
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- one-time network probe on mount
    runNet();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const ready = mic === "ok" && stt === "ok" && (spk === "ok") && net === "ok";

  return (
    <div className="space-y-4">
      <Card className="p-5">
        <Row icon={<Mic />} title="Microphone" status={mic}>
          {mic === "fail" ? <p className="text-danger-ink">{micErr}</p> : (
            <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-surface-2" role="meter" aria-label="Microphone level" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(Math.min(1, level * 8) * 100)}>
              <div className="h-full rounded-full bg-listen transition-[width] duration-75" style={{ width: `${Math.min(100, level * 800)}%` }} />
            </div>
          )}
          {mic === "fail" && <Button variant="secondary" size="sm" className="mt-2" onClick={startMic}>Try again</Button>}
        </Row>
      </Card>

      <Card className="p-5">
        <Row icon={<Mic />} title="Speech test" status={stt}>
          <p className="text-muted">Say a sentence like &ldquo;I&apos;m ready for my interview&rdquo;. We&apos;ll show what we heard.</p>
          {heard && <p className="mt-2 rounded-[10px] bg-listen-soft px-3 py-2 text-listen-ink">We heard: &ldquo;{heard}&rdquo;</p>}
          {sttErr && <p className="mt-2 text-danger-ink">{sttErr}</p>}
          <Button variant="secondary" size="sm" className="mt-3" onClick={runStt} loading={stt === "running"} disabled={mic !== "ok"}>
            {stt === "running" ? "Listening for 3 seconds…" : stt === "ok" ? "Test again" : "Start speech test"}
          </Button>
        </Row>
      </Card>

      <Card className="p-5">
        <Row icon={<Headphones />} title="Speakers" status={spk}>
          <p className="text-muted">Play a short sample of the interviewer&apos;s voice.</p>
          <div className="mt-3 flex flex-wrap gap-2">
            <Button variant="secondary" size="sm" onClick={runSpeaker} loading={spk === "running"}>Play sample</Button>
            <Button variant={spk === "ok" ? "soft" : "ghost"} size="sm" onClick={() => setSpk("ok")}>I heard it clearly</Button>
          </div>
          {spk === "fail" && <p className="mt-2 text-danger-ink">The sample couldn&apos;t play. Check your volume and output device, then try again.</p>}
        </Row>
      </Card>

      <Card className="p-5">
        <Row icon={<Wifi />} title="Network" status={net}>
          {net === "ok" && <p className="text-muted">Connected in <span className="tabular">{netMs} ms</span>.</p>}
          {net === "fail" && <><p className="text-danger-ink">{netErr}</p><Button variant="secondary" size="sm" className="mt-2" onClick={runNet}>Test again</Button></>}
          {net === "running" && <p className="text-muted">Checking your connection…</p>}
        </Row>
      </Card>

      <div className="flex items-center justify-between gap-3 pt-2">
        <p className="text-[13px] text-muted">{ready ? "Everything works." : "All four checks need to pass before you start."}</p>
        <Button size="lg" onClick={onDone} disabled={!ready}>Continue</Button>
      </div>
    </div>
  );
}

function Row({ icon, title, status, children }: { icon: React.ReactNode; title: string; status: Status; children: React.ReactNode }) {
  return (
    <div className="flex gap-4">
      <div className={cn("grid size-10 shrink-0 place-items-center rounded-full [&_svg]:size-5", status === "ok" ? "bg-success-soft text-success-ink" : status === "fail" ? "bg-danger-soft text-danger-ink" : "bg-surface-2 text-muted")}>{icon}</div>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <h3 className="font-semibold">{title}</h3>
          {status === "ok" && <Chip tone="success"><Check className="size-3" /> Works</Chip>}
          {status === "fail" && <Chip tone="danger"><X className="size-3" /> Needs attention</Chip>}
        </div>
        {children}
      </div>
    </div>
  );
}
