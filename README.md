# ⛳ Tee Time Voice Agent

**An AI phone assistant that books golf tee times.**

![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![Pipecat](https://img.shields.io/badge/Voice-Pipecat-6C47FF)
![PostgreSQL](https://img.shields.io/badge/Database-PostgreSQL-4169E1?logo=postgresql&logoColor=white)

## What is this project?

Call a phone number and talk to Riley, an AI assistant for a fictional golf course. In a normal
conversation, Riley can:

- 🔎 find open tee times
- 📅 book a slot
- 📋 look up your bookings
- ❌ cancel a booking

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
