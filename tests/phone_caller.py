"""A pretend phone: speaks to the server over the Telnyx protocol, in real time."""

import asyncio
import base64
import json
import re
import urllib.request

import numpy as np
import soxr
import websockets
from pipecat.audio import g711
from pipecat.services.piper.tts import PIPER_CACHE_DIR

FRAME = 160  # 20 ms at 8 kHz
SILENCE = b"\xff" * FRAME


class PhoneCaller:
    def __init__(self, port: int, voice):
        self.port, self.voice = port, voice
        self.outgoing: asyncio.Queue[bytes] = asyncio.Queue()
        self.heard = bytearray()  # everything the agent said, u-law
        self.last_audio = 0.0
        self.closed = asyncio.Event()

    async def dial(self, number: str) -> None:
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/texml", data=f"From=%2B{number.lstrip('+')}".encode()
        )
        reply = await asyncio.to_thread(lambda: urllib.request.urlopen(request).read().decode())
        path = re.search(r'url="wss://[^/]+(/ws/[^"]+)"', reply).group(1)
        self.ws = await websockets.connect(f"ws://127.0.0.1:{self.port}{path}")
        await self.ws.send(json.dumps({"event": "connected", "version": "1.0.0"}))
        await self.ws.send(json.dumps({
            "event": "start", "sequence_number": "1", "stream_id": "s1",
            "start": {"call_control_id": "c1", "from": number, "to": "+15550199",
                      "media_format": {"encoding": "PCMU", "sample_rate": 8000, "channels": 1}},
        }))
        self.tasks = [asyncio.create_task(self._send()), asyncio.create_task(self._receive())]

    async def _send(self) -> None:
        loop = asyncio.get_running_loop()
        due = loop.time()
        while not self.closed.is_set():
            chunk = SILENCE if self.outgoing.empty() else self.outgoing.get_nowait()
            payload = base64.b64encode(chunk).decode()
            try:
                await self.ws.send(json.dumps(
                    {"event": "media", "stream_id": "s1", "media": {"track": "inbound", "payload": payload}}))
            except websockets.ConnectionClosed:
                return
            due += 0.02
            await asyncio.sleep(max(0, due - loop.time()))

    async def _receive(self) -> None:
        try:
            async for raw in self.ws:
                message = json.loads(raw)
                if message["event"] == "media":
                    self.heard += base64.b64decode(message["media"]["payload"])
                    self.last_audio = asyncio.get_running_loop().time()
        except websockets.ConnectionClosed:
            pass
        self.closed.set()

    async def listen(self, timeout: float = 25) -> str:
        """Wait until the agent has spoken and gone quiet, and return what it said."""
        import mlx_whisper

        async with asyncio.timeout(timeout):
            while not self.heard and not self.closed.is_set():
                await asyncio.sleep(0.05)
            while not self.closed.is_set() and asyncio.get_running_loop().time() - self.last_audio < 1.0:
                await asyncio.sleep(0.05)
        audio, self.heard = bytes(self.heard), bytearray()
        pcm = np.frombuffer(g711.ulaw_to_pcm(audio), dtype=np.int16).astype(np.float32) / 32768
        result = await asyncio.to_thread(
            mlx_whisper.transcribe, soxr.resample(pcm, 8000, 16000).astype(np.float32),
            path_or_hf_repo="mlx-community/whisper-small.en-mlx", language="en",
            temperature=0.0)  # one pass, no slow retries
        return result["text"].strip()

    async def say(self, text: str) -> None:
        def synthesize() -> bytes:
            pcm = np.concatenate([
                np.frombuffer(c.audio_int16_bytes, dtype=np.int16) for c in self.voice.synthesize(text)
            ]).astype(np.float32)
            out = soxr.resample(pcm, self.voice.config.sample_rate, 8000)
            return g711.pcm_to_ulaw(np.clip(out, -32768, 32767).astype(np.int16).tobytes())

        audio = await asyncio.to_thread(synthesize)
        for i in range(0, len(audio) - FRAME + 1, FRAME):
            self.outgoing.put_nowait(audio[i:i + FRAME])

    async def interrupt(self, text: str) -> None:
        """Start talking one second into whatever the agent is saying, ignoring the rest of it."""
        async with asyncio.timeout(15):
            while len(self.heard) < 8000:
                await asyncio.sleep(0.02)
        await self.say(text)
        while not self.outgoing.empty():
            await asyncio.sleep(0.02)
        self.heard = bytearray()

    async def hang_up(self) -> None:
        await self.ws.close()
        await asyncio.gather(*self.tasks, return_exceptions=True)


def load_voice(name: str = "en_US-amy-medium"):
    from piper_tts import PiperVoice

    return PiperVoice.load(PIPER_CACHE_DIR / f"{name}.onnx")
