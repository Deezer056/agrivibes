# Architecture

AgriVibe extended with Case 4 (Memory with Manners) and Case 5 (Ask First), as deployed on one EC2 server.
New parts are marked **Case 4** and **Case 5**.

```mermaid
flowchart LR
    farmer(["Farmer (browser)"])

    subgraph aws["AWS ap-southeast-2 · EC2 t3.small · security group: 80 public, 22 from one IP"]
        subgraph compose["Docker Compose network (private)"]
            fe["Gradio frontend<br/>:7860, published as :80"]

            subgraph be["FastAPI backend :8000"]
                chat["POST /chat<br/>ChatService"]
                intake["Case 5: ask_first<br/>IntakeReader + NEEDS rules"]
                orch["Orchestrator agent<br/>remember_the_farm (Case 4 facts, today's date)"]
                tools["Orchestrator tools<br/>list_fields · save_requirements<br/>update_farm_memory (Case 4)"]
                mem["Case 4: GET / DELETE<br/>/memory/{user_id}"]
                specs["Specialists<br/>Weather · Farm Context<br/>Knowledge (FieldOracle) · Advisory"]
            end

            pg[("Case 4: Postgres 17<br/>LangGraph store<br/>('farmers', user_id)")]
            fs["FieldSat MCP server :8001"]
        end
    end

    farmer -- "HTTP :80" --> fe
    fe -- "POST /chat (timeout 180 s)" --> chat
    chat --> intake
    intake -- "detail missing:<br/>status needs_clarification" --> chat
    intake -- "nothing missing" --> orch
    intake -. "saved field?" .-> pg
    orch --> tools
    orch --> specs
    tools --> pg
    orch -. "aget facts" .-> pg
    mem --> pg
    specs -- "MCP" --> fs
    fs --> sat["Copernicus Sentinel-2"]
    fs --> wx["Open-Meteo"]
    specs --> pc["Pinecone index"]
    be --> oai["OpenAI"]
    be --> lf["Langfuse (production)"]
```

The parts I added are the Postgres service (Case 4 memory) and the intake check before the orchestrator
(Case 5). Everything else follows the starter's design.

## What is public

| Service | Port | Reachable from |
|---|---|---|
| Frontend | 80 (container 7860) | the internet |
| SSH | 22 | the developer's IP only |
| Backend | 8000 | the Compose network only |
| FieldSat | 8001 | the Compose network only |
| Postgres | 5432 | the Compose network only |

## One `/chat` turn

1. The frontend posts the message with `user_id` and `thread_id`.
2. **Case 5:** `ask_first` reads the conversation so far with one structured-output call and checks
   `NEEDS`. If the field or problem is missing (and the field is not saved in Case 4 memory or this
   conversation), it writes one question into the thread and returns `needs_clarification`. No specialist runs.
3. Otherwise the orchestrator runs. Before each model call, `remember_the_farm` adds today's date and the
   farmer's saved facts (**Case 4**).
4. The orchestrator routes by question type, as in the baseline: knowledge → Knowledge agent; field state →
   Farm Context + Weather; decision → those three, then Advisory. It saves the requirements for this
   conversation and, when the farmer states a fact about their farm, calls `update_farm_memory` (**Case 4**).
5. Specialists write findings to central memory; the reply returns with `status: answered`, the tools called,
   the requirements, the findings and the Langfuse `trace_id`.

## What happens when a service goes down

| Down | Effect |
|---|---|
| FieldSat | If a specialist's FieldSat call fails, its finding says so and the answer names what is missing. But the orchestrator's own `list_fields` call (starter code) has no error handling, so a turn that needs it fails with HTTP 500 (live scenario 16 in [evaluation.md](evaluation.md)). The backend starts only once FieldSat is healthy |
| Postgres | The backend does not start (it waits for Postgres to be healthy). Data is on the `pgdata` volume and survives container restarts |
| OpenAI | Every chat fails with HTTP 500 (seen when the class key ran out of credit); `/health` still answers |
| Backend | The frontend shows "Backend offline" |
