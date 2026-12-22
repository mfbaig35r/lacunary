"""Offline evaluation against labeled synthetic sets. Results stay separate from live review."""

from lacunary.evaluation.scoring import (
    CLEAR,
    SCORING_REVISION,
    AnswerKey,
    Finding,
    Label,
    Miss,
    MissCause,
    Scorecard,
    Severity,
    Unjudged,
    diagnose,
    load_answer_key,
    render_markdown,
    score,
    to_json,
)

__all__ = [
    "CLEAR",
    "SCORING_REVISION",
    "AnswerKey",
    "Finding",
    "Label",
    "Miss",
    "MissCause",
    "Scorecard",
    "Severity",
    "Unjudged",
    "diagnose",
    "load_answer_key",
    "render_markdown",
    "score",
    "to_json",
]
