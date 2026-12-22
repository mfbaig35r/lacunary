"""Pydantic AI adapter (DEC-04): record what an agent retrieved, what reached the model and what it
answered, using Pydantic AI's capability hooks. Install with `pip install "lacunary[pydantic-ai]"`.

    from lacunary.adapters.pydantic_ai import LacunaryCapability

    agent = Agent(model, capabilities=[LacunaryCapability(review, texts=export_texts, ...)])

Delivery is checked against the request as actually sent: the hook runs after every other
capability has changed the request, and receives the model's response, which is the
acknowledgment. A unit counts as fully delivered only if its exact text appears in that request;
if only its opening appears, it counts as partial. Units the adapter cannot see the text of are
not guessed at. If the model provider may rewrite input where the adapter cannot see it, pass
`provider_rewrites_input=True`: deliveries are then recorded as unverified claims, the narrower
evidence that is actually available.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from lacunary.sdk import Assessment, Review, Session

try:
    from pydantic_ai.capabilities import AbstractCapability
    from pydantic_ai.messages import ModelResponse
except ImportError as exc:  # pragma: no cover - exercised by the install-guidance test
    raise ImportError(
        'The Pydantic AI adapter needs the "pydantic-ai" extra: pip install "lacunary[pydantic-ai]"'
    ) from exc

PREFIX = 64  # characters of a unit's opening that signal a partial, truncated delivery


class LacunaryCapability(AbstractCapability[Any]):
    def __init__(
        self,
        review: Review,
        *,
        texts: Callable[[Session], Mapping[str, str]],
        retrieval_tools: Mapping[str, Callable[[Any], Sequence[str]]] | None = None,
        answer: Callable[[Any], Assessment | None] | None = None,
        provider_rewrites_input: bool = False,
        model: str | None = None,
    ) -> None:
        """`texts` returns, for the current session, the canonical text of each unit the request
        might carry (for example, the units retrieved so far). `retrieval_tools` maps tool names
        to selectors of the unit refs their results returned. `answer` turns the agent's output
        into an Assessment, or None."""
        super().__init__()
        self.review = review
        self.texts = texts
        self.retrieval_tools = dict(retrieval_tools or {})
        self.answer = answer
        self.provider_rewrites_input = provider_rewrites_input
        self.model = model

    async def after_model_request(
        self, ctx: Any, *, request_context: Any, response: ModelResponse
    ) -> ModelResponse:
        session = self.review.current()
        if session is not None:
            self._record(session, lambda: self._delivery(session, request_context))
        return response

    async def after_tool_execute(
        self, ctx: Any, *, call: Any, tool_def: Any, args: Any, result: Any
    ) -> Any:
        session = self.review.current()
        select = self.retrieval_tools.get(tool_def.name)
        if session is not None and select is not None:
            self._record(session, lambda: session.record_retrieval(list(select(result))))
        return result

    async def after_run(self, ctx: Any, *, result: Any) -> Any:
        session = self.review.current()
        if session is not None and self.answer is not None:
            found = self.answer(result.output)
            if found is not None:
                self._record(
                    session, lambda: session.record(session.answer(found, model=self.model))
                )
        return result

    def _delivery(self, session: Session, request_context: Any) -> None:
        sent = request_text(request_context.messages)
        full, partial = [], []
        for ref, text in self.texts(session).items():
            if text and carried(text, sent):
                full.append(ref)
            elif text and carried(text[:PREFIX], sent):
                partial.append(ref)
        if full or partial:
            session.record_delivery(full, partial, verified=not self.provider_rewrites_input)

    def _record(self, session: Session, action: Callable[[], object]) -> None:
        """Never let recording break the agent run in observe mode."""
        try:
            action()
        except Exception as exc:
            self.review._problem(exc)
            if self.review.mode == "controlled":
                raise


def request_text(messages: Sequence[Any]) -> str:
    """All text the request carries: instructions and every string part of every message."""
    pieces: list[str] = []
    for message in messages:
        instructions = getattr(message, "instructions", None)
        if isinstance(instructions, str):
            pieces.append(instructions)
        for part in getattr(message, "parts", ()):
            serialized = getattr(part, "model_response_str", None)
            content = getattr(part, "content", None)
            if callable(serialized):  # tool results reach the model in serialized form
                pieces.append(serialized())
            elif isinstance(content, str):
                pieces.append(content)
            elif isinstance(content, Sequence):
                pieces += [c for c in content if isinstance(c, str)]
    return "\n".join(pieces)


def carried(text: str, sent: str) -> bool:
    """True if `text` appears in `sent` verbatim, or as it reads inside a JSON string."""
    return text in sent or json.dumps(text, ensure_ascii=False)[1:-1] in sent
