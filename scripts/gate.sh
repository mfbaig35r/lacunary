#!/usr/bin/env bash
# The local release gate, run from a clean worktree of a committed ref. Uncommitted changes are not
# checked, by design, so each log describes exactly one commit.
#
# Usage: scripts/gate.sh [ref]        default: HEAD
# Logs:  .gate/<short-sha>/<step>.log  one file per step; summary.txt lists outcomes;
#        benchmark.json holds the tiny-profile measurements
# Exit:  0 when every step passes, 1 otherwise.

set -u

ref="${1:-HEAD}"
root="$(git rev-parse --show-toplevel)"
sha="$(git -C "$root" rev-parse --short "$ref")"
work="$(mktemp -d)/lacunary-$sha"
logdir="$root/.gate/$sha"
mkdir -p "$logdir"
: > "$logdir/summary.txt"

git -C "$root" worktree add --detach "$work" "$ref" >/dev/null 2>&1 || {
  echo "cannot create a worktree for $ref"; exit 1;
}
cleanup() { git -C "$root" worktree remove --force "$work" >/dev/null 2>&1 || true; }
trap cleanup EXIT
cd "$work" || exit 1

status=0

run() {  # run <name> <command...>
  local name="$1"; shift
  printf '%-14s' "$name"
  if "$@" >"$logdir/$name.log" 2>&1; then
    echo ok; echo "$name ok" >>"$logdir/summary.txt"
  else
    echo FAIL; echo "$name FAIL" >>"$logdir/summary.txt"; status=1
  fi
}

echo "gate for $sha ($(git log -1 --format=%s "$ref"))"
run lock         uv lock --check
run sync         uv sync --frozen
run lint         uv run --frozen ruff check .
run format       uv run --frozen ruff format --check .
run types        uv run --frozen mypy
run imports      uv run --frozen lint-imports
run tests-3.11   uv run --frozen pytest
run tests-3.15   env UV_PROJECT_ENVIRONMENT=.venv-3.15 uv run --frozen --python 3.15 pytest
run reference    uv run --frozen python checks/verify.py
run clean-wheel  scripts/clean_install.sh
run mutations    uv run --frozen python scripts/mutation_checks.py
# Raw measurements and their method are kept with the build (T31). The tiny profile shows that
# every scenario runs and how this commit's phases compare; it is not a performance baseline.
run benchmark    uv run --frozen lacunary benchmark --profile tiny --overwrite \
  --out "$logdir/benchmark.json"

echo "logs in $logdir"
exit $status
