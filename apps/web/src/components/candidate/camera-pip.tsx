"use client";

import { Eye, EyeOff, GripHorizontal, VideoOff } from "lucide-react";
import { motion } from "motion/react";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { cn } from "@/lib/cn";
import { Proctor } from "@/lib/proctor";

/** Small, draggable self-view in the top-right corner. Runs integrity monitoring on-device. */
export function CameraPip({ sessionId, resume }: { sessionId: string; resume: string | null }) {
  const bounds = useRef<HTMLDivElement>(null);
  const video = useRef<HTMLVideoElement>(null);
  const [proctor] = useState(() => new Proctor(sessionId, resume));
  const [hidden, setHidden] = useState(false);
  const snap = useSyncExternalStore(
    (fn) => proctor.subscribe(fn),
    () => `${proctor.camera}|${proctor.face}`,
    () => "starting|ok",
  );
  const [camera, face] = snap.split("|");

  useEffect(() => {
    if (video.current) proctor.start(video.current);
    return () => proctor.stop();
  }, [proctor]);

  const status = camera === "starting" ? { tone: "muted", text: "Starting camera…" }
    : camera !== "on" ? { tone: "warn", text: "Camera off" }
    : face === "none" ? { tone: "warn", text: "We can't see your face" }
    : face === "multiple" ? { tone: "warn", text: "More than one person in view" }
    : { tone: "ok", text: "Camera on" };

  return (
    <div ref={bounds} className="pointer-events-none fixed inset-3 z-40" aria-hidden={false}>
      <motion.div
        drag
        dragConstraints={bounds}
        dragMomentum={false}
        dragElastic={0}
        className="pointer-events-auto absolute right-0 top-0 w-[184px] cursor-grab touch-none select-none overflow-hidden rounded-[12px] border border-border bg-surface shadow-[var(--shadow)] active:cursor-grabbing"
        role="region"
        aria-label="Your camera. Drag to move."
      >
        <div className="flex items-center gap-1 px-2 py-1 text-[11px] text-muted">
          <GripHorizontal className="size-3.5" aria-hidden />
          <span className="flex-1">Drag to move</span>
          <button
            type="button"
            onPointerDown={(e) => e.stopPropagation()}
            onClick={() => setHidden((h) => !h)}
            className="rounded p-0.5 hover:bg-surface-2"
            aria-label={hidden ? "Show my camera preview" : "Hide my camera preview"}
          >
            {hidden ? <Eye className="size-3.5" /> : <EyeOff className="size-3.5" />}
          </button>
        </div>
        <div className={cn("relative aspect-[4/3] bg-surface-2", hidden && "hidden")}>
          <video ref={video} muted playsInline className="size-full -scale-x-100 object-cover" />
          {camera !== "on" && camera !== "starting" && (
            <div className="absolute inset-0 grid place-items-center text-muted"><VideoOff className="size-6" aria-hidden /></div>
          )}
        </div>
        <p className="flex items-center gap-1.5 px-2 py-1.5 text-[11px]" role="status" aria-live="polite">
          <span className={cn("size-2 rounded-full", status.tone === "ok" ? "bg-success" : status.tone === "warn" ? "bg-warn" : "bg-border-strong")} aria-hidden />
          <span className={status.tone === "warn" ? "text-warn-ink" : "text-muted"}>{status.text}</span>
        </p>
      </motion.div>
    </div>
  );
}
