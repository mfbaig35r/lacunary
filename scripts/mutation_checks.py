"""T30 release check: the suite must fail when any of three central guarantees is broken.

Each mutation is applied to a scratch copy of the repository and the test suite runs against
that copy. A mutation the suite does not catch fails this check, and so does a mutation that no
longer applies to the source, so the check cannot silently go stale.

    uv run python scripts/mutation_checks.py
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = "src/lacunary/engine"

MUTATIONS: dict[str, list[tuple[str, str, str]]] = {
    "a duplicate earns extra credit": [
        (
            "src/lacunary/domain/metrics.py",
            "eligible = members.intersection(weights)",
            "eligible = [m for m in members if m in weights]",
        ),
        (
            f"{ENGINE}/queries.py",
            "analyzed = {ref for key in state.current for ref in state.questions[key].requires}",
            "analyzed = [ref for key in state.current for ref in state.questions[key].requires]",
        ),
    ],
    "a stale result stays current": [
        (
            f"{ENGINE}/transitions.py",
            "        if not codes:\n            continue\n        del state.current[key]\n",
            "        if not codes:\n            continue\n        continue\n",
        ),
    ],
    "an unreadable document disappears from scope": [
        (
            f"{ENGINE}/queries.py",
            "question_weights = {key: q.weight for key, q in state.questions.items()}",
            "question_weights = {k: q.weight for k, q in state.questions.items()"
            " if not q.blocked_by}",
        ),
    ],
}

IGNORE = shutil.ignore_patterns(".venv*", ".git", ".gate", "*_cache", ".hypothesis", "dist")


def run_mutation(name: str, edits: list[tuple[str, str, str]]) -> str | None:
    """Return a problem description, or None when the suite caught the mutation."""
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "repo"
        shutil.copytree(ROOT, copy, ignore=IGNORE)
        for relative, old, new in edits:
            path = copy / relative
            text = path.read_text(encoding="utf-8")
            if text.count(old) != 1:
                return f"no longer applies to {relative}; update this check"
            path.write_text(text.replace(old, new), encoding="utf-8")
        env = {
            **os.environ,
            "PYTHONPATH": str(copy / "src"),
            "LACUNARY_HYPOTHESIS_PROFILE": "mutation",
        }
        where = subprocess.run(
            [sys.executable, "-c", "import lacunary; print(lacunary.__file__)"],
            cwd=copy,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        if not where.startswith(str(copy)):
            return f"tests would import {where}, not the mutated copy"
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider"],
            cwd=copy,
            env=env,
            capture_output=True,
            text=True,
        )
        if result.returncode == 1:
            return None
        if result.returncode == 0:
            return "the suite passed with the mutation in place"
        return f"pytest exited {result.returncode}:\n{result.stdout[-2000:]}{result.stderr[-2000:]}"


def main() -> int:
    failed = False
    for name, edits in MUTATIONS.items():
        problem = run_mutation(name, edits)
        print(f"{'caught' if problem is None else 'MISSED'}: {name}")
        if problem is not None:
            print(f"  {problem}")
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
