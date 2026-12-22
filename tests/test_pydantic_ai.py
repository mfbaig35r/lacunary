"""The Pydantic AI adapter against a real agent with an offline function model (DEC-04)."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from pydantic_ai import Agent
from pydantic_ai.capabilities import Hooks
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart, UserPromptPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

import lacunary as ly
from lacunary.adapters.pydantic_ai import LacunaryCapability
from tests.test_sdk import S1, SCOPE, counter_ids

TEXTS = {
    "U1": (
        'Neither party may assign this Agreement without the "prior written consent" of the other.'
    ),
    "U2": "A change of control of the Customer requires notice within thirty days. " * 3,
    "U3a": "Amendment 1 adjusts fees. All other terms remain unchanged.",
}


def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    if len(messages) == 1:
        return ModelResponse(parts=[ToolCallPart("search", {"query": "assignment"})])
    return ModelResponse(parts=[TextPart("K1: consent required")])


def agent(capability: Any, *extra: Any) -> Agent[None, str]:
    built: Agent[None, str] = Agent(FunctionModel(model), capabilities=[*extra, capability])

    @built.tool_plain
    def search(query: str) -> list[dict[str, str]]:
        """Returns U1 whole and U2 cut short, as a host's packer might."""
        return [{"ref": "U1", "text": TEXTS["U1"]}, {"ref": "U2", "text": TEXTS["U2"][:80]}]

    return built


@pytest.fixture
def review() -> Iterator[ly.Review]:
    handle = ly.configure("sqlite:///:memory:", ids=counter_ids())
    yield handle
    handle.close()


def _capability(review: ly.Review, **kwargs: Any) -> LacunaryCapability:
    return LacunaryCapability(
        review,
        texts=lambda session: TEXTS,
        retrieval_tools={"search": lambda rows: [r["ref"] for r in rows]},
        answer=lambda output: ly.Assessment("K1", ["U1"], conclusion=output),
        model="function-model",
        **kwargs,
    )


def _run(review: ly.Review, built: Agent[None, str]) -> str:
    async def go() -> str:
        async with review.session(SCOPE, actor="agent") as run:
            await run.publish(S1, "S1")
            result = await built.run("Is consent needed to assign?")
            return result.output

    return asyncio.run(go())


def test_agent_run_records_retrieval_delivery_and_answer(review: ly.Review) -> None:
    assert _run(review, agent(_capability(review))) == "K1: consent required"
    state = review.ledger.state(SCOPE)
    assert state.retrieved == {"U1", "U2"}
    assert "U1" in state.delivered  # quoted text survived JSON escaping
    assert "U2" in state.partially_delivered and "U2" not in state.delivered
    record = state.assessments[state.current["K1"]]
    assert (record.model, record.conclusion, record.actor) == (
        "function-model",
        "K1: consent required",
        "agent",
    )


def test_delivery_is_checked_after_other_capabilities_change_the_request(
    review: ly.Review,
) -> None:
    async def strip_tool_results(ctx: Any, request_context: Any) -> Any:
        for message in request_context.messages:
            message.parts = [p for p in message.parts if isinstance(p, UserPromptPart)]
        return request_context

    rewriter = Hooks(before_model_request=strip_tool_results)
    _run(review, agent(_capability(review), rewriter))
    state = review.ledger.state(SCOPE)
    assert state.retrieved == {"U1", "U2"}  # the tool did return them
    assert state.delivered == set()  # but the model never saw them
    assert "K1" not in state.current  # so the answer cannot be credited
    assert review.health.rejected == 1


def test_an_input_rewriting_provider_yields_only_claims(review: ly.Review) -> None:
    _run(review, agent(_capability(review, provider_rewrites_input=True)))
    state = review.ledger.state(SCOPE)
    assert state.delivered == set() and "U1" in state.claimed


def test_the_agent_works_unchanged_outside_a_session(review: ly.Review) -> None:
    result = asyncio.run(agent(_capability(review)).run("Is consent needed?"))
    assert result.output == "K1: consent required"
    assert review.ledger.state(SCOPE).head == 0
