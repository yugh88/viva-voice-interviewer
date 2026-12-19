"use client";

import { motion, useReducedMotion } from "motion/react";
import { cn } from "@/lib/cn";

export type OrbState = "speaking" | "listening" | "thinking" | "reconnecting" | "connecting" | "idle" | "muted";

const LABEL: Record<OrbState, string> = {
  speaking: "Speaking",
  listening: "Listening",
  thinking: "Thinking",
  reconnecting: "Reconnecting",
  connecting: "Connecting",
  idle: "Ready",
  muted: "Muted",
};

/** Voice presence orb. Indigo breathes with the agent's voice; a teal ring follows the
 * candidate's mic level while listening. Static ring when reduced motion is preferred. */
export function VoiceOrb({ state, agentLevel, micLevel }: { state: OrbState; agentLevel: number; micLevel: number }) {
  const reduce = useReducedMotion();
  const speaking = state === "speaking";
  const listening = state === "listening";
  const a = Math.min(1, agentLevel * 2.2);
  const m = Math.min(1, micLevel * 2.5);
  const ringColor = listening ? "var(--listen)" : state === "reconnecting" ? "var(--warn)" : state === "muted" ? "var(--border-strong)" : "var(--accent-brand)";

  return (
    <div className="flex flex-col items-center gap-5">
      <div className="relative grid size-[200px] place-items-center sm:size-[240px]" aria-hidden>
        {/* candidate ring */}
        <motion.div
          className="absolute inset-0 rounded-full border-[3px]"
          style={{ borderColor: ringColor }}
          animate={reduce ? undefined : { scale: listening ? 1 + m * 0.12 : 1, opacity: listening ? 0.35 + m * 0.65 : 0.25 }}
          transition={{ duration: 0.12, ease: "easeOut" }}
        />
        {/* agent body */}
        <motion.div
          className={cn("size-[150px] rounded-full sm:size-[180px]", !reduce && speaking && "will-change-transform")}
          style={{
            background:
              state === "listening"
                ? "radial-gradient(circle at 35% 30%, #E6F3F1, #8FC9C0 55%, var(--listen) 100%)"
                : state === "reconnecting"
                  ? "radial-gradient(circle at 35% 30%, #F8EFE0, #E2C38F 60%, var(--warn) 100%)"
                  : state === "muted"
                    ? "radial-gradient(circle at 35% 30%, #EEF0F6, #C4C9D8 60%, #9AA1B6 100%)"
                    : "radial-gradient(circle at 35% 30%, #EEEDFD, #A7A1F4 50%, var(--accent-brand) 100%)",
            boxShadow: "0 20px 60px rgb(91 81 224 / .22)",
          }}
          animate={reduce ? undefined : { scale: speaking ? 1 + a * 0.09 : state === "idle" || state === "thinking" ? [1, 1.03, 1] : 1 }}
          transition={speaking ? { duration: 0.1, ease: "easeOut" } : { duration: 3.2, repeat: Infinity, ease: "easeInOut" }}
        />
        {state === "thinking" && (
          <div className="dot-shimmer absolute flex gap-1.5">
            <span className="size-2 rounded-full bg-surface" />
            <span className="size-2 rounded-full bg-surface" />
            <span className="size-2 rounded-full bg-surface" />
          </div>
        )}
      </div>
      <p className="smallcaps text-muted" aria-live="polite">{LABEL[state]}</p>
    </div>
  );
}
