# Architecture and design decisions

## The picture

```
 ┌──────────────── your machine ────────────────┐
 │                                              │
 │  MCP host (Claude Desktop / Claude Code)     │
 │    └─ MCP client ──stdin/stdout (JSON-RPC)──┐│
 │                                             ││
 │  bil-mcp process  ◄─────────────────────────┘│
 │   server.py   MCP layer: tools/resources/prompts
 │   strict.py   middleware: reject unknown tool arguments
 │   cli.py      `bil` command: same operations, JSON out
 │   ops.py      small shared operations (record, access, group DOI)
 │   search.py   multi-filter logic, value counts, linkage
 │   files.py    download-server directory pages
 │   client.py   HTTP + retry + cache (no MCP)  │
 │   fields.py   filter key → (endpoint, field) │
 │   models.py   Pydantic output shapes         │
 └───────────────────────┬──────────────────────┘
                         │ HTTPS
          api.brainimagelibrary.org  (metadata)
          download.brainimagelibrary.org (files)
```

Imports only point downward: `server / cli → ops/search/files → client/fields/models → config`.
Nothing below `server.py` imports `mcp`, so the BIL logic can be reused from a notebook or script
and tested without a server. `cli.py` is the second front end on that logic (D16).

## Decisions

| # | Decision | Why | Alternative not taken |
|---|---|---|---|
| D1 | Official `mcp` Python SDK (v2, `MCPServer`) | Tracks the spec, few dependencies, matches the official docs; lets you drop down to the low-level `Server` | Standalone `fastmcp` 2.x: more features, more abstraction |
| D2 | stdio transport by default | Local, per-user, no auth or ports; it's what desktop clients launch | Streamable HTTP is available behind a flag for shared or remote use |
| D3 | Live API + in-memory TTL cache | Always fresh, no index to rebuild; BIL is fast (~0.2 s/query, ~0.5 s per 200-record POST) | A local SQLite index: instant value counts, but goes stale and adds code |
| D4 | Field-level filters: the agent turns the question into filters, the server turns filter values into correct BIL queries (e.g. `species` via `taxonomy.py`) | The agent understands the person; the server understands BIL (its spellings, traps like "spiny mouse", data quirks), tested once and identical for every agent | Leaving BIL spellings to the agent: each agent would discover them with extra calls, and differently each time |
| D5 | Links + one-level file listing, no downloads | BIL datasets are often terabytes; an agent shouldn't start those transfers | Download tool with size caps |
| D6 | Pydantic return types | SDK publishes an output schema and returns structured content; forces compact responses | Raw dicts (still used where the shape is BIL's own, e.g. `get_dataset`) |
| D7 | Errors become `ToolError` | The model gets a readable message (`is_error: true`) it can recover from, and the session stays up | Letting exceptions escape |
| D8 | Lifespan-managed shared client | One connection pool and one cache per process, closed cleanly on shutdown | A client per call: no caching, slower |
| D10 | Unknown tool arguments are rejected (middleware in `strict.py`); schemas carry `additionalProperties: false` | The SDK's default silently drops misnamed arguments (`max_results` instead of `limit`), so the model gets default behaviour and no warning. mcp 2.3 has no setting for this, so it goes through the public `MCPServer.middleware` hook | Accept the SDK default |
| D9 | Ids sorted by bildid, rows ordered newest first | BIL returns ids in no stable order; sorting makes results reproducible. Ordering by date needs the records, which D11 now fetches anyway | Paging over bare ids |
| D11 | Search reads every record up to `stats_limit` (2000, so the automatic wait stays under 5 s) and returns breakdowns + 20 brief rows, never all records | GETs (ids) are cheap; POSTs cost 0.3–1 s per round of 4×200 records. Fetching is fast, but sending records to the model is not: 1000 summaries ≈ 575k chars. So the server reads everything and returns a small result. Above the limit it returns counts and `next_steps`, and the agent asks the user (narrow, or `fetch_all`). Records stay in the cache, so narrowing afterwards needs no POSTs | `limit`/`offset` pages plus up to 500 bare ids (the old design: ~14k chars at `limit=10`, mostly ids) |
| D12 | `sex` is always matched exactly by the server (against the records, case ignored); every other filter matches as a substring; no `match` option | Substring matching is always wrong for sex ("male" is inside "Female") and right for text fields ("BICAN" finds "Brain Initiative Cell Atlas Network (BICAN)"). Identifiers work as substrings too, since people paste the full id | A `match="exact"` option for all filters: it turned `consortium=BICAN` into 0 datasets without saying why |
| D13 | Every search saves its full result (all bildids, a brief row per dataset, breakdowns with every value, the queries sent) to a JSON file; the reply carries `result_id` + `result_file`, and `read_result` pages through it. Above the automatic limit the file is marked `partial` with the reason (no rows or breakdowns; with a sex filter the ids are an upper bound) | The reply must stay small (D11), but some questions need the complete list (export, "give me all ids", the benchmark's answer file). The server already holds everything after a search, so writing it costs nothing; the agent reads the file only when the question needs it. Ids are made by the server and checked against a fixed pattern, so `read_result` can never open a path the caller chose. Writing a local file is a cache-like side effect, so the tools stay annotated read-only | Returning all ids in the reply (fills the context); paging through `get_dataset_summaries` (many calls); a separate `export_results` tool (one more call, same data) |
| D14 | Nothing is shortened silently. Any list or count the server cuts (rows, values, contributors, records read, file entries, pages) carries the full total and a note saying how to get the rest (`offset`, `top`, `max_records`, `max_entries`, the saved result). Every place that cuts has a test checking the total and the note | An agent treats what it sees as complete. In the Dec 2026 benchmark (q11), summaries showed only the first 5 contributors without saying so; the agent concluded Hongkui Zeng was not on three MERFISH datasets and dropped them. A total costs a few bytes; a silent cut costs a wrong answer that looks right | Returning everything (fills the context, D11); a bare `truncated: true` (says something is missing, not how much or how to get it) |
| D15 | `contributorname` is searched in every name order: "Zeng, Hongkui" also as "Hongkui Zeng" and the reverse; with 3+ words every split into given and family name. The result lists each spelling's matches in `filters` and a note says both orders were searched | BIL stores the same person both ways (Hongkui Zeng: ~2,890 datasets as "Zeng, Hongkui", 297 as "Hongkui Zeng"), and a substring match finds only the order typed. In the Dec 2026 benchmark (q11) an agent searched "Hongkui Zeng" and returned 3 of 210 datasets. Same division of work as species (D4): the agent names the person, the server knows how BIL spells names | Leaving the order to the agent (it found 207 in one run and 3 in the next); a curated name list (goes stale, and BIL has thousands of contributors) |
| D16 | One package, two front ends, two skills. `cli.py` (`bil <command>`) has one command per MCP tool (`cli.TOOL_COMMANDS`) and calls the same functions; logic that lived inside tool functions moved to `ops.py`, error text to `ops.error_message`. `skills/bil-cli` runs `bil` through a launcher; `skills/bil-api-guide` is knowledge only (raw API URLs) for agents that cannot run code. Reference files derived from code (fields, species queries, command help, tool→command table) are written by `scripts/build_skills.py`; `tests/test_skills.py` fails if they are stale or a SKILL.md names a command or option that does not exist | One source of truth: a skill that copied the logic or retyped the field list would drift from the server unnoticed. Skills reach agents that have no MCP client, and are the "agent + skill" arm of the benchmark. Search replies are identical in both front ends, so `next_steps` names MCP tools; the bil-cli skill translates them, and says the CLI has no cache between commands | A separate skills repo (drifts); vendoring the package into the skill (a second copy); front-end-specific `next_steps` (worth doing later) |

## BIL API facts the code depends on

All verified live in Oct 2026 (facts 2 and 9 in Nov 2026), and re-checked by `tests/test_live.py` and
`tests/test_taxonomy_live.py`:

1. `/query/<endpoint>?<field>=<value>` takes **one** variable. Two are rejected.
2. Query values are **case-insensitive regular expressions**, searched anywhere in the field: a plain
   word acts as a substring (`sex=Male` ⊇ `sex=Female`), `^mouse$` is exact, and an invalid pattern
   (e.g. `(`) returns **HTTP 500**. So every filter value is sent through `re.escape`, and the
   `species` filter sends one anchored pattern per BIL species string (`taxonomy.exact_pattern`).
3. Multi-word `fulltext` is **OR**.
4. "No hits" is **HTTP 404 + JSON** `{"success":"false","message":"GET failure, no entry found"}`.
   A 404 with an HTML body means the endpoint doesn't exist.
5. `POST /retrieve {"bildids":[...]}` returns found records plus a `status` map. If none are found
   it returns **HTTP 405** "POST failure, no entries found". An empty list gives HTTP 500.
6. `success` is the string `"true"`/`"false"`.
7. `Dataset.bildirectory` `/bil/data/ab/cd/<uuid>/x` → `https://download.brainimagelibrary.org/ab/cd/<uuid>/x/`.
8. Field values are not normalized (`Mouse`, `mouse`, `common marmoset`).
9. `GET /stats?type=all` (undocumented) returns archive-wide counts, including a `species` list of
   `{name, ...}` entries. The counts are **specimen entries, not datasets**: a dataset with several
   specimens counts several times. Used only by the live test that checks `species_map.yaml` covers
   every species string BIL holds; dataset counts always come from `/query` ids.

Fact 4 is a lesson in why contract tests exist: the first version of the client treated every 404
as "endpoint missing", and the fake API in the offline tests had the same wrong assumption, so
every offline test passed. The live test caught it.

## Request flow: `search_datasets({"species":"Human","technique":"MERFISH"})`

1. Client sends `tools/call`. The SDK validates arguments against the JSON Schema it generated
   from the function signature.
2. `search.matching_ids` resolves each key through `fields.resolve`. `species` goes through
   `taxonomy.Taxonomy.search`: "Human" resolves to *Homo sapiens*, so it sends one anchored query per
   BIL string for that organism (`^\s*human\s*$`, `^\s*homo\ sapiens\s*$`) and keeps a
   `species_report`. Other values are escaped (`technique=MERFISH`). All queries run **concurrently**.
   A species term that resolves to no organism BIL holds sends nothing and returns 0 with the report.
3. It intersects the two id sets (1273 ∩ 280 → 40) and sorts them.
4. `search.resolve_set`: 40 ≤ `stats_limit`, so it retrieves all 40 records (`POST /retrieve`, one
   batch; cached). Above the limit it stops here and returns counts + `next_steps`.
5. If there is a `sex` filter, it keeps only records with a specimen whose sex equals the value
   (D12). Above the limit this check can't run, and `next_steps` says the total is an upper bound.
6. It builds breakdowns of all matches and brief rows for the 20 newest. The species breakdown is
   grouped by organism (via `species_map.yaml`), with each BIL spelling's own count in `spellings`.
7. It saves everything it found to `<BIL_RESULTS_DIR>/<result_id>.json` (D13) and adds `result_id`,
   `result_file` and a note on when to read it.
8. It returns a `SearchResult`. The SDK serializes it as `structuredContent`, plus a text copy for
   older clients.

## Where to extend

* **Cross-archive (NeMO)**: a sibling `nemo_client.py`, plus a tool that joins on `linkage.xid`
  (NHash).
* **Local index**: implement `retrieve_many` from SQLite behind the same interface. Nothing above
  `client.py` would change.
