"use client";

import { RoomAudioRenderer, RoomContext, useLocalParticipant, useTrackVolume, useTranscriptions, useVoiceAssistant } from "@livekit/components-react";
import { DisconnectReason, type Participant, ParticipantKind, Room, RoomEvent, Track, type LocalAudioTrack, type RemoteParticipant } from "livekit-client";
import { Mic, MicOff, RotateCcw, Square } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { Button, Dialog, DialogClose, DialogContent, DialogTrigger } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { cn } from "@/lib/cn";
import { CameraPip } from "./camera-pip";
import { type OrbState, VoiceOrb } from "./voice-orb";

type TokenResp = { token: string; url: string; room: string; agent: string } | { waiting: true; position: number; active: number; capacity: number };
type AgentStateMsg = { phase: string; elapsed_ms?: number; duration_ms?: number; current_item?: string | null; asked?: string[]; paused?: string | null; end_reason?: string };
type Section = { id: string; label: string };

export type LiveProps = {
  sessionId: string;
  resume: string | null;
  roleTitle: string;
  sections: Section[];
  onEnded: (reason: string) => void;
};

const GRACE_S = 120;

export function LiveInterview(props: LiveProps) {
  const [room] = useState(() => new Room({ adaptiveStream: false, dynacast: false, audioCaptureDefaults: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } }));
  const [phase, setPhase] = useState<"connecting" | "waiting" | "live" | "reconnecting" | "duplicate" | "failed">("connecting");
  const phaseRef = useRef(phase);
  useEffect(() => { phaseRef.current = phase; }, [phase]);
  const [waitInfo, setWaitInfo] = useState<{ position: number } | null>(null);
  const [failMsg, setFailMsg] = useState<string | null>(null);
  const [graceLeft, setGraceLeft] = useState(GRACE_S);
  const [agentGone, setAgentGone] = useState(false);
  const endedRef = useRef(false);

  const connect = useCallback(async () => {
    setPhase("connecting");
    try {
      const t = await api<TokenResp>(`/api/public/sessions/${props.sessionId}/token`, { method: "POST", resume: props.resume });
      if ("waiting" in t) {
        setWaitInfo({ position: t.position });
        setPhase("waiting");
        return false;
      }
      await room.connect(t.url, t.token);
      await room.localParticipant.setMicrophoneEnabled(true);
      await room.startAudio().catch(() => undefined);
      setPhase("live");
      return true;
    } catch (e) {
      if (e instanceof ApiError && e.status === 410) {
        endedRef.current = true;
        props.onEnded("completed");
        return false;
      }
      setFailMsg(e instanceof Error ? e.message : "We couldn't connect.");
      setPhase("failed");
      return false;
    }
  }, [props, room]);

  // initial connect; waiting room polls every 5 s and auto-starts
  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const run = async () => {
      const ok = await connect();
      if (!ok && !cancelled && !endedRef.current && room.state !== "connected") timer = setTimeout(() => { if (phaseRef.current === "waiting") run(); }, 5000);
    };
    run();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
      room.disconnect();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // room lifecycle: reconnecting banner, duplicate tab, retry with fresh token
  useEffect(() => {
    const onReconnecting = () => { setGraceLeft(GRACE_S); setPhase("reconnecting"); };
    const onReconnected = () => setPhase("live");
    const onDisconnected = async (reason?: DisconnectReason) => {
      if (endedRef.current) return;
      if (reason === DisconnectReason.DUPLICATE_IDENTITY) {
        setPhase("duplicate");
        return;
      }
      if (reason === DisconnectReason.CLIENT_INITIATED) return;
      setGraceLeft(GRACE_S);
      setPhase("reconnecting");
      const started = Date.now();
      while (!endedRef.current && Date.now() - started < GRACE_S * 1000) {
        await new Promise((r) => setTimeout(r, 2500));
        try {
          if (await connect()) return;
        } catch { /* keep trying */ }
      }
      if (!endedRef.current) {
        setFailMsg("We couldn't reconnect. Your answers so far are saved, and the hiring team will see what happened.");
        setPhase("failed");
      }
    };
    room.on(RoomEvent.Reconnecting, onReconnecting).on(RoomEvent.Reconnected, onReconnected).on(RoomEvent.Disconnected, onDisconnected);
    return () => {
      room.off(RoomEvent.Reconnecting, onReconnecting).off(RoomEvent.Reconnected, onReconnected).off(RoomEvent.Disconnected, onDisconnected);
    };
  }, [room, connect]);

  // countdown while reconnecting
  useEffect(() => {
    if (phase !== "reconnecting") return;
    const t = setInterval(() => setGraceLeft((g) => Math.max(0, g - 1)), 1000);
    return () => clearInterval(t);
  }, [phase]);

  // agent left the room (crash / redeploy): ask the API to recover, keep asking until it is back
  useEffect(() => {
    let timer: ReturnType<typeof setInterval> | undefined;
    const isAgent = (p: Participant) => (p as RemoteParticipant).kind === ParticipantKind.AGENT;
    const onLeft = (p: RemoteParticipant) => {
      if (!isAgent(p) || endedRef.current) return;
      setAgentGone(true);
      const tick = async () => {
        try {
          const r = await api<{ state: string }>(`/api/public/sessions/${props.sessionId}/recover`, { method: "POST", resume: props.resume });
          if (r.state === "ended") { endedRef.current = true; props.onEnded("completed"); }
        } catch { /* next tick */ }
      };
      tick();
      timer = setInterval(tick, 4000);
    };
    const onJoined = (p: RemoteParticipant) => {
      if (!isAgent(p)) return;
      setAgentGone(false);
      if (timer) clearInterval(timer);
    };
    room.on(RoomEvent.ParticipantDisconnected, onLeft).on(RoomEvent.ParticipantConnected, onJoined);
    return () => {
      room.off(RoomEvent.ParticipantDisconnected, onLeft).off(RoomEvent.ParticipantConnected, onJoined);
      if (timer) clearInterval(timer);
    };
  }, [room, props]);

  // headset plugged in: follow the new default input
  useEffect(() => {
    const onChange = async () => {
      try {
        const devs = await navigator.mediaDevices.enumerateDevices();
        const def = devs.find((d) => d.kind === "audioinput" && d.deviceId === "default") ?? devs.find((d) => d.kind === "audioinput");
        if (def && room.state === "connected") {
          await room.switchActiveDevice("audioinput", def.deviceId);
          toast(`Switched to ${def.label.replace(/^Default - /, "") || "your new microphone"}`);
        }
      } catch { /* ignore */ }
    };
    navigator.mediaDevices?.addEventListener("devicechange", onChange);
    return () => navigator.mediaDevices?.removeEventListener("devicechange", onChange);
  }, [room]);

  const takeOver = async () => {
    await connect();
  };

  return (
    <RoomContext.Provider value={room}>
      <RoomAudioRenderer />
      {phase === "waiting" && waitInfo ? (
        <WaitingRoom position={waitInfo.position} />
      ) : phase === "duplicate" ? (
        <CenterCard title="This interview is open in another tab" body="Only one tab can be connected at a time.">
          <Button onClick={takeOver}>Continue here</Button>
        </CenterCard>
      ) : phase === "failed" ? (
        <CenterCard title="We lost the connection" body={failMsg ?? "Please try again."}>
          <Button onClick={() => connect()}>Try again</Button>
        </CenterCard>
      ) : (
        <LiveStage {...props} roomPhase={phase} graceLeft={graceLeft} agentGone={agentGone} endedRef={endedRef} room={room} />
      )}
    </RoomContext.Provider>
  );
}

function CenterCard({ title, body, children }: { title: string; body: string; children?: React.ReactNode }) {
  return (
    <div className="mx-auto mt-24 max-w-md rounded-[12px] border border-border bg-surface p-8 text-center shadow-[var(--shadow)]">
      <h2 className="text-[20px] font-semibold">{title}</h2>
      <p className="mt-2 text-muted">{body}</p>
      <div className="mt-5">{children}</div>
    </div>
  );
}

function WaitingRoom({ position }: { position: number }) {
  return (
    <CenterCard title="You're in the waiting room" body={`Our interviewers are busy right now. You're number ${position} in line, and your interview will start automatically. Please keep this tab open.`}>
      <div className="dot-shimmer flex justify-center gap-1.5" aria-hidden>
        <span className="size-2 rounded-full bg-accent" /><span className="size-2 rounded-full bg-accent" /><span className="size-2 rounded-full bg-accent" />
      </div>
    </CenterCard>
  );
}

function useAgentState(room: Room) {
  const [s, setS] = useState<(AgentStateMsg & { receivedAt: number }) | null>(null);
  useEffect(() => {
    const onData = (payload: Uint8Array, _p?: unknown, _k?: unknown, topic?: string) => {
      if (topic !== "viva.state") return;
      try { setS({ ...JSON.parse(new TextDecoder().decode(payload)), receivedAt: Date.now() }); } catch { /* ignore */ }
    };
    room.on(RoomEvent.DataReceived, onData);
    return () => { room.off(RoomEvent.DataReceived, onData); };
  }, [room]);
  return s;
}

function LiveStage({ sessionId, resume, roleTitle, sections, onEnded, roomPhase, graceLeft, agentGone, endedRef, room }: LiveProps & {
  roomPhase: string; graceLeft: number; agentGone: boolean; endedRef: React.MutableRefObject<boolean>; room: Room;
}) {
  const va = useVoiceAssistant();
  const { localParticipant, microphoneTrack } = useLocalParticipant();
  const agentLevel = useTrackVolume(va.audioTrack);
  const micTrack = microphoneTrack?.track as LocalAudioTrack | undefined;
  const micLevel = useTrackVolume(micTrack);
  const st = useAgentState(room);
  const [muted, setMuted] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  const transcriptions = useTranscriptions();

  useEffect(() => {
    if (st?.phase === "ENDED" && !endedRef.current) {
      endedRef.current = true;
      setTimeout(() => { room.disconnect(); onEnded(st.end_reason ?? "completed"); }, 1500);
    }
  }, [st, endedRef, onEnded, room]);
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, []);

  const toggleMute = useCallback(async () => {
    const next = !muted;
    await localParticipant.setMicrophoneEnabled(!next);
    setMuted(next);
    await localParticipant.publishData(new TextEncoder().encode(JSON.stringify({ type: "mute", muted: next })), { reliable: true, topic: "viva.intent" }).catch(() => undefined);
  }, [muted, localParticipant]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (e.code === "Space" && !["INPUT", "TEXTAREA", "BUTTON", "SELECT"].includes(t.tagName) && !t.isContentEditable) {
        e.preventDefault();
        toggleMute();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [toggleMute]);

  const sendIntent = async (type: "repeat" | "end") => {
    try {
      await localParticipant.publishData(new TextEncoder().encode(JSON.stringify({ type })), { reliable: true, topic: "viva.intent" });
    } catch {
      if (type === "end") await api(`/api/public/sessions/${sessionId}/end`, { method: "POST" }).catch(() => undefined);
    }
  };

  const agentId = va.agent?.identity;
  const agentCaption = useMemo(() => {
    const mine = transcriptions.filter((t) => t.participantInfo.identity === agentId);
    return mine.length ? mine[mine.length - 1].text : "";
  }, [transcriptions, agentId]);
  const candidateLine = useMemo(() => {
    const mine = transcriptions.filter((t) => t.participantInfo.identity === localParticipant.identity);
    return mine.length ? mine[mine.length - 1].text : "";
  }, [transcriptions, localParticipant.identity]);

  const orb: OrbState = roomPhase === "reconnecting" || agentGone ? "reconnecting"
    : roomPhase === "connecting" || !va.agent ? "connecting"
    : muted ? "muted"
    : va.state === "speaking" ? "speaking"
    : va.state === "thinking" ? "thinking"
    : va.state === "listening" ? "listening" : "idle";

  const remainingMs = st?.elapsed_ms != null && st.duration_ms
    ? Math.max(0, st.duration_ms - st.elapsed_ms - (st.paused || orb === "reconnecting" ? 0 : Math.max(0, now - st.receivedAt)))
    : null;
  const lowTime = remainingMs != null && remainingMs <= 120_000;
  const asked = new Set(st?.asked ?? []);
  const quality = roomPhase === "reconnecting" ? "poor" : "good";

  return (
    <div className="mx-auto flex min-h-[100dvh] max-w-[720px] flex-col px-4 pb-6 pt-4 sm:px-6">
      {/* top bar */}
      <header className="flex items-center gap-3">
        <div className="min-w-0 flex-1">
          <p className="truncate text-[13px] text-muted">{roleTitle}</p>
          <ol className="mt-1.5 flex gap-1" aria-label="Interview progress">
            {sections.map((s) => {
              const current = st?.current_item === s.id;
              const done = asked.has(s.id) && !current;
              return (
                <li key={s.id} className="flex-1" aria-current={current ? "step" : undefined}>
                  <div className={cn("h-1.5 rounded-full transition-colors duration-200", current ? "bg-accent" : done ? "bg-accent-soft" : "bg-surface-2")} />
                  <span className="sr-only">{s.label}{current ? " (current)" : done ? " (done)" : ""}</span>
                </li>
              );
            })}
          </ol>
        </div>
        <span className={cn("tabular rounded-full px-3 py-1 text-[13px] font-medium", lowTime ? "bg-warn-soft text-warn-ink" : "bg-surface text-ink border border-border")} aria-label="Time remaining">
          {remainingMs == null ? "—:—" : `${Math.floor(remainingMs / 60000)}:${String(Math.floor((remainingMs % 60000) / 1000)).padStart(2, "0")}`}
        </span>
        <span className={cn("size-2.5 rounded-full", quality === "good" ? "bg-success" : "bg-warn")} role="img" aria-label={`Connection ${quality}`} />
      </header>

      {/* stage */}
      <main id="main" className="flex flex-1 flex-col items-center justify-center gap-8 py-8">
        <VoiceOrb state={orb} agentLevel={agentLevel} micLevel={micLevel} />
        <div className="w-full text-center">
          <p className="min-h-[3.2em] text-[20px] leading-snug text-ink sm:text-[24px]" aria-live="polite">{agentCaption}</p>
          {muted ? (
            <p className="mt-3 text-[15px] font-medium text-warn-ink">Viva can&apos;t hear you. Press Space or the mic button to unmute.</p>
          ) : candidateLine ? (
            <p className="mt-3 line-clamp-1 text-[15px] text-muted"><span className="sr-only">You said: </span>&ldquo;{candidateLine}&rdquo;</p>
          ) : null}
        </div>
      </main>

      {/* controls */}
      <footer className="flex items-center justify-center gap-3">
        <Button variant={muted ? "soft" : "secondary"} size="lg" onClick={toggleMute} aria-pressed={muted} aria-keyshortcuts="Space" className="min-w-[148px]">
          {muted ? <MicOff /> : <Mic />}
          <span>{muted ? "Unmute" : "Mute"}</span>
          <MicMeter level={muted ? 0 : micLevel} />
        </Button>
        <Button variant="secondary" size="lg" onClick={() => sendIntent("repeat")} disabled={!va.agent}>
          <RotateCcw /> Repeat question
        </Button>
        <Dialog>
          <DialogTrigger asChild>
            <Button variant="ghost" size="lg" aria-label="End interview"><Square /> <span className="hidden sm:inline">End</span></Button>
          </DialogTrigger>
          <DialogContent title="End the interview now?" description="Your answers so far will be shared with the hiring team. You can't restart after ending.">
            <div className="flex justify-end gap-2">
              <DialogClose asChild><Button variant="secondary">Keep going</Button></DialogClose>
              <DialogClose asChild><Button variant="danger" onClick={() => sendIntent("end")}>End interview</Button></DialogClose>
            </div>
          </DialogContent>
        </Dialog>
      </footer>
      <p className="mt-3 text-center text-[12px] text-muted">Press <kbd className="rounded border border-border bg-surface px-1 font-mono">Space</kbd> to mute or unmute</p>

      <CameraPip sessionId={sessionId} resume={resume} />

      {/* reconnecting overlays */}
      <AnimatePresence>
        {(roomPhase === "reconnecting" || agentGone) && (
          <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.2 }}
            className="fixed inset-0 z-30 grid place-items-center bg-[rgb(238_240_246/.7)] backdrop-blur-md" role="status" aria-live="assertive">
            <div className="max-w-sm rounded-[12px] border border-border bg-surface p-6 text-center shadow-[var(--shadow)]">
              <div className="dot-shimmer mb-3 flex justify-center gap-1.5" aria-hidden>
                <span className="size-2 rounded-full bg-warn" /><span className="size-2 rounded-full bg-warn" /><span className="size-2 rounded-full bg-warn" />
              </div>
              {agentGone && roomPhase !== "reconnecting" ? (
                <>
                  <p className="text-[17px] font-semibold">One moment, reconnecting your interviewer…</p>
                  <p className="mt-1 text-muted">The clock is paused. Your answers so far are saved.</p>
                </>
              ) : (
                <>
                  <p className="text-[17px] font-semibold">We lost the connection for a moment</p>
                  <p className="mt-1 text-muted">Reconnecting… Your answers so far are saved and the clock is paused.</p>
                  <p className="tabular mt-3 text-[13px] text-muted">Trying for another {graceLeft}s</p>
                </>
              )}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

function MicMeter({ level }: { level: number }) {
  const bars = 4;
  const v = Math.min(1, level * 3);
  return (
    <span className="ml-1 flex h-4 items-end gap-0.5" aria-hidden>
      {Array.from({ length: bars }).map((_, i) => (
        <span key={i} className={cn("w-[3px] rounded-full transition-all duration-75", v > (i + 0.5) / bars ? "bg-listen" : "bg-border")} style={{ height: `${30 + i * 22}%` }} />
      ))}
    </span>
  );
}

export { Track };
