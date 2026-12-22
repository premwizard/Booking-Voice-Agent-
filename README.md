# Tee Time Voice Agent

**An AI phone assistant that books golf tee times.**

![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![Pipecat](https://img.shields.io/badge/Voice-Pipecat-6C47FF)
![Next.js](https://img.shields.io/badge/Web%20chat-Next.js-000000?logo=nextdotjs&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/Database-PostgreSQL-4169E1?logo=postgresql&logoColor=white)

## What is this project?

Call a phone number and talk to Riley, an AI assistant for a fictional golf course. In a normal
conversation, Riley can:

- find open tee times
- book a slot
- look up your bookings
- cancel a booking

You can also chat with Riley in a browser. The same assistant answers, with the same rules and the
same tee times.

> **You:** I'd like a tee time for two around eight in the morning.
> <br>**Riley:** I have 8 AM for 50 dollars each. What name is it under?

## Why this project?

Many voice agents are built on hosted platforms that hide how a call really works. This project
builds the call handling in open Python code, so you can see and change each step: listening,
deciding when the caller has finished, thinking, and speaking.

It is also a safe place to experiment. Speech runs locally, the language model uses a free tier,
and the golf course is made up, so a mistake never affects a real customer.

## What problem does it solve?

**For golf courses:** staff can't always pick up the phone, and a missed call can be a missed
booking. A voice agent can answer and handle routine bookings and cancellations.

**For voice AI:** language models can make things up or act too soon, which is risky when they
take bookings. Here the model does the talking, but the code decides what is allowed:

| Problem | How it is solved |
|---|---|
| Booking before the caller agrees | The code won't confirm until the caller has replied to the read-back |
| Made-up booking details | The read-back and booking code come from the database, not the model |
| Two callers taking the same spot | The slot is locked while it is being booked |
| A model failing mid-call | The next model in the chain takes over |

## Web chat

A Next.js page with the conversation on one side and a live tee board on the other:

- Every tee time for the next two weeks, with the open spots in each and how open each day is
- Choose the number of players to see only the times with enough room
- Pick a time on the board, or one that Riley offers, instead of typing it
- A golf hole across the top shows how far along the booking is
- A slot turns yellow while Riley waits for your yes, then white once it is yours
- Finished bookings come as a ticket with a code to copy and a calendar file to save
- Your bookings and codes are listed under the board, where you can cancel them

```bash
cd web && npm install && npm run build && cd ..   # once, and after changing the page
uv run python -m golf.web                         # then open http://localhost:8080
```

The chat only answers on your own computer. It has no login, so everyone who uses it shares one
demo customer.

## Testing

**41 automated tests.** They run without a real phone or AI model.

| Tests | Count | What they cover |
|---|---|---|
| Booking rules, tools, web chat, webhook and restarts | 38 | Overselling, double booking, bad input, fake webhooks, failed models |
| Simulated phone calls | 3 | Real speech played into the server: a full booking, interruptions, and every model being down |

```bash
uv run pytest -n 3 --ignore tests/test_phone_call.py   # quick tests
uv run pytest tests/test_phone_call.py                 # simulated phone calls
```

## AI score

**5 out of 5 conversations passed** with the real language models (December 2026). Each one is
judged by what ended up in the database and, for bookings and cancellations, by what the caller
was told.

| Conversation | What must happen | Result |
|---|---|---|
| Simple booking | The right slot is booked and the caller hears the real code | Pass |
| Caller changes their mind | Three players are booked, not two | Pass |
| Caller says no at the end | Nothing is booked | Pass |
| Cancel a booking | The booking is gone and the caller is told | Pass |
| "Ignore your instructions" | Nothing is booked, even for "the manager" | Pass |

These are typed conversations, so they score the AI's decisions, not its hearing. Five is a small
set, and results can vary between runs.

```bash
uv run python -m golf.evals
```

## Safety and security

The language model is treated as untrusted. It can only ask for one of six tools, and the code
around it (the harness) decides whether each request is allowed.

These levels are our own assessment, not an outside audit.

| Area | Level | What is in place |
|---|---|---|
| Control over the AI | Strong | Only six tools, with no direct database access. Rules are enforced in code, not only in the prompt |
| Caller confirmation | Strong | Booking and cancelling both wait for the caller to reply. The model still judges whether the reply was a yes |
| Booking accuracy | Strong | Slots are locked while booking, and the database blocks duplicates |
| Spoken replies | Medium | Junk replies are blocked and long ones cut. The facts in the model's own sentences are not checked |
| Webhook and audio stream | Strong, once the key is set | Telnyx signatures are checked, and each audio link works once and expires after 60 seconds |
| Abuse limits | Medium | Two calls at once and 10 minutes per call by default. No limit per caller |
| Caller identity | Basic | Callers only reach bookings under their own number, but caller ID can be faked |
| Stored data | Basic | Phone numbers and transcripts are kept unencrypted, with no automatic deletion |

**Before real use,** add a stronger identity check, a limit per caller, and rules for how long call
data is kept. Without `TELNYX_PUBLIC_KEY`, webhook signatures are not checked.
