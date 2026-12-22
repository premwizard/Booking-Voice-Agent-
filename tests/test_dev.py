import asyncio
import sys

import pytest

from golf.dev import supervise

SERVER = "import pathlib, time; open('starts', 'a').write('x'); time.sleep({secs})"


@pytest.fixture
async def dev(tmp_path):
    (tmp_path / "golf").mkdir()
    (tmp_path / "golf" / "a.py").write_text("x = 1\n")
    state = {"busy": False}
    tasks = []

    async def busy():
        return state["busy"]

    async def run(secs, healthy_secs=60):
        command = [sys.executable, "-c", SERVER.format(secs=secs)]
        tasks.append(asyncio.create_task(supervise(command, tmp_path, busy, healthy_secs)))
        await until(1)
        await asyncio.sleep(0.5)  # let the file watcher settle

    def starts():
        file = tmp_path / "starts"
        return len(file.read_text()) if file.exists() else 0

    async def until(count):
        async with asyncio.timeout(10):
            while starts() < count:
                await asyncio.sleep(0.05)

    def save(name, text):
        (tmp_path / name).write_text(text)

    yield run, save, starts, until, state
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


async def test_restarts_on_change_but_not_during_a_call(dev):
    run, save, starts, until, state = dev
    await run(secs=60)
    state["busy"] = True
    save("golf/a.py", "x = 2\n")
    await asyncio.sleep(1.5)
    assert starts() == 1
    state["busy"] = False
    await until(2)
    await asyncio.sleep(0.5)
    save(".env", "A=1\n")
    await until(3)


async def test_ignores_syntax_errors_and_other_files(dev):
    run, save, starts, until, _ = dev
    await run(secs=60)
    save("golf/a.py", "x = = 2\n")
    save("notes.md", "hello")
    save("golf/b.py", "")  # a new file while a.py is still broken
    await asyncio.sleep(1.5)
    assert starts() == 1
    save("golf/a.py", "x = 2\n")
    await until(2)


async def test_recovers_from_a_crash_but_does_not_loop_on_a_broken_start(dev):
    run, save, starts, until, _ = dev
    await run(secs=0)  # dies at once
    await asyncio.sleep(2.5)
    assert starts() == 1
    save("golf/a.py", "x = 3\n")
    await until(2)


async def test_restarts_a_healthy_server_that_dies(dev):
    run, _, _, until, _ = dev
    await run(secs=0.3, healthy_secs=0.2)
    await until(2)
