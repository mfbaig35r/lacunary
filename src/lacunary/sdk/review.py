"""`configure` and the review handle: decorators that record what a host pipeline already does.

Decorated functions keep their signature, return value identity, exceptions and cancellation.
In observe mode a recording problem is counted and signaled, and the host carries on. In
controlled mode it raises `CaptureError`, and a call with no session fails before it runs.
"""

from __future__ import annotations

import functools
import inspect
import logging
import uuid
from collections.abc import Callable, Sequence
from contextvars import ContextVar
from dataclasses import replace
from datetime import datetime
from typing import Any, ParamSpec, TypeVar

from lacunary.application import Ledger
from lacunary.application.ledger import utc_now
from lacunary.domain import Rejected, Scope
from lacunary.sdk.session import Session, SessionContext
from lacunary.sdk.types import Assessment, Call, CaptureError, Handoff, Health, Mode
from lacunary.stores import SqliteStore

P = ParamSpec("P")
R = TypeVar("R")

log = logging.getLogger("lacunary")

SQLITE = "sqlite:///"


def configure(
    store: str = "sqlite:///review.db",
    *,
    mode: Mode | str = Mode.OBSERVE,
    on_health: Callable[[str, str], None] | None = None,
    ids: Callable[[str], str] | None = None,
    clock: Callable[[], datetime] = utc_now,
) -> Review:
    """Open an independent review handle. Nothing is patched globally."""
    if not store.startswith(SQLITE):
        raise ValueError(
            f"unsupported store {store!r}. The local profile supports sqlite:///<path> "
            "(sqlite:///:memory: for tests); shared stores arrive with the service profile."
        )
    path = store[len(SQLITE) :] or ":memory:"
    return Review(Ledger(SqliteStore(path), clock), Mode(mode), on_health, ids or _random_id)


class Review:
    def __init__(
        self,
        ledger: Ledger,
        mode: Mode,
        on_health: Callable[[str, str], None] | None,
        ids: Callable[[str], str],
    ) -> None:
        self.ledger = ledger
        self.mode = mode
        self.ids = ids
        self._on_health = on_health
        self._health = Health()
        self._current: ContextVar[Session | None] = ContextVar(
            f"lacunary.session.{id(self)}", default=None
        )

    @property
    def health(self) -> Health:
        return self._health

    def session(self, scope: Scope, actor: str, run_id: str | None = None) -> SessionContext:
        return SessionContext(self, lambda: Session(self, scope, actor, run_id or self.ids("run")))

    def current(self) -> Session | None:
        return self._current.get()

    def retrieve(
        self, *, refs: Callable[[Any], Sequence[str]]
    ) -> Callable[[Callable[P, R]], Callable[P, R]]:
        """Record the unit references a retrieval returned to its caller."""

        def observe(session: Session, call: Call) -> None:
            session.record_retrieval(list(refs(call.response)))

        return self._decorator(observe)

    def submit(
        self, *, receipt: Callable[[Call], Handoff | None], boundary: str = "model"
    ) -> Callable[[Callable[P, R]], Callable[P, R]]:
        """Record what an acknowledged request delivered. The receipt extractor sees the final
        request and response and returns the confirmed units, or None when it cannot tell."""

        def observe(session: Session, call: Call) -> None:
            handoff = receipt(call)
            if handoff is None:
                self._count(unknown_receipts=1)
                self._signal("unknown_receipt", f"no confirmed spans for call {call.call_id}")
                return
            session.record_delivery(handoff.full, handoff.partial, boundary)

        return self._decorator(observe)

    def analyze(
        self, *, result: Callable[[Any], Assessment | None]
    ) -> Callable[[Callable[P, R]], Callable[P, R]]:
        """Record the structured answer a function produced. None means it produced no answer."""

        def observe(session: Session, call: Call) -> None:
            assessment = result(call.response)
            if assessment is not None:
                session.record_assessment(
                    assessment.question, assessment.cites, assessment.disposition
                )

        return self._decorator(observe)

    def close(self) -> None:
        self.ledger.close()

    def _decorator(
        self, observe: Callable[[Session, Call], None]
    ) -> Callable[[Callable[P, R]], Callable[P, R]]:
        def decorate(fn: Callable[P, R]) -> Callable[P, R]:
            if inspect.iscoroutinefunction(fn):

                @functools.wraps(fn)
                async def async_wrapper(*args: P.args, **kwargs: P.kwargs) -> Any:
                    session = self._session_for(fn)
                    response = await fn(*args, **kwargs)
                    self._observe(observe, session, args, kwargs, response)
                    return response

                return async_wrapper  # type: ignore[return-value]

            @functools.wraps(fn)
            def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
                session = self._session_for(fn)
                response = fn(*args, **kwargs)
                self._observe(observe, session, args, kwargs, response)
                return response

            return wrapper

        return decorate

    def _session_for(self, fn: Callable[..., Any]) -> Session | None:
        session = self._current.get()
        if session is None:
            if self.mode is Mode.CONTROLLED:
                raise CaptureError("NO_SESSION", f"{fn.__qualname__} called outside a session")
            self._count(no_session=1)
            log.debug("lacunary: %s called outside a session; not recorded", fn.__qualname__)
        return session

    def _observe(
        self,
        observe: Callable[[Session, Call], None],
        session: Session | None,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
        response: Any,
    ) -> None:
        if session is None:
            return
        call = Call(call_id=self.ids("call"), args=args, kwargs=kwargs, response=response)
        try:
            observe(session, call)
        except Exception as exc:
            code = str(exc.code) if isinstance(exc, Rejected) else type(exc).__name__
            if isinstance(exc, Rejected):
                self._count(rejected=1)
            else:
                self._count(failed=1)
            self._signal(code, str(exc))
            if self.mode is Mode.CONTROLLED:
                raise CaptureError(code, str(exc)) from exc

    def _count(self, **deltas: int) -> None:
        h = self._health
        self._health = replace(h, **{k: getattr(h, k) + v for k, v in deltas.items()})

    def _signal(self, code: str, detail: str) -> None:
        h = self._health
        problem = f"{code}: {detail}"
        self._health = replace(h, last_problem=problem, problems=(*h.problems[-99:], problem))
        log.warning("lacunary capture problem: %s", problem)
        if self._on_health is not None:
            self._on_health(code, detail)


def _random_id(kind: str) -> str:
    return uuid.uuid4().hex
