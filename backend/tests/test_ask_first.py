"""Case 5: Ask First. A missing detail is asked for before any specialist runs."""

from langchain_core.messages import AIMessage

from agrivibe.agents.orchestrator.memory import STOP_ASKING
from agrivibe.dependencies import get_chat_service
from agrivibe.main import app
from agrivibe.service.chatting import ChatService
from agrivibe.service.intake import QUESTIONS, Intake
from tests.test_chat import FIELD_STATE, MINNERIYA, chat, use_orchestrator

FIELD_QUESTION = QUESTIONS["field"]
PROBLEM_QUESTION = QUESTIONS["problem"]


class FakeIntakeReader:
    """Returns scripted intakes in order and records what it was asked to read."""

    def __init__(self, intakes):
        self.intakes = list(intakes)
        self.read_calls: list[list[str]] = []

    async def read(self, conversation, config=None):
        self.read_calls.append(list(conversation))
        return self.intakes.pop(0)


def use_ask_first(vector_store, intakes, moderate=None, **replies):
    """The real agents with scripted models, behind POST /chat with asking first on."""
    agent, models = use_orchestrator(vector_store, **replies)
    reader = FakeIntakeReader(intakes)
    service = ChatService(agent, intake=reader, moderate=moderate)
    app.dependency_overrides[get_chat_service] = lambda: service
    return agent, models, reader


def human_texts(agent, thread_id):
    messages = agent.get_state({"configurable": {"thread_id": thread_id}}).values["messages"]
    return [m.text for m in messages]


def test_should_i_spray_asks_for_the_field_then_the_problem_then_answers(client, vector_store):
    _, models, reader = use_ask_first(
        vector_store,
        intakes=[
            Intake(question_type="decision"),
            Intake(question_type="decision", field="Minneriya"),
            Intake(question_type="decision", field="Minneriya", problem="leaf blast"),
        ],
        orchestrator=[AIMessage(content="Wait: heavy rain is coming.")],
    )

    first = chat(client, "Should I spray?")
    second = chat(client, "Minneriya", thread_id=first["thread_id"])

    assert (first["status"], first["answer"], first["tools_called"]) == ("needs_clarification", FIELD_QUESTION, [])
    assert (second["status"], second["answer"], second["tools_called"]) == (
        "needs_clarification", PROBLEM_QUESTION, [],
    )
    assert second["thread_id"] == first["thread_id"]
    assert models["orchestrator"].calls == 0  # no agent ran while asking

    third = chat(client, "Leaf blast", thread_id=first["thread_id"])

    assert (third["status"], third["answer"]) == ("answered", "Wait: heavy rain is coming.")
    # The intake read the exchange so far, including AgriVibe's own question. After two questions
    # the third reply goes straight to the orchestrator, so the intake is not called again.
    assert reader.read_calls == [
        ["Farmer: Should I spray?"],
        ["Farmer: Should I spray?", f"AgriVibe: {FIELD_QUESTION}", "Farmer: Minneriya"],
    ]
    # The orchestrator saw the whole exchange too, so it does not ask again.
    sent = [m.text for m in models["orchestrator"].received[0][1:]]
    assert sent == ["Should I spray?", FIELD_QUESTION, "Minneriya", PROBLEM_QUESTION, "Leaf blast"]


def test_a_knowledge_question_is_never_held_up(client, vector_store):
    _, models, _ = use_ask_first(
        vector_store,
        intakes=[Intake(question_type="knowledge", problem="top dressing")],
        orchestrator=[AIMessage(content="About 2 to 3 weeks after sowing.")],
    )

    body = chat(client, "When is the first top dressing due?")

    assert body["status"] == "answered"
    assert models["orchestrator"].calls == 1


def test_a_saved_field_is_never_asked_for(client, vector_store):
    agent, _, _ = use_ask_first(
        vector_store,
        intakes=[Intake(question_type="field_state")],
        orchestrator=[AIMessage(content="Your field looks fine.")],
    )
    agent.store.put(("farmers", "farmer-001"), "farm", {"field_id": MINNERIYA})

    body = chat(client, "Is my field stressed?")

    assert body["status"] == "answered"


def test_a_saved_field_still_needs_the_problem(client, vector_store):
    agent, models, _ = use_ask_first(vector_store, intakes=[Intake(question_type="decision")])
    agent.store.put(("farmers", "farmer-001"), "farm", {"field_id": MINNERIYA})

    body = chat(client, "Should I spray?")

    assert (body["status"], body["answer"]) == ("needs_clarification", PROBLEM_QUESTION)
    assert models["orchestrator"].calls == 0


def test_another_farmers_saved_field_does_not_count(client, vector_store):
    agent, _, _ = use_ask_first(vector_store, intakes=[Intake(question_type="field_state")])
    agent.store.put(("farmers", "farmer-002"), "farm", {"field_id": MINNERIYA})

    body = chat(client, "Is my field stressed?", user_id="farmer-001")

    assert (body["status"], body["answer"]) == ("needs_clarification", FIELD_QUESTION)


def test_the_field_in_this_conversation_is_not_asked_for_again(client, vector_store):
    replies = dict(FIELD_STATE)
    replies["orchestrator"] = FIELD_STATE["orchestrator"] + [AIMessage(content="Spraying now is fine.")]
    use_ask_first(
        vector_store,
        intakes=[
            Intake(question_type="field_state", field="Minneriya"),
            Intake(question_type="decision", problem="leaf blast"),  # no field named this time
        ],
        **replies,
    )

    first = chat(client, "Is my Minneriya field stressed?")
    second = chat(client, "Should I spray for leaf blast?", thread_id=first["thread_id"])

    # save_requirements saved the field in the first turn, so the second needs no question.
    assert first["requirements"]["field_id"] == MINNERIYA
    assert second["status"] == "answered"


def test_never_more_than_two_questions_in_a_row(client, vector_store):
    _, models, reader = use_ask_first(
        vector_store,
        intakes=[Intake(question_type="decision"), Intake(question_type="decision"), Intake(question_type="decision")],
        orchestrator=[
            AIMessage(content="Do not spray until you know the pest or disease."),
            AIMessage(content="Hello."),
        ],
    )

    first = chat(client, "Should I spray?")
    second = chat(client, "I am not sure", thread_id=first["thread_id"])
    third = chat(client, "Just tell me", thread_id=first["thread_id"])

    assert [first["status"], second["status"], third["status"]] == [
        "needs_clarification", "needs_clarification", "answered",
    ]
    assert len(reader.read_calls) == 2  # the third message goes straight to the orchestrator
    assert models["orchestrator"].calls == 1
    # The orchestrator is told in code, not just in its prompt, not to ask a third question.
    assert STOP_ASKING in models["orchestrator"].received[0][0].text

    # The next request on the same thread starts afresh: it can be clarified, and the rule is gone.
    fourth = chat(client, "Should I fertilise?", thread_id=first["thread_id"])
    assert (fourth["status"], fourth["answer"]) == ("needs_clarification", FIELD_QUESTION)
    assert reader.read_calls[-1] == ["Farmer: Should I fertilise?"]


def test_a_new_request_after_an_answer_can_be_clarified_again(client, vector_store):
    _, _, reader = use_ask_first(
        vector_store,
        intakes=[
            Intake(question_type="decision"),
            Intake(question_type="decision", field="Minneriya", problem="leaf blast"),
            Intake(question_type="decision", field="Minneriya"),
        ],
        orchestrator=[AIMessage(content="Wait for the rain to pass.")],
    )

    first = chat(client, "Should I spray?")
    chat(client, "Minneriya, for leaf blast", thread_id=first["thread_id"])
    again = chat(client, "And should I fertilise?", thread_id=first["thread_id"])

    assert again["status"] == "needs_clarification"
    assert reader.read_calls[-1] == ["Farmer: And should I fertilise?"]  # a fresh request, not the old one


def test_phone_numbers_are_redacted_before_they_are_kept(client, vector_store):
    agent, _, reader = use_ask_first(vector_store, intakes=[Intake(question_type="decision")])

    body = chat(client, "Should I spray? Call me on 0771234567.")

    assert reader.read_calls[0] == ["Farmer: Should I spray? Call me on [REDACTED_PHONE]."]
    assert "0771234567" not in " ".join(human_texts(agent, body["thread_id"]))


def test_a_flagged_message_skips_the_intake(client, vector_store):
    async def flag_everything(text):
        return True

    _, models, reader = use_ask_first(
        vector_store,
        intakes=[],
        moderate=flag_everything,
        orchestrator=[AIMessage(content="I can only help with farming questions.")],
    )

    body = chat(client, "Should I spray?")

    # The orchestrator handles it (its moderation guardrail refuses it in the app); nothing was asked.
    assert reader.read_calls == []
    assert body["status"] == "answered"
    assert models["orchestrator"].calls == 1


def test_a_failing_moderation_check_does_not_break_the_chat(client, vector_store):
    # The class key gets 403 from OpenAI's Moderations endpoint. Like the orchestrator's guardrail,
    # the intake fails open: the message goes on, and the question is still asked.
    async def forbidden(text):
        raise PermissionError("Error code: 403 - Forbidden")

    _, _, reader = use_ask_first(vector_store, intakes=[Intake(question_type="decision")], moderate=forbidden)

    body = chat(client, "Should I spray?")

    assert (body["status"], body["answer"]) == ("needs_clarification", FIELD_QUESTION)
    assert len(reader.read_calls) == 1


def test_without_an_intake_every_message_is_answered(client, vector_store):
    use_orchestrator(vector_store, orchestrator=[AIMessage(content="Which field do you mean?")])

    body = chat(client, "Should I spray?")

    assert body["status"] == "answered"
