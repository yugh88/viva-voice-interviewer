// Builds Excalidraw scenes for the README. Runs in the browser (needs canvas for text metrics).
const C = {
  blue: "#a5d8ff", green: "#b2f2bb", yellow: "#ffec99", violet: "#d0bfff", red: "#ffc9c9", gray: "#e9ecef", teal: "#96f2d7", orange: "#ffd8a8",
};
const INK = "#1e1e1e";
let seed = 1;
const rid = () => Math.random().toString(36).slice(2, 10);
const base = (type, x, y, w, h, extra = {}) => ({
  id: rid(), type, x, y, width: w, height: h, angle: 0, strokeColor: INK, backgroundColor: "transparent", fillStyle: "solid",
  strokeWidth: 2, strokeStyle: "solid", roughness: 1, opacity: 100, groupIds: [], frameId: null, roundness: null,
  seed: seed++, version: 1, versionNonce: seed * 7919, isDeleted: false, boundElements: [], updated: 1766188800000, link: null, locked: false,
  ...extra,
});

let ctx;
function measure(text, size) {
  if (!ctx) ctx = document.createElement("canvas").getContext("2d");
  ctx.font = `${size}px Excalifont`;
  const lines = text.split("\n");
  return { w: Math.max(...lines.map((l) => ctx.measureText(l).width)), h: lines.length * size * 1.25 };
}
function text(x, y, s, size = 20, opts = {}) {
  const m = measure(s, size);
  const align = opts.align ?? "center";
  const left = align === "center" ? x - m.w / 2 : x;
  return base("text", left, y - m.h / 2, m.w, m.h, {
    text: s, originalText: s, fontSize: size, fontFamily: 5, textAlign: align, verticalAlign: "middle", containerId: null,
    lineHeight: 1.25, autoResize: true, strokeColor: opts.color ?? INK, baseline: size,
  });
}

export function scene(build) {
  const els = [];
  const boxes = {};
  const api = {
    box(id, x, y, w, h, title, sub, color = "gray", opts = {}) {
      const r = base(opts.ellipse ? "ellipse" : "rectangle", x, y, w, h, { backgroundColor: C[color] ?? color, roundness: opts.ellipse ? null : { type: 3 }, strokeStyle: opts.dashed ? "dashed" : "solid" });
      els.push(r);
      boxes[id] = { x, y, w, h };
      const tSize = opts.size ?? 22;
      if (sub) {
        const tm = measure(title, tSize), sm = measure(sub, 16);
        const total = tm.h + 6 + sm.h;
        els.push(text(x + w / 2, y + h / 2 - total / 2 + tm.h / 2, title, tSize));
        els.push(text(x + w / 2, y + h / 2 + total / 2 - sm.h / 2, sub, 16, { color: "#495057" }));
      } else els.push(text(x + w / 2, y + h / 2, title, tSize));
    },
    // arrow between box edges; side: auto | explicit [fromSide, toSide]; via: extra absolute points
    arrow(a, b, label, opts = {}) {
      const A = boxes[a], B = boxes[b];
      const anchor = (bx, side) => ({
        l: [bx.x, bx.y + bx.h / 2], r: [bx.x + bx.w, bx.y + bx.h / 2], t: [bx.x + bx.w / 2, bx.y], b: [bx.x + bx.w / 2, bx.y + bx.h],
      })[side];
      let fs = opts.from, ts = opts.to;
      if (!fs || !ts) {
        const dx = (B.x + B.w / 2) - (A.x + A.w / 2), dy = (B.y + B.h / 2) - (A.y + A.h / 2);
        if (Math.abs(dx) * 0.6 > Math.abs(dy)) { fs = fs ?? (dx > 0 ? "r" : "l"); ts = ts ?? (dx > 0 ? "l" : "r"); }
        else { fs = fs ?? (dy > 0 ? "b" : "t"); ts = ts ?? (dy > 0 ? "t" : "b"); }
      }
      const p0 = opts.start ?? anchor(A, fs), p1 = opts.end ?? anchor(B, ts);
      const gap = 6;
      const nudge = (p, side, s) => side === "l" ? [p[0] - s, p[1]] : side === "r" ? [p[0] + s, p[1]] : side === "t" ? [p[0], p[1] - s] : [p[0], p[1] + s];
      const s0 = opts.start ? p0 : nudge(p0, fs, gap), s1 = opts.end ? p1 : nudge(p1, ts, gap);
      const pts = [s0, ...(opts.via ?? []), s1];
      const ox = s0[0], oy = s0[1];
      const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
      els.push(base("arrow", ox, oy, Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys), {
        points: pts.map((p) => [p[0] - ox, p[1] - oy]), startArrowhead: opts.both ? "arrow" : null, endArrowhead: "arrow",
        startBinding: null, endBinding: null, lastCommittedPoint: null, elbowed: false, roundness: null,
        strokeStyle: opts.dashed ? "dashed" : "solid", strokeColor: opts.color ?? INK, strokeWidth: opts.width ?? 2,
      }));
      if (label) {
        const mid = opts.labelAt ?? (pts.length > 2 ? pts[Math.floor(pts.length / 2)] : [(s0[0] + s1[0]) / 2, (s0[1] + s1[1]) / 2]);
        const off = opts.labelOffset ?? [0, -14];
        els.push(text(mid[0] + off[0], mid[1] + off[1], label, 16, { color: opts.color ?? "#343a40", align: opts.labelAlign }));
      }
    },
    text(x, y, s, size = 20, opts) { els.push(text(x, y, s, size, opts)); },
    note(x, y, w, h, s, color = "yellow") {
      els.push(base("rectangle", x, y, w, h, { backgroundColor: C[color], strokeStyle: "dashed", strokeWidth: 1, roundness: { type: 3 } }));
      els.push(text(x + 14, y + h / 2, s, 16, { align: "left" }));
    },
    title(x, y, s) { els.push(text(x, y, s, 30, { align: "left" })); },
  };
  build(api);
  return els;
}

export const DIAGRAMS = {
  "system-architecture": (d) => {
    d.title(40, 0, "Viva: system architecture");
    d.box("cand", 40, 80, 340, 120, "Candidate browser", "interview page · mic\ncamera self-view + on-device checks", "blue");
    d.box("sfu", 540, 90, 300, 100, "LiveKit Cloud SFU", "WebRTC rooms · agent dispatch", "violet");
    d.box("agent", 1000, 80, 340, 120, "Viva voice agent", "LiveKit Agents (India)\norchestrator · VAD · turn detector", "green");
    d.box("gnani", 1500, 30, 270, 90, "Gnani.ai", "Prisma STT · Timbre TTS", "orange");
    d.box("groq", 1500, 190, 270, 90, "Groq LLM", "openai/gpt-oss-120b", "orange");
    d.box("web", 540, 340, 300, 100, "Vercel · Next.js", "pages + same-origin /api proxy", "violet");
    d.box("api", 1000, 340, 340, 100, "Render · FastAPI", "API + embedded evaluation worker", "green");
    d.box("db", 1000, 560, 340, 100, "Neon Postgres", "system of record · job queue · leases", "yellow");
    d.box("rec", 40, 470, 340, 100, "Recruiter browser", "roles · invites · review · /ops", "blue");
    d.arrow("cand", "sfu", "audio", { both: true });
    d.arrow("sfu", "agent", "audio + data", { both: true });
    d.arrow("agent", "gnani", "speech in/out", { start: [1346, 120], end: [1494, 75], labelAt: [1420, 80], labelOffset: [0, -16] });
    d.arrow("agent", "groq", "next reply", { start: [1346, 160], end: [1494, 235], labelAt: [1420, 215], labelOffset: [0, 14] });
    d.arrow("cand", "web", "pages · /api", { start: [210, 206], via: [[210, 390]], end: [534, 390], labelAt: [372, 390] });
    d.arrow("rec", "web", "pages · /api", { start: [386, 520], via: [[690, 520]], end: [690, 446], labelAt: [540, 520] });
    d.arrow("web", "api", "proxy /api");
    d.arrow("api", "db", "SQL", { labelOffset: [26, 0] });
    d.arrow("api", "sfu", "room token + dispatch", { start: [1100, 334], via: [[1100, 270], [690, 270]], end: [690, 196], labelAt: [895, 270] });
    d.arrow("agent", "db", "snapshots · transcript · leases", { start: [1290, 206], via: [[1290, 290], [1420, 290], [1420, 610]], end: [1346, 610], labelAt: [1430, 470], labelOffset: [0, 0], labelAlign: "left" });
    d.arrow("api", "groq", "evaluation", { start: [1346, 410], via: [[1635, 410]], end: [1635, 286], labelAt: [1560, 410] });
  },

  "voice-turn": (d) => {
    d.title(40, 0, "One conversational turn");
    const y1 = 80, y2 = 320, w = 230, h = 100, gx = 350;
    d.box("speak", 40, y1, w, h, "Candidate speaks", "mic → WebRTC", "blue");
    d.box("vad", 40 + gx, y1, w, h, "Silero VAD", "+ Gnani STT stream", "orange");
    d.box("eot", 40 + 2 * gx, y1, w, h, "Turn detector", "answer finished?\nwaits 0.7–4.5 s", "violet");
    d.box("orch", 40 + 3 * gx, y1, w, h, "Orchestrator", "question · probes\ntime left", "green");
    d.box("pg", 40 + 4 * gx, y1, w, h, "Postgres", "turn + snapshot", "yellow");
    d.box("llm", 40 + 3 * gx, y2, w, h, "Groq LLM", "streams the reply", "orange");
    d.box("tts", 40 + 2 * gx, y2, w, h, "Gnani TTS", "sentence by sentence", "orange");
    d.box("hear", 40 + gx, y2, w, h, "Candidate hears", "agent audio track", "blue");
    d.arrow("speak", "vad");
    d.arrow("vad", "eot", "final text");
    d.arrow("eot", "orch", "end of turn");
    d.arrow("orch", "pg", "every turn", { dashed: true, color: "#868e96" });
    d.arrow("orch", "llm", "turn context", { labelOffset: [62, 0] });
    d.arrow("llm", "tts", "tokens");
    d.arrow("tts", "hear", "audio");
    d.note(40, 480, 1620, 64, "Barge-in: if the candidate starts talking, VAD stops playback within about half a second, the LLM and TTS are cancelled,\nand the transcript keeps only the words the candidate actually heard.", "red");
  },

  "interview-lifecycle": (d) => {
    d.title(40, 0, "Interview lifecycle and recovery");
    const y = 80, w = 210, h = 100, gx = 280;
    const steps = [
      ["invite", "Invite link", "one per candidate\nused once", "blue"],
      ["check", "Device check", "mic · speakers\nnetwork", "blue"],
      ["consent", "Consent", "no consent =\nno room token", "violet"],
      ["live", "Live interview", "voice + camera\nsignals on device", "green"],
      ["eval", "Evaluation job", "Postgres queue\nSKIP LOCKED", "yellow"],
      ["review", "Recruiter review", "a person decides", "orange"],
    ];
    steps.forEach(([id, t, s, c], i) => d.box(id, 40 + i * gx, y, w, h, t, s, c, { size: 20 }));
    for (let i = 0; i < steps.length - 1; i++) d.arrow(steps[i][0], steps[i + 1][0]);
    const lx = 40 + 3 * gx; // live box x
    d.box("refresh", 420, 340, 320, 100, "Refresh or network drop", "resume secret · clock paused\n120 s grace, same question", "gray", { size: 20, dashed: true });
    d.box("crash", 800, 340, 340, 100, "Agent crash or redeploy", "10 s lease expires → new agent\nloads the snapshot and resumes", "red", { size: 20, dashed: true });
    d.box("integrity", 1200, 340, 320, 100, "Integrity signals", "face · gaze · phone · tab\nsignals, not proof", "teal", { size: 20, dashed: true });
    d.arrow("refresh", "live", "resume", { start: [580, 334], end: [lx + 40, y + h + 6], both: true, labelAt: [735, 260], labelOffset: [-50, -10] });
    d.arrow("crash", "live", "recover", { start: [970, 334], end: [lx + 105, y + h + 6], both: true, labelAt: [962, 260], labelOffset: [48, 0] });
    d.arrow("live", "integrity", "", { start: [lx + 175, y + h + 6], end: [1300, 334], dashed: true, color: "#0ca678" });
    d.arrow("integrity", "review", "shown to the recruiter", { start: [1420, 334], end: [40 + 5 * gx + 105, y + h + 6], dashed: true, color: "#0ca678", labelAt: [1465, 262], labelOffset: [100, 0] });
  },

  "evaluation": (d) => {
    d.title(40, 0, "Evidence-backed evaluation");
    const y = 80, w = 230, h = 110, gx = 340;
    d.box("tx", 40, y, w, h, "Transcript", "treated as untrusted\ndata, never instructions", "blue", { size: 20 });
    d.box("ext", 40 + gx, y, w, h, "Evidence extraction", "LLM proposes quotes\nper competency", "orange", { size: 20 });
    d.box("ver", 40 + 2 * gx, y, w, h, "Quote verifier", "code, not the LLM:\nexact or fuzzy ≥ 92", "green", { size: 20 });
    d.box("score", 40 + 3 * gx, y, w, h, "Scoring", "3 samples, median\nanchored rubric", "orange", { size: 20 });
    d.box("rec", 40 + 4 * gx, y, w, h, "Recommendation", "published formula\n+ flags", "violet", { size: 20 });
    d.box("rej", 40 + 2 * gx, 320, w, 100, "Rejected quote", "discarded and counted\nas a hallucination", "red", { size: 20, dashed: true });
    d.box("human", 40 + 4 * gx, 320, w, 100, "Human decision", "note required\noverrides audited", "yellow", { size: 20 });
    d.arrow("tx", "ext", "quotes?");
    d.arrow("ext", "ver", "proposed");
    d.arrow("ver", "score", "verified");
    d.arrow("score", "rec", "scores");
    d.arrow("ver", "rej", "not found", { labelOffset: [52, 0] });
    d.arrow("rec", "human", "advise", { labelOffset: [40, 0] });
    d.note(40, 320, 560, 100, "No verified quote → no score: \"insufficient evidence\",\nnever a low score. Unreached questions count as\nnot covered. Injection lines are never evidence.", "yellow");
  },
};
