"""LiveKit LLM that rotates Groq keys around the real streaming request.

Imported only by the voice worker. Selection, cooldown and quarantine live in
GroqKeyPool; this adapter applies them per inference and never restarts a
response once text or a tool call has been produced.
"""

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any

import openai
from livekit.agents import APIConnectionError, APIConnectOptions, APIStatusError, llm
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS, NOT_GIVEN, NotGivenOr
from livekit.plugins import groq

from shared.providers.groq_pool import GroqError, GroqKeyPool, KeySlot

logger = logging.getLogger(__name__)

_GROQ_BASE_URL = "https://api.groq.com/openai/v1"
_FIRST_CHUNK_BUDGET_SECONDS = 4.0


class PooledGroqLLM(llm.LLM):
    def __init__(
        self,
        raw_keys: str,
        *,
        model: str,
        pool: GroqKeyPool | None = None,
        client_factory: Callable[[KeySlot], llm.LLM] | None = None,
        first_chunk_budget: float = _FIRST_CHUNK_BUDGET_SECONDS,
    ) -> None:
        super().__init__()
        self.pool = pool or GroqKeyPool(raw_keys)
        self._model = model
        self._factory = client_factory or self._make_client
        self._clients: dict[int, llm.LLM] = {}
        self._openai: list[openai.AsyncClient] = []
        self._retry_after: dict[int, float] = {}
        self.first_chunk_budget = first_chunk_budget

    @property
    def model(self) -> str:
        return self._model

    @property
    def provider(self) -> str:
        return "Groq"

    def _make_client(self, slot: KeySlot) -> llm.LLM:
        async def note_retry_after(response) -> None:
            value = response.headers.get("retry-after", "")
            if response.status_code == 429 and value.replace(".", "", 1).isdigit():
                self._retry_after[slot.index] = float(value)

        client = openai.AsyncClient(
            api_key=slot.api_key,
            base_url=_GROQ_BASE_URL,
            max_retries=0,
            http_client=openai.DefaultAsyncHttpxClient(
                event_hooks={"response": [note_retry_after]}
            ),
        )
        self._openai.append(client)
        options: dict[str, Any] = {"temperature": 0.6}
        if self._model.startswith("openai/gpt-oss"):
            options["reasoning_effort"] = "low"  # a phone reply must start quickly
        return groq.LLM(model=self._model, api_key=slot.api_key, client=client, **options)

    def client_for(self, slot: KeySlot) -> llm.LLM:
        if slot.index not in self._clients:
            self._clients[slot.index] = self._factory(slot)
        return self._clients[slot.index]

    def retry_after(self, slot: KeySlot) -> float | None:
        return self._retry_after.pop(slot.index, None)

    def chat(
        self,
        *,
        chat_ctx: llm.ChatContext,
        tools: list[llm.Tool] | None = None,
        conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS,
        parallel_tool_calls: NotGivenOr[bool] = NOT_GIVEN,
        tool_choice: NotGivenOr[llm.ToolChoice] = NOT_GIVEN,
        extra_kwargs: NotGivenOr[dict[str, Any]] = NOT_GIVEN,
    ) -> llm.LLMStream:
        return _PooledStream(
            self,
            chat_ctx=chat_ctx,
            tools=tools or [],
            # Retries are decided here, not by LiveKit or the SDK.
            conn_options=APIConnectOptions(max_retry=0, timeout=conn_options.timeout),
            kwargs={
                "parallel_tool_calls": False,  # one proposal at a time
                "tool_choice": tool_choice,
                "extra_kwargs": extra_kwargs,
            },
        )

    async def aclose(self) -> None:
        await super().aclose()
        for client in self._clients.values():
            await client.aclose()
        for client in self._openai:
            await client.close()


class _PooledStream(llm.LLMStream):
    def __init__(self, owner: PooledGroqLLM, *, kwargs: dict[str, Any], **base: Any) -> None:
        self._owner = owner
        self._kwargs = kwargs
        super().__init__(owner, **base)

    async def _run(self) -> None:
        owner, pool = self._owner, self._owner.pool
        deadline = time.monotonic() + owner.first_chunk_budget
        attempts = max(1, min(3, pool.healthy_key_count()))
        transient_retried = False
        sent = False
        attempt = 0
        while attempt < attempts:
            attempt += 1
            try:
                slot = pool.acquire_slot()
            except GroqError as exc:
                raise APIConnectionError(type(exc).__name__, retryable=False) from exc
            started = time.monotonic()
            stream = None
            try:
                stream = owner.client_for(slot).chat(
                    chat_ctx=self._chat_ctx,
                    tools=self._tools,
                    conn_options=self._conn_options,
                    **self._kwargs,
                )
                chunks = stream.__aiter__()
                while True:
                    try:
                        if sent:
                            chunk = await anext(chunks)
                        else:
                            chunk = await asyncio.wait_for(
                                anext(chunks), max(0.05, deadline - time.monotonic())
                            )
                    except StopAsyncIteration:
                        break
                    if chunk.delta and (chunk.delta.content or chunk.delta.tool_calls):
                        sent = True
                    self._event_ch.send_nowait(chunk)
                self._log(slot, 200, attempt, started)
                return
            except APIStatusError as exc:
                status = exc.status_code
                self._log(slot, status, attempt, started)
                if sent:
                    raise APIConnectionError("stream interrupted", retryable=False) from exc
                if status == 401:
                    pool.mark_unauthorized(slot)
                    continue
                if status == 429:
                    pool.mark_rate_limited(slot, owner.retry_after(slot))
                    continue
                if status >= 500 and not transient_retried:
                    transient_retried = True
                    attempts = max(attempts, attempt + 1)
                    continue
                raise APIStatusError(
                    "Groq refused the request", status_code=status, retryable=False
                ) from exc
            except (APIConnectionError, TimeoutError, OSError) as exc:
                self._log(slot, "network", attempt, started)
                if sent or transient_retried or time.monotonic() >= deadline:
                    raise APIConnectionError("Groq unreachable", retryable=False) from exc
                transient_retried = True
                attempts = max(attempts, attempt + 1)
            finally:
                if stream is not None:
                    await stream.aclose()
        raise APIConnectionError("No Groq key could answer", retryable=False)

    @staticmethod
    def _log(slot: KeySlot, status: object, attempt: int, started: float) -> None:
        logger.info(
            "groq_call channel=voice key_index=%d status=%s attempt=%d elapsed_ms=%d",
            slot.index,
            status,
            attempt,
            int((time.monotonic() - started) * 1000),
        )
