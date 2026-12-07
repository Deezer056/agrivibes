# Demo video script (5 to 8 minutes, on the deployed system)

The spec asks for: your cases' acceptance examples, one failure scenario, and one Langfuse trace, on the
deployed system. Record the browser at `http://<public_ip>` plus an SSH terminal and Langfuse. Times are
targets.

Before recording: `DELETE /memory/farmer-001` (clean farmer), all 4 containers Up, Langfuse open on the
`production` environment, a terminal SSH'd into the server in `~/agrivibes`.

## 0:00 – 0:40 Intro

- One sentence on AgriVibe (orchestrator + four specialists, FieldSat, Pinecone).
- The two cases in one line each: Case 4 remembers each farmer's farm properly; Case 5 asks first.
- Show the URL: this is the deployed EC2 server, only the frontend is public.

## 0:40 – 2:40 Case 5: Ask First (acceptance examples 1 to 3)

1. New chat: **"Should I spray?"** → "Which field is this about?" appears in a second or two, with **no agent
   thoughts**. Say: a code check ran before the orchestrator; no specialist ran.
2. **"Minneriya"** → the problem question, still no agents. It did not ask for the field again.
3. **"Leaf blast"** → the four agents run (the thoughts show weather, farm context, knowledge, advisory) and a
   cautious, sourced recommendation comes back. Point out how much longer this answer took: that is the cost
   that asking first avoids when details are missing.

## 2:40 – 4:40 Case 4: Memory with Manners (acceptance examples 1 to 4)

1. New chat: **"I grow BG 300 on my Minneriya field, sown on 10 October."** → confirms three facts.
2. Terminal: `docker compose restart backend`, wait for healthy. New chat: **"When is my top dressing
   due?"** → uses BG 300 and 10 October, no question (Case 5 acceptance example 4 at the same time).
3. **"I sold the Minneriya field. I now rent one in Kala Wewa."** → "I've updated your field from Minneriya to
   Kala Wewa".
4. Terminal: `GET` then `DELETE /memory/farmer-001` (204). New chat: **"Should I spray?"** → the field
   question is back.

## 4:40 – 5:40 One failure scenario

Terminal: `docker compose stop fieldsat`. Ask **"Is my Minneriya field stressed?"** (after giving the field)
→ the answer says the field data is unavailable and invents no numbers. `docker compose start fieldsat`.

## 5:40 – 6:50 One Langfuse trace

Open the trace of the "Leaf blast" turn (environment `production`): the intake call first, then the
orchestrator, each specialist and its FieldSat tool calls, tokens and timing. Then the trace of a
clarifying turn: only the small intake call, no specialists.

## 6:50 – 7:30 Close

- Tests: 77 passing; golden set: 20 new items (memory 1.00, clarify 0.97); the CI eval gate passes.
- One limitation per case (unauthenticated `user_id` and `DELETE`; a paused clarification is lost on
  restart).
