# Research MCP Implementation Plan

> **For agentic workers:** Use executing-plans for the server implementation and a focused parallel agent for the independent marketplace skill; request a separate review before publication. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Publish a reusable read-only MCP overlay backed by one validated JSON snapshot, and a Research Workflow skill that maintains its consistency.

**Architecture:** Read immutable blobs from configured Git repositories; export the combined documentation catalog and linked lab/workflow evidence into research.json. Search/fetch use that file only; the optional official SDK supplies MCP transport.

**Tech Stack:** Python3.11+, standard-library core, official mcp2.3.0, unittest, Git/GitHub Actions.

## Global Constraints

- Preserve source repositories, original evidence, stable stage IDs, failed cases and evidence tiers.
- One self-contained JSON runtime catalog; external raw/binary evidence remains pinned by commit/path/hash.
- No automatic simulations, source mutations, publishing or agent installation when searching.
- Deterministic output, strict JSON integrity, atomic writes, bounded search outputs and explicit source freshness.
- Separate new repository; marketplace work on an isolated branch/worktree; source licenses are not changed.

### Task1: immutable catalog and schema

Files: src/research_mcp/catalog.py, src/research_mcp/repositories.py, tests/test_catalog.py, projects/crawler.json.
Interface: build_catalog(project, repositories), write_catalog(catalog,path), load_catalog(path), check_sources(catalog,repositories). Git reader accepts an explicit root and revision and reads committed objects only.

- [ ] Write temporary real-Git fixture tests for one consolidated registry, imported lab pin, full notebooks, selected JSON, graph/hierarchy, source hashes and no duplicate imported nodes.
- [ ] Observe failure with `python3.11 -m unittest discover -s tests -p test_catalog.py -v` before implementation.
- [ ] Implement deterministic catalog export and validation. Reject malformed IDs/relationships, identity mismatch, escaping paths, missing historical evidence and edited content. Preserve original metadata.
- [ ] Add and observe failing tests for tampering, changed source commits, dirty source files, repeated byte equality and atomic failed output preservation; implement until green.
- [ ] Commit catalog code, tests and documented contract together.

### Task2: search/fetch and CLI

Files: src/research_mcp/search.py, src/research_mcp/cli.py, src/research_mcp/__main__.py, tests/test_search.py.
Interface: search(catalog,query,evidence_kind='',status='',limit=10), fetch(catalog,id), commands build/validate/check/search/fetch/serve. CLI takes `--project projects/crawler.json`, repeated `--repo alias=/absolute/path`, `--output research.json`.

- [ ] Write realistic positive, unrelated, filtered, historical and Unicode query tests; fetch unknown IDs must fail clearly, citations must carry source commit/path/hash.
- [ ] Observe red, implement a bounded lexical ranker with focused domain aliases and graph context, then observe green. Keep record kinds/evidence distinct and avoid counting imported duplicates.
- [ ] Test CLI JSON output and failure exit status. Document citations, refresh and catalog limits.

### Task3: actual MCP adapter

Files: src/research_mcp/server.py, tests/test_mcp.py, pyproject.toml, .github/workflows/validate.yml.
Interface: create_server(catalog_path), tools search_research/fetch_research, resource research://catalog, stdio default and explicitly selected Streamable HTTP.

- [ ] Inspect the installed official2.3.0 SDK interfaces.
- [ ] Write a real client/server test initializing the server, listing tools, calling search/fetch and reading the catalog resource; observe red before implementation.
- [ ] Implement the thin SDK adapter with read-only annotations. Test error handling for unknown IDs/tampered catalogs; no dependency imports in core commands.
- [ ] Run core Python3.11 tests and the installed-SDK integration tests; build the actual crawler catalog from matching committed docs/lab/workflow snapshots and test Pi/battery search/fetch against it.

### Task4: marketplace skill (independent agent)

Files: plugins/research-workflow/skills/mcp-catalog/SKILL.md, related routing entrypoints, manifest/release versions, README/CHANGELOG, focused tests.

- [ ] Read AGENTS.md and existing skill/release patterns. Add a concise MCP catalog skill using the CLI contract above and link the new public repository.
- [ ] Integrate catalog refresh into the relevant notebook/graph/pages workflow with a scoped instruction when MCP configuration exists. Keep source records authoritative; never hand-edit the generated catalog to improve an answer.
- [ ] Add meaningful release/package tests; run marketplace tests and metadata validation. Bump Research Workflow minor version and marketplace version; preserve Engineering Story's version.

### Task5: review and publication

- [ ] Review changed code against the spec using a separate reviewer. Resolve important findings with regression tests.
- [ ] Run complete relevant suites, source/catalog validation, reproducible catalog build and actual MCP client round trips.
- [ ] Create/publish the requested public research-mcp repository with tested code, schema, crawler catalog, project config and usage instructions.
- [ ] Submit/merge the tested marketplace feature PR after required checks; verify public source and package contents. Update the new project's workflow snapshot to the final marketplace commit and rebuild the catalog.
- [ ] Report repository URLs, invocation commands, actual catalog coverage, tests and remote-hosting boundary.
