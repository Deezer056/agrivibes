import logging
from collections.abc import Awaitable, Callable
from uuid import uuid4

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from agrivibe.agents.orchestrator.memory import FarmerContext
from agrivibe.core.guardrails import PHONE, start_recording
from agrivibe.core.tracing import Observability, run_config
from agrivibe.models.chat import ChatResponse
from agrivibe.service.answering import current_turn
from agrivibe.service.intake import MAX_QUESTIONS, QUESTIONS, IntakeReader, missing_details

logger = logging.getLogger(__name__)


def tools_called(messages: list[BaseMessage]) -> list[str]:
    """Lists the tools the orchestrator called, in order.

    Args:
        messages: The orchestrator's messages for one turn.

    Returns:
        The tool names. A specialist's own tool calls are not here: they stay inside
        the specialist's run.
    """
    return [call["name"] for message in messages if isinstance(message, AIMessage) for call in message.tool_calls]


class ChatService:
    """Runs the farmer's messages through the orchestrator."""

    def __init__(
        self,
        orchestrator,
        tracer: BaseCallbackHandler | None = None,
        observability: Observability | None = None,
        tags: list[str] | None = None,
        intake: IntakeReader | None = None,
        moderate: Callable[[str], Awaitable[bool]] | None = None,
    ):
        """Initializes the service.

        Args:
            orchestrator: The agent built by `build_orchestrator`.
            tracer: A callback handler to trace with, or None. Tests pass a recording one.
            observability: Langfuse, one trace per turn with a known id (Lesson 3). Takes precedence over `tracer`.
            tags: Tags for every trace, for example ["guardrails:on"].
            intake: Case 5. Reads each message before the orchestrator, so a missing detail is asked
                for before any specialist runs. None turns asking first off.
            moderate: The moderation check, if on. A flagged message skips the intake, so the
                orchestrator's input guardrail refuses it as before.
        """
        self.orchestrator = orchestrator
        self.tracer = tracer
        self.observability = observability
        self.tags = tags or []
        self.intake = intake
        self.moderate = moderate

    async def chat(self, message: str, user_id: str, thread_id: str | None = None) -> ChatResponse:
        """Sends one message to the orchestrator and returns its reply.

        Args:
            message: What the farmer wrote.
            user_id: Who wrote it. Keys the farmer's long-term memory.
            thread_id: The conversation to continue. A new one is started when empty.

        Returns:
            The reply, the tools the orchestrator called for it, and the saved requirements
            and findings. With status "needs_clarification", the answer is one short question
            and no specialist ran.
        """
        thread_id = thread_id or str(uuid4())
        trace_id, tracer = None, self.tracer
        if self.observability is not None:
            trace_id, tracer = self.observability.new_trace()
        events = start_recording()  # guardrails and tool errors append here during the run
        config = run_config("chat", thread_id, tracer, user_id, self.tags)
        clarifying = {}  # an empty clarifying ends any clarification: the orchestrator now has what it needs
        if self.intake is not None:
            question, clarifying = await self.ask_first(message, user_id, config)
            if question is not None:
                state = (await self.orchestrator.aget_state(config)).values
                return ChatResponse(
                    message=message,
                    user_id=user_id,
                    thread_id=thread_id,
                    status="needs_clarification",
                    answer=question,
                    tools_called=[],
                    requirements=state.get("requirements"),
                    findings={},
                    trace_id=trace_id,
                    guardrails=[],
                )
        result = await self.orchestrator.ainvoke(
            # The empty findings clear the last question's evidence (see merge_findings).
            {"messages": [{"role": "user", "content": message}], "findings": {}, "clarifying": clarifying},
            config,
            context=FarmerContext(user_id=user_id),
        )
        if self.observability is not None and trace_id is not None:
            self.observability.record_events(trace_id, events)
        return ChatResponse(
            message=message,
            user_id=user_id,
            thread_id=thread_id,
            answer=result["messages"][-1].text,
            tools_called=tools_called(current_turn(result["messages"])),
            requirements=result.get("requirements"),
            findings=result.get("findings") or {},
            trace_id=trace_id,
            guardrails=sorted({name for name, _ in events}),
        )

    async def ask_first(self, message: str, user_id: str, config: dict) -> tuple[str | None, dict]:
        """Case 5: the one short question to ask before any specialist runs, or None to go ahead.

        The intake model reads the request so far; the rules in service/intake.py decide. A question
        is written into the conversation, so the orchestrator later sees the whole exchange and does
        not ask again. At most MAX_QUESTIONS in a row: after that, AgriVibe answers with what it has.

        Returns:
            The question (None to go ahead), and the clarifying state to run the orchestrator with:
            empty, or marked exhausted when the questions ran out, so it must not ask a third.
        """
        if self.moderate is not None:
            try:
                flagged = await self.moderate(message)
            except Exception as error:  # noqa: BLE001 - fail open, like the orchestrator's InputModeration
                logger.warning("moderation failed before the intake, message let through: %s", error)
                flagged = False
            if flagged:
                return None, {}  # the orchestrator's moderation guardrail refuses it, as without Case 5
        # The phone guardrail only redacts the newest message, so redact here too: these lines are
        # kept in the conversation and sent to the intake model.
        message = PHONE.sub("[REDACTED_PHONE]", message)
        state = (await self.orchestrator.aget_state(config)).values
        pending = state.get("clarifying") or {}
        if pending.get("exhausted"):
            pending = {}  # that request was answered; this message starts a new one
        asked = pending.get("asked", 0)
        conversation = [*pending.get("conversation", []), f"Farmer: {message}"]
        if asked >= MAX_QUESTIONS:
            return None, {"asked": asked, "exhausted": True}
        intake = await self.intake.read(conversation, config)
        missing = missing_details(intake, field_known=await self.field_known(state, user_id))
        if not missing:
            return None, {}
        question = QUESTIONS[missing[0]]
        await self.orchestrator.aupdate_state(
            config,
            {
                "messages": [HumanMessage(message), AIMessage(question)],
                "clarifying": {"asked": asked + 1, "conversation": [*conversation, f"AgriVibe: {question}"]},
            },
            as_node="model",  # as if the orchestrator had asked: the next message starts a normal turn
        )
        return question, {}

    async def field_known(self, state: dict, user_id: str) -> bool:
        """True when the field is known without asking: in this conversation, or saved for the farmer (Case 4)."""
        if (state.get("requirements") or {}).get("field_id"):
            return True
        store = self.orchestrator.store
        saved = await store.aget(("farmers", user_id), "farm") if store is not None else None
        return bool(saved and saved.value.get("field_id"))
