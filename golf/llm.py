"""A chain of free models behind one call.

Free tiers have small per-model limits, so when a model is rate limited or failing it is
rested for a while and the next one answers instead.
"""

import asyncio
import os
import time
from dataclasses import dataclass, field
from typing import Any

from loguru import logger
from openai import APIConnectionError, APIStatusError, AsyncOpenAI, RateLimitError

from golf.config import settings
from golf.speech import clean, is_broken

PROVIDERS = {  # name -> (base URL, API key variable). All speak the OpenAI protocol.
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai/", "GEMINI_API_KEY"),
    "ollama": ("http://localhost:11434/v1", None),
    "custom": (None, "CUSTOM_LLM_API_KEY"),  # CUSTOM_LLM_URL
}


MAX_TOKENS = 500  # includes the model's hidden thinking; a spoken reply is about 50
MAX_WAIT_SECS = 4  # a short pause on the phone is better than giving up


class NoModelAvailable(Exception):
    pass


def _check(response) -> str | None:
    """Tidy a complete reply in place. Returns what is wrong if it must not be used."""
    if not response.choices:
        return "empty response"
    choice = response.choices[0]
    message = choice.message
    if message.tool_calls:
        # One step at a time, and no talking over it: the reply comes after the result.
        message.tool_calls, message.content = message.tool_calls[:1], None
        return None
    text = message.content or ""
    if choice.finish_reason == "length" or is_broken(text):
        return f"unusable reply {text[:60]!r}"
    message.content = clean(text)
    return None


def _options(model: str) -> dict:
    """Keep thinking short: the caller is waiting in silence."""
    if "gpt-oss" in model:
        return {"reasoning_effort": "low"}
    if "qwen3" in model:
        return {"reasoning_effort": "none"}
    return {}


def _rest_secs(error: Exception) -> float:
    if isinstance(error, RateLimitError):
        try:
            return float(error.response.headers["retry-after"])
        except (KeyError, ValueError):
            return 20
    if isinstance(error, APIStatusError) and error.status_code in (401, 403, 404):
        return 3600  # wrong key or model name: it will not fix itself mid-call
    return 5


@dataclass
class _Model:
    label: str
    name: str
    client: AsyncOpenAI
    resting_until: float = field(default=0.0)


class ModelChain:
    def __init__(self, spec: str | None = None, max_wait_secs: float = MAX_WAIT_SECS):
        self.max_wait_secs = max_wait_secs
        self.last_model = ""
        self.models: list[_Model] = []
        for item in (spec or settings.llm_models).split(","):
            provider, _, name = item.strip().partition(":")
            if provider not in PROVIDERS or not name:
                raise ValueError(f"LLM_MODELS: expected provider:model, got {item!r}")
            url, key_var = PROVIDERS[provider]
            key = os.getenv(key_var, "").strip() if key_var else "none"
            if provider == "custom":
                url, key = os.environ["CUSTOM_LLM_URL"], key or "none"
            if not key:
                logger.warning(f"Skipping {item.strip()}: {key_var} is not set")
                continue
            client = AsyncOpenAI(api_key=key, base_url=url, timeout=8, max_retries=0)
            self.models.append(_Model(item.strip(), name, client))
        if not self.models:
            raise NoModelAvailable("No model has an API key. Set GROQ_API_KEY in .env.")

    async def create(self, **params: Any):
        """A complete, checked reply from the first model able to give one.

        Not streamed on purpose: nothing is spoken until the whole reply has been checked.
        """
        params.pop("model", None)
        deadline = time.monotonic() + self.max_wait_secs
        while (response := await self._try_each(params)) is None:
            ready = min(m.resting_until for m in self.models)
            if ready > deadline:
                raise NoModelAvailable("Every model is rate limited or failing right now.")
            await asyncio.sleep(max(0, ready - time.monotonic()))
        return response

    async def _try_each(self, params: dict):
        for m in self.models:
            if m.resting_until > time.monotonic():
                continue
            try:
                response = await m.client.chat.completions.create(
                    model=m.name, max_completion_tokens=MAX_TOKENS, **params, **_options(m.name)
                )
                problem = _check(response)
                if problem is None:
                    self.last_model = m.label
                    return response
                m.resting_until = time.monotonic() + 3
                logger.warning(f"{m.label}: {problem}, trying another")
            except (APIStatusError, APIConnectionError) as e:  # timeouts are connection errors
                rest = _rest_secs(e)
                m.resting_until = time.monotonic() + rest
                logger.warning(f"{m.label} failed, resting it {rest:.0f}s: {str(e)[:250]}")
        return None
