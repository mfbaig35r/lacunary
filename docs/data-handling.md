# Data handling

What Lacunary keeps, where it keeps it, and what the host must protect (GOV-02). This describes the local profile: one SQLite file per store, used by one owner.

## What is stored

Lacunary never stores document text, prompts or model output. It stores facts about them, and those facts are still sensitive. A list of document IDs, question keys and who looked at what, and when, can reveal a matter's shape, its parties and the direction of a review. Treat every store, export and log as confidential to the matter.

| Where | What | Notes |
| --- | --- | --- |
| Store file (`review.db`, plus `-wal` and `-shm` while open) | Scopes (tenant, matter, collection), unit and document IDs, revisions, byte offsets, SHA-256 digests of canonical text, question keys, weights, actors, roles, run IDs, model and prompt revision names, host-sanitized parameter references, timestamps, and bounded free-text reasons (exclusions, degradations, adjudications) | Append-only. Rejection reasons name the field and rule, never the value. |
| Store file, `store_meta` | The owner, and signing keys for cursors and context tokens when no `secrets` provider is configured | Anyone who can read the file can forge cursors and tokens for it. |
| Store file, `checkpoints` | Snapshots of derived state, rebuilt from the events on demand | |
| `<store>.capture-markers.jsonl` | Capture problems the ledger could not record: scope, call ID, error class, time | Written only when the store is unavailable; moved into the ledger by `reconcile_host_markers`. |
| Export packages | The event log and manifest blobs for one scope, with digests | Written only to a directory you name, which must be empty. |
| `lacunary report --out` | A report, which lists question keys, unit IDs and actors | Written only to a path you name. |
| Logs (`lacunary` logger) | Capture warnings, which can include IDs | Silent unless the host adds a handler. |
| Telemetry metrics | Counts tagged with the capture mode | Never IDs or content. |
| Telemetry diagnostics | Problem codes and details, which can include IDs | A separate channel, so the host can route it differently. |

Free-text reasons are part of the audit record and are kept as long as the store. Do not put document content, personal data beyond actor names, or secrets in them. The local profile keeps no other optional review detail. A profile that does must keep it apart from the ledger, under the same controls, with a stated purpose and lifetime.

## What Lacunary does

- Store files are created with mode 0600, and an existing store any other user can read or write is refused unless the host opens it with `SqliteStore(path, allow_shared=True)`. SQLite creates the `-wal` and `-shm` files with the store's permissions.
- Host markers, export files and `--out` files are written with mode 0600; export and blob directories with mode 0700.
- Importing Lacunary opens no files or connections. Commands that read a store never create one.
- Each run records a digest of the redacted configuration: no paths, no identities.
- Writes use `synchronous=FULL` with write-ahead logging where the filesystem supports it.

## What the host must do

**Encryption.** A SQLite file is not encrypted. Put stores, exports and backups on encrypted storage: an encrypted volume or full-disk encryption at minimum. Lacunary does not support SQLCipher or application-level encryption in this release.

**Keys.** Pass `secrets=` to `lacunary.configure` to supply signing keys from your own secret manager, at least 32 bytes per name (`"cursor"`, `"context"`). Without it, keys are generated once and kept in the store, which suits a single-user local file only. Changing a key invalidates every outstanding cursor and context token, which is the intended way to revoke them.

**File access.** Keep the store's directory private to the account that runs the review. Do not pass `allow_shared=True` unless something else, such as an access-controlled volume, restricts who can read the file. Anyone who can write the file can rewrite history: local integrity checking detects accidental corruption, not deliberate rewriting.

**Logs and telemetry.** Route the `lacunary` logger and telemetry diagnostics only to destinations cleared for matter data, or drop them. Metrics may go to ordinary monitoring.

**Backups.** Copying the file while a writer is active can capture an inconsistent pair of database and write-ahead log. Use SQLite's online backup (`sqlite3 review.db ".backup '/secure/path/review.db'"`) or an export package (`lacunary.application.packages.export_package`). Encrypt backups and give them the same access controls as the store.

**Recovery.** After restoring a store:

1. Run `lacunary doctor --store sqlite:///<path> --scope <tenant/matter/collection>` and `lacunary replay` for each scope. Both exit non-zero if the chain or the stored projection fails to verify, and read no further than the last position that verified.
2. Call `Review.reconcile_host_markers()` to move any capture problems recorded outside the ledger into it.
3. Resolve controlled calls that have no recorded outcome with `Session.reconcile`, and treat runs without an end marker as incomplete. Reports flag both.

An export package can be verified and replayed without the original store (`read_package`, `replay_package`).

**Deletion.** A stream is append-only and cannot be partly deleted. To remove a matter, delete its store file, its `-wal` and `-shm` files, its host-marker file, its exports, its reports and its backups.
