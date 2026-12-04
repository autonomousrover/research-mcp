# Initial release verification

This is software/retrieval verification, not a new vehicle experiment or a physical acceptance claim.

## Source snapshot and one JSON

- Server version: 0.1.0; tested official Python MCP SDK: 2.3.0; Python 3.11.15.
- Documentation source: f72fa65b0184adc0efe936dcbf7d9a820cab00cc.
- Published lab source: c046fa9f576c4b91327e1fbe051918c40cf14f89.
- Workflow/marketplace source: 9665fc541390ba8fb85677de987f0af4eb1be443 (Research Workflow 0.7.0).
- Catalog: research.json, 17,704,572 bytes.
- Payload SHA-256:702d99a1bb54fa9efe8f863d215d028be749af9caf834b71dd12e85471f2394b.
- Coverage: 75 research records, 137 directed edges, 12 milestone targets, 377 supporting documents and 3,513 external references.
- Selected Pi/battery summaries preserve 92 study 041 cases and 24 study 042 cases.
- Full JSON Schema and semantic validation passed; repeated export bytes matched; source freshness check returned true with no issues.
- Existing source audits passed:lab 60 nodes / 104 edges / 1,716 artifacts and docs 75 nodes / 137 edges / 3,833 artifacts / 2,042 mirrors.

## Executed checks

The complete 32-test suite passed with protocol/schema extras and RESEARCH_MCP_HTTP_TEST=1. Tests exercise real temporary Git repositories, historical/imported snapshots, identity/path rejection, raw external hashes, deterministic bytes, atomic failed export preservation, dirty/changed source checks, graph and hierarchy references, original registry metadata and notebook source hashes, numeric/domain-alias search, evidence/status filters and read-only result copies.

Protocol tests use the actual SDK:initialize, list tools, filtered search, fetch, unknown-ID tool errors and the complete catalog resource. Both stdio and Streamable HTTP ran against the real 17.7 MB crawler catalog; the returned payload digest matched the queried snapshot. The HTTP fixture also exercises a response larger than 1 MB. All temporary server processes were terminated.

Known retrieval smoke cases:
- Pi shutdown with completed/simulation filters returns crawler:stage:pi-wake-control-039; fetch preserves the simulation evidence kind and full notebook.
- Pi battery returns study 041 and related evidence; result citations distinguish registry metadata excerpts from notebook bytes.
- An unrelated distinctive query returns no results.
- Superseded records remain queryable in fixture regressions; planned, simulation and physical evidence are never upgraded by retrieval.

A read-only reviewer reproduced six actionable provenance/consistency issues during development. Each received an observed failing regression and a fix:Git replacement refs, omitted reference hashes, hierarchy links/cycles, excerpt citation origin, conflicting omission/inline hashes and missing registry-search provenance. Targeted re-review confirmed these fixes. Subsequent read-only-copy regression also passed.

## Boundaries

The catalog includes committed source text and selected structured summaries, not binary payloads or all raw trace bodies. Registered raw references retain their expected SHA and an explicit verification state; source-map-only omissions are hashed from Git. Payload hashing detects accidental changes and internal disagreement, not publisher authenticity. Search ranking is lexical and does not establish scientific truth. Serving is read-only and loads one snapshot at startup; refresh/promote and restart deliberately. No persistent remote endpoint or global client/plugin installation is supplied by publishing these repositories.
