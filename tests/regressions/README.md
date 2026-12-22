# Regression cases

Every `*.json` here replays on each test run (`tests/test_regressions.py`) and must keep producing its recorded `expected` outcome, which comes from the unmodified reference checker.

When a property test finds a disagreement, it writes the minimized input to `pending/` and prints it in the failure message, so the case survives a gate run in a throwaway worktree. To keep it: fix the defect, give the file a descriptive name and a `note`, and move it up into this directory.

Each file records the `case`, the `input_version` of its events, the `events` themselves and the `expected` outcome: `["ok", projections]` or `["rejected", code]`.
