"""Every independently versioned part of Lacunary, in one place (BLD-03).

Each part changes on its own schedule. Readers check the parts they depend on and refuse
combinations they do not support: stores refuse newer storage schemas, checkpoints refuse other
engines and policies, replay stops at event families it does not understand.
"""

from __future__ import annotations

from functools import cache
from importlib.metadata import PackageNotFoundError, version
from typing import Any


@cache
def _versions() -> tuple[tuple[str, Any], ...]:
    return tuple(_collect().items())


def versions() -> dict[str, Any]:
    """Computed once per process; the parts cannot change while it runs."""
    return dict(_versions())


def _collect() -> dict[str, Any]:
    from lacunary.application.report import METRICS_REVISION, REPORT_VERSION
    from lacunary.domain.codec import INTERCHANGE_VERSION
    from lacunary.engine.checkpoint import ENGINE, FORMAT
    from lacunary.engine.policy import DEFAULT_POLICY
    from lacunary.evaluation.scoring import SCORING_REVISION
    from lacunary.stores.records import CURRENT_PROFILE, FAMILY_VERSIONS
    from lacunary.stores.sqlite import STORAGE_SCHEMA

    try:
        sdk = version("lacunary")
    except PackageNotFoundError:  # running from a source tree without an installed distribution
        sdk = "unknown"
    return {
        "sdk": sdk,
        "event_families": {k: f"{major}.{minor}" for k, (major, minor) in FAMILY_VERSIONS.items()},
        "fact_contract": "fact/1",
        "interchange": INTERCHANGE_VERSION,
        "storage_schema": STORAGE_SCHEMA,
        "integrity_profile": CURRENT_PROFILE,
        "checkpoint": f"{FORMAT} ({ENGINE})",
        "policy": DEFAULT_POLICY.revision,
        "report": REPORT_VERSION,
        "metrics": METRICS_REVISION,
        "scoring": SCORING_REVISION,
    }
