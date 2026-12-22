"""Run the phone server and keep it fresh:  uv run python -m golf.dev

Restarts it when the code or .env changes, and after a crash. It never cuts off a call: a
restart waits until nobody is on the line. A file saved with a syntax error is ignored, so the
working server stays up until the mistake is fixed.
"""

import asyncio
import json
import os
import signal
import sys
import time
import urllib.request
from collections.abc import Awaitable, Callable
from pathlib import Path

from dotenv import dotenv_values
from watchfiles import awatch

# Do not import golf.config here. It loads .env into this process, and the servers we start
# would inherit those old values instead of reading the changed file.

ROOT = Path(__file__).resolve().parent.parent
HEALTHY_SECS = 60  # a server that dies sooner than this is broken, not unlucky


def say(text: str) -> None:
    print(f"[dev] {text}", flush=True)


def matters(root: Path, path: str) -> bool:
    p = Path(path)
    return p == root / ".env" or (p.parent == root / "golf" and p.suffix in (".py", ".sql"))


def snapshot(root: Path) -> dict[str, bytes]:
    """The files that matter, so a save that changes nothing does not restart anything."""
    files = [root / ".env", *(root / "golf").glob("*.py"), *(root / "golf").glob("*.sql")]
    return {f.name: f.read_bytes() for f in files if f.exists()}


def syntax_error(root: Path) -> str | None:
    for file in (root / "golf").glob("*.py"):
        try:
            compile(file.read_text(), file.name, "exec")
        except (SyntaxError, ValueError) as e:
            return f"{file.name}: {e}"
    return None


async def call_in_progress() -> bool:
    port = os.getenv("PORT") or dotenv_values(ROOT / ".env").get("PORT") or "8000"

    def ask() -> bool:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as reply:
            return json.load(reply)["active_calls"] > 0

    try:
        return await asyncio.to_thread(ask)
    except (OSError, ValueError, KeyError):
        return False  # not up yet, or not answering: nobody to cut off


async def stop(server: asyncio.subprocess.Process) -> None:
    if server.returncode is None:
        server.terminate()
        try:
            await asyncio.wait_for(server.wait(), 10)
        except TimeoutError:
            server.kill()
            await server.wait()


async def supervise(
    command: list[str],
    root: Path = ROOT,
    busy: Callable[[], Awaitable[bool]] = call_in_progress,
    healthy_secs: float = HEALTHY_SECS,
) -> None:
    root = root.resolve()
    changed = asyncio.Event()

    async def watch() -> None:
        async for _ in awatch(root, watch_filter=lambda _, path: matters(root, path)):
            changed.set()

    async def usable_change(running: dict[str, bytes]) -> None:
        """Wait for a change that is safe to restart into."""
        while True:
            await changed.wait()
            changed.clear()
            if snapshot(root) == running:
                continue
            if problem := syntax_error(root):
                say(f"not restarting, fix this first: {problem}")
                continue
            if await busy():
                say("a call is in progress, restarting when it ends")
                while await busy():
                    await asyncio.sleep(1)
                if syntax_error(root):
                    continue
            return

    watcher = asyncio.create_task(watch())
    server = None
    try:
        while True:
            started, running = time.monotonic(), snapshot(root)
            server = await asyncio.create_subprocess_exec(*command, cwd=root)
            exited = asyncio.create_task(server.wait())
            change = asyncio.create_task(usable_change(running))
            await asyncio.wait({exited, change}, return_when=asyncio.FIRST_COMPLETED)
            if change.done():
                now = snapshot(root)
                names = sorted(n for n in now.keys() | running.keys() if now.get(n) != running.get(n))
                say(f"{', '.join(names)} changed, restarting")
                await stop(server)
            elif time.monotonic() - started >= healthy_secs:
                change.cancel()
                say(f"the server stopped (exit code {server.returncode}), restarting")
                await asyncio.sleep(2)
            else:
                say("the server could not start, see above. Waiting for you to save a fix")
                await change
    finally:
        watcher.cancel()
        if server:
            await stop(server)


async def main() -> None:
    task = asyncio.create_task(supervise([sys.executable, "-m", "golf.server"]))
    for stop_signal in (signal.SIGINT, signal.SIGTERM):  # always take the server down with us
        asyncio.get_running_loop().add_signal_handler(stop_signal, task.cancel)
    try:
        await task
    except asyncio.CancelledError:
        say("stopped")


if __name__ == "__main__":
    asyncio.run(main())
