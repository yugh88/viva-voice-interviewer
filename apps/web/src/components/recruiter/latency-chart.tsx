"use client";

type Point = { turn_seq: number; voice_to_voice_ms: number | null; interrupted: boolean };
type Marker = { at_seq: number; label: string };

/** Per-turn voice-to-voice latency with target reference lines (targets, not claims). */
export function LatencyChart({ points, markers = [], height = 180 }: { points: Point[]; markers?: Marker[]; height?: number }) {
  const vals = points.filter((p) => p.voice_to_voice_ms != null);
  if (!vals.length) return <p className="text-muted">No latency measurements for this session yet.</p>;
  const w = Math.max(320, vals.length * 28);
  const max = Math.max(2600, ...vals.map((p) => p.voice_to_voice_ms!));
  const y = (ms: number) => height - 24 - ((height - 40) * ms) / max;
  const bw = Math.max(8, Math.min(18, (w - 40) / vals.length - 6));
  return (
    <div className="overflow-x-auto">
      <svg width={w} height={height} role="img" aria-label={`Voice-to-voice latency for ${vals.length} turns`} className="font-mono text-[10px]">
        {[1200, 2000].map((t) => (
          <g key={t}>
            <line x1={32} x2={w} y1={y(t)} y2={y(t)} stroke={t === 1200 ? "var(--listen)" : "var(--warn)"} strokeDasharray="4 4" />
            <text x={34} y={y(t) - 3} fill="var(--text-muted)">target {t === 1200 ? "p50" : "p95"} {t} ms</text>
          </g>
        ))}
        <line x1={32} x2={w} y1={height - 24} y2={height - 24} stroke="var(--border)" />
        {vals.map((p, i) => {
          const x = 40 + i * (bw + 6);
          const v = p.voice_to_voice_ms!;
          return (
            <g key={p.turn_seq}>
              <rect x={x} y={y(v)} width={bw} height={height - 24 - y(v)} rx={3} fill={p.interrupted ? "var(--warn)" : "var(--accent)"} opacity={0.85}>
                <title>{`turn ${p.turn_seq}: ${Math.round(v)} ms${p.interrupted ? " (interrupted)" : ""}`}</title>
              </rect>
              {markers.filter((m) => m.at_seq === p.turn_seq).map((m) => <text key={m.label} x={x} y={12} fill="var(--danger-ink)">▼ {m.label}</text>)}
            </g>
          );
        })}
        <text x={0} y={y(max) + 4} fill="var(--text-muted)">{Math.round(max / 100) / 10}s</text>
        <text x={0} y={height - 26} fill="var(--text-muted)">0</text>
      </svg>
    </div>
  );
}
