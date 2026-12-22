"""Telemetry for capture health (OPS-02): low-cardinality metrics apart from diagnostics, and
optional trace correlation. Content capture is off: nothing here ever carries document text,
prompts or model output. Traces are sampled and may be incomplete; they correlate events but
never stand in for the ledger."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any


class ConsoleTelemetry:
    """Metrics and diagnostics to the `lacunary.telemetry` logger, on separate channels."""

    def __init__(self, logger: logging.Logger | None = None) -> None:
        self.log = logger or logging.getLogger("lacunary.telemetry")

    def metric(self, name: str, value: float, attributes: Mapping[str, str]) -> None:
        self.log.info("metric %s=%s %s", name, value, dict(sorted(attributes.items())))

    def diagnostic(self, event: str, detail: Mapping[str, Any]) -> None:
        self.log.debug("diagnostic %s %s", event, dict(detail))


def current_trace() -> tuple[str | None, str | None]:
    """The active OpenTelemetry trace and span IDs, if OpenTelemetry is installed and a span is
    recording; otherwise (None, None). Never required."""
    try:
        from opentelemetry import trace  # type: ignore[import-not-found, unused-ignore]
    except ImportError:
        return None, None
    context = trace.get_current_span().get_span_context()
    if not context.is_valid:
        return None, None
    return f"{context.trace_id:032x}", f"{context.span_id:016x}"
