"""The `lacunary` command (CFG-04).

Every command prints JSON to standard output, takes an explicit scope where it reads a stream,
exits 0 when it succeeded, 1 when what it checked failed and 2 on a usage error. Nothing is
written anywhere except a path given with `--out`. Commands that read a store never create one.

    lacunary doctor   [--store URL] [--config FILE] [--scope T/M/C]
    lacunary validate FILE                 # events (.jsonl) or configuration (.toml)
    lacunary replay   --store URL --scope T/M/C [--as-of N]
    lacunary report   --store URL --scope T/M/C [--as-of N] [--actor A] [--markdown]
                      [--out PATH]
    lacunary benchmark [--profile tiny|small|representative] [--scenario NAME ...]
                       [--repetitions N] [--baseline PATH] [--out PATH]
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sqlite3
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from lacunary.application import Ledger
from lacunary.application.ledger import Verification
from lacunary.application.report import build_report, render_markdown
from lacunary.domain import Rejected, Scope
from lacunary.sdk.config import ConfigError, load_config
from lacunary.stores import SqliteStore
from lacunary.stores.files import write_private
from lacunary.stores.sqlite import STORAGE_SCHEMA
from lacunary.versions import versions

OK, FAILED, USAGE = 0, 1, 2
SQLITE = "sqlite:///"
MIN_SQLITE = (3, 35, 0)
EXTRAS = {"contracts": "jsonschema", "pydantic-ai": "pydantic_ai"}


class UsageError(Exception):
    pass


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        run: Callable[[argparse.Namespace], tuple[dict[str, Any] | None, int]] = args.run
        result, status = run(args)
    except UsageError as exc:
        result, status = {"error": str(exc)}, USAGE
    if result is not None:
        print(json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False))
    return status


def doctor(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    checks: list[dict[str, str]] = []

    def check(name: str, status: str, detail: str) -> None:
        checks.append({"check": name, "status": status, "detail": detail})

    python = sys.version_info
    check(
        "python",
        "ok" if python >= (3, 11) else "fail",
        f"{python.major}.{python.minor}.{python.micro}",
    )
    found = tuple(int(p) for p in sqlite3.sqlite_version.split("."))
    check(
        "sqlite",
        "ok" if found >= MIN_SQLITE else "fail",
        f"{sqlite3.sqlite_version} (needs {'.'.join(map(str, MIN_SQLITE))} or later)",
    )
    for extra, module in EXTRAS.items():
        present = importlib.util.find_spec(module) is not None
        check(f"extra:{extra}", "ok" if present else "absent", module)
    try:
        settings = load_config(args.config)
        check("config", "ok", f"digest {settings.digest()} from {', '.join(settings.sources)}")
    except (ConfigError, OSError) as exc:
        check("config", "fail", str(exc))
        settings = None
    url = args.store or (settings.storage_url if settings else None)
    if url is not None:
        _doctor_store(url, args.scope, check)
    failed = any(c["status"] == "fail" for c in checks)
    return {"status": "failed" if failed else "ok", "checks": checks}, FAILED if failed else OK


def _doctor_store(url: str, scope: Scope | None, check: Callable[[str, str, str], None]) -> None:
    try:
        ledger = _open(url)
    except UsageError as exc:
        check("store", "fail", str(exc))
        return
    try:
        store = ledger.store
        assert isinstance(store, SqliteStore)
        schema = store.schema_version()
        check(
            "store",
            "ok" if schema == STORAGE_SCHEMA else "fail",
            f"schema {schema} (this release writes {STORAGE_SCHEMA}), "
            f"journal {store.journal_mode()}",
        )
        markers = Path(f"{_path(url)}.capture-markers.jsonl")
        pending = len(markers.read_text("utf-8").splitlines()) if markers.exists() else 0
        check(
            "host-markers",
            "warn" if pending else "ok",
            f"{pending} capture problems wait outside the ledger" if pending else "none pending",
        )
        if scope is not None:
            verification = ledger.verify(scope)
            check(
                "integrity",
                "ok" if verification.level == "local" else "fail",
                f"{verification.level} through {verification.position}"
                + ("; " + "; ".join(verification.problems) if verification.problems else ""),
            )
            if verification.level == "local":
                state = ledger.state(scope)
                runs, intents = len(state.open_runs), len(state.open_calls)
                check(
                    "runs",
                    "warn" if runs or intents else "ok",
                    f"{runs} runs without an end marker, {intents} unresolved call intents",
                )
    finally:
        ledger.close()


def validate(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    path = Path(args.file)
    if not path.exists():
        raise UsageError(f"no such file: {path}")
    if path.suffix == ".toml":
        try:
            settings = load_config(path, env={})
        except ConfigError as exc:
            return {"kind": "config", "valid": False, "problems": [str(exc)]}, FAILED
        return {
            "kind": "config",
            "valid": True,
            "resolved": settings.redacted(),
            "digest": settings.digest(),
        }, OK
    from lacunary.adapters.contract import validate_record
    from lacunary.adapters.interchange import loads

    problems: list[dict[str, Any]] = []
    count = 0
    for number, line in enumerate(path.read_text("utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        count += 1
        try:
            validate_record(loads(line))
        except ImportError as exc:  # the contracts extra is not installed
            raise UsageError(str(exc)) from None
        except Rejected as exc:
            problems.append({"line": number, "code": str(exc.code), "detail": exc.detail})
        except ValueError as exc:
            problems.append({"line": number, "code": "SCHEMA", "detail": f"not JSON: {exc}"})
    valid = not problems
    return {"kind": "events", "records": count, "valid": valid, "problems": problems}, (
        OK if valid else FAILED
    )


def replay(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    scope = _required_scope(args)
    ledger = _open(_required_store(args))
    try:
        verification = ledger.verify(scope)
        result: dict[str, Any] = {
            "scope": _scope_json(scope),
            "verification": {
                "level": verification.level,
                "position": verification.position,
                "problems": list(verification.problems),
            },
        }
        state = ledger.state(scope, as_of=_trusted(verification, args.as_of))
        result["state"] = {
            "head": state.head,
            "snapshot": state.snapshot,
            "activity": dict(state.activity),
            "current_answers": len(state.current),
            "open_runs": sorted(state.open_runs),
            "unresolved_intents": len(state.open_calls),
        }
        return result, OK if verification.level == "local" else FAILED
    finally:
        ledger.close()


def report(args: argparse.Namespace) -> tuple[dict[str, Any] | None, int]:
    scope = _required_scope(args)
    out = Path(args.out) if args.out else None
    if out is not None and out.exists() and not args.overwrite:
        raise UsageError(f"{out} exists; pass --overwrite to replace it")
    ledger = _open(_required_store(args))
    try:
        verification = ledger.verify(scope)
        as_of = _trusted(verification, args.as_of)
        built = build_report(
            ledger.state(scope, as_of=as_of),
            verification,
            policy=ledger.policy,
            generated_at=ledger.now(),
            as_of=as_of,
            actor=args.actor,
        )
        built["versions"] = versions()
    finally:
        ledger.close()
    status = OK if verification.level == "local" else FAILED
    text = render_markdown(built) if args.markdown else None
    if out is None:
        if text is not None:
            sys.stdout.write(text)
            return None, status
        return built, status
    write_private(out, text if text is not None else json.dumps(built, indent=2), replace=True)
    return {"written": str(out), "integrity": verification.level}, status


def benchmark(args: argparse.Namespace) -> tuple[dict[str, Any] | None, int]:
    from lacunary import bench

    out = Path(args.out) if args.out else None
    if out is not None and out.exists() and not args.overwrite:
        raise UsageError(f"{out} exists; pass --overwrite to replace it")
    profile = bench.PROFILES[args.profile]
    if args.repetitions is not None:
        profile = bench.with_repetitions(profile, args.repetitions)
    try:
        result = bench.run(profile, scenarios=args.scenario or bench.SCENARIOS)
    except ValueError as exc:
        raise UsageError(str(exc)) from None
    if args.baseline:
        baseline = json.loads(Path(args.baseline).read_text("utf-8"))
        result["compared_with"] = {
            "baseline": args.baseline,
            "findings": bench.compare(baseline, result),
        }
    if out is None:
        return result, OK
    write_private(out, json.dumps(result, indent=1), replace=True)
    return {"written": str(out), "wall_seconds": result["wall_seconds"]}, OK


def _trusted(verification: Verification, as_of: int | None) -> int | None:
    """Read no further than the last position that verified."""
    if verification.level == "local":
        return as_of
    return verification.position if as_of is None else min(as_of, verification.position)


def _open(url: str) -> Ledger:
    path = _path(url)
    if path == ":memory:":
        raise UsageError("an in-memory store has nothing to read; give a sqlite:///<path> store")
    if not Path(path).exists():
        raise UsageError(f"no store at {path}; commands that read a store never create one")
    return Ledger(SqliteStore(path))


def _path(url: str) -> str:
    if not url.startswith(SQLITE):
        raise UsageError(f"unsupported store {url!r}: the local profile reads sqlite:///<path>")
    return url[len(SQLITE) :] or ":memory:"


def _required_store(args: argparse.Namespace) -> str:
    if not args.store:
        raise UsageError("--store is required")
    return str(args.store)


def _required_scope(args: argparse.Namespace) -> Scope:
    if args.scope is None:
        raise UsageError("--scope tenant/matter/collection is required")
    return args.scope  # type: ignore[no-any-return]


def _scope(text: str) -> Scope:
    parts = text.split("/")
    if len(parts) != 3 or not all(parts):
        raise argparse.ArgumentTypeError("scope must be tenant/matter/collection")
    return Scope(*parts)


def _scope_json(scope: Scope) -> dict[str, str]:
    return {"tenant": scope.tenant, "matter": scope.matter, "collection": scope.collection}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lacunary", description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(required=True, metavar="command")

    def command(name: str, run: Callable[..., Any], help_text: str) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=help_text, description=help_text)
        sub.set_defaults(run=run)
        return sub

    def store_and_scope(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("--store", help="sqlite:///<path> of an existing store")
        sub.add_argument("--scope", type=_scope, help="tenant/matter/collection")

    sub = command("doctor", doctor, "check the runtime, configuration, store and a scope")
    store_and_scope(sub)
    sub.add_argument("--config", help="configuration file (TOML)")

    sub = command("validate", validate, "validate an events file or a configuration file")
    sub.add_argument("file")

    sub = command("replay", replay, "replay and verify a scope from its events")
    store_and_scope(sub)
    sub.add_argument("--as-of", type=int, help="replay through this sequence")

    sub = command("report", report, "build the coverage report for a scope")
    store_and_scope(sub)
    sub.add_argument("--as-of", type=int, help="historical view through this sequence")
    sub.add_argument("--actor", help="list only this actor's answers")
    sub.add_argument("--markdown", action="store_true", help="human-readable Markdown")
    sub.add_argument("--out", help="write here instead of standard output")
    sub.add_argument("--overwrite", action="store_true", help="replace an existing --out file")

    sub = command("benchmark", benchmark, "measure capture, commit, query and replay costs")
    sub.add_argument("--profile", choices=["tiny", "small", "representative"], default="small")
    sub.add_argument("--scenario", action="append", help="run only this scenario (repeatable)")
    sub.add_argument("--repetitions", type=int, help="measured repetitions, at least five")
    sub.add_argument("--baseline", help="earlier results to attribute regressions against")
    sub.add_argument("--out", help="write here instead of standard output")
    sub.add_argument("--overwrite", action="store_true", help="replace an existing --out file")
    return parser


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
