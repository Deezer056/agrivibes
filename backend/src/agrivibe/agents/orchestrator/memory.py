"""Central memory: what the orchestrator and the specialists share, and for how long.

- Context (`FarmerContext`): who is asking. The app passes it with every run. Agents read it
  and never change it.
- State (`AgriVibeState`): one conversation, saved per thread_id by the checkpointer.
  `messages` belong to the orchestrator alone. `requirements` and `findings` are the shared
  workflow state: specialist tools read the requirements and write their findings.
- Store: what outlives a conversation. Each farmer's field, crop, variety and sowing date,
  under ("farmers", user_id), item "farm".
"""

from dataclasses import dataclass
from datetime import date
from typing import Annotated, Any, NotRequired, TypedDict

from langchain.agents import AgentState
from langchain.agents.middleware import ModelRequest, dynamic_prompt


@dataclass
class FarmerContext:
    """Who is asking. Passed with every run."""

    user_id: str


class Requirements(TypedDict):
    """What the orchestrator gathered from the farmer before calling a specialist."""

    field_id: str
    crop: str
    problem: str
    timeframe: str


class Finding(TypedDict):
    """One specialist's report: a summary to read, and the data it is based on."""

    summary: str
    data: dict[str, Any]  


def merge_findings(current: dict[str, Finding], update: dict[str, Finding]) -> dict[str, Finding]:
    """Combines the findings that specialists write.

    Specialists called in parallel finish in the same step, each under its own key, so
    their updates are merged instead of one replacing the other. An empty update clears
    the findings: the service sends one with every new message, so the evidence gathered
    for one question never leaks into the next.
    """
    if not update:
        return {}
    return current | update


class Clarifying(TypedDict, total=False):
    """Case 5: a request AgriVibe is still clarifying before any specialist runs. Empty when there is none."""

    asked: int  # questions asked in a row so far
    conversation: list[str]  # "Farmer: ..." and "AgriVibe: ..." lines, for the intake reader
    exhausted: bool  # True for the one turn after the last allowed question: the orchestrator must not ask again

STOP_ASKING = (
    "\n\nYou have already asked the farmer two questions in a row about this request. Do not ask "
    "another: give safe, general guidance with what you know, and say as a statement which detail "
    "would make it specific."
)


class AgriVibeState(AgentState):
    """The orchestrator's state: its messages, plus the shared workflow state."""

    requirements: NotRequired[Requirements]
    findings: Annotated[dict[str, Finding], merge_findings]
    clarifying: NotRequired[Clarifying]


@dynamic_prompt
async def remember_the_farm(request: ModelRequest[FarmerContext]) -> str:
    """Adds what we know about this farmer, from the long-term store, to the orchestrator's prompt.

    This runs before every model call, so a new conversation (even after a restart) already
    knows the farmer's field, variety and sowing date. Only this farmer's facts are read.

    It is async because the store is Postgres in production: `aget` does not block the
    event loop, and AsyncPostgresStore refuses a sync `get` from inside it.
    """
    # Today's date, so "sown on 10 October" becomes a full date and "when is it due?" can be counted.
    prompt = (request.system_prompt or "") + f"\n\nToday is {date.today().isoformat()}."
    # Case 5: after the second question in a row, a rule in code, not just in the prompt above.
    if (request.state.get("clarifying") or {}).get("exhausted"):
        prompt += STOP_ASKING
    store = request.runtime.store
    # Without a store (the orchestrator was built without one) there is nothing to remember.
    saved = await store.aget(("farmers", request.runtime.context.user_id), "farm") if store else None
    if saved is None or not saved.value.get("field_id"):
        return prompt
    farm = saved.value
    crop = f" ({farm['crop']})" if farm.get("crop") else ""
    extras = [
        f"{label}: {farm[key]}" for key, label in (("variety", "variety"), ("sowing_date", "sown on")) if farm.get(key)
    ]
    facts = f" Other saved facts: {'; '.join(extras)}." if extras else ""
    return (
        prompt
        + f"\n\nThis farmer's saved field is {farm['field_id']}{crop}.{facts}"
        " Use these when the farmer does not say otherwise; do not ask for them again."
    )
