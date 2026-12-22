"""A content-addressed blob store on disk: one file per blob, named by its SHA-256."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterator
from pathlib import Path


class DirectoryBlobStore:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)

    def put(self, data: bytes) -> str:
        hexdigest = hashlib.sha256(data).hexdigest()
        path = self.root / f"{hexdigest}.json"
        if not path.exists():
            fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
        return f"sha256:{hexdigest}"

    def get(self, digest: str) -> bytes | None:
        path = self.root / f"{digest.removeprefix('sha256:')}.json"
        if not path.exists():
            return None
        data = path.read_bytes()
        if "sha256:" + hashlib.sha256(data).hexdigest() != digest:
            return None  # damaged: treat as missing rather than trust it
        return data

    def digests(self) -> Iterator[str]:
        return iter(sorted(f"sha256:{p.stem}" for p in self.root.glob("*.json")))
