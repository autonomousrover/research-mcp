# Client ownership and resource lifecycle

Each stdio wire has one client. The server never takes a singleton lock across
independent clients. EOF closes the SDK transport, cancels the idle-eviction task,
closes the pinned catalog descriptor and removes the lifecycle receipt. The CLI
also closes resources on failed eager startup and unwinding. SIGTERM/process death
releases OS resources; `cleanup` removes receipts for confirmed dead PIDs.

Codex may share a connection across equivalent conversations and retain it for
the host lifetime after conversations unsubscribe. Different MCP configurations
can create independent retained connections. A process with live protocol pipes
is not an orphan. The SDK duplicates stdin/stdout; fd 0 may be `/dev/null` while
the actual wire is still connected. Closing a conversation or changing a global
registration does not prove that an existing connection was disconnected.

Lazy startup pins an open file descriptor, not a filename to reopen later. A
five-minute idle timer discards the parsed object graph. Reloads retain the same
source bytes, hash and citations even if the catalog path has been atomically
replaced. In-place changes are rejected. Physical pages can take time to be
reclaimed by the allocator/OS after objects are released. Full-resource responses
still transfer the whole dataset and temporarily require substantial memory.

Keep the standard-library JSON core for now. Removing the duplicate CLI/server
load, streaming the digest, lazy activation and idle eviction are independent of
storage format and avoid a daemon/cache migration. SQLite/FTS5 could reduce
per-client loaded data further, but would add index invalidation and a query/rank
compatibility obligation. mmap alone does not avoid the Python JSON object graph.
A shared HTTP backend needs explicit ownership, authentication and shutdown
policy; it is not created automatically. Incremental indexing is unnecessary
for a frozen snapshot with about a thousand documents and subsecond warm search.

`diagnostics --footprint` reports PID/parent/start identity/age, RSS, macOS physical
footprint, snapshot path, on-disk hash and (for this runtime) receipt version,
load state, pinned file identity and last verified payload/file hashes. Pipe-peer
status is connection evidence, not proof of a particular conversation. Missing
permissions or legacy metadata remain unknown; disk bytes do not establish a
legacy process's loaded snapshot. Receipts are private best-effort observations,
not research records or an authoritative client registry.

`cleanup` with no PID only deletes receipts for confirmed dead processes. Process
termination requires `cleanup --pid PID --expect-start 'START FROM DIAGNOSTICS'`
and a matching receipt explicitly recording a returned/disconnected stdio
transport. Unknown or connected instances are refused, regardless of parent or
age. The command rechecks identity/receipt before SIGTERM and never escalates to
SIGKILL. A healthy process normally exits before such cleanup is necessary.

Use a trusted project's `.codex/config.toml` for registration. Verify each separate
Git root: project configuration is resolved from that root to the current working
directory. [Codex documents this scope](https://developers.openai.com/codex/mcp)
and its [configuration precedence](https://developers.openai.com/codex/config-basic).
Use `configure-codex` without `--apply` to preview and then apply the migration.
It refuses differing targets/custom registration fields rather than guessing.
Do not keep persistent direct SDK fallback sessions. Use an async client context,
close/reap its owned child in `finally`, and return a reproducible invocation.
Do not kill native clients to force refresh. Verify the tool-returned hash.

For rollback, reinstall the retained 0.1.1 wheel with dependencies unchanged:

```sh
uv pip install --python /absolute/venv/bin/python --no-deps --offline /absolute/research_mcp-0.1.1-py3-none-any.whl
```

Restore the config migration's recorded private backup only if the current file
still matches its recorded after hash; otherwise merge just the research-mcp
table into newer settings. Remove newly created project config files only if
their hashes still match the migration receipt. Existing processes do not change
runtime on reinstall; allow their owning clients to close/reconnect normally.
Catalog data, selections and research evidence need no rollback because this
runtime/configuration migration never rewrites them.
