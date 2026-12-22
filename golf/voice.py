"""One phone call: Telnyx audio -> Whisper -> model chain -> Piper -> Telnyx audio.

Whisper and Piper run on this machine, so only the thinking uses a hosted free tier.
"""

import asyncio

import asyncpg
import numpy as np
from fastapi import WebSocket
from loguru import logger
from openai.types.chat import ChatCompletionChunk
from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
from pipecat.adapters.llm.schemas.tools_schema import ToolsSchema
from pipecat.audio.turn.smart_turn.base_smart_turn import SmartTurnParams
from pipecat.audio.turn.smart_turn.local_smart_turn_v3 import LocalSmartTurnAnalyzerV3
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.frames.frames import (
    EndFrame,
    FunctionCallResultProperties,
    TTSAudioRawFrame,
    TTSSpeakFrame,
    TranscriptionFrame,
)
from pipecat.observers.user_bot_latency_observer import UserBotLatencyObserver
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
)
from pipecat.serializers.telnyx import TelnyxFrameSerializer
from pipecat.services.llm_service import FunctionCallParams
from pipecat.services.openai.llm import OpenAILLMService
from pipecat.services.piper.tts import PiperTTSService
from pipecat.services.whisper.stt import WhisperSTTServiceMLX
from pipecat.transports.websocket.fastapi import (
    FastAPIWebsocketParams,
    FastAPIWebsocketTransport,
)
from pipecat.transcriptions.language import Language
from pipecat.turns.user_mute import MuteUntilFirstBotCompleteUserMuteStrategy
from pipecat.turns.user_stop import TurnAnalyzerUserTurnStopStrategy
from pipecat.turns.user_turn_strategies import UserTurnStrategies
from pipecat.utils.time import time_now_iso8601
from pipecat.workers.runner import WorkerRunner

from golf import calls
from golf.booking import BookingEngine
from golf.config import settings
from golf.llm import ModelChain
from golf.prompt import GOODBYE, TROUBLE, greeting, system_prompt
from golf.tools import TOOLS, CallSession, count_turns

IDLE_SECS = 12
# When the turn model thinks the caller is mid-sentence, how long a silence still ends the turn.
# The default of 3s left callers waiting after a plain "yes, please book it".
UNFINISHED_PAUSE_SECS = 1.2
PHONE_RATE = 8000
# Topic only. Listing likely phrases here made Whisper "hear" them: an unclear "three players"
# came back as a confident "two players".
STT_HINT = "A caller is booking a golf tee time."


class ChainLLMService(OpenAILLMService):
    """Pipecat's OpenAI service, answering through our model chain."""

    supports_developer_role = False

    def __init__(self, chain: ModelChain, prompt: str):
        super().__init__(
            api_key="unused", settings=self.Settings(model="chain", system_instruction=prompt)
        )
        self._chain = chain

    async def get_chat_completions(self, context: LLMContext):
        """One complete, checked reply, handed to Pipecat in the streaming shape it expects."""
        params = await self.get_llm_adapter().get_llm_invocation_params(
            context,
            system_instruction=self._settings.system_instruction,
            convert_developer_to_user=True,
        )
        params = self.build_chat_completion_params(params)
        for streaming_only in ("stream", "stream_options", "max_completion_tokens"):
            params.pop(streaming_only, None)
        response = await self._chain.create(**params)
        message = response.choices[0].message
        delta: dict = {"role": "assistant", "content": message.content}
        if message.tool_calls:
            delta["tool_calls"] = [{"index": 0, **message.tool_calls[0].model_dump()}]
        chunk = ChatCompletionChunk.model_validate({
            "id": response.id, "created": response.created, "model": response.model,
            "object": "chat.completion.chunk",
            "choices": [{"index": 0, "delta": delta, "finish_reason": None}],
        })

        async def stream():
            yield chunk

        return stream()


class GolfWhisper(WhisperSTTServiceMLX):
    """Whisper with a hint about the topic, so it hears "tee time" and not "cutting time"."""

    def __init__(self):
        super().__init__(
            settings=self.Settings(model=settings.stt_model),
            ttfs_p99_latency=0.8,  # measured about 0.3s; this bounds the wait for a transcript
        )

    async def run_stt(self, audio: bytes):
        await self.start_processing_metrics()
        text = await asyncio.to_thread(transcribe, audio)
        await self.stop_processing_metrics()
        if text:
            logger.debug(f"Transcription: [{text}]")
            yield TranscriptionFrame(text, self._user_id, time_now_iso8601(), Language.EN)


def transcribe(pcm: bytes) -> str:
    """16 kHz 16-bit audio to text."""
    import mlx_whisper

    samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768
    result = mlx_whisper.transcribe(
        samples, path_or_hf_repo=settings.stt_model, language="en", temperature=0.0,
        condition_on_previous_text=False, initial_prompt=STT_HINT,
    )
    segments = [
        s["text"].strip() for s in result["segments"]
        if s["no_speech_prob"] < 0.6 and s["compression_ratio"] < 2.4
    ]
    return " ".join(segments).strip()


class WordTimedPiper(PiperTTSService):
    """Piper, plus an estimate of when each word is spoken.

    Without word times, a sentence the caller interrupts is lost from the conversation, and the
    model forgets it asked "Should I book it?". Piper makes a whole sentence in about 0.1s, so
    we spread its words over the finished audio by length.
    """

    def __init__(self):
        super().__init__(
            settings=self.Settings(voice=settings.tts_voice), push_text_frames=False
        )
        self._timed_context, self._timed_secs = "", 0.0  # audio so far in the current reply

    async def run_tts(self, text: str, context_id: str):
        frames = [frame async for frame in super().run_tts(text, context_id)]
        secs = sum(
            len(f.audio) / (2 * f.sample_rate) for f in frames if isinstance(f, TTSAudioRawFrame)
        )
        if context_id != self._timed_context:
            self._timed_context, self._timed_secs = context_id, 0.0
        words = text.split()
        per_letter = secs / max(1, sum(len(w) + 1 for w in words))
        at, times = self._timed_secs, []
        for word in words:
            end = at + (len(word) + 1) * per_letter
            times.append((word, at, end))
            at = end
        self._timed_secs += secs
        await self.add_word_timestamps(times, context_id)
        for frame in frames:
            yield frame


def warm_up() -> None:
    """Load (and on first run download) the speech models before anyone calls."""
    WordTimedPiper()
    transcribe(bytes(32000))


def _tools_schema() -> ToolsSchema:
    functions = [t["function"] for t in TOOLS]
    return ToolsSchema(standard_tools=[
        FunctionSchema(
            name=f["name"], description=f["description"],
            properties=f["parameters"]["properties"], required=f["parameters"]["required"],
        )
        for f in functions
    ])


async def run_call(
    websocket: WebSocket,
    stream_id: str,
    encoding: str,
    phone: str | None,
    pool: asyncpg.Pool,
    chain: ModelChain,
) -> None:
    """Hold the whole conversation. Returns when the call is over."""
    engine = BookingEngine(pool)
    call_id = await calls.start_call(pool, "phone", phone)
    name = await engine.customer_name(phone) if phone else None
    session = CallSession(engine, phone, call_id)

    transport = FastAPIWebsocketTransport(
        websocket,
        FastAPIWebsocketParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            session_timeout=settings.max_call_secs,
            serializer=TelnyxFrameSerializer(
                stream_id=stream_id,
                outbound_encoding=encoding,
                inbound_encoding="PCMU",
                # Closing the socket ends <Connect> in our TeXML, which hangs up.
                params=TelnyxFrameSerializer.InputParams(auto_hang_up=False),
            ),
        ),
    )
    stt = GolfWhisper()
    tts = WordTimedPiper()
    llm = ChainLLMService(chain, system_prompt(name))
    context = LLMContext(tools=_tools_schema())
    aggregators = LLMContextAggregatorPair(
        context,
        user_params=LLMUserAggregatorParams(
            vad_analyzer=SileroVADAnalyzer(),
            user_idle_timeout=IDLE_SECS,
            # Echo and noise as a call connects used to cut the greeting off.
            user_mute_strategies=[MuteUntilFirstBotCompleteUserMuteStrategy()],
            user_turn_strategies=UserTurnStrategies(stop=[
                TurnAnalyzerUserTurnStopStrategy(turn_analyzer=LocalSmartTurnAnalyzerV3(
                    params=SmartTurnParams(stop_secs=UNFINISHED_PAUSE_SECS)))
            ]),
        ),
    )
    latency = UserBotLatencyObserver()
    worker = PipelineWorker(
        Pipeline([
            transport.input(), stt, aggregators.user(), llm, tts,
            transport.output(), aggregators.assistant(),
        ]),
        params=PipelineParams(audio_in_sample_rate=16000, audio_out_sample_rate=PHONE_RATE),
        observers=[latency],
        enable_rtvi=False,
    )

    async def say(text: str, then_hang_up: bool = False) -> None:
        frames = [TTSSpeakFrame(text)]
        await worker.queue_frames([*frames, EndFrame()] if then_hang_up else frames)

    # --- tools ---
    async def handle_tool(params: FunctionCallParams) -> None:
        args = dict(params.arguments)
        turn = count_turns(params.context.messages)
        # Shielded: a caller talking over us must not cut a booking off halfway.
        result = await asyncio.shield(session.run(params.function_name, args, turn))
        await calls.log(pool, call_id, "tool", name=params.function_name, args=args, result=result)
        if session.ended:
            await params.result_callback(
                result, properties=FunctionCallResultProperties(run_llm=False)
            )
            await say(GOODBYE, then_hang_up=True)
        elif "say" in result:
            await params.result_callback(
                result, properties=FunctionCallResultProperties(run_llm=False)
            )
            await say(result["say"])
        else:
            await params.result_callback(result)

    for tool in TOOLS:
        llm.register_function(tool["function"]["name"], handle_tool)

    # --- what happens around the conversation ---
    silences = failures = 0

    @transport.event_handler("on_client_connected")
    async def on_connected(_transport, _client):
        await say(greeting(name))

    @transport.event_handler("on_client_disconnected")
    async def on_disconnected(_transport, _client):
        await worker.cancel()

    @transport.event_handler("on_session_timeout")
    async def on_too_long(_transport, _client):
        await say("I'm sorry, we've reached the time limit for this call. Goodbye!", True)

    @aggregators.user().event_handler("on_user_turn_stopped")
    async def on_caller(_aggregator, _strategy, message):
        nonlocal silences
        silences = 0
        await calls.log(pool, call_id, "caller", text=message.content)

    @aggregators.assistant().event_handler("on_assistant_turn_stopped")
    async def on_agent(_aggregator, message):
        nonlocal failures
        if message.content:
            if message.content != TROUBLE:
                failures = 0
            await calls.log(
                pool, call_id, "agent", text=message.content, interrupted=message.interrupted,
                model=chain.last_model,
            )

    @aggregators.user().event_handler("on_user_turn_idle")
    async def on_silence(_aggregator):
        nonlocal silences
        silences += 1
        if silences == 1:
            await say("Are you still there?")
        elif silences == 2:
            await say("I can't hear you, so I'll hang up now. Please call again!", True)

    @worker.event_handler("on_pipeline_error")
    async def on_error(_worker, frame):
        nonlocal failures
        logger.error(f"Call {call_id}: {frame.error}")
        await calls.log(pool, call_id, "error", text=str(frame.error))
        failures += 1
        if failures == 1:
            await say(TROUBLE)
        elif failures == 2:
            await say("I'm sorry, I'm having technical trouble. Please call back shortly.", True)

    @latency.event_handler("on_latency_measured")
    async def on_latency(_observer, secs):
        await calls.log(pool, call_id, "latency", secs=round(secs, 2))

    logger.info(f"Call {call_id} started")
    try:
        runner = WorkerRunner(handle_sigint=False)
        await runner.add_workers(worker)
        await runner.run()
    finally:
        await calls.end_call(pool, call_id)
        logger.info(f"Call {call_id} ended")
