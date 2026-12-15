# AgriVibe

A multi-agent paddy advisory assistant for Sri Lankan farmers: a FastAPI backend with an orchestrator and
four specialist agents, a Gradio frontend, and the FieldSat MCP server for field evidence.

This is my fork for the STEM Link AI Engineer final project. I chose Case 4 and Case 5 because
a farming assistant that forgets the farm, or guesses instead of asking, isn't useful to a real farmer.
It runs live on AWS EC2 at http://52.64.215.13, deployed with Terraform, and I tested it with 17 live scenarios
(see [docs/evaluation.md](docs/evaluation.md)).

**Demo video:** https://youtu.be/sPu4uTxTo5U (the deployed system: both cases, a failure scenario and a Langfuse trace)

This fork adds two extension cases:

- **Case 4, Memory with Manners:** each farmer's field, crop, variety and sowing date are kept in Postgres,
  saved only when the farmer states them, updated with a note to the farmer, reused in new conversations,
  and removable with `DELETE /memory/{user_id}`.
- **Case 5, Ask First:** when a question lacks what it needs (a decision needs the field and the problem),
  `/chat` asks one short question first and returns `status: "needs_clarification"`; no specialist runs
  until it has what it needs, and it never asks more than two questions in a row.

| Document | What it covers |
|---|---|
| [docs/architecture.md](docs/architecture.md) | Architecture diagram, what is public, one `/chat` turn |
| [docs/extension.md](docs/extension.md) | Design of both cases: problem, design, alternatives, trade-offs, limitations |
| [docs/evaluation.md](docs/evaluation.md) | Tests, golden set results, manual scenarios, failures and fixes |
| [docs/deployment.md](docs/deployment.md) | Deploying to AWS EC2 with Terraform, from scratch, and tearing it down |

## Requirements

- Python 3.12 and [uv](https://docs.astral.sh/uv/)
- Docker with Compose v2
- OpenAI and Pinecone API keys
- Copernicus Data Space OAuth client credentials
- Langfuse keys (optional, for tracing)

## Environment variables

Copy `.env.example` to `.env` in the repository root and fill it in. `.env` is git-ignored.

| Variable | Required | Used by | Notes |
|---|---|---|---|
| `OPENAI_API_KEY` | yes | backend | Chat model, intake (Case 5), moderation |
| `PINECONE_API_KEY` | yes | backend | Knowledge base |
| `PINECONE_INDEX` | no | backend | Defaults to `fieldoracle` |
| `COPERNICUS_CLIENT_ID`, `COPERNICUS_CLIENT_SECRET` | yes | FieldSat | Live Sentinel-2 data |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | no | backend | Tracing and 👍/👎 feedback; left empty, the app runs untraced |
| `LANGFUSE_BASE_URL` | no | backend | Defaults to `https://cloud.langfuse.com`; use your project's region URL |
| `LANGFUSE_ENVIRONMENT` | no | backend | Compose sets `production`; set `development` in a local `.env` to keep local traces apart |
| `MODERATION` | no | backend | `true` runs OpenAI moderation on input; set `false` if your key cannot call the Moderations endpoint |
| `FRONTEND_PORT` | no | Compose | The published frontend port: `7860` locally, `80` on the server |
| **`POSTGRES_PASSWORD`** | **yes (new, Case 4)** | Compose | Password of the Postgres service; Compose refuses to start without it. Generate one: `python -c "import secrets; print(secrets.token_hex(24))"` |
| **`DATABASE_URL`** | no (new, Case 4) | backend | Set by Compose to the Postgres service. When unset (backend run on its own), farmer memory is in-memory and lost on restart |

## Run with Docker Compose

```bash
cp .env.example .env      # then fill it in, including POSTGRES_PASSWORD
docker compose up -d --build
```

The app runs at http://localhost:7860. Postgres keeps its data in the `pgdata` volume.

## Run the services separately

```bash
cd fieldsat
uv sync
cp .env.example .env
uv run fieldsat --transport http --port 8001
```

```bash
cd backend
uv sync
cp .env.example .env
uv run fastapi dev
```

```bash
cd frontend
uv sync
cp .env.example .env
AGRIVIBE_BACKEND_MODE=lesson2 uv run python app.py
```

Without `DATABASE_URL`, the backend keeps farmer memory in process memory.

## API additions

| Endpoint | Case | What it does |
|---|---|---|
| `POST /chat` | 5 | The response now has `status`: `answered`, or `needs_clarification` with one short question as `answer` and an empty `tools_called`. Reply on the same `thread_id` |
| `GET /memory/{user_id}` | 4 | What AgriVibe remembers about a farmer |
| `DELETE /memory/{user_id}` | 4 | Forgets everything saved about that farmer (204) |

## Tests

```bash
cd backend && uv run pytest
cd frontend && uv run pytest
cd fieldsat && uv run pytest
```

The backend tests use scripted models and a fake FieldSat, so they need no API keys.
`tests/test_memory.py` covers Case 4 and `tests/test_ask_first.py` covers Case 5.

## Evals

The golden set (`backend/evals/golden.jsonl`) is scored with the real model. Tags: `smoke` (the CI gate),
`memory` (Case 4), `clarify` (Case 5).

```bash
cd backend
uv run --env-file ../.env python -m evals.run_evals --set memory --runs 2 --no-langfuse --no-pinecone
uv run --env-file ../.env python -m evals.run_evals --set clarify --runs 2 --no-langfuse --no-pinecone
uv run --env-file ../.env python -m evals.run_evals --set smoke --runs 2 --no-langfuse --no-pinecone
uv run python -m evals.gate
```

On Windows, set `PYTHONIOENCODING=utf-8` first so the results table prints.

## Deploy

See [docs/deployment.md](docs/deployment.md): Terraform in `infra/` creates one EC2 server in
ap-southeast-2 that runs this `compose.yaml`, with only the frontend public.
