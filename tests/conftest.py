"""Test-wide settings."""

from __future__ import annotations

import os

from hypothesis import Phase, settings

# The release mutation check only needs to know that a suite fails, not the minimal input,
# so it skips shrinking (scripts/mutation_checks.py sets this).
settings.register_profile("mutation", phases=[Phase.explicit, Phase.reuse, Phase.generate])
settings.load_profile(os.environ.get("LACUNARY_HYPOTHESIS_PROFILE", "default"))
