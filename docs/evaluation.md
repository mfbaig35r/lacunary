# Evaluation method

How `lacunary.evaluation` scores a reviewer, and what its figures can and cannot mean (VAL-01, VAL-02, VAL-03).

## What is scored

A labeled set has questions, each a planted issue or a clean control, and an answer key kept apart from what reviewers see. A reviewer's findings are matched to labels: a finding matches an issue when it is on the same question, uses the expected finding code or an allowed alternative, and cites every necessary source. Each finding matches at most one issue and each issue at most one finding. Equivalent findings (same code, same question) count once.

Anything that is not clearly right or wrong is set aside, never guessed: a flag on an issue's question with another code or thinner evidence is pending adjudication, a flag on an unlabeled question is missing a label, and a labeled question the reviewer never answered is an abstention. A control nobody answered is not a true negative; only explicitly cleared controls are counted as cleared.

## Figures

Catch rate (overall and by severity), precision, false discovery share, false positive rate (false positives over all labeled negatives, as the specification defines it), and false clearance rate, each as an exact pair. A zero denominator is reported as unavailable, not as zero. Abstentions, unjudged findings and cleared controls are reported beside them, with the ledger's own coverage for the run.

Every miss gets a cause read from the ledger, in this order: blocked, wrongly excluded, stale, unobserved, partial, or delivered but missed. That is the point of the exercise: a miss can be traced to what the reviewer never saw.

## What a scorecard records

The corpus and its revision, the sample (planted issues, controls, abstentions, cleared controls), the reviewer's configuration, the scoring revision (`score/1`) and the date. A scorecard is stale once any of model, prompt, adapter, schema, splitting, policy, planner or detector changes; `needs_rerun` names which.

## Keeping it apart from live review

Scorecards describe a labeled set and nothing else. Live reports never carry them; `attach_evaluation` adds one only with its set, sample sizes, scoring revision and date, labeled "Not a catch rate for this matter." The bundled set, `evaluation/corpus/portfolio-v1`, is small and built to exercise each miss cause; its figures say nothing about any real matter.
