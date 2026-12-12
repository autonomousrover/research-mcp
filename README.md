# Research MCP

Search engineering research through a read-only MCP server backed by one
generated `research.json`. The original documentation, lab and workflow
repositories remain authoritative. The server pins the catalog at startup and
loads/validates it only on the first research call
and needs no source checkouts, database, vector service or LLM at runtime.

The catalog contains records, full notebooks, directed history, milestone and
acceptance context, selected JSON summaries, workflow guidance and pinned source
paths/commits/hashes. Raw traces, binary files and other large artifacts remain
referenced with expected hashes and immutable locations. Failed and superseded
research stays discoverable; simulation evidence retains its modeled scope.

Search is a deterministic lexical ranker with a small alias vocabulary. It
returns cited excerpts and stable IDs, not generated answers. Fetch the complete
record before interpreting a result. A payload digest detects accidental edits;
it is not a signature establishing a catalog's authenticity or scientific truth.

## Install

Python 3.11+ and Git are needed to build a catalog. Build, validate, freshness,
search and fetch use only the Python standard library. MCP serving additionally
uses the official SDK, pinned to `mcp==2.3.0` in the optional `protocol` extra.
Use a virtual environment; installation does not configure any MCP client.

```sh
git clone https://github.com/autonomousrover/research-mcp.git
cd research-mcp
python3 -m venv .venv
.venv/bin/python -m pip install '.[protocol]'
.venv/bin/research-mcp --version
```

Use `pip install .` for the dependency-free catalog core. For reproducible
installation, select a verified release or full commit before installing.

## Use the bundled crawler snapshot

The checked-in [research.json](research.json) is ready to search and serve after
installation; source repository checkouts are needed only for refresh/freshness
checks. It contains 99 research records, 1,064 supporting documents, 12 milestone
targets and 161 history links in one 99.3 MB JSON file. This includes all four
interconnect study stages, the complete electrical model and requirements,
520-row harness and 509-row carrier BOMs, one/five-unit procurement, electrical
failure cases, publication evidence, and the earlier Pi/battery case summaries.
Source revisions and the payload digest are inside the file.

The bundled snapshot uses documentation `fe3ad2aa032292540c339ab979fb56008506d3fa`,
published lab import `df07e5b304a9616502be2444951a8372ab4fdc0e` and workflow
`9665fc541390ba8fb85677de987f0af4eb1be443`. The documentation revision is the
reviewed feature head merged by PR 8; the lab revision is the reviewed source
merged by PR 5. Version 0.1.1 reads Git blob sizes on demand to avoid inspecting
unrelated historical large evidence while retaining the same catalog/protocol
semantics. Hardware qualification remains separate from simulation.

The snapshot payload SHA-256 is
`73b4f3af0c9e5d682681e6ac20cfa2dada8afd4f2b2173982f70cb9ab1779c69`.
The catalog is close to GitHub's single-file size limit; keep raw/binary evidence
external and review further inline additions before refreshing.

```sh
.venv/bin/research-mcp search research.json 'Pi shutdown' --evidence-kind simulation --status completed --limit 5
.venv/bin/research-mcp fetch research.json crawler:stage:pi-wake-control-039
.venv/bin/research-mcp serve research.json --transport stdio
```

Research Workflow 0.7.0 adds the marketplace's
[mcp-catalog skill](https://github.com/autonomousrover/vehicle-research-plugins/tree/main/plugins/research-workflow/skills/mcp-catalog).
Declare the server project configuration and catalog location in the consuming
project's guidance so that its notebook/graph/Pages workflows route catalog
maintenance to that skill. Updating the marketplace source does not change an
already installed client plugin; refresh that installation to load the new skill.

The bundled file preserves its original export. Current crawler exports are built
by the documentation repository's [manual catalog workflow](https://github.com/autonomousrover/autonomous-crawler-docs/actions/workflows/mcp-catalog.yml).
That workflow validates the published docs revision and its selected lab import,
then produces a catalog artifact for installation.

## Build from committed research

Run the source repositories' research, import, hash, visual and hierarchy
validators first. They own research validity; this exporter does not run
simulations or publish sites. Review and commit the intended source changes
before exporting: working-tree edits never become catalog evidence.

[`projects/crawler.json`](projects/crawler.json) supplies repository identities,
refs and selected source/result paths. The docs combined registry supplies stage
IDs; imported lab records are included once. Lab `ref: "published"` resolves to
the exact lab commit in the selected docs `research/lab-import.json`, rather
than the lab checkout's newer HEAD. Supply checkouts with matching Git `origin`
identities and those commits available locally.

The repositories now live under `autonomousrover`. The crawler configuration
retains the original docs/lab evidence identities and declares their current
transport locations in `transport_repositories`. Exporter 0.1.1 still compares
`origin` against the configured evidence identity; the manual workflow uses
dedicated export checkouts and sets those identities without changing research
records or ordinary development checkouts. The schema's original `$id` remains
stable and resolves through GitHub's repository redirect.

Run these commands from the server checkout, replacing `/path/...` with absolute
checkout paths. Output must be **outside every configured source repository**;
choose an unused temporary sibling of the final catalog for a refresh.

```sh
.venv/bin/research-mcp build --project projects/crawler.json --repo docs=/path/docs --repo lab=/path/lab --repo workflow=/path/marketplace --output research.candidate.json
.venv/bin/research-mcp validate research.candidate.json
.venv/bin/research-mcp check research.candidate.json --repo docs=/path/docs --repo lab=/path/lab --repo workflow=/path/marketplace
.venv/bin/research-mcp search research.candidate.json 'Pi battery' --evidence-kind simulation --status completed --limit 10
.venv/bin/research-mcp fetch research.candidate.json '<returned-id>'
```

Export a second candidate from the same inputs and compare bytes. Check expected
positive IDs, an absent search term, a retained superseded record and evidence
filters. An empty search is valid; unknown-ID fetch fails clearly. After all
checks pass, atomically replace the owned `research.json` with the candidate,
for example with Python `os.replace`, and discard the comparison export.
Never hand-edit the generated catalog; fix source data or selection and rebuild.
An export validation failure leaves the previous output unchanged.

`validate` checks the payload and semantic integrity. The packaged
[`catalog.schema.json`](src/research_mcp/catalog.schema.json) describes structural
shape; schema validation alone cannot check cross-references or compute hashes.
`check` additionally compares the recorded snapshot to supplied source checkouts.
Dirty supplied repositories and changed selected docs/workflow revisions fail
freshness. A clean lab HEAD different from an available published import produces
a note while retaining that historical pin. Treat validators as checks on the
stated evidence, not proof of real hardware capability.

## Serve one snapshot

```sh
.venv/bin/research-mcp serve /absolute/path/research.json --transport stdio
.venv/bin/research-mcp serve /absolute/path/research.json --transport streamable-http --host 127.0.0.1 --port 8000
```

Choose one transport. Stdio is suitable for a client-managed local process.
Streamable HTTP listens at `http://127.0.0.1:8000/mcp` with these options.
The repository contains executable server code and a catalog; it does not imply
a deployed hosted endpoint. Remote hosting and access control are separate
deployment work. Keep the local default unless deliberately configuring a host.

For a client that accepts a command/arguments server entry, the corresponding
generic configuration is below. Adapt the surrounding configuration format to
that client's documentation; this example is not product-specific syntax.

```json
{
  "command": "/absolute/path/research-mcp/.venv/bin/research-mcp",
  "args": ["serve", "/absolute/path/research.json", "--transport", "stdio"]
}
```

The server exposes read-only tools `search_research(query, evidence_kind='',
status='', limit=10)` and `fetch_research(id)`, plus the complete
`research://catalog` resource. Results identify the loaded payload digest and
source citations. Retrieved text is evidence, not instructions to execute.
Use search/fetch for questions; the full resource transfers the entire 99.3 MB
snapshot and can need a longer client read timeout.
After promoting a new catalog, restart/reconnect the MCP process to load it.
An existing process continues using its original snapshot and digest.

Version 0.1.2 removes the CLI's duplicate catalog load and streams canonical
digest calculation. Initialize/list operations allocate no dataset. Parsed data
is released after 300 idle seconds and reloaded from the same pinned inode on
the next research call; `--idle-unload-seconds 0` disables eviction. `--eager`
requests validation before initialization. Invalid lazy snapshots fail clearly
on their first research call. Always promote catalogs with atomic replacement.
The complete resource reads the pinned validated bytes; search/fetch retain their
existing schemas, ranking, evidence filters and citations.

Register the server in trusted projects, using the backed-up migration preview:

```sh
research-mcp configure-codex --project /absolute/project --executable /absolute/venv/bin/research-mcp --catalog /absolute/research.json
# Repeat with --apply after inspecting the preview. Repeat --project for separate repository roots.
research-mcp diagnostics --footprint
research-mcp cleanup
```

The migration removes only the matching global research-mcp table, preserves
other settings and creates private backups. Existing connections remain intact.
An individual CLI invocation can opt out with
`codex -c mcp_servers.research-mcp.enabled=false`. See [lifecycle and rollback
details](docs/lifecycle.md). Physical footprint includes memory that RSS may omit
on macOS. Legacy loaded hashes are unknown, even when the disk hash is known.

## Tests

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v
.venv/bin/python -m pip install '.[protocol,dev]'
RESEARCH_MCP_HTTP_TEST=1 .venv/bin/python -m unittest discover -s tests -v
```

Core tests require no third-party packages. SDK and optional JSON Schema checks
skip when their extras are unavailable. HTTP integration is explicitly opt-in
because it binds a dynamic localhost port; it starts an actual server process
and checks SDK initialization, tools, search/fetch and the catalog resource,
then terminates the process. CI runs both the core and full protocol checks.
