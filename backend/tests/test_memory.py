"""Case 4: long-term farmer memory. What is saved, how changes are reported, and how a farmer is forgotten."""

from datetime import date, timedelta

import pytest
from langchain_core.messages import AIMessage
from langgraph.store.memory import InMemoryStore

from agrivibe.dependencies import get_store
from agrivibe.main import app
from tests.test_chat import FIELD_STATE, MINNERIYA, calls, chat, use_orchestrator

POOR = "SL-PADDY-POOR"
SOWN = (date.today() - timedelta(days=50)).isoformat()  # always in the past, whenever the tests run
TOMORROW = (date.today() + timedelta(days=1)).isoformat()


def remember(**facts):
    """One orchestrator turn that saves the facts, then a short reply."""
    return [calls(("update_farm_memory", facts)), AIMessage(content="Noted.")]


def saved(agent, user_id="farmer-001"):
    """What the store holds for one farmer."""
    item = agent.store.get(("farmers", user_id), "farm")
    return item.value if item else {}


def tool_reports(agent, thread_id):
    """What the tools told the orchestrator in one conversation."""
    messages = agent.get_state({"configurable": {"thread_id": thread_id}}).values["messages"]
    return [m.text for m in messages if m.type == "tool"]


def test_stated_facts_are_saved(client, vector_store):
    agent, _ = use_orchestrator(
        vector_store,
        orchestrator=remember(field_id=MINNERIYA, crop="paddy", variety="BG 300", sowing_date=SOWN),
    )

    body = chat(client, f"I grow BG 300 on my Minneriya field, sown on {SOWN}.")

    assert saved(agent) == {"field_id": MINNERIYA, "crop": "paddy", "variety": "BG 300", "sowing_date": SOWN}
    assert tool_reports(agent, body["thread_id"]) == [
        f"Saved field: {MINNERIYA}; crop: paddy; variety: BG 300; sowing date: {SOWN}."
    ]


def test_the_requirements_alone_are_not_long_term_memory(client, vector_store):
    # save_requirements is for this conversation. Only update_farm_memory writes the store.
    agent, _ = use_orchestrator(vector_store, **FIELD_STATE)

    chat(client, "Is my Minneriya field stressed?")

    assert saved(agent) == {}


def test_a_correction_is_reported_as_an_update(client, vector_store):
    agent, _ = use_orchestrator(
        vector_store,
        orchestrator=remember(field_id=MINNERIYA, variety="BG 300") + remember(variety="BG 352"),
    )

    chat(client, "I grow BG 300 on my Minneriya field.")
    second = chat(client, "Sorry, the variety is BG 352.")

    assert saved(agent) == {"field_id": MINNERIYA, "variety": "BG 352"}
    assert tool_reports(agent, second["thread_id"]) == [
        "Updated variety from BG 300 to BG 352. Tell the farmer what you changed."
    ]


def test_a_new_field_drops_the_old_fields_facts(client, vector_store):
    agent, _ = use_orchestrator(
        vector_store,
        orchestrator=remember(field_id=MINNERIYA, crop="paddy", variety="BG 300", sowing_date=SOWN)
        + remember(field_id=POOR),
    )

    chat(client, "I grow BG 300 on my Minneriya field.")
    second = chat(client, "I sold that field. I now farm the other one.")

    assert saved(agent) == {"field_id": POOR}
    assert tool_reports(agent, second["thread_id"]) == [
        (
            f"Updated field from {MINNERIYA} to {POOR}. Tell the farmer what you changed. "
            "Removed the old crop, variety, sowing date, since they belonged to the previous field."
        )
    ]


def test_restating_a_fact_changes_nothing(client, vector_store):
    agent, _ = use_orchestrator(
        vector_store,
        orchestrator=remember(field_id=MINNERIYA) + remember(field_id=MINNERIYA),
    )

    chat(client, "My field is Minneriya.")
    second = chat(client, "As I said, Minneriya.")

    assert tool_reports(agent, second["thread_id"]) == ["Nothing changed: these facts were already saved."]


@pytest.mark.parametrize(
    ("facts", "report"),
    [
        ({"field_id": "Minneriya"}, "Not saved: 'Minneriya' is not a field ID."),
        ({"sowing_date": "10 October"}, "Not saved: write the sowing date as YYYY-MM-DD"),
        ({"sowing_date": TOMORROW}, f"Not saved: the sowing date {TOMORROW} is in the future."),
        ({}, "Nothing to save"),
    ],
)
def test_bad_facts_are_not_saved(client, vector_store, facts, report):
    agent, _ = use_orchestrator(vector_store, orchestrator=remember(**facts))

    body = chat(client, "Remember my farm.")

    assert saved(agent) == {}
    assert tool_reports(agent, body["thread_id"])[0].startswith(report)


def test_one_farmers_facts_are_never_written_for_another(client, vector_store):
    agent, _ = use_orchestrator(vector_store, orchestrator=remember(field_id=MINNERIYA, variety="BG 300"))

    chat(client, "I grow BG 300 on my Minneriya field.", user_id="farmer-001")

    assert saved(agent, "farmer-001") == {"field_id": MINNERIYA, "variety": "BG 300"}
    assert saved(agent, "farmer-002") == {}


# GET and DELETE /memory/{user_id}


@pytest.fixture
def store(client):
    store = InMemoryStore()
    store.put(("farmers", "farmer-001"), "farm", {"field_id": MINNERIYA, "variety": "BG 300"})
    store.put(("farmers", "farmer-002"), "farm", {"field_id": POOR})
    app.dependency_overrides[get_store] = lambda: store  # the client fixture clears overrides afterwards
    return store


def test_get_memory_shows_one_farmers_facts(client, store):
    assert client.get("/memory/farmer-001").json() == {
        "user_id": "farmer-001",
        "facts": {"field_id": MINNERIYA, "variety": "BG 300"},
    }
    assert client.get("/memory/nobody").json() == {"user_id": "nobody", "facts": {}}


def test_delete_memory_forgets_only_that_farmer(client, store):
    response = client.delete("/memory/farmer-001")

    assert response.status_code == 204
    assert client.get("/memory/farmer-001").json()["facts"] == {}
    assert client.get("/memory/farmer-002").json()["facts"] == {"field_id": POOR}


def test_deleting_an_unknown_farmer_is_not_an_error(client, store):
    assert client.delete("/memory/nobody").status_code == 204
