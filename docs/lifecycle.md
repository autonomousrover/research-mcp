# Client ownership and resource lifecycle

Each stdio wire has one client. The server never takes a singleton lock across
independent clients. EOF closes the SDK transport, cancels the idle-eviction task,
closes the pinned catalog descriptor and removes the lifecycle receipt. The CLI
also closes resources on failed eager startup and unwinding. SIGTERM/process death
releases OS resources; `cleanup` removes receipts for confirmed dead PIDs.

Codex may share a connection across equivalent conversations and retain it while
threads remain loaded, including the inactivity grace period after unsubscribe. Different MCP configurations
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

## macOS benchmark (2026-12-12)

The same 99,725,907-byte installed snapshot and pinned MCP SDK 2.3.0 were used
with isolated owned stdio clients on a 16 GB Apple Silicon MacBook Air. Physical
footprint was measured with `footprint -p`, including compressed memory. The
existing five native clients remained running throughout the measurements.

| Check | 0.1.1 | Installed 0.1.2 |
| --- | ---: | ---: |
| Initialize/list only, after 5 seconds | 1,089 MB | 51 MB |
| First research search, after 5 seconds | 942 MB | 558 MB |
| Peak across initialize and first search | 1,263 MB | 561 MB |
| Initialize/list duration | 5.349 s | 0.304 s |
| First search duration (new version includes deferred load) | 0.570 s | 2.228 s |
| After parsed-data eviction | retained until process exit | 145 MB |

Idle eviction used a two-second test setting, with measurement five seconds after
search, followed by successful fetch/reload and EOF exit. Production defaults to
300 seconds, sampled at intervals up to 30 seconds. Unit tests cover the default
threshold and reload consistency after atomic replacement. The original
long-lived native process reported 415 MB with a 1,147 MB historical peak.
Fresh-process and long-idle values differ because macOS/Python reclamation is
asynchronous; later runs varied. Do not treat a lower RSS as freed physical memory
or compare differently aged processes as a controlled measurement.

Search returned the same top three IDs, source commits and payload hash before
and after; fetch and negative search passed. EOF exited with status 0 before and
after, confirming that the observed accumulation was connected client retention,
not a reproduced EOF leak. Three identical Codex 0.177.1 conversations shared one
connection; two environment variants created two more, all still present during
the short post-unsubscribe observation. This does not establish host-lifetime
retention: Codex documents a no-subscriber inactivity grace period before thread
unload. An unrelated project without registration created none. Shutting
down and restarting that isolated app-server released all owned connections.
The actual shared desktop host was not restarted.

Reproduce on macOS, choosing a suitable research catalog and executable:

```sh
python3 scripts/benchmark_stdio.py --output /tmp/mcp-profile.json -- /absolute/venv/bin/research-mcp serve /absolute/research.json
python3 scripts/benchmark_stdio.py --output /tmp/mcp-eviction.json -- /absolute/venv/bin/research-mcp serve /absolute/research.json --idle-unload-seconds 2
```

Use the consuming workspace's resource admission procedure before the real-data
benchmark. The script owns one child and always closes/reaps it, including failures.
