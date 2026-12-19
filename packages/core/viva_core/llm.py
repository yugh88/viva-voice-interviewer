"""OpenAI-compatible JSON calls (Groq by default) with Pydantic validation and retries."""

from __future__ import annotations

import asyncio
import json
import logging
import random
from typing import TypeVar

from openai import AsyncOpenAI
from pydantic import BaseModel, ValidationError

from .config import get_settings

log = logging.getLogger("viva.llm")
T = TypeVar("T", bound=BaseModel)


class LLMUnavailable(RuntimeError):
    pass


def _client(base_url: str, api_key: str) -> AsyncOpenAI:
    if not api_key:
        raise LLMUnavailable("No LLM API key configured")
    return AsyncOpenAI(base_url=base_url, api_key=api_key, timeout=60, max_retries=2)


async def json_call(
    schema: type[T],
    system: str,
    user: str,
    *,
    model: str | None = None,
    temperature: float = 0.2,
    eval_model: bool = False,
    retries: int = 2,
) -> tuple[T, str]:
    """Returns (validated object, model id). Retries on invalid JSON / schema errors."""
    s = get_settings()
    base = s.eval_base_url if eval_model else s.llm_base_url
    key = s.eval_api_key if eval_model else s.llm_api_key
    mdl = model or (s.eval_model if eval_model else s.llm_model)
    client = _client(base, key)
    last: Exception | None = None
    msgs = [
        {"role": "system", "content": system + "\n\nRespond with a single JSON object only."},
        {"role": "user", "content": user},
    ]
    for attempt in range(retries + 1):
        try:
            kwargs: dict[str, object] = {}
            if "gpt-oss" in mdl:
                kwargs["reasoning_effort"] = "medium"
            resp = await client.chat.completions.create(  # type: ignore[call-overload]
                model=mdl,
                messages=msgs,
                temperature=temperature,
                response_format={"type": "json_object"},
                **kwargs,
            )
            raw = resp.choices[0].message.content or "{}"
            return schema.model_validate(json.loads(raw)), mdl
        except (ValidationError, json.JSONDecodeError) as e:
            last = e
            log.warning("llm json invalid (attempt %s): %s", attempt + 1, str(e)[:300])
            msgs.append({"role": "user", "content": f"Your previous output was invalid: {str(e)[:500]}. Return valid JSON matching the schema."})
        except Exception as e:  # network / rate limit
            last = e
            log.warning("llm call failed (attempt %s): %s", attempt + 1, str(e)[:300])
            await asyncio.sleep(1.5 * (attempt + 1) + random.random())
    raise LLMUnavailable(f"LLM failed after {retries + 1} attempts: {last}")
