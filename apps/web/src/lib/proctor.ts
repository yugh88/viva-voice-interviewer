// Integrity monitoring on the candidate's device. Video never leaves the browser: we post time
// counters every few seconds and, when a signal starts, one small still image (the API caps
// how many it keeps). These are signals for a person to review, not proof of anything.

import type { FaceLandmarker, ObjectDetector } from "@mediapipe/tasks-vision";

export type CameraState = "starting" | "on" | "denied" | "unavailable" | "error";
export type FaceState = "ok" | "none" | "multiple";
type Kind = "no_face" | "multiple_people" | "phone" | "looking_away" | "tab_hidden" | "window_blur" | "camera_off";
type Incident = { kind: Kind; at_ms: number; dur_ms: number; image?: string };

const MODELS = {
  face: "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task",
  objects: "https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite0/int8/1/efficientdet_lite0.tflite",
};
// how long a condition must hold before it counts as an incident (ms)
const HOLD: Partial<Record<Kind, number>> = { no_face: 3000, multiple_people: 1500, phone: 1500, looking_away: 4000 };
const GLANCE_MS = 2000; // shorter look-aways are normal thinking and are not counted
const FACE_EVERY_MS = 250;
const OBJECTS_EVERY_MS = 1000;
const FLUSH_EVERY_MS = 10_000;

const zero = () => ({ sampled_ms: 0, face_ms: 0, no_face_ms: 0, multi_ms: 0, away_ms: 0, phone_ms: 0, hidden_ms: 0, tab_hidden: 0, window_blur: 0 });

export class Proctor {
  camera: CameraState = "starting";
  face: FaceState = "ok";
  private stream: MediaStream | null = null;
  private video: HTMLVideoElement | null = null;
  private faceModel: FaceLandmarker | null = null;
  private objectModel: ObjectDetector | null = null;
  private counters = zero();
  private queue: Incident[] = [];
  private open = new Map<Kind, { since: number; started: boolean; image?: string }>();
  private awayRun = 0;
  private lastTick = 0;
  private lastObjects = 0;
  private phoneSeenAt = 0;
  private persons = 0;
  private timers: ReturnType<typeof setInterval>[] = [];
  private stopped = false;
  private listeners = new Set<() => void>();

  constructor(private sessionId: string, private resume: string | null) {}

  subscribe(fn: () => void) { this.listeners.add(fn); return () => { this.listeners.delete(fn); }; }
  private emit() { this.listeners.forEach((f) => f()); }

  async start(video: HTMLVideoElement) {
    this.video = video;
    document.addEventListener("visibilitychange", this.onVisibility);
    window.addEventListener("blur", this.onBlur);
    window.addEventListener("focus", this.onFocus);
    window.addEventListener("pagehide", this.onPageHide);
    this.timers.push(setInterval(() => this.flush(), FLUSH_EVERY_MS));
    try {
      this.stream = await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 640 }, height: { ideal: 480 }, facingMode: "user" }, audio: false });
    } catch (e) {
      this.setCamera(e instanceof DOMException && e.name === "NotAllowedError" ? "denied" : "unavailable");
      return;
    }
    if (this.stopped) { this.stream.getTracks().forEach((t) => t.stop()); return; }
    this.stream.getVideoTracks()[0]?.addEventListener("ended", () => this.setCamera("unavailable"));
    video.srcObject = this.stream;
    await video.play().catch(() => undefined);
    this.setCamera("on");
    try {
      const { FilesetResolver, FaceLandmarker, ObjectDetector } = await import("@mediapipe/tasks-vision");
      const files = await FilesetResolver.forVisionTasks("/mediapipe");
      const make = async (delegate: "GPU" | "CPU") => Promise.all([
        FaceLandmarker.createFromOptions(files, { baseOptions: { modelAssetPath: MODELS.face, delegate }, runningMode: "VIDEO", numFaces: 3, outputFaceBlendshapes: true }),
        ObjectDetector.createFromOptions(files, { baseOptions: { modelAssetPath: MODELS.objects, delegate }, runningMode: "VIDEO", scoreThreshold: 0.45, maxResults: 5, categoryAllowlist: ["cell phone", "person"] }),
      ]);
      [this.faceModel, this.objectModel] = await make("GPU").catch(() => make("CPU"));
    } catch {
      // camera works but detection couldn't load: the recruiter sees "camera on" with no measurements
      this.emit();
      return;
    }
    if (this.stopped) return;
    this.lastTick = performance.now();
    this.timers.push(setInterval(() => this.tick(), FACE_EVERY_MS));
  }

  private setCamera(c: CameraState) {
    this.camera = c;
    if (c !== "on") this.queue.push({ kind: "camera_off", at_ms: Date.now(), dur_ms: 0 });
    this.emit();
    this.flush();
  }

  private tick() {
    const v = this.video;
    if (!v || !this.faceModel || v.readyState < 2 || document.hidden || this.camera !== "on") { this.lastTick = performance.now(); return; }
    const t = performance.now();
    const dt = Math.min(1000, t - this.lastTick);
    this.lastTick = t;
    const res = this.faceModel.detectForVideo(v, t);
    const faces = res.faceLandmarks.length;

    if (this.objectModel && t - this.lastObjects >= OBJECTS_EVERY_MS) {
      this.lastObjects = t;
      const det = this.objectModel.detectForVideo(v, t);
      const names = det.detections.map((d) => d.categories[0]?.categoryName);
      if (names.includes("cell phone")) this.phoneSeenAt = t;
      this.persons = names.filter((n) => n === "person").length;
    }
    const phone = t - this.phoneSeenAt < 1500;
    const multiple = faces >= 2 || this.persons >= 2;
    const away = faces >= 1 && isLookingAway(res.faceLandmarks[0], res.faceBlendshapes?.[0]?.categories ?? []);

    const c = this.counters;
    c.sampled_ms += dt;
    if (faces >= 1) c.face_ms += dt; else c.no_face_ms += dt;
    if (multiple) c.multi_ms += dt;
    if (phone) c.phone_ms += dt;
    if (away) this.awayRun += dt;
    else { if (this.awayRun >= GLANCE_MS) c.away_ms += this.awayRun; this.awayRun = 0; }

    this.track("no_face", faces === 0);
    this.track("multiple_people", multiple);
    this.track("phone", phone);
    this.track("looking_away", away);

    const nextFace: FaceState = faces === 0 ? "none" : multiple ? "multiple" : "ok";
    if (nextFace !== this.face) { this.face = nextFace; this.emit(); }
  }

  /** Opens an incident once a condition has held for HOLD ms; closes it when it clears. */
  private track(kind: Kind, on: boolean) {
    const now = Date.now();
    const cur = this.open.get(kind);
    if (on) {
      if (!cur) this.open.set(kind, { since: now, started: false });
      else if (!cur.started && now - cur.since >= (HOLD[kind] ?? 0)) { cur.started = true; cur.image = this.still(); }
    } else if (cur) {
      this.open.delete(kind);
      if (cur.started) this.queue.push({ kind, at_ms: cur.since, dur_ms: now - cur.since, image: cur.image });
    }
  }

  private still(): string | undefined {
    const v = this.video;
    if (!v || v.readyState < 2) return undefined;
    const cv = document.createElement("canvas");
    cv.width = 192; cv.height = 144;
    cv.getContext("2d")?.drawImage(v, 0, 0, cv.width, cv.height);
    return cv.toDataURL("image/jpeg", 0.6);
  }

  private hiddenSince = 0;
  private blurSince = 0;
  private onVisibility = () => {
    if (document.hidden) { this.hiddenSince = Date.now(); this.counters.tab_hidden += 1; }
    else if (this.hiddenSince) {
      const dur = Date.now() - this.hiddenSince;
      this.counters.hidden_ms += dur;
      this.queue.push({ kind: "tab_hidden", at_ms: this.hiddenSince, dur_ms: dur });
      this.hiddenSince = 0;
    }
  };
  // focus moving to another app or window while this tab stays visible
  private onBlur = () => { if (!document.hidden) { this.blurSince = Date.now(); this.counters.window_blur += 1; } };
  private onFocus = () => {
    if (this.blurSince) { this.queue.push({ kind: "window_blur", at_ms: this.blurSince, dur_ms: Date.now() - this.blurSince }); this.blurSince = 0; }
  };
  private onPageHide = () => { for (const k of [...this.open.keys()]) this.track(k, false); this.flush(true); };

  private payload() {
    const counters = Object.fromEntries(Object.entries(this.counters).map(([k, v]) => [k, Math.min(120_000, Math.round(v))]));
    const camera = this.camera === "starting" ? "on" : this.camera;
    return { camera, counters, incidents: this.queue.splice(0, 50) };
  }

  flush(final = false) {
    if (this.camera === "starting" && !final) return;
    const body = this.payload();
    this.counters = zero();
    if (!final && body.incidents.length === 0 && body.counters.sampled_ms === 0 && body.counters.tab_hidden === 0 && body.counters.window_blur === 0 && this.camera === "on") return;
    const headers: Record<string, string> = { "content-type": "application/json" };
    if (this.resume) headers["x-resume-secret"] = this.resume;
    fetch(`/api/public/sessions/${this.sessionId}/proctor`, {
      method: "POST", headers, credentials: "include", keepalive: final && JSON.stringify(body).length < 60_000, body: JSON.stringify(body),
    }).catch(() => undefined);
  }

  stop() {
    if (this.stopped) return;
    this.stopped = true;
    for (const k of [...this.open.keys()]) this.track(k, false);
    if (this.awayRun >= GLANCE_MS) this.counters.away_ms += this.awayRun;
    this.flush(true);
    this.timers.forEach(clearInterval);
    document.removeEventListener("visibilitychange", this.onVisibility);
    window.removeEventListener("blur", this.onBlur);
    window.removeEventListener("focus", this.onFocus);
    window.removeEventListener("pagehide", this.onPageHide);
    this.stream?.getTracks().forEach((t) => t.stop());
    this.faceModel?.close();
    this.objectModel?.close();
  }
}

type Pt = { x: number; y: number };
type Blend = { categoryName: string; score: number };

/** Head turned well to the side, or eyes looking far left, right or down (not blinking). */
function isLookingAway(lm: Pt[], blend: Blend[]): boolean {
  const nose = lm[1], a = lm[234], b = lm[454];
  if (!nose || !a || !b) return false;
  const left = Math.min(a.x, b.x), right = Math.max(a.x, b.x);
  const yaw = (nose.x - left) / Math.max(1e-6, right - left);
  if (yaw < 0.28 || yaw > 0.72) return true;
  const s = (n: string) => blend.find((c) => c.categoryName === n)?.score ?? 0;
  if ((s("eyeBlinkLeft") + s("eyeBlinkRight")) / 2 > 0.45) return false;
  const lookLeft = (s("eyeLookOutLeft") + s("eyeLookInRight")) / 2;
  const lookRight = (s("eyeLookInLeft") + s("eyeLookOutRight")) / 2;
  const lookDown = (s("eyeLookDownLeft") + s("eyeLookDownRight")) / 2;
  return lookLeft > 0.6 || lookRight > 0.6 || lookDown > 0.65;
}
