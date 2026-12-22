# 0023. Report contents, abstentions and evaluation labels

- Status: Provisional, awaiting owner review
- Effective: 0.0.1 (this change)
- Requirements: UI-01, VAL-03, GOV-02

## Decision

Reports now state denominator health (healthy, qualified with reasons, or none), exclusions (documents, inapplicable questions, references before any inventory, unmapped byte ranges, and whether material outside the view is withheld), issue counts, the ordering basis, call counts as the cost measure the ledger can establish, and other runs without an end marker. An actor filter narrows the answer listings only: coverage always counts every actor, and the basis says which actor's answers are listed.

Live reports never carry evaluation figures. `attach_evaluation` adds a scorecard only if it names its labeled benchmark set, revision, sample sizes, scoring revision and date, and labels it "Not a catch rate for this matter."

Scorecards record abstentions (labeled questions with no finding) and explicitly cleared controls apart from everything else. A control nobody answered is not a true negative. The false positive rate keeps the specification's definition, false positives over all labeled negatives, so the scoring revision stays `score/1`; the new counts sit beside it. `needs_rerun` names which of model, prompt, adapter, schema, splitting, policy, planner and detector changed since a scorecard was produced; a setting recorded on only one side counts as changed.

Files written outside a store (exports, `--out` reports) are created with mode 0600 like the store and host markers. `docs/data-handling.md` sets out what is stored where and what the host must protect.

## Consequences

Spend is not in the ledger. Hosts that need cost in the report must add it from their own billing.

## Tests

`tests/test_report_contents.py::test_report_names_every_required_part`, `tests/test_report_contents.py::test_abstentions_are_not_true_negatives`, `tests/test_report_contents.py::test_evaluations_appear_only_with_their_label`, `tests/test_report_contents.py::test_files_written_outside_the_store_are_private`
