# Extension design note: Case 4 (Memory with Manners) and Case 5 (Ask First)

This fork extends AgriVibe with two cases from the Extension Sprint. Both change what happens around the
orchestrator, not how it routes between specialists: the routing rules (knowledge, field state, decision)
are the baseline's, with two prompt fixes the evaluation found (see `docs/evaluation.md`).

- [Case 4: Memory with Manners](#case-4-memory-with-manners)
- [Case 5: Ask First](#case-5-ask-first)
- [How the two cases work together](#how-the-two-cases-work-together)

---

## Case 4: Memory with Manners

### The problem

The baseline keeps each farmer's facts in an `InMemoryStore` inside the backend process. A restart or
redeploy forgets every farmer, nothing can be corrected, and nothing can be deleted. The baseline also
saved the field implicitly, as a side effect of `save_requirements`, so a field the orchestrator guessed
could become "memory".

### The design

| Piece | Where | What it does |
|---|---|---|
| Postgres store | `compose.yaml`, `main.py` | A `postgres:17` service with a `pgdata` volume, no published port and a healthcheck. The FastAPI lifespan opens LangGraph's `AsyncPostgresStore` from `DATABASE_URL` and runs `setup()`. Without `DATABASE_URL`, the app falls back to `InMemoryStore` (tests, quick local runs). |
| One writer | `agents/orchestrator/tools.py` | `update_farm_memory(field_id, crop, variety, sowing_date)` is the only code that writes long-term memory. `save_requirements` now only updates this conversation's state. |
| Validation | `update_farm_memory` | The field ID must have FieldSat's shape (`SL-PADDY-MINNERIYA`); the sowing date must be `YYYY-MM-DD` and not in the future. A bad value returns "Not saved: …" and nothing is written. |
| Updates, not duplicates | `update_farm_memory` | New facts are merged over old ones. When the field changes, the old field's crop, variety and sowing date are removed unless restated. The tool reports "Saved …", "Updated X from A to B. Tell the farmer what you changed." or "Removed the old …". |
| Only stated facts | tool docstring + orchestrator prompt | Save only what the farmer states about their own farm now: never a guess, an example, a plan, a "what if", a question, someone else's farm, or a specialist's finding. |
| Reuse | `agents/orchestrator/memory.py` | The `remember_the_farm` dynamic prompt reads the farmer's facts (`aget`) before every model call, so a new conversation, even after a restart, knows the field, variety and sowing date. It also adds today's date. |
| Forget | `api/memory.py` | `GET /memory/{user_id}` shows what is saved; `DELETE /memory/{user_id}` removes everything in that farmer's namespace and returns 204. |

Facts live under the namespace `("farmers", user_id)`, item `"farm"`. `user_id` comes from the run's
context, which no tool or model output can change, so one farmer's facts are never read or written for
another.

### Where it plugs into AgriVibe

```
POST /chat ─► ChatService ─► orchestrator ──(each model call)──► remember_the_farm ──aget──► Postgres store
                                  │
                                  └─ tool call: update_farm_memory ──aget/aput──► Postgres store
GET/DELETE /memory/{user_id} ─────────────────────────────────────asearch/adelete──► Postgres store
```

### Alternatives considered

| Alternative | Why not |
|---|---|
| Neon (managed Postgres) | I already use Neon, but it's in Singapore and my server is in Sydney, so every memory read would cross Regions. A Postgres container next to the backend is faster, and it's one less secret to manage. |
| Mem0 | I looked at Mem0, but the main rule is "only save what the farmer says", and I wanted full control over that. |
| Keep writing in `save_requirements` | That tool records what the orchestrator needs for this question, including fields it looked up itself. Memory written there is implicit and can hold guesses. A separate, explicit tool makes "save" a decision with its own rules and tests. |
| A sync store (`PostgresStore`) | It would block the event loop inside an async app; `AsyncPostgresStore` refuses sync calls from the loop anyway. |

### Trade-offs

- **The model still decides when to call the tool.** Code validates *what* is saved, but whether a sentence
  is a stated fact is the model's judgement. The prompt, the docstring and 10 golden items (5 of them must
  *not* save) cover it; an eval found and fixed one case ("I've saved BG 360" for a what-if question).
- **The crop is read from the field ID.** For "I grow BG 300 on SL-PADDY-MINNERIYA", the model saves
  `crop: paddy` although the farmer never said "paddy". Rules against it did not hold. I accepted
  it, because the farmer typed SL-PADDY-…, so "paddy" is really their own words.
- **A field change drops facts.** Stale facts on the wrong field are worse than asking again.

### Known limitation

**Memory is keyed by a `user_id` the client sends, and `DELETE /memory/{user_id}` has no authentication.**
Anyone who can reach the backend could read or delete another farmer's facts. The deployment keeps the
backend off the internet (only the frontend's port is open), which contains it; a real login that derives
`user_id` on the server would fix it.

Other limits: conversations themselves (the checkpointer) are still in memory, so an open chat is lost on
restart; the field ID is checked for shape, not against FieldSat's registered fields.

---

## Case 5: Ask First

### The problem

"Should I spray?" from a new farmer gives too little to work with. The orchestrator either guesses a field
and problem or runs every specialist on almost nothing, and the farmer waits for an answer that cannot be
right.

### The design: the model reads, code decides

| Piece | Where | What it does |
|---|---|---|
| What each question needs | `service/intake.py`, `NEEDS` | decision: field and problem · field state: field · knowledge: nothing · other: nothing |
| The questions | `QUESTIONS` | One short, fixed question per missing detail: "Which field is this about?", "What problem are you seeing, for example a pest or a disease?" |
| The reader | `IntakeReader` | One structured-output model call fills in an `Intake` (question type, field, problem) from the conversation so far. The `Intake` field descriptions are its instructions. |
| The rules | `missing_details` | Plain Python: which needed details are missing. The field counts as known if the farmer named it, if this conversation's requirements have it, or if Case 4 memory has a saved field. |
| The gate | `service/chatting.py`, `ChatService.ask_first` | Runs **before** the orchestrator. If something is missing and fewer than 2 questions were asked, it returns `status: "needs_clarification"` with the question, the `thread_id` and an empty `tools_called`: no specialist runs. |
| Continuing | `ask_first` | The farmer's message and the question are written into the thread with `aupdate_state(..., as_node="model")`; `state["clarifying"]` keeps the exchange for the reader. The reply on the same `thread_id` is read with everything before it, and the orchestrator later sees the whole exchange, so nothing is asked twice. |
| Never more than two | `MAX_QUESTIONS`, `STOP_ASKING` | After two questions the message goes straight to the orchestrator, marked `exhausted`; `remember_the_farm` then tells it in code, for that turn, not to ask a third. |
| The response | `models/chat.py` | `ChatResponse.status`: `"answered"` (default, so existing clients are unchanged) or `"needs_clarification"`. |

### Where it plugs into AgriVibe

```
POST /chat ─► ChatService.chat
               ├─ ask_first: moderation flagged? ─► skip (the orchestrator's guardrail refuses it)
               ├─ redact phone numbers
               ├─ IntakeReader.read(conversation) ─► Intake ─► missing_details(NEEDS, field known?)
               │     missing and < 2 asked ─► aupdate_state(question) ─► status: needs_clarification
               └─ otherwise ─► orchestrator.ainvoke (unchanged routing) ─► status: answered
```

### Guardrails

Clarifying messages enter the thread without passing the orchestrator's middleware, and the phone and
moderation guardrails only check the newest message. So `ask_first` redacts phone numbers with the same
pattern first, and a message the moderation check flags skips the intake, so the orchestrator refuses it as
before.

### Alternatives considered

| Alternative | Why not |
|---|---|
| A prompt rule: "ask first" | A prompt rule like "ask first" can't be guaranteed, because the model could still call a specialist first. I wanted something I could test, so I put the check in code, before the orchestrator. |
| Keyword rules ("spray" means decision) | Brittle: the spec asks for similar inputs, not just the examples. |
| Model-written questions | Less predictable and harder to test; fixed questions match the spec and cost nothing. |
| A LangGraph `interrupt()` inside the orchestrator | It would pause the agent mid-run, but the decision to ask would still be inside the model loop. The gate before the orchestrator keeps the guarantee in plain code. |

### Trade-offs

- **One extra small model call per message** (about 0.5 to 1 s): the price of a guaranteed check. After two
  questions, the next message skips it.
- **The reader is a model, and its descriptions matter.** A live test before wiring found three inputs where
  the first wording would have asked a needless question, including a safety smoke item (see the evaluation).
- **Fixed questions ask for the first missing detail only**, one at a time.

### Known limitation

**A paused clarification lives in the in-memory checkpointer.** If the backend restarts between "Which field
is this about?" and the farmer's reply, the exchange is forgotten and the reply is read as a new request.
The stretch goal, a Postgres checkpointer on the same database as Case 4, would fix it.

---

## How the two cases work together

A saved field (Case 4) means Case 5 never asks for the field. A farmer with BG 300 sown on 10 October saved
asks "When is the first top dressing due?" and gets no question, with their own date worked out. "Should I
spray?" from that farmer asks only about the problem. After `DELETE /memory/{user_id}`, the field question
comes back.
