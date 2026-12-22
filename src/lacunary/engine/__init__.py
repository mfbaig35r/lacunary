"""The coverage engine: pure transitions and read-only queries over a scope's state.

No network, SQL, clocks or implicit randomness. A native engine must satisfy the same contract.
"""

from lacunary.engine.queries import (
    explain,
    inventory,
    latest_delivery,
    next_action,
    objective_coverage,
    rank,
    status,
    summarize,
)
from lacunary.engine.state import ReviewState
from lacunary.engine.transitions import Applied, apply_batch

__all__ = [
    "Applied",
    "ReviewState",
    "apply_batch",
    "explain",
    "inventory",
    "latest_delivery",
    "next_action",
    "objective_coverage",
    "rank",
    "status",
    "summarize",
]
