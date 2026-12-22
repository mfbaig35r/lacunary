"""Configuration precedence and limits, the command line, and import hygiene (CFG-02, CFG-03,
CFG-04)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

import lacunary as ly
from lacunary.cli import main
from lacunary.domain import RunStarted
from lacunary.domain.codec import encode_fact
from tests.support import EVENTS, decode
from tests.test_sdk import S1, SCOPE

SCOPE_ARG = "demo/synthetic/portfolio"


def write(path: Path, text: str) -> Path:
    path.write_text(text, "utf-8")
    return path


def test_precedence_defaults_file_environment_arguments_run(tmp_path: Path) -> None:
    file = write(
        tmp_path / "c.toml", "[capture]\nmax_batch_items = 100\n[planner]\nmax_steps = 20\n"
    )
    env = {"LACUNARY_CAPTURE__MAX_BATCH_ITEMS": "50", "LACUNARY_PLANNER__MAX_STEPS": "15"}
    config = ly.load_config(
        file,
        env=env,
        arguments={"max_steps": 10},
        run_overrides={"max_batch_items": 5},
    )
    assert (config.max_batch_items, config.max_steps) == (5, 10)
    assert config.sources == (
        "defaults",
        f"file:{file}",
        "environment",
        "arguments",
        "run overrides",
    )
    assert ly.load_config(env={}).max_batch_items == 256


@pytest.mark.parametrize(
    ("text", "env", "message"),
    [
        ("[capture]\nmode = 'yolo'\n", {}, "not observe or controlled"),
        ("[capture]\nmax_rows = 3\n", {}, "unknown setting capture.max_rows"),
        ("[surprise]\nx = 1\n", {}, "unknown setting surprise.x"),
        ("[capture]\nmax_batch_items = -1\n", {}, "must not be negative"),
        ("[capture]\nmax_batch_items = 2.5\n", {}, "whole number"),
        ("[plugins]\ntimeout = '5 parsecs'\n", {}, "must be a duration"),
        ("[capture]\nraw_content = true\n", {}, "content is never stored"),
        ("[planner]\nmode = 'execute'\n", {}, "execution arrives with gate D"),
        ("[storage]\nowner = 'mallory'\n", {}, "identity comes from host code"),
        ("", {"LACUNARY_SESSION__ACTOR": "mallory"}, "identity comes from host code"),
        ("", {"LACUNARY_CAPTURE__NOPE": "1"}, "unknown setting LACUNARY_CAPTURE__NOPE"),
        ("[capture]\nmax_batch_items = 5000\n", {}, "exceeds the host limit"),
    ],
)
def test_bad_configuration_is_refused(
    tmp_path: Path, text: str, env: dict[str, str], message: str
) -> None:
    with pytest.raises(ly.ConfigError, match=message):
        ly.load_config(write(tmp_path / "c.toml", text), env=env)


def test_host_limits_bound_every_later_layer(tmp_path: Path) -> None:
    host = {"host_max_steps": 20}
    loose = write(tmp_path / "loose.toml", "[host]\nmax_steps = 500\n")
    assert ly.load_config(loose, env={}, host=host).host_max_steps == 20  # files only tighten
    with pytest.raises(ly.ConfigError, match="environment may not set host limits"):
        ly.load_config(env={"LACUNARY_HOST__MAX_STEPS": "999"}, host=host)
    with pytest.raises(ly.ConfigError, match=r"arguments: planner\.max_steps 25 exceeds"):
        ly.load_config(env={}, arguments={"max_steps": 25}, host=host)
    with pytest.raises(ly.ConfigError, match="run overrides may not set host_max_steps"):
        ly.load_config(env={}, run_overrides={"host_max_steps": 999}, host=host)
    with pytest.raises(ly.ConfigError, match="arguments: owner is identity"):
        ly.load_config(env={}, arguments={"owner": "mallory"})


def test_configure_records_a_redacted_digest_per_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret_path = tmp_path / "matter-for-a-named-client" / "review.db"
    secret_path.parent.mkdir()
    monkeypatch.setenv("LACUNARY_STORAGE__URL", f"sqlite:///{secret_path}")
    monkeypatch.setenv("LACUNARY_CAPTURE__MAX_BATCH_ITEMS", "64")
    review = ly.configure()
    assert review.settings.max_batch_items == 64 and review.max_items == 64
    assert "matter-for-a-named-client" not in json.dumps(review.settings.redacted())
    with review.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
    [started] = [f for f in review.ledger.facts(SCOPE) if isinstance(f, RunStarted)]
    assert started.config_digest == review.config_digest
    assert ly.configure(f"sqlite:///{secret_path}", max_items=8).max_items == 8  # args win
    review.close()


def test_importing_does_no_work() -> None:
    probe = (
        "import sys, socket, sqlite3\n"
        "opened = []\n"
        "socket.socket.connect = lambda self, *a: opened.append(a)\n"
        "real = sqlite3.connect\n"
        "sqlite3.connect = lambda *a, **k: opened.append(a) or real(*a, **k)\n"
        "import lacunary, lacunary.cli, lacunary.sdk\n"
        "heavy = [m for m in ('pydantic_ai', 'jsonschema', 'opentelemetry', 'numpy')"
        " if m in sys.modules]\n"
        "print(opened, heavy)\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True, check=True
    ).stdout
    assert out.strip() == "[] []"


def run_cli(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, Any]:
    status = main(list(argv))
    out = capsys.readouterr().out
    try:
        return status, json.loads(out)
    except json.JSONDecodeError:
        return status, out


@pytest.fixture
def store(tmp_path: Path) -> str:
    url = f"sqlite:///{tmp_path / 'review.db'}"
    review = ly.configure(url)
    with review.session(SCOPE, actor="a") as run:
        run.publish(S1, "S1")
        run.record_delivery(["U1"])
        run.record_assessment("K1", ["U1"])
    review.close()
    return url


def test_doctor_checks_the_store_and_scope(store: str, capsys: pytest.CaptureFixture[str]) -> None:
    status, out = run_cli(capsys, "doctor", "--store", store, "--scope", SCOPE_ARG)
    assert status == 0 and out["status"] == "ok"
    assert {c["check"] for c in out["checks"]} >= {
        "python",
        "sqlite",
        "config",
        "store",
        "integrity",
    }


def test_commands_fail_loudly_and_never_create_stores(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = f"sqlite:///{tmp_path / 'nope.db'}"
    status, out = run_cli(capsys, "replay", "--store", missing, "--scope", SCOPE_ARG)
    assert status == 2 and "never create one" in out["error"]
    assert not (tmp_path / "nope.db").exists()
    status, out = run_cli(capsys, "doctor", "--store", missing)
    assert status == 1 and out["status"] == "failed"
    status, out = run_cli(capsys, "replay", "--store", missing)
    assert status == 2 and "--scope" in out["error"]
    with pytest.raises(SystemExit) as usage:
        main(["replay", "--scope", "not-a-scope"])
    assert usage.value.code == 2


def test_replay_reports_and_fails_on_tampering(
    store: str, capsys: pytest.CaptureFixture[str]
) -> None:
    status, out = run_cli(capsys, "replay", "--store", store, "--scope", SCOPE_ARG)
    assert status == 0 and out["verification"]["level"] == "local"
    assert out["state"]["current_answers"] == 1 and out["state"]["open_runs"] == []
    import sqlite3

    with sqlite3.connect(store.removeprefix("sqlite:///")) as raw:
        raw.execute("DROP TRIGGER events_are_append_only_update")  # acting as an operator
        raw.execute("UPDATE events SET body = replace(body, 'U1', 'U2') WHERE seq = 3")
    status, out = run_cli(capsys, "replay", "--store", store, "--scope", SCOPE_ARG)
    assert status == 1 and out["verification"]["level"] == "failed"
    assert out["state"]["head"] == out["verification"]["position"] == 2  # read only what verified
    status, out = run_cli(capsys, "report", "--store", store, "--scope", SCOPE_ARG)
    assert status == 1 and out["integrity"]["level"] == "failed"


def test_report_to_stdout_or_an_explicit_path(
    store: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    status, out = run_cli(capsys, "report", "--store", store, "--scope", SCOPE_ARG)
    assert status == 0 and out["integrity"]["level"] == "local" and "versions" in out
    status, text = run_cli(capsys, "report", "--store", store, "--scope", SCOPE_ARG, "--markdown")
    assert status == 0 and text.startswith("#")
    target = tmp_path / "report.md"
    args = ["report", "--store", store, "--scope", SCOPE_ARG, "--markdown", "--out", str(target)]
    status, out = run_cli(capsys, *args)
    assert status == 0 and out["written"] == str(target) and target.read_text().startswith("#")
    status, out = run_cli(capsys, *args)
    assert status == 2 and "--overwrite" in out["error"]


def test_validate_events_and_configuration(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    good = [json.dumps(encode_fact(decode(e))) for e in EVENTS]
    events = write(tmp_path / "events.jsonl", "\n".join(good) + "\n")
    status, out = run_cli(capsys, "validate", str(events))
    assert status == 0 and out["records"] == len(EVENTS)
    bad = write(tmp_path / "bad.jsonl", good[0] + "\n" + good[1].replace('"seq": 2', '"seq": 2.0'))
    status, out = run_cli(capsys, "validate", str(bad))
    assert status == 1 and [p["line"] for p in out["problems"]] == [2]
    status, out = run_cli(
        capsys, "validate", str(write(tmp_path / "c.toml", "[capture]\nmode = 'controlled'\n"))
    )
    assert status == 0 and out["resolved"]["capture_mode"] == "controlled"
    status, out = run_cli(capsys, "validate", str(write(tmp_path / "x.toml", "[x]\ny = 1\n")))
    assert status == 1 and not out["valid"]


def test_the_console_script_is_installed() -> None:
    out = subprocess.run(
        [Path(sys.executable).parent / "lacunary", "validate", "/no/such/file"],
        capture_output=True,
        text=True,
    )
    assert out.returncode == 2 and "no such file" in json.loads(out.stdout)["error"]


def test_signing_keys_can_come_from_the_host() -> None:
    keys = {"context": b"k" * 32, "cursor": b"c" * 32}
    review = ly.configure("sqlite:///:memory:", secrets=keys.__getitem__)
    other = ly.configure("sqlite:///:memory:", secrets=keys.__getitem__)
    with review.session(SCOPE, actor="a") as run:
        token = run.token()
    with other.attach(token) as attached:  # a different store, the same host key
        assert attached.actor == "a"
    weak = ly.configure("sqlite:///:memory:", secrets=lambda name: b"short")
    with (
        pytest.raises(ValueError, match="shorter than 32 bytes"),
        weak.session(SCOPE, actor="a") as run,
    ):
        run.token()
    for handle in (review, other, weak):
        handle.close()
