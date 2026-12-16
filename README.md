# bil-mcp: Brain Image Library MCP server

An [MCP](https://modelcontextprotocol.io) (Model Context Protocol) server that lets your AI agent
(Claude Desktop, Claude Code, Cursor, or any other MCP client) search and inspect datasets in the
[Brain Image Library](https://www.brainimagelibrary.org) (BIL). It runs **locally** on your machine,
needs **no API key**, and is **read-only**.

> "Find human MERFISH datasets in BIL, break them down by project, and tell me how to download the
> largest one."

The server turns requests like that into calls against the public
[BIL metadata API](https://www.brainimagelibrary.org/metadataapi.html), and covers its limits:

| BIL API on its own | With bil-mcp |
|---|---|
| One field per query | Multi-filter AND, OR lists, AND-ed full-text words |
| Returns only ids | Compact summaries, paging, and value counts ("how many of these are mouse / human / marmoset?") |
| Substring match (`sex=male` also matches `Female`) | `sex` is always checked exactly against each hit's full record; other filters keep substring matching |
| A species search for `mouse` also matches `spiny mouse`; `macaque` misses `Macaca mulatta` | `species` is matched by organism (NCBI Taxonomy): each BIL species string under the term is queried exactly, and `species_report` lists what was included and what was left out |
| Search ignores upper/lower case, but the stored values are spelled inconsistently (`Mouse` in 384 spatial-transcriptomics datasets, `mouse` in 48), so counting them naively splits one species in two | Value counts merge spellings that differ only in case (`Mouse` + `mouse` = 432) |
| Finding other datasets from the same BICAN donor, tissue or section takes several manual steps: retrieve the dataset, read the specimen ids in its `Specimen.linkage` field, then query each id | `find_related_datasets` does all of that in one call |

## Quick start

Requires [uv](https://docs.astral.sh/uv/) (it installs Python 3.10+ for you if needed).

```bash
git clone <this repo> bil_mcp && cd bil_mcp
uv sync                 # create .venv and install dependencies
uv run pytest           # offline tests (no network needed)
uv run bil-mcp --help
```

You don't run `bil-mcp` by hand in normal use. Your MCP client starts it as a subprocess and talks
to it over stdin/stdout.

### Claude Desktop

A script edits Claude Desktop's config for you (macOS). It changes only the `bil` entry, keeps
your other servers, and backs the file up first:

```bash
uv run python scripts/configure_claude_desktop.py            # dry run: shows the change
uv run python scripts/configure_claude_desktop.py --write    # apply
```

Then quit Claude Desktop completely (Cmd+Q) and reopen it. In a chat, "+" → Connectors shows a
**bil** switch (the tools) and **Add from bil** (prompts and the field-catalog resource).

Logs: `~/Library/Logs/Claude/mcp-server-bil.log` holds Claude Desktop's record of the JSON-RPC
messages plus the server's own stderr. To log every request sent to BIL:

```bash
uv run python scripts/configure_claude_desktop.py --log-level DEBUG --write
grep "bil_mcp" ~/Library/Logs/Claude/mcp-server-bil.log | tail -n 20
```

`--log-level default --write` switches back to warnings only, and `--remove --write` uninstalls.
To edit by hand instead, see [`examples/claude_desktop_config.json`](examples/claude_desktop_config.json);
use the absolute path from `which uv`, because desktop apps don't inherit your shell's PATH.

### Claude Code

```bash
claude mcp add bil -- uv --directory /ABSOLUTE/PATH/TO/bil_mcp run bil-mcp
```

Or copy [`examples/claude_code.mcp.json`](examples/claude_code.mcp.json) to `.mcp.json` at the root of a repository (project scope), so everyone working there gets it.

### Any other client / debugging with MCP Inspector

```bash
npx @modelcontextprotocol/inspector uv --directory . run bil-mcp
```

This opens a web UI where you can list and call every tool by hand. It's the best way to see the
raw protocol messages.

### HTTP mode (optional)

`uv run bil-mcp --transport streamable-http --port 8000` serves MCP at `http://localhost:8000/mcp`.
It has no authentication, so keep it on localhost.

## What the agent gets

**Tools** (all read-only):

| Tool | Purpose |
|---|---|
| `search_datasets` | Filters + free text → total, per-filter counts with reproducible query URLs; up to 2000 matches (`BIL_STATS_LIMIT`) also breakdowns (species, technique, consortium, contributor, specimen sex) and the 20 newest as brief rows. Above that, counts only, `partial=true`, and `next_steps` for the agent to offer (narrow, or `fetch_all`). Every search also saves its full result to a JSON file (`result_id`, `result_file`) |
| `read_result` | Pages through a saved result: all bildids (2000 per call), a brief row per dataset (100 per call), or breakdowns with every value |
| `get_dataset` | Full record by bildid or DOI, optionally only some sections |
| `get_dataset_summaries` | Summaries for up to 200 ids, or one page of a search (newest first, `limit`/`offset`, `detail="brief"`) |
| `count_by_field` | Value counts of one field over a search or id list ("which techniques?") |
| `find_related_datasets` | Other datasets from the same BICAN donor / tissue / section |
| `get_access_info` | HTTPS URL, `wget` command, Bridges-2 path, viewer link, license |
| `list_dataset_files` | One directory level from the download server (no downloading) |
| `get_group_doi` | Collection DOI (`g.N`) metadata |
| `list_fields` | All filter keys with descriptions and verified example values |

**Resources**: `bil://fields` (field catalog) and `bil://dataset/{bildid}` (full record as JSON).

**Prompts**: `find_datasets(question)` and `dataset_report(bildid)`, reusable instructions the user
can pick from the client's prompt menu.

### Command line and skills

The same operations run from the shell as `bil <command>` (JSON out), one command per tool:
`bil search --filter species=mouse --filter technique=MERFISH`. See `bil --help`.

`skills/` holds two agent skills built on this package:

| Skill | For agents that | How it works |
|---|---|---|
| `skills/bil-cli` | can run shell commands | runs `bil` through `scripts/bil`, which installs the package from GitHub on first use (set `BIL_REF` to pin a branch or tag) |
| `skills/bil-api-guide` | can only fetch URLs, or only give links | knowledge only: the BIL API's rules, request URLs, record fields, recipes |

Their reference files are generated from the code: after changing fields, species, or the CLI, run
`uv run python scripts/build_skills.py` (the tests fail until you do).

### Filters

```json
{"filters": {"species": "Mouse", "generalmodality": "spatial transcriptomics", "consortium": "BICAN"},
 "text": "hypothalamus"}
```

* Keys are short names (`species`, `technique`, `contributorname`, `linkage.xid`, ...) or aliases
  (`organism`, `modality`, `nhash`). See `list_fields`.
* A list value is OR: `{"species": ["Human", "Macaque"]}`.
* Multi-word `text` is AND by default (`text_mode="any"` for BIL's native OR).

## Configuration

All optional, set through the `env` block of your client config:

| Variable | Default | |
|---|---|---|
| `BIL_API_BASE` | `https://api.brainimagelibrary.org` | |
| `BIL_DOWNLOAD_BASE` | `https://download.brainimagelibrary.org` | |
| `BIL_TIMEOUT` | `60` | seconds per HTTP call to the metadata API |
| `BIL_DOWNLOAD_TIMEOUT` | `15` | seconds per directory page on the download server (fail fast when it's down) |
| `BIL_CACHE_TTL` | `3600` | seconds; metadata changes rarely |
| `BIL_RETRIEVE_BATCH` | `200` | ids per POST /retrieve |
| `BIL_MAX_CONCURRENCY` | `4` | parallel HTTP calls (be polite to BIL) |
| `BIL_RESULTS_DIR` | `~/.cache/bil-mcp/results` | where each search saves its full result (one JSON file per search) |
| `BIL_RESULTS_TTL_DAYS` | `7` | saved results older than this are deleted when the next one is saved |

## Development

```bash
uv run pytest            # offline tests: unit, MCP-protocol, stdio subprocess, CLI, skills sync
uv run pytest -m live    # contract tests against the real BIL API
uv run python scripts/record_fixtures.py   # refresh the real records used offline
```

* Offline tests run against **real BIL records** (`tests/fixtures/records.json`) served by a fake
  API that copies BIL's actual behaviour (substring matching, 404+JSON for "no entry found", ...).
* Live tests check that BIL still behaves that way. If one fails, the API changed.
* `test_download_server_listing` could not be run while building (the download server was not
  reachable from the build sandbox). Run `uv run pytest -m live` on your machine to check it.

Architecture and design decisions: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Troubleshooting

* **Server doesn't show up in Claude Desktop**: use an absolute path to `uv`, then check
  `~/Library/Logs/Claude/mcp-server-bil.log`.
* **"Could not reach the BIL API"**: check your network or VPN; try `curl https://api.brainimagelibrary.org/`.
* **stdout is the protocol channel.** Output written to stdout before the server starts (e.g. a
  `print()` at import time) corrupts it. mcp 2.x diverts stdout to stderr while serving, so a
  stray `print()` inside a tool is harmless here, but log to stderr anyway (`--log-level DEBUG`
  shows every request to BIL).
