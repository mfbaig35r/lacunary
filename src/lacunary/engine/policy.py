"""Policy values the engine applies. A stream is replayed under the policy it was written with."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Policy:
    revision: str = "policy/1"
    boundary: str = "model"
    """The one boundary at which delivery counts. Per-boundary coverage arrives with gate B."""
    max_batch: int = 10_000
    """Largest batch apply_batch accepts, so every call has a bounded cost (ARC-02)."""
    max_impact: int = 100_000
    """Most answers one change may reopen by traversal; beyond it, every answer reopens (DEP-03)."""


DEFAULT_POLICY = Policy()
