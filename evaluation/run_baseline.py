"""Run the baseline evaluation: static RAG against coverage-guided review on the synthetic set.

    python -m evaluation.run_baseline [--out results.json] [--date YYYY-MM-DD]

Prints a Markdown comparison. With --out, also writes the JSON scorecards to that path.
"""

from __future__ import annotations

import argparse
import datetime
import json
import sys
from pathlib import Path

from evaluation.harness import CORPUS, CoverageGuided, StaticRag, evaluate, load_matter
from lacunary.evaluation import load_answer_key, render_markdown, to_json


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus", default="portfolio-v1")
    parser.add_argument("--out", type=Path, help="write JSON scorecards to this path")
    parser.add_argument("--date", default=datetime.date.today().isoformat())
    args = parser.parse_args(argv)

    matter = load_matter(CORPUS / args.corpus / "matter.json")
    key = load_answer_key(CORPUS / args.corpus / "answer_key.json")
    cards = [
        evaluate(reviewer, matter, key, args.date) for reviewer in (StaticRag(), CoverageGuided())
    ]
    print(render_markdown(cards))
    if args.out:
        args.out.write_text(json.dumps([to_json(c) for c in cards], indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
