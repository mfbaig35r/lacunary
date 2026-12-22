"""Lacunary: review coverage for document-review agents.

    import lacunary as ly
    review = ly.configure(store="sqlite:///review.db")

Importing the package opens nothing, downloads nothing and patches nothing.
"""

from lacunary.application import Receipt
from lacunary.domain import (
    UNBOUND,
    Document,
    ErrorCode,
    Manifest,
    ParseState,
    Question,
    Rejected,
    Scope,
    Span,
    Unit,
)
from lacunary.domain.codec import decode_manifest
from lacunary.sdk import (
    Assessment,
    AsyncSession,
    Call,
    CaptureError,
    Config,
    ConfigError,
    ConsoleTelemetry,
    ContextError,
    Handoff,
    Health,
    Mode,
    Review,
    Session,
    attr,
    configure,
    key,
    load_config,
)
from lacunary.versions import versions

__version__ = "0.0.1"

__all__ = [
    "UNBOUND",
    "Assessment",
    "AsyncSession",
    "Call",
    "CaptureError",
    "Config",
    "ConfigError",
    "ConsoleTelemetry",
    "ContextError",
    "Document",
    "ErrorCode",
    "Handoff",
    "Health",
    "Manifest",
    "Mode",
    "ParseState",
    "Question",
    "Receipt",
    "Rejected",
    "Review",
    "Scope",
    "Session",
    "Span",
    "Unit",
    "attr",
    "configure",
    "decode_manifest",
    "key",
    "load_config",
    "versions",
]
