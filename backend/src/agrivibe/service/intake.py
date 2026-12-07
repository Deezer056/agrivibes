"""Case 5, Ask First: what each kind of question needs before any specialist runs.

A model reads the farmer's messages into an `Intake` (Part B). The rules below are plain code:
what each question type needs, which question to ask, and when to stop asking.
"""

from typing import Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, Field

QuestionType = Literal["decision", "field_state", "knowledge", "other"]

NEEDS: dict[str, tuple[str, ...]] = {
    "decision": ("field", "problem"),  
    "field_state": ("field",),  
    "knowledge": (),  
    "other": (),  
}

QUESTIONS = {
    "field": "Which field is this about?",
    "problem": "What problem are you seeing, for example a pest or a disease?",
}

MAX_QUESTIONS = 2  


class Intake(BaseModel):
    """What the intake model read from the farmer's messages. The field descriptions are its instructions."""

    question_type: QuestionType = Field(
        description=(
            "decision: whether or when to do something on their field, such as spray, fertilise, irrigate "
            "or harvest. field_state: how their field is doing now, such as stress, greenness or rain on it. "
            "knowledge: a general fact, rate, timing, rule or policy that does not need one particular field. "
            "other: anything else, such as a greeting, thanks, or telling facts about their farm."
        )
    )
    field: str | None = Field(
        default=None,
        description=(
            "The field the farmer named: a place such as Minneriya, or a field ID such as SL-PADDY-MINNERIYA. "
            "None if they did not name one ('my field' is not a name)."
        ),
    )
    problem: str | None = Field(
        default=None,
        description=(
            "What the decision is about, in a few words: a pest, disease or symptom (leaf blast, yellow leaves), "
            "or the specific work or input (fertiliser, urea, fungicide, insecticide, irrigation, harvest). "
            "None when that is not clear, as in a bare 'Should I spray?', which does not say against what."
        ),
    )


def missing_details(intake: Intake, field_known: bool) -> list[str]:
    """The details this question still needs, in the order to ask for them.

    Args:
        intake: What the model read from the farmer's messages.
        field_known: True when the field is already known without asking: saved in long-term
            memory (Case 4) or in this conversation's requirements.
    """
    have = {"field": field_known or bool(intake.field), "problem": bool(intake.problem)}
    return [need for need in NEEDS[intake.question_type] if not have[need]]

READER_PROMPT = (
    "You read a farmer's messages to a paddy advisory assistant in Sri Lanka and fill in the form. "
    "The conversation may be a question followed by the farmer's answers to short questions: "
    "read it as one request. Use only what the farmer wrote. Never guess a field or a problem."
)


class IntakeReader:
    """Reads the conversation so far into an Intake, with one structured-output model call."""

    def __init__(self, model: BaseChatModel):
        # with_structured_output sends Intake's field descriptions to the model as its form to fill in.
        self.model = model.with_structured_output(Intake)

    async def read(self, conversation: list[str], config: RunnableConfig | None = None) -> Intake:
        """Reads what the farmer asked and answered so far.

        Args:
            conversation: One line per message, such as "Farmer: Should I spray?" and
                "AgriVibe: Which field is this about?". Our questions are included so the
                model knows "Minneriya" answers "Which field?".
            config: The turn's run config, so the call is traced with the rest of the turn.
        """
        messages = [SystemMessage(READER_PROMPT), HumanMessage("\n".join(conversation))]
        return await self.model.ainvoke(messages, config)