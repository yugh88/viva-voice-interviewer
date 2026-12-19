from __future__ import annotations

import json
import logging
from datetime import timedelta
from uuid import UUID

from livekit import api
from viva_core.config import get_settings

log = logging.getLogger("viva.livekit")


def room_name(session_id: UUID | str) -> str:
    return f"iv_{session_id}"


def candidate_identity(session_id: UUID | str) -> str:
    return f"cand_{session_id}"


def lk_configured() -> bool:
    s = get_settings()
    return bool(s.livekit_url and s.livekit_api_key and s.livekit_api_secret)


def http_url() -> str:
    u = get_settings().livekit_url
    return u.replace("wss://", "https://").replace("ws://", "http://")


def candidate_token(session_id: UUID, name: str) -> str:
    s = get_settings()
    grants = api.VideoGrants(
        room_join=True,
        room=room_name(session_id),
        can_publish=True,
        can_subscribe=True,
        can_publish_data=True,  # agent only honours the "viva.intent" topic
        can_publish_sources=["microphone"],
        can_update_own_metadata=False,
    )
    return (
        api.AccessToken(s.livekit_api_key, s.livekit_api_secret)
        .with_identity(candidate_identity(session_id))
        .with_name(name or "Candidate")
        .with_ttl(timedelta(minutes=10))
        .with_grants(grants)
        .to_jwt()
    )


def test_token(identity: str) -> tuple[str, str]:
    """Short-lived token for the device-check network test (separate throwaway room)."""
    s = get_settings()
    room = f"nettest_{identity}"
    t = (
        api.AccessToken(s.livekit_api_key, s.livekit_api_secret)
        .with_identity(identity)
        .with_ttl(timedelta(minutes=2))
        .with_grants(api.VideoGrants(room_join=True, room=room, can_publish=False, can_publish_data=False))
        .to_jwt()
    )
    return t, room


async def dispatch_agent(session_id: UUID, generation: int, reason: str) -> str:
    s = get_settings()
    async with api.LiveKitAPI(http_url(), s.livekit_api_key, s.livekit_api_secret) as lk:
        d = await lk.agent_dispatch.create_dispatch(
            api.CreateAgentDispatchRequest(
                agent_name=s.agent_name,
                room=room_name(session_id),
                metadata=json.dumps({"session_id": str(session_id), "generation": generation, "reason": reason}),
            )
        )
        log.info("dispatched agent", extra={"session_id": str(session_id), "generation": generation})
        return d.id


async def agent_in_room(session_id: UUID) -> bool | None:
    """True/False if we could ask LiveKit; None if unknown."""
    s = get_settings()
    try:
        async with api.LiveKitAPI(http_url(), s.livekit_api_key, s.livekit_api_secret) as lk:
            res = await lk.room.list_participants(api.ListParticipantsRequest(room=room_name(session_id)))
            return any(p.kind == api.ParticipantInfo.Kind.AGENT for p in res.participants)
    except Exception as e:  # room may not exist yet
        log.info("list_participants failed: %s", str(e)[:200])
        return None


async def remove_agent(session_id: UUID) -> int:
    """Chaos helper: kicks agent participants out of the room (simulates a crash)."""
    s = get_settings()
    n = 0
    async with api.LiveKitAPI(http_url(), s.livekit_api_key, s.livekit_api_secret) as lk:
        res = await lk.room.list_participants(api.ListParticipantsRequest(room=room_name(session_id)))
        for p in res.participants:
            if p.kind == api.ParticipantInfo.Kind.AGENT:
                await lk.room.remove_participant(api.RoomParticipantIdentity(room=room_name(session_id), identity=p.identity))
                n += 1
    return n
