# About this project

Tee Time Voice Agent is a phone agent that finds, books, lists and cancels tee times. It is a small,
from-scratch version of the idea behind our main voice project, built to run on one Mac with
free tools.

**It does not replace the main project.** The main project serves real golf courses. This one has
a made-up course and is a place to learn, test ideas and measure them before moving the good ones
across.

## Tech stack

| Layer | What we use | Why |
|---|---|---|
| Language | Python 3.11, managed with uv | Most voice and AI libraries are Python first |
| Phone line | Telnyx (TeXML and an audio stream), ngrok | Uses the number we already had |
| Web server | FastAPI and Uvicorn | Handles the webhook and the live audio |
| Voice pipeline | Pipecat 1.19 | Joins listening, thinking and speaking, and handles interruptions |
| Knowing when you finished talking | Silero VAD and Smart Turn v3, on this Mac | Tells a pause from the end of a sentence |
| Speech to text | Whisper `small.en` through MLX, on this Mac | Free, no limits |
| Language model | Groq: gpt-oss-120b, then gpt-oss-20b, then qwen3.8-27b | Free and fast; the next one steps in if one fails |
| Text to speech | Piper, on this Mac | Free, no limits |
| Database | Postgres with asyncpg | Holds slots, bookings and call transcripts |
| Tests | pytest, simulated phone calls, real-model scoring | Finds problems without dialling |
| Auto-restart | watchfiles, in `golf/dev.py` | Picks up saved changes without cutting off a call |

The only running cost is Telnyx's normal charge for the number and the minutes.

## Compared with the main project

This comes from reading the main project's code. Neither system was load tested, and the main
project's tests were not run.

| | This project | Main project |
|---|---|---|
| Purpose | Learning and experiments | Real golf courses |
| Size, without tests | About 1,700 lines | About 60,800 lines |
| Stack | Python, Pipecat | TypeScript, NestJS, Vapi |
| Speech | Whisper and Piper, on the Mac | Deepgram and ElevenLabs, paid services |
| Models | Groq free tier | Mainly OpenAI, plus others |
| Tee times | Made-up slots in a local database | Live bookings through real systems |
| AI tools | 6 | 15 |

### Where this one is better

- **Easy to understand.** You can read all of it in an afternoon. In the main project, the main
  tool file alone is about 9,700 lines.
- **You control the whole call.** Turn-taking, interruptions and speech all run in code we can
  change. In the main project, Vapi runs that part.
- **The code checks that the caller answered.** Both projects prepare a booking before confirming
  it. Here, `confirm` also refuses to run until the caller has spoken again. In the main project's
  booking code we found checks that the details match and have not expired, but not this one.
- **Cheap to experiment with.** Speech costs nothing, and the model is free within daily limits.
- **Whole calls can be tested without a phone.** Tests play real speech into the server and check
  what was booked. A separate run scores the real model on five conversations.

### Where the main project is better

- It takes real bookings and payments, for one course or several.
- It answers questions from each course's own information, and handles weather and directions.
- It has a waitlist, text messages, reminder calls, call forwarding and Spanish.
- It uses hosted services built for many calls at once. This project depends on one Mac.
- Its speech services are likely to cope better with accents and noisy lines. We have not compared them.

**Speed is not a fair comparison.** On our real test calls this project took 1.3 to
2.1 seconds to reply on average, but it only asks a local database. The main project waits for real booking
systems, and its own prompts allow 10 to 20 seconds for a search and longer for a booking.

## Why build it

1. **To learn how a voice agent works inside.** A hosted platform hides the hard parts:
   deciding when someone has finished talking, being interrupted, and keeping silences short.
2. **To try ideas safely.** A mistake here cannot book, cancel or charge a real customer.
3. **To see what free tools can do** before paying for something.
4. **To find ideas worth moving to the main project.** The best candidates are:
   - refusing to book until the caller has spoken after the read-back
   - speaking the read-back and booking code directly from the database
   - checking each model reply before it is spoken
   - replaying whole calls as automatic tests

## What makes it stand out

- **The model talks, the code decides.** The model cannot skip the confirmation step, oversell a
  slot or see another caller's bookings, whatever it says.
- **Important details are never written by the model.** The read-back and booking code come
  straight from the database.
- **Bad replies are caught.** If one model returns junk or is unavailable, the next one is asked.
- **Speech runs on the Mac.** Call audio is not sent to a speech company. It does pass through
  Telnyx and ngrok, and the text of the conversation goes to Groq.
- **Every call can be replayed as text,** with each tool used and how long each reply took.

## Limits

- Whisper still mishears some words on a phone line, especially with strong accents.
- Groq's free tier allows about 100 requests a day per model, which is only a handful of calls.
- Callers are recognised by caller ID, which can be faked.
- It needs an Apple Silicon Mac that stays on, and has only been tested with one call at a time.
- Piper is GPL-3.0, so check the licence before distributing the app.
