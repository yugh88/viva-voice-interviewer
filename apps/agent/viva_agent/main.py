"""Viva interviewer: a LiveKit Agents worker. One job per interview room.

Pipeline: Silero VAD + Gnani Prisma STT (streaming WS) -> LiveKit turn detector -> deterministic
orchestrator + LLM (Groq, OpenAI-compatible, tool calls) -> Gnani Timbre TTS -> room audio.

Resilience: the job claims a lease in Postgres (generation-checked), heartbeats every 3 s,
writes every turn together with the orchestrator snapshot, and pauses the active clock while
the candidate is away. A replacement agent (dispatched by the API's /recover) loads the
snapshot and continues at the same question.

Run:  python -m viva_agent.main start   (or `dev` for local hot reload)
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
import time
import uuid
from importlib import resources
from typing import Annotated, Any

from dotenv import load_dotenv
from livekit import rtc
from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    ChatContext,
    ChatMessage,
    JobContext,
    JobProcess,
    RunContext,
    StopResponse,
    cli,
    function_tool,
    room_io,
)
from livekit.agents import llm as lk_llm
from livekit.agents import stt as lk_stt
from livekit.agents import tts as lk_tts
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS
from livekit.plugins import gnani, openai, silero
from livekit.plugins.turn_detector.multilingual import (
    MultilingualModel,  # top-level so download-files fetches its weights
)
from pydantic import Field
from viva_core.config import get_settings
from viva_core.db import ENDED_STATUSES, SessionStatus, get_sessionmaker
from viva_core.gnani import gnani_bucket
from viva_core.jobs import claim_lease, heartbeat, release_lease
from viva_core.orchestrator import (
    HOLD_WAIT_MS,
    Orchestrator,
    OrchestratorState,
    Phase,
    PlanSpec,
)
from viva_core.speech_filter import SpeechFilter

from .store import Store, load_context, worker_heartbeat

load_dotenv()
log = logging.getLogger("viva.agent")
WORKER_ID = f"{socket.gethostname()}:{os.getpid()}"
PROMPT = resources.files("viva_core").joinpath("prompts/interviewer.md").read_text()
PROMPT_VERSION = "interviewer-v1"
SILENCE_NUDGE_MS = 8_000
RECONNECT_GRACE_S = get_settings().reconnect_grace_s
HEARTBEAT_S = 3.0
TICK_S = 0.25
MAX_CHAT_ITEMS = 12  # ~ last 6 exchanges


# ---------------------------------------------------------------------------------------
# Gnani TTS with the process-wide connection token bucket (1 req/s per key)
# ---------------------------------------------------------------------------------------
class _BucketedWS(gnani.tts.WebSocketChunkedStream):
    async def _run(self, output_emitter: lk_tts.AudioEmitter) -> None:
        waited = await gnani_bucket().acquire()
        if waited > 200:
            log.info("gnani tts waited %.0f ms for a connection token", waited)
        await super()._run(output_emitter)


class BucketedGnaniTTS(gnani.TTS):
    def synthesize(self, text: str, *, conn_options: Any = DEFAULT_API_CONNECT_OPTIONS) -> lk_tts.ChunkedStream:  # type: ignore[override]
        return _BucketedWS(tts=self, input_text=text, conn_options=conn_options)


def build_tts() -> lk_tts.TTS:
    s = get_settings()
    primary = BucketedGnaniTTS(
        model=s.gnani_tts_model, voice=s.gnani_tts_voice, language=s.gnani_language,
        sample_rate=16000, container="raw", synthesize_method="websocket",
    )
    # sentence-by-sentence: the first short sentence starts playing while the rest is generated
    adapted: lk_tts.TTS = lk_tts.StreamAdapter(tts=primary)
    if os.environ.get("OPENAI_API_KEY"):
        return lk_tts.FallbackAdapter([adapted, lk_tts.StreamAdapter(tts=openai.TTS())])
    return adapted


def build_stt(keyterms: list[str]) -> lk_stt.STT:
    s = get_settings()
    primary = gnani.STT(
        language=s.gnani_language, model=s.gnani_stt_model,  # type: ignore[arg-type]
        format="verbatim", keyterms=keyterms[:20] or None, idle_timeout_sec=300,
    )
    if os.environ.get("OPENAI_API_KEY"):
        return lk_stt.FallbackAdapter([primary, lk_stt.StreamAdapter(stt=openai.STT(), vad=silero.VAD.load())])
    return primary


def _llm(model: str) -> openai.LLM:
    s = get_settings()
    kw: dict[str, Any] = {}
    if "gpt-oss" in model:
        kw["reasoning_effort"] = os.environ.get("LLM_REASONING_EFFORT", "low")
    return openai.LLM(model=model, base_url=s.llm_base_url, api_key=s.llm_api_key, temperature=0.5,
                      parallel_tool_calls=False, max_completion_tokens=400, **kw)


def build_llm() -> lk_llm.LLM:
    """Primary model, plus a fallback with its own rate limit: Groq's free tier returns 429
    on tokens-per-minute during a busy interview, and the fallback keeps the turn going."""
    s = get_settings()
    primary = _llm(s.llm_model)
    fallback = os.environ.get("LLM_FALLBACK_MODEL", "openai/gpt-oss-20b")
    if not fallback or fallback == s.llm_model:
        return primary
    return lk_llm.FallbackAdapter([primary, _llm(fallback)], attempt_timeout=8.0, max_retry_per_llm=0, retry_interval=0.3)


KEYTERMS = ["API", "PostgreSQL", "Postgres", "Redis", "Kafka", "Kubernetes", "Docker", "idempotency",
            "latency", "p95", "microservices", "cache", "SQL", "Python", "FastAPI", "queue", "webhook"]


# ---------------------------------------------------------------------------------------
# The interviewer agent
# ---------------------------------------------------------------------------------------
class Interviewer(Agent):
    def __init__(self, rt: Runtime) -> None:
        self.rt = rt
        super().__init__(instructions=rt.instructions())

    async def on_enter(self) -> None:
        await self.rt.on_enter()

    async def on_user_turn_completed(self, turn_ctx: ChatContext, new_message: ChatMessage) -> None:
        await self.rt.on_user_turn(turn_ctx, new_message)

    async def llm_node(self, chat_ctx, tools, model_settings):  # type: ignore[no-untyped-def]
        """Streams the LLM reply through SpeechFilter: invisible characters are stripped, text is
        released a whole sentence at a time, and if the model degenerates into junk we stop it
        and speak the orchestrator's approved question instead (see viva_core.speech_filter)."""
        self.rt.reply_text = []
        self.rt.llm_started_at = time.time()
        f = SpeechFilter()
        stream = Agent.default.llm_node(self, chat_ctx, tools, model_settings)
        async for chunk in stream:
            text = None
            if isinstance(chunk, str):
                text = chunk
            elif getattr(chunk, "delta", None) is not None:
                text = chunk.delta.content
                if chunk.delta.tool_calls:
                    chunk.delta.content = None
                    yield chunk  # tool calls pass through untouched
            if not text:
                continue
            for sentence in f.feed(text):
                self.rt.reply_text.append(sentence)
                yield sentence
            if f.degenerate:
                break
        if f.degenerate:
            log.warning("llm output degenerated; spoken so far: %r", f.spoken[:120])
            self.rt.store.event("llm_degenerate", spoken=f.spoken[:200])
            approved = self.rt.approved_text
            if approved and approved.strip().lower()[:40] not in f.spoken.lower():
                self.rt.approved_text = None
                self.rt.reply_text.append(approved)
                yield approved
            aclose = getattr(stream, "aclose", None)
            if aclose:
                await aclose()
            return
        for sentence in f.flush():
            self.rt.reply_text.append(sentence)
            yield sentence

    # ---- tools (validated by the orchestrator) ----
    @function_tool()
    async def begin_questions(self, ctx: RunContext) -> str:
        """Start the interview questions once the candidate says they are ready."""
        return self.rt.tool("begin", self.rt.orch.begin_questions())

    @function_tool()
    async def assess_answer(
        self, ctx: RunContext, item_id: str,
        coverage: Annotated[str, Field(description="none | partial | sufficient")],
        missing_aspects: list[str],
    ) -> str:
        """Record how well the candidate's answer covers the current question."""
        return self.rt.tool("assess", self.rt.orch.assess_answer(item_id, coverage, missing_aspects))

    @function_tool()
    async def ask_probe(
        self, ctx: RunContext, item_id: str,
        probe_text: Annotated[str, Field(description="the neutral follow-up you want to ask")],
        coverage: Annotated[str, Field(description="none | partial | sufficient")] = "partial",
        missing_aspects: list[str] | None = None,
    ) -> str:
        """Ask one neutral, non-leading follow-up on the current question."""
        self.rt.orch.assess_answer(item_id, coverage, missing_aspects or [])
        return self.rt.tool("probe", self.rt.orch.ask_probe(item_id, probe_text))

    @function_tool()
    async def advance(
        self, ctx: RunContext,
        reason: Annotated[str, Field(description="why we move on: sufficient | dont_know | probes_used | time")],
        coverage: Annotated[str, Field(description="none | partial | sufficient")] = "sufficient",
    ) -> str:
        """Move on to the next question."""
        if self.rt.orch.s.current_item:
            self.rt.orch.assess_answer(self.rt.orch.s.current_item, coverage, self.rt.orch.s.missing.get(self.rt.orch.s.current_item, []))
        return self.rt.tool("advance", self.rt.orch.advance(reason))

    @function_tool()
    async def repeat_or_rephrase(self, ctx: RunContext) -> str:
        """The candidate asked you to repeat the question or did not understand it."""
        return self.rt.tool("repeat", self.rt.orch.repeat_or_rephrase())

    @function_tool()
    async def start_candidate_questions(self, ctx: RunContext) -> str:
        """The candidate has a question for you during wrap-up."""
        return self.rt.tool("cq", self.rt.orch.start_candidate_questions())

    @function_tool()
    async def end_interview(
        self, ctx: RunContext,
        reason: Annotated[str, Field(description="completed | candidate_ended")],
        candidate_confirmed: bool = False,
    ) -> str:
        """End the interview. Only in wrap-up, or after the candidate confirmed they want to stop."""
        r = self.rt.orch.end_interview(reason, candidate_confirmed)
        if r.ok:
            self.rt.finalize_after_speech = True
        return self.rt.tool("end", r)


# ---------------------------------------------------------------------------------------
# Per-job runtime: state, clock, persistence, room events
# ---------------------------------------------------------------------------------------
class Runtime:
    def __init__(self, ctx: JobContext, session_id: uuid.UUID, data: dict[str, Any]) -> None:
        self.ctx = ctx
        self.session_id = session_id
        self.data = data
        self.plan = PlanSpec.from_snapshot(data["snapshot"])
        st = OrchestratorState.from_json(data["orchestrator"]) if data["orchestrator"] else None
        self.orch = Orchestrator(self.plan, st)
        self.orch.s.elapsed_ms = max(self.orch.s.elapsed_ms, data["elapsed_ms"])
        self.resumed = st is not None and st.phase != Phase.GREETING_DISCLOSURE
        self.seq = data["next_seq"]
        self.store = Store(session_id)
        self.session: AgentSession | None = None
        self.agent: Interviewer | None = None
        self.candidate_present = False
        self.muted = False
        self.paused_reason: str | None = "waiting_for_candidate"
        self.reply_text: list[str] = []
        self.reply_kind = "ack"
        self.approved_text: str | None = None  # what the orchestrator approved for the next line
        self.llm_started_at: float | None = None
        self.user_speech_end: float | None = None
        self.user_speech_start: float | None = None
        self.pending_metrics: dict[str, Any] = {}
        self.agent_listening_since: float | None = None
        self.finalize_after_speech = False
        self.finalized = False
        self.disconnect_task: asyncio.Task[None] | None = None
        self.first_name = (data["candidate_name"] or "").split(" ")[0]

    # ---------- prompt ----------
    def instructions(self) -> str:
        return PROMPT.format(
            company=get_settings().company_name, role_title=self.data["role_title"],
            role_level=self.data["role_level"], turn_context=self.orch.turn_context(),
        )

    def tool(self, name: str, r: Any) -> str:
        if r.say_next:
            self.approved_text = r.say_next
        self.reply_kind = {"begin": "question", "advance": "question", "probe": "probe", "repeat": "question"}.get(name, self.reply_kind) if r.say_next else self.reply_kind
        if not r.ok:
            self.store.event("tool_rejected", tool=name, message=r.message[:200])
        self.snapshot()
        self.publish_state()
        return r.message

    def snapshot(self) -> None:
        self.store.snapshot(orch=self.orch.s.to_json(), elapsed_ms=self.orch.s.elapsed_ms)

    def publish_state(self) -> None:
        payload = {
            "phase": self.orch.s.phase.value, "elapsed_ms": self.orch.s.elapsed_ms, "duration_ms": self.orch.total_ms,
            "current_item": self.orch.s.current_item, "asked": self.orch.s.asked, "paused": self.paused_reason,
        }
        try:
            asyncio.create_task(self.ctx.room.local_participant.publish_data(json.dumps(payload), reliable=True, topic="viva.state"))
        except Exception:
            pass

    # ---------- lifecycle ----------
    async def on_enter(self) -> None:
        assert self.session
        if self.resumed:
            self.store.event("agent_resumed", worker=WORKER_ID, phase=self.orch.s.phase.value)
            await self.wait_for_candidate(30)
            q = self.orch.s.pending_question
            if self.orch.s.phase == Phase.QUESTION and q:
                line = f"Thanks for waiting, I'm back. We were on this question: {q}"
            elif self.orch.s.phase == Phase.READY_CHECK:
                line = "Thanks for waiting, I'm back. Are you ready to begin?"
            else:
                line = "Thanks for waiting, I'm back. Let's continue."
            self.reply_kind = "meta"
            self.session.say(line)
            return
        await self.wait_for_candidate(60)
        company = get_settings().company_name
        hi = f"Hi {self.first_name}," if self.first_name else "Hi,"
        mins = self.plan.duration_s // 60
        greeting = (
            f"{hi} I'm Viva, an AI interviewer working with {company}'s hiring team. This conversation "
            "is recorded and transcribed so the team can review it. A person makes the final decision. "
            f"We have about {mins} minutes and I'll ask about a few topics from your experience. "
            "You can ask me to repeat a question at any time. Are you ready to begin?"
        )
        self.reply_kind = "meta"
        handle = self.session.say(greeting, allow_interruptions=False)
        self.orch.greeting_done()
        self.snapshot()
        await handle

    async def wait_for_candidate(self, timeout: float) -> None:
        t0 = time.monotonic()
        while not self.candidate_present and time.monotonic() - t0 < timeout:
            await asyncio.sleep(0.2)

    async def on_user_turn(self, turn_ctx: ChatContext, msg: ChatMessage) -> None:
        assert self.session and self.agent
        self.approved_text = None
        text = msg.text_content or ""
        sig = self.orch.on_candidate_turn(text)
        if sig["injection"]:
            self.store.event("injection_attempt", phase=self.orch.s.phase.value)
        if sig["forced"]:
            self.store.event("forced_transition", kind=sig["forced"])
        self.publish_state()
        if sig["hold"]:
            self.reply_kind = "ack"
            self.session.say("Sure, take your time.")
            self.snapshot()
            raise StopResponse()
        if self.orch.s.phase == Phase.CLOSING and sig["forced"] in ("time_up", "closing"):
            self.reply_kind = "meta"
            closing = ("I need to stop us there for time. " if sig["forced"] == "time_up" else "") + (
                f"Thank you so much for your time today{', ' + self.first_name if self.first_name else ''}. "
                "The hiring team will review our conversation and get back to you. Goodbye!"
            )
            self.finalize_after_speech = True
            self.session.say(closing, allow_interruptions=False)
            raise StopResponse()
        self.reply_kind = "ack"
        await self.agent.update_instructions(self.instructions())
        turn_ctx.truncate(max_items=MAX_CHAT_ITEMS)

    # ---------- persistence of conversation items ----------
    def on_item(self, ev: Any) -> None:
        item = ev.item
        if not isinstance(item, ChatMessage) or item.role not in ("user", "assistant"):
            return
        text = (item.text_content or "").strip()
        if not text:
            return
        seq = self.seq
        self.seq += 1
        if item.role == "user":
            self.store.turn(seq=seq, speaker="candidate", text=text, kind="answer",
                            plan_item_id=self._item_uuid(), started_at=self.user_speech_start, ended_at=self.user_speech_end,
                            orch=self.orch.s.to_json(), elapsed_ms=self.orch.s.elapsed_ms)
            return
        full = "".join(self.reply_text).strip() if item.interrupted else text
        self.store.turn(seq=seq, speaker="agent", text=full or text, spoken_text=text if item.interrupted else None,
                        interrupted=bool(item.interrupted), kind=self.reply_kind, plan_item_id=self._item_uuid(),
                        started_at=item.created_at, ended_at=time.time(), orch=self.orch.s.to_json(),
                        elapsed_ms=self.orch.s.elapsed_ms, last_agent_utterance=text)
        m = self.pending_metrics
        self.pending_metrics = {}
        if m.get("voice_to_voice_ms") is not None or m.get("llm_ttft_ms") is not None:
            self.store.metric(turn_seq=seq, interrupted=bool(item.interrupted), **m)

    def _item_uuid(self) -> uuid.UUID | None:
        return uuid.UUID(self.orch.s.current_item) if self.orch.s.current_item else None

    # ---------- metrics ----------
    def on_metrics(self, ev: Any) -> None:
        m = ev.metrics
        t = getattr(m, "type", "")
        if t == "llm_metrics" and "llm_ttft_ms" not in self.pending_metrics:
            self.pending_metrics["llm_ttft_ms"] = round(m.ttft * 1000, 1)
            self.pending_metrics["tokens"] = m.total_tokens
        elif t == "tts_metrics" and "tts_ttfb_ms" not in self.pending_metrics:
            self.pending_metrics["tts_ttfb_ms"] = round(m.ttfb * 1000, 1)
        elif t == "eou_metrics":
            self.pending_metrics["eou_delay_ms"] = round(m.end_of_utterance_delay * 1000, 1)
            self.pending_metrics["stt_latency_ms"] = round(m.transcription_delay * 1000, 1)

    def on_user_state(self, ev: Any) -> None:
        if ev.new_state == "speaking":
            self.user_speech_start = ev.speech_timestamp or ev.created_at
            self.agent_listening_since = None
        elif ev.old_state == "speaking" and ev.new_state == "listening":
            self.user_speech_end = ev.speech_timestamp or ev.created_at
            self.agent_listening_since = None

    def on_agent_state(self, ev: Any) -> None:
        if ev.new_state == "speaking":
            if self.user_speech_end and "voice_to_voice_ms" not in self.pending_metrics:
                v2v = (ev.created_at - self.user_speech_end) * 1000
                if 0 < v2v < 30_000:
                    self.pending_metrics["voice_to_voice_ms"] = round(v2v, 1)
                self.user_speech_end = None
            self.agent_listening_since = None
        elif ev.new_state == "listening":
            self.agent_listening_since = time.monotonic()
            if self.finalize_after_speech and not self.finalized:
                asyncio.create_task(self.finalize("completed"))

    # ---------- room events ----------
    def on_participant_connected(self, p: rtc.RemoteParticipant) -> None:
        if p.identity != f"cand_{self.session_id}":
            return
        was_away = self.paused_reason == "candidate_disconnected"
        self.candidate_present = True
        self.paused_reason = None
        if self.disconnect_task:
            self.disconnect_task.cancel()
            self.disconnect_task = None
        self.store.status(status=SessionStatus.live.value, disconnected=False)
        self.publish_state()
        if was_away:
            self.store.event("reconnect")
            asyncio.create_task(self._welcome_back())

    async def _welcome_back(self) -> None:
        await asyncio.sleep(1.2)  # let the client subscribe to our audio
        if not self.session or self.finalized:
            return
        q = self.orch.s.pending_question
        if self.orch.s.phase == Phase.QUESTION and q:
            topic = self.plan.item(self.orch.s.current_item).competency_name.lower() if self.orch.s.current_item else "the last question"
            line = f"Welcome back. We were talking about {topic}. The question was: {q} Please continue from where you left off."
        elif self.orch.s.phase == Phase.READY_CHECK:
            line = "Welcome back. Are you ready to begin?"
        else:
            line = "Welcome back. Let's continue."
        self.reply_kind = "meta"
        self.session.say(line)

    def on_participant_disconnected(self, p: rtc.RemoteParticipant) -> None:
        if p.identity != f"cand_{self.session_id}" or self.finalized:
            return
        self.candidate_present = False
        self.paused_reason = "candidate_disconnected"
        self.store.event("disconnect")
        self.store.status(status=SessionStatus.paused_disconnected.value, disconnected=True)
        self.snapshot()
        if self.session:
            self.session.interrupt()
        self.disconnect_task = asyncio.create_task(self._abandon_after_grace())

    async def _abandon_after_grace(self) -> None:
        await asyncio.sleep(RECONNECT_GRACE_S)
        if not self.candidate_present and not self.finalized:
            self.store.event("abandoned", grace_s=RECONNECT_GRACE_S)
            await self.finalize("abandoned", partial=True)

    def on_data(self, pkt: rtc.DataPacket) -> None:
        if pkt.topic != "viva.intent" or not pkt.participant or pkt.participant.identity != f"cand_{self.session_id}":
            return
        try:
            intent = json.loads(pkt.data.decode())
        except Exception:
            return
        kind = intent.get("type")
        if kind == "repeat" and self.session:
            r = self.orch.repeat_or_rephrase()
            if r.ok and r.say_next:
                self.session.interrupt()
                self.reply_kind = "question"
                self.session.say(f"Sure. {r.say_next}")
                self.store.event("repeat_button")
        elif kind == "end" and self.session:
            self.orch.end_interview("candidate_ended", candidate_confirmed=True)
            self.session.interrupt()
            self.finalize_after_speech = True
            self.reply_kind = "meta"
            self.session.say("Okay, we'll stop here. Thank you for your time. The hiring team will be in touch. Goodbye!", allow_interruptions=False)
            self.store.event("candidate_end", via="button")
        elif kind == "mute":
            self.muted = bool(intent.get("muted"))
            self.agent_listening_since = None

    # ---------- background loops ----------
    async def clock_loop(self) -> None:
        last = time.monotonic()
        while not self.finalized:
            await asyncio.sleep(TICK_S)
            now_ = time.monotonic()
            delta = int((now_ - last) * 1000)
            last = now_
            if self.candidate_present and self.paused_reason is None and self.orch.s.phase not in (Phase.GREETING_DISCLOSURE, Phase.ENDED):
                self.orch.tick(delta)
            # time over + grace while the candidate keeps talking: stop politely
            if self.session and self.orch.must_cut_for_time() and not self.finalize_after_speech:
                self.orch._finish("time_up")
                self.finalize_after_speech = True
                self.session.interrupt()
                self.session.say("I need to stop us there for time. Thank you so much for your time today. The hiring team will review our conversation and get back to you. Goodbye!", allow_interruptions=False)
            # silence after our question
            if (self.session and self.agent_listening_since and not self.muted and self.candidate_present
                    and self.orch.s.phase in (Phase.QUESTION, Phase.READY_CHECK) and not self.finalize_after_speech):
                wait_ms = HOLD_WAIT_MS if self.orch.s.hold_granted_for == self.orch.s.current_item else SILENCE_NUDGE_MS
                if (now_ - self.agent_listening_since) * 1000 >= wait_ms:
                    nudge = self.orch.silence_nudge()
                    self.agent_listening_since = None if nudge is None else now_ + 4  # next window
                    if nudge:
                        self.reply_kind = "meta"
                        self.session.say(nudge)

    async def heartbeat_loop(self) -> None:
        sm = get_sessionmaker()
        n = 0
        while not self.finalized:
            try:
                async with sm() as db:
                    ok = await heartbeat(db, self.session_id, self.ctx.job.id, get_settings().agent_lease_ttl_s)
                if not ok:
                    log.error("lost the lease; another agent owns this session. Exiting.")
                    self.finalized = True
                    self.ctx.shutdown("lease lost")
                    return
                n += 1
                if n % 3 == 0:
                    self.snapshot()
                    self.publish_state()
            except Exception:
                log.exception("heartbeat failed")
            await asyncio.sleep(HEARTBEAT_S)

    async def finalize(self, reason: str, partial: bool = False) -> None:
        if self.finalized:
            return
        self.finalized = True
        self.orch.mark_ended()
        end_reason = self.orch.s.end_reason or reason
        status = SessionStatus.abandoned if reason == "abandoned" else SessionStatus.completed
        self.store.snapshot(orch=self.orch.s.to_json(), elapsed_ms=self.orch.s.elapsed_ms)
        self.store.status(status=status.value, end_reason=end_reason if reason != "abandoned" else "abandoned",
                          is_partial=partial, ended=True, evaluate=True, elapsed_active_ms=self.orch.s.elapsed_ms)
        self.store.event("ended", reason=end_reason)
        try:
            await self.ctx.room.local_participant.publish_data(json.dumps({"phase": "ENDED", "end_reason": end_reason}), reliable=True, topic="viva.state")
        except Exception:
            pass
        await self.store.close()
        async with get_sessionmaker()() as db:
            await release_lease(db, self.session_id, self.ctx.job.id)
        await asyncio.sleep(1.0)
        self.ctx.shutdown(f"interview {end_reason}")


# ---------------------------------------------------------------------------------------
# Worker wiring
# ---------------------------------------------------------------------------------------
def prewarm(proc: JobProcess) -> None:
    proc.userdata["vad"] = silero.VAD.load(min_silence_duration=0.45, activation_threshold=0.5)


server = AgentServer(setup_fnc=prewarm, drain_timeout=int(os.environ.get("VIVA_DRAIN_TIMEOUT_S", "1200")))


@server.rtc_session(agent_name=get_settings().agent_name)
async def entrypoint(ctx: JobContext) -> None:
    meta = json.loads(ctx.job.metadata or "{}")
    session_id = uuid.UUID(meta["session_id"])
    generation = int(meta.get("generation", 0))
    ctx.log_context_fields = {"session_id": str(session_id), "worker_id": WORKER_ID}

    async with get_sessionmaker()() as db:
        if not await claim_lease(db, session_id, WORKER_ID, ctx.job.id, generation, get_settings().agent_lease_ttl_s):
            log.warning("stale dispatch (generation %s); exiting", generation)
            return
    data = await load_context(session_id)
    if data["status"] in ENDED_STATUSES:
        log.info("session already ended; exiting")
        return

    rt = Runtime(ctx, session_id, data)
    rt.store.start()
    if generation > 1 or meta.get("reason") == "recover":
        rt.store.event("agent_restart", generation=generation, worker=WORKER_ID)


    session: AgentSession = AgentSession(
        vad=ctx.proc.userdata["vad"],
        stt=build_stt(KEYTERMS),
        llm=build_llm(),
        tts=build_tts(),
        turn_handling={
            "turn_detection": MultilingualModel(),
            "endpointing": {"min_delay": 0.7, "max_delay": 4.5},
            "interruption": {"enabled": True, "mode": "vad", "min_duration": 0.55, "resume_false_interruption": True, "false_interruption_timeout": 1.5},
            "preemptive_generation": {"enabled": False},
        },
        max_tool_steps=3,
        user_away_timeout=None,
    )
    rt.session = session
    session.on("conversation_item_added", rt.on_item)
    session.on("metrics_collected", rt.on_metrics)
    session.on("user_state_changed", rt.on_user_state)
    session.on("agent_state_changed", rt.on_agent_state)
    session.on("error", lambda ev: rt.store.event("error", source=type(getattr(ev, "source", None)).__name__, error=str(getattr(ev, "error", ""))[:300]))

    ctx.room.on("participant_connected", rt.on_participant_connected)
    ctx.room.on("participant_disconnected", rt.on_participant_disconnected)
    ctx.room.on("data_received", rt.on_data)

    await ctx.connect()
    for p in ctx.room.remote_participants.values():
        rt.on_participant_connected(p)

    agent = Interviewer(rt)
    rt.agent = agent
    await session.start(
        agent, room=ctx.room,
        room_options=room_io.RoomOptions(participant_identity=f"cand_{session_id}", close_on_disconnect=False),
    )
    loops = [asyncio.create_task(rt.clock_loop()), asyncio.create_task(rt.heartbeat_loop()), asyncio.create_task(_worker_beat())]

    async def _shutdown() -> None:
        for t in loops:
            t.cancel()
        if not rt.finalized:
            # graceful drain / crash path: keep the snapshot, leave the lease to expire so
            # /recover (client) or recover_orphans (worker) re-dispatches
            rt.snapshot()
            rt.store.event("agent_shutdown", worker=WORKER_ID)
            await rt.store.close()

    ctx.add_shutdown_callback(_shutdown)


async def _worker_beat() -> None:
    try:
        import psutil
    except ImportError:
        psutil = None
    while True:
        try:
            cpu = psutil.cpu_percent(interval=None) if psutil else None
            await worker_heartbeat(WORKER_ID, 0, cpu, {"prompt_version": PROMPT_VERSION})
        except Exception:
            pass
        await asyncio.sleep(10)


if __name__ == "__main__":
    cli.run_app(server)
