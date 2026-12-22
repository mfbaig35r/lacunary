"""Files Lacunary writes outside a store are readable and writable by their owner only (GOV-02).
Identifiers and access patterns are sensitive even though no document text is stored."""

from __future__ import annotations

import os
from pathlib import Path


def write_private(path: Path, text: str, *, replace: bool = False) -> None:
    """Write `text` to `path` with mode 0600. Refuses an existing file unless `replace`; a
    replaced file is restricted to its owner too."""
    flags = os.O_CREAT | os.O_WRONLY | os.O_TRUNC | (0 if replace else os.O_EXCL)
    fd = os.open(path, flags, 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
