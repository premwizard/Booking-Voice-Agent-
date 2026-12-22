# Avava Golf: book a tee time by phone

Call a phone number and talk to Ava, who finds, books, lists and cancels tee times at a
fictional golf course.

[ABOUT.md](ABOUT.md) covers the full tech stack, why this exists and how it compares with the main
voice project.

| Part | Tool | Cost |
|---|---|---|
| Phone line | Telnyx number and ngrok | Telnyx's normal number and per-minute charges |
| Speech to text | Whisper `small.en`, on this Mac | free, no limits |
| Thinking | Groq free tier, falling back across three models | free, about 100 requests a day per model |
| Text to speech | Piper, on this Mac | free, no limits |
| Database | Local Postgres (`avava_golf`) | free |

It needs an Apple Silicon Mac, Postgres, [uv](https://docs.astral.sh/uv/) and ngrok.

## Set up

1. Put a free [Groq key](https://console.groq.com/keys) in `.env` as `GROQ_API_KEY`.
2. Create the database and two weeks of tee times:

       uv sync
       uv run python -m golf.db

3. Try it by typing first:

       uv run python -m golf.chat

## Take phone calls

1. Start the server and wait for "Ready for calls":

       uv run python -m golf.dev

   This restarts the server by itself; see [Auto-restart](#auto-restart).

2. In a second terminal, open the tunnel:

       ngrok http 8000

3. In the [Telnyx portal](https://portal.telnyx.com/#/call-control/texml), open your TeXML
   application (or create one), set the webhook URL to `https://<your ngrok address>/texml`
   with method POST, and assign your number to it.
4. Call the number.

Set `TELNYX_PUBLIC_KEY` in `.env` before leaving the tunnel open. Without it, anyone who finds
the address can start calls and use up your Groq quota.

## Auto-restart

`golf.dev` runs the server and restarts it when:

- you save a change to `.env` or to a `.py` or `.sql` file in `golf/`
- the server crashes after running for at least a minute

It waits for any call to finish before restarting for a change. If you save a syntax error, it
keeps the working server running and tells you what to fix. Stop everything with Ctrl+C.

ngrok can stay open the whole time. A new table added to
`golf/schema.sql` is created on restart, but changes to an existing table are not applied; do
those by hand in Postgres. To run without auto-restart, use `uv run python -m golf.server`.

## See what happened

    uv run python -m golf.calls        # recent calls, bookings, average reply time
    uv run python -m golf.calls 12     # full transcript of call 12, with tools and timings

## How it works

    caller -> Telnyx -> ngrok -> server.py -> voice.py
                                               Whisper -> model -> Piper
                                                            |
                                                         tools.py -> booking.py -> Postgres

| File | Job |
|---|---|
| `golf/booking.py` | The booking rules. Plain Python and SQL, no AI. |
| `golf/tools.py` | What the model may do, and the "caller must answer first" check. |
| `golf/prompt.py` | How Ava behaves and speaks. |
| `golf/llm.py` | The chain of free models. |
| `golf/speech.py` | Checks and tidies every model reply before it is spoken. |
| `golf/voice.py` | One phone call, from audio in to audio out. |
| `golf/server.py` | The Telnyx webhook and audio stream. |
| `golf/dev.py` | Runs the server and restarts it when files change. |
| `golf/chat.py`, `golf/calls.py`, `golf/evals.py` | Typing to Ava, call log, scoring. |

The model decides what to say and which tool to use. The code decides what is allowed:

- **Nothing is booked before the caller answers.** `prepare_booking` only prepares. `confirm`
  refuses to run until the caller has spoken again. Judging whether they said yes is the model's job.
- **Details and codes are never made up.** The read-back and the booking code are spoken from the
  database, not written by the model.
- **Broken replies are never spoken.** If a model answers with junk, the next model is asked.
- **A slot can't be oversold.** Booking locks the slot, even with two calls at once.
- **A repeated "yes" can't book twice.** The database allows one live booking per caller per slot.
- **Callers only see their own bookings,** matched by caller ID. Caller ID can be faked, so add
  a stronger check before using this for anything real.

## Tests

    uv run pytest -n 3 --ignore tests/test_phone_call.py    # quick: rules, tools, webhook, restarts
    uv run pytest tests/test_phone_call.py                  # real speech calls, scripted model
    uv run python -m golf.evals                             # the real model; uses Groq quota

Run the phone tests with nothing heavy alongside, or the reply-time check can fail: they play audio in real time.

Piper is GPL-3.0. That is fine for running this yourself, but check it before distributing the app.
