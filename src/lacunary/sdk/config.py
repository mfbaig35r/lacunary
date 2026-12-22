"""Configuration (CFG-02).

Precedence, lowest to highest: built-in defaults, the config file, `LACUNARY_<SECTION>__<KEY>`
environment variables, explicit constructor arguments, and permitted run overrides. Host limits
come only from host code (`host=`) or the file's `[host]` section, never from the environment,
arguments or run overrides, and every layer is checked against them as it is applied. Unknown
sections and fields, malformed durations, negative limits and unsupported combinations are
refused, and so is any attempt to set identity (owner, principal, actor, role) from
configuration: identity comes from host code.

    [storage]
    url = "sqlite:///review.db"

    [capture]
    mode = "observe"            # or "controlled"
    boundary = "model"
    raw_content = false         # must stay false: content is never stored
    max_batch_items = 256

    [planner]
    mode = "suggest"            # "off" or "suggest"; execution arrives with gate D
    exploration_basis_points = 0
    max_steps = 30

    [engine]
    backend = "python"

    [plugins]
    trusted = []                # names of installed plugins allowed to load
    timeout = "5s"

    [host]                      # upper bounds for everything above
    max_batch_items = 1000
    max_steps = 100
"""

from __future__ import annotations

import hashlib
import os
import re
import tomllib
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

from lacunary.domain.codec import canonical

IDENTITY_FIELDS = {"owner", "principal", "actor", "role", "user", "identity"}
_DURATION = re.compile(r"^(\d+(?:\.\d+)?)(ms|s|m)$")


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Config:
    storage_url: str = "sqlite:///review.db"
    capture_mode: str = "observe"
    capture_boundary: str = "model"
    raw_content: bool = False
    max_batch_items: int = 256
    planner_mode: str = "suggest"
    exploration_basis_points: int = 0
    max_steps: int = 30
    engine_backend: str = "python"
    trusted_plugins: tuple[str, ...] = ()
    plugin_timeout: float = 5.0
    host_max_batch_items: int = 1000
    host_max_steps: int = 100
    sources: tuple[str, ...] = field(default=("defaults",), compare=False)

    def redacted(self) -> dict[str, Any]:
        """The resolved configuration without anything that locates or identifies data."""
        values = asdict(self)
        values.pop("sources")
        url = values.pop("storage_url")
        values["storage"] = "sqlite-memory" if url.endswith(":memory:") else "sqlite-file"
        return values

    def digest(self) -> str:
        return hashlib.sha256(canonical(self.redacted())).hexdigest()


# (section, key) -> (Config field, parser)
_FIELDS: dict[tuple[str, str], tuple[str, str]] = {
    ("storage", "url"): ("storage_url", "str"),
    ("capture", "mode"): ("capture_mode", "str"),
    ("capture", "boundary"): ("capture_boundary", "str"),
    ("capture", "raw_content"): ("raw_content", "bool"),
    ("capture", "max_batch_items"): ("max_batch_items", "count"),
    ("planner", "mode"): ("planner_mode", "str"),
    ("planner", "exploration_basis_points"): ("exploration_basis_points", "count"),
    ("planner", "max_steps"): ("max_steps", "count"),
    ("engine", "backend"): ("engine_backend", "str"),
    ("plugins", "trusted"): ("trusted_plugins", "names"),
    ("plugins", "timeout"): ("plugin_timeout", "duration"),
    ("host", "max_batch_items"): ("host_max_batch_items", "count"),
    ("host", "max_steps"): ("host_max_steps", "count"),
}
_BY_FIELD = {name: (section, key, kind) for (section, key), (name, kind) in _FIELDS.items()}
RUN_OVERRIDABLE = {"capture_mode", "max_batch_items", "max_steps", "planner_mode"}
HOST_LIMITS = {"host_max_batch_items", "host_max_steps"}


def load_config(
    path: str | Path | None = None,
    *,
    env: Mapping[str, str] | None = None,
    arguments: Mapping[str, Any] | None = None,
    run_overrides: Mapping[str, Any] | None = None,
    host: Mapping[str, int] | None = None,
) -> Config:
    """Resolve configuration. `host` sets limits from host code, for example
    `{"host_max_steps": 50}`; the stricter of it and the file's `[host]` section applies."""
    config, sources = Config(), ["defaults"]
    if host:
        unknown = set(host) - HOST_LIMITS
        if unknown:
            raise ConfigError(f"host: unknown limit {', '.join(sorted(unknown))}")
        config = _apply(config, host, "host")
        sources.append("host")
    values: dict[str, Any] = {}
    if path is not None:
        with open(path, "rb") as handle:
            values = _flatten(tomllib.load(handle))
        for limit in HOST_LIMITS & set(values):  # a file may tighten host limits, never loosen
            limit_value = min(_parse(limit, values.pop(limit), str(path)), getattr(config, limit))
            config = replace(config, **{limit: limit_value})
    config = _within_limits(config)
    if path is not None:
        config = _layer(config, values, str(path))
        sources.append(f"file:{path}")
    found = _from_env(os.environ if env is None else env)
    if found:
        config = _layer(config, _settable(found, "environment"), "environment")
        sources.append("environment")
    if arguments:
        config = _layer(config, _settable(_named(arguments, "arguments"), "arguments"), "arguments")
        sources.append("arguments")
    if run_overrides:
        refused = set(run_overrides) - RUN_OVERRIDABLE
        if refused:
            raise ConfigError(f"run overrides may not set {', '.join(sorted(refused))}")
        config = _layer(config, _named(run_overrides, "run overrides"), "run overrides")
        sources.append("run overrides")
    return replace(config, sources=tuple(sources))


def _within_limits(config: Config) -> Config:
    """Bring built-in defaults within host limits. Anything a later layer sets is checked, not
    clamped: a setting above a limit is an error, never silently lowered."""
    return replace(
        config,
        max_batch_items=min(config.max_batch_items, config.host_max_batch_items),
        max_steps=min(config.max_steps, config.host_max_steps),
    )


def _layer(config: Config, values: Mapping[str, Any], origin: str) -> Config:
    applied = _apply(config, values, origin)
    try:
        _check(applied)
    except ConfigError as exc:
        raise ConfigError(f"{origin}: {exc}") from None
    return applied


def _settable(values: Mapping[str, Any], origin: str) -> Mapping[str, Any]:
    raised = HOST_LIMITS & set(values)
    if raised:
        raise ConfigError(f"{origin} may not set host limits ({', '.join(sorted(raised))})")
    return values


def _flatten(data: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for section, values in data.items():
        if not isinstance(values, Mapping):
            raise ConfigError(f"[{section}] must be a table")
        for key, value in values.items():
            if key in IDENTITY_FIELDS:
                raise ConfigError(f"{section}.{key}: identity comes from host code, not config")
            entry = _FIELDS.get((section, key))
            if entry is None:
                raise ConfigError(f"unknown setting {section}.{key}")
            out[entry[0]] = value
    return out


def _from_env(env: Mapping[str, str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, value in env.items():
        if not name.startswith("LACUNARY_") or "__" not in name:
            continue  # only LACUNARY_<SECTION>__<KEY> names are configuration
        section, _, key = name.removeprefix("LACUNARY_").lower().partition("__")
        if key in IDENTITY_FIELDS or section in IDENTITY_FIELDS:
            raise ConfigError(f"{name}: identity comes from host code, not the environment")
        entry = _FIELDS.get((section, key))
        if entry is None:
            raise ConfigError(f"unknown setting {name}")
        out[entry[0]] = value
    return out


def _named(values: Mapping[str, Any], origin: str) -> dict[str, Any]:
    for name in values:
        if name in IDENTITY_FIELDS:
            raise ConfigError(f"{origin}: {name} is identity and comes from host code")
        if name not in _BY_FIELD:
            raise ConfigError(f"{origin}: unknown setting {name}")
    return dict(values)


def _apply(config: Config, values: Mapping[str, Any], origin: str) -> Config:
    parsed = {name: _parse(name, value, origin) for name, value in values.items()}
    return replace(config, **parsed)


def _parse(name: str, value: Any, origin: str) -> Any:
    section, key, kind = _BY_FIELD[name]
    where = f"{origin}: {section}.{key}"
    if kind == "str":
        if not isinstance(value, str) or not value:
            raise ConfigError(f"{where} must be a non-empty string")
        return value
    if kind == "bool":
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.lower() in ("true", "false"):
            return value.lower() == "true"
        raise ConfigError(f"{where} must be true or false")
    if kind == "count":
        if isinstance(value, int) and not isinstance(value, bool):
            number = value
        elif isinstance(value, str) and re.fullmatch(r"-?\d+", value.strip()):
            number = int(value)
        else:
            raise ConfigError(f"{where} must be a whole number")
        if number < 0:
            raise ConfigError(f"{where} must not be negative")
        return number
    if kind == "names":
        names = value.split(",") if isinstance(value, str) else value
        if not isinstance(names, list | tuple) or not all(isinstance(n, str) for n in names):
            raise ConfigError(f"{where} must be a list of names")
        return tuple(n.strip() for n in names if n.strip())
    if kind == "duration":
        match = _DURATION.match(str(value).strip())
        if match is None:
            raise ConfigError(f'{where} must be a duration such as "500ms", "5s" or "2m"')
        amount, unit = float(match.group(1)), match.group(2)
        return amount / 1000 if unit == "ms" else amount * 60 if unit == "m" else amount
    raise AssertionError(kind)


def _check(config: Config) -> None:
    if config.capture_mode not in ("observe", "controlled"):
        raise ConfigError(f"capture.mode {config.capture_mode!r} is not observe or controlled")
    if config.raw_content:
        raise ConfigError("capture.raw_content = true is not supported: content is never stored")
    if config.capture_boundary != "model":
        raise ConfigError("capture.boundary: only the model boundary is supported before gate C")
    if config.planner_mode not in ("off", "suggest"):
        raise ConfigError(
            f"planner.mode {config.planner_mode!r} is not supported; execution arrives with gate D"
        )
    if config.exploration_basis_points and config.planner_mode != "suggest":
        raise ConfigError("planner.exploration_basis_points needs planner.mode = suggest")
    if config.exploration_basis_points > 10_000:
        raise ConfigError("planner.exploration_basis_points cannot exceed 10000")
    if config.engine_backend != "python":
        raise ConfigError(f"engine.backend {config.engine_backend!r}: only python is available")
    if not config.storage_url.startswith("sqlite:///"):
        raise ConfigError("storage.url must be sqlite:///<path> in the local profile")
    if config.max_batch_items < 1 or config.max_steps < 1:
        raise ConfigError("capture.max_batch_items and planner.max_steps must be at least 1")
    if config.max_batch_items > config.host_max_batch_items:
        raise ConfigError(
            f"capture.max_batch_items {config.max_batch_items} exceeds the host limit "
            f"{config.host_max_batch_items}"
        )
    if config.max_steps > config.host_max_steps:
        raise ConfigError(
            f"planner.max_steps {config.max_steps} exceeds the host limit {config.host_max_steps}"
        )
