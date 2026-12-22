# 0008. Status meanings and stop reasons

- Status: Provisional, awaiting owner review
- Effective: 0.0.1 (1f33b0e)
- Requirements: GAP-01, GAP-03, PUR-04

## Decision

Primary status follows the spec's precedence. Where the spec is silent: `partial` means at least one required unit has a full delivery and there is no current answer; `untouched` means none has. Blocked work never appears as actionable. `next_action` stops with `ONLY_BLOCKED_WORK`, `NO_OPEN_QUESTIONS` or `NO_SNAPSHOT`, never with a reason that reads as completion or sign-off.

## Tests

`tests/test_worked_case.py::test_x03_delivery_credits_only_the_evidenced_question`, `tests/test_worked_case.py::test_t09_report_mentions_the_scan_at_full_delivery`
