"""Talk to the agent by typing. Same brain and tools as the phone:  uv run python -m golf.chat"""

import asyncio
import json

from golf import calls, db
from golf.booking import BookingEngine
from golf.config import settings
from golf.llm import ModelChain, NoModelAvailable
from golf.prompt import GOODBYE, greeting, system_prompt
from golf.tools import TOOLS, CallSession, count_turns

MAX_STEPS = 6  # tool calls in a row before we stop a confused model


class TextAgent:
    def __init__(self, chain: ModelChain, session: CallSession, name: str | None):
        self.chain, self.session = chain, session
        self.messages: list[dict] = [
            {"role": "system", "content": system_prompt(name)},
            {"role": "assistant", "content": greeting(name)},
        ]
        self.tool_log: list[tuple[str, dict, dict]] = []

    async def reply(self, text: str) -> str:
        self.messages.append({"role": "user", "content": text})
        for _ in range(MAX_STEPS):
            response = await self.chain.create(messages=self.messages, tools=TOOLS)
            message = response.choices[0].message
            entry: dict = {"role": "assistant", "content": message.content or ""}
            if message.tool_calls:
                entry["tool_calls"] = [
                    {"id": c.id, "type": "function",
                     "function": {"name": c.function.name, "arguments": c.function.arguments}}
                    for c in message.tool_calls
                ]
            self.messages.append(entry)
            if not message.tool_calls:
                return entry["content"]
            result = await self._run_tool(message.tool_calls[0])
            if "say" in result:
                self.messages.append({"role": "assistant", "content": result["say"]})
                return result["say"]
            if self.session.ended:
                return GOODBYE
        return "Sorry, I got stuck. Could you say that another way?"

    async def _run_tool(self, call) -> dict:
        try:
            args = json.loads(call.function.arguments or "{}")
            result = await self.session.run(call.function.name, args, count_turns(self.messages))
        except json.JSONDecodeError:
            args, result = {}, {"status": "error", "message": "Arguments were not valid JSON."}
        self.tool_log.append((call.function.name, args, result))
        self.messages.append(
            {"role": "tool", "tool_call_id": call.id, "content": json.dumps(result)}
        )
        return result


async def main() -> None:
    chain = ModelChain()
    pool = await db.connect()
    await db.stock_tee_times(pool)
    engine, phone = BookingEngine(pool), "+15550100"
    call_id = await calls.start_call(pool, "text", phone)
    agent = TextAgent(chain, CallSession(engine, phone, call_id), await engine.customer_name(phone))
    print(f"{settings.assistant_name}: {agent.messages[-1]['content']}\n(ctrl-D to quit)")
    try:
        while not agent.session.ended:
            text = (await asyncio.to_thread(input, "You: ")).strip()
            if not text:
                continue
            await calls.log(pool, call_id, "caller", text=text)
            seen = len(agent.tool_log)
            try:
                answer = await agent.reply(text)
            except NoModelAvailable as e:
                answer = f"[{e}]"
            for name, args, result in agent.tool_log[seen:]:
                print(f"   · {name} {args} -> {result['status']}")
                await calls.log(pool, call_id, "tool", name=name, args=args, result=result)
            await calls.log(pool, call_id, "agent", text=answer)
            print(f"{settings.assistant_name}: {answer}")
    except (EOFError, KeyboardInterrupt):
        print()
    finally:
        await calls.end_call(pool, call_id)
        await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
