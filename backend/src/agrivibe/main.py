import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from langgraph.store.memory import InMemoryStore
from langgraph.store.postgres.aio import AsyncPostgresStore

from agrivibe.api import ask, chat, feedback, knowledge, memory
from agrivibe.core.mcp import load_fieldsat
from agrivibe.dependencies import build_chat_service, get_settings

# Print our own INFO lines, such as how long each rerank took. Libraries stay at WARNING.
logging.basicConfig(format="%(levelname)s:     %(name)s: %(message)s")
logging.getLogger("agrivibe").setLevel(logging.INFO)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Runs once when the app starts, before the first request.

    Asking an MCP server for its tools is async, so it happens here rather than in an
    lru_cache function in dependencies.py. Like the API keys, FieldSat is required:
    the app refuses to start if the server cannot be reached.

    Case 4: with DATABASE_URL set, farmer memory lives in Postgres, so it survives restarts
    and redeploys. The connection stays open for the app's whole life (`yield` is inside
    the `async with`) and closes on shutdown. Without it, memory stays in the process.
    """
    settings = get_settings()
    fieldsat = await load_fieldsat(settings.fieldsat_url)
    print("FieldSat tools:", ", ".join(tool.name for tool in fieldsat.tools))
    if settings.database_url:
        async with AsyncPostgresStore.from_conn_string(settings.database_url) as store:
            await store.setup()  # creates the store's tables on first start; safe to repeat
            print("Farmer memory: Postgres")
            app.state.store = store
            app.state.chat_service = build_chat_service(settings, fieldsat, store)
            yield
    else:
        print("Farmer memory: in-memory (lost on restart)")
        app.state.store = InMemoryStore()
        app.state.chat_service = build_chat_service(settings, fieldsat, app.state.store)
        yield


app = FastAPI(
    title="AgriVibe",
    description="The AgriVibe backend: FieldOracle's cited answers, and the agents that read FieldSat over MCP.",
    version="0.2.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(knowledge.router)
app.include_router(ask.router)
app.include_router(chat.router)
app.include_router(feedback.router)
app.include_router(memory.router)


@app.get("/health", tags=["system"])
def health() -> dict[str, str]:
    """Reports that the service is up."""
    return {"status": "ok"}
