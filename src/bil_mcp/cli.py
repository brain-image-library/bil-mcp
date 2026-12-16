"""Command-line front end: the same operations as the MCP tools, as `bil <command>`.

Every MCP tool has one command here (TOOL_COMMANDS), calling the same function (search.py, ops.py,
files.py, results.py), so the two front ends cannot drift apart. tests/test_cli.py fails if a tool
is added to the server without a command here.

Output is the tool's result as JSON on stdout. Errors go to stderr as one line starting with
"error:" (exit code 1); a mistyped option is rejected by argparse (exit code 2), the command-line
equivalent of the server rejecting unknown arguments (ARCHITECTURE D10).

Differences from the server, all caused by each command being a new process:
* No in-memory cache between commands, so a repeated search queries BIL again.
* Saved search results ARE shared: they are files (results.py), so `bil read-result` works on a
  result_id from an earlier `bil search`, and on one saved by the MCP server.
* No update notice (the server checks PyPI once per session).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
from typing import Any

from pydantic import BaseModel

from . import __version__, ops
from .client import BILClient
from .config import Settings
from .fields import UnknownFieldError
from .files import list_files
from .results import ResultStore, read_page
from .search import count_by_field, dataset_summaries, related_datasets, search
from .taxonomy import Taxonomy

# MCP tool name -> command name. scripts/build_skills.py prints this table into the bil-cli skill,
# because search replies (next_steps) name the MCP tools.
TOOL_COMMANDS: dict[str, str] = {
    "search_datasets": "search",
    "get_dataset_summaries": "summaries",
    "get_dataset": "get",
    "count_by_field": "count",
    "find_related_datasets": "related",
    "get_access_info": "access",
    "list_dataset_files": "files",
    "get_group_doi": "group-doi",
    "read_result": "read-result",
    "list_fields": "fields",
}
COMMANDS = tuple(TOOL_COMMANDS.values())


# ------------------------------------------------------------ arguments
def _bounded(lo: int, hi: int | None = None):
    """argparse type: an int in [lo, hi], with the same bounds as the MCP tool schema."""
    def parse(s: str) -> int:
        try:
            v = int(s)
        except ValueError:
            raise argparse.ArgumentTypeError(f"{s!r} is not a whole number") from None
        if v < lo or (hi is not None and v > hi):
            raise argparse.ArgumentTypeError(f"{v} is outside {lo}..{hi if hi is not None else ''}")
        return v
    return parse


def parse_filters(items: list[str] | None) -> dict[str, str | list[str]] | None:
    """--filter KEY=VALUE, repeatable. Different keys are AND-ed; the same key twice is OR-ed."""
    if not items:
        return None
    out: dict[str, list[str]] = {}
    for item in items:
        key, sep, value = item.partition("=")
        if not sep or not key.strip():
            raise ValueError(f"--filter needs KEY=VALUE, got {item!r} (e.g. --filter species=Mouse).")
        out.setdefault(key.strip(), []).append(value.strip())
    return {k: v[0] if len(v) == 1 else v for k, v in out.items()}


def _add_search_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--filter", action="append", metavar="KEY=VALUE",
                   help="Field filter, repeatable. Different keys are AND-ed; the same key twice is OR-ed. "
                        "Keys: `bil fields`. Example: --filter species=Mouse --filter technique=MERFISH")
    p.add_argument("--text", help="Free text searched across all metadata")
    p.add_argument("--text-mode", choices=["all", "any"], default="all", help="'all' = every word must match")
    p.add_argument("--fetch-all", action="store_true",
                   help="Read all matching records even above the automatic limit. Only after the user agreed to wait")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bil",
        description="Search and inspect Brain Image Library (BIL) datasets. Prints JSON.",
    )
    parser.add_argument("--version", action="version", version=f"bil {__version__}")
    parser.add_argument("--log-level", default="WARNING", help="Logging to stderr, e.g. INFO or DEBUG")
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    p = sub.add_parser("search", help="Search datasets by filters and/or free text (counts, breakdowns, 20 newest)")
    _add_search_args(p)

    p = sub.add_parser("summaries", help="Summaries of chosen bildids, or one page of a search's matches")
    p.add_argument("--bildid", action="append", help="A bildid, repeatable (up to 200)")
    _add_search_args(p)
    p.add_argument("--limit", type=_bounded(1, 100), default=20, help="Search mode: datasets per page")
    p.add_argument("--offset", type=_bounded(0), default=0, help="Search mode: skip this many (newest first)")
    p.add_argument("--detail", choices=["full", "brief"], default="full")

    p = sub.add_parser("get", help="Full metadata record of one dataset (large; use --section)")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--bildid", help="BIL dataset id, e.g. ace-ban-win")
    g.add_argument("--doi", help="Dataset DOI, e.g. https://doi.org/10.35077/rut")
    p.add_argument("--section", action="append",
                   help="Only this section, repeatable: Submission, Contributors, Funders, Publication, "
                        "Instrument, Dataset, Specimen, Image, Assets")

    p = sub.add_parser("count", help="Break a set of datasets down by the values of one field")
    p.add_argument("field", help="Field to count, e.g. species, technique, consortium")
    p.add_argument("--filter", action="append", metavar="KEY=VALUE", help="Field filter, repeatable (as in search)")
    p.add_argument("--text", help="Free text to restrict the set")
    p.add_argument("--bildid", action="append", help="Count over these ids instead of a search, repeatable")
    p.add_argument("--top", type=_bounded(1, 200), default=25)
    p.add_argument("--max-records", type=_bounded(1, 20000), help="Cap on records read to count")
    p.add_argument("--case-sensitive", action="store_true", help="Keep 'Mouse' and 'mouse' as separate values")

    p = sub.add_parser("related", help="Other datasets from the same donor / tissue / section (BICAN linkage)")
    p.add_argument("bildid")
    p.add_argument("--level", action="append", help="Linkage level to follow, repeatable, e.g. donor")

    p = sub.add_parser("access", help="How to get a dataset's files: URL, wget, Bridges-2 path, viewer, license")
    p.add_argument("bildid")

    p = sub.add_parser("files", help="List one directory level of a dataset on the download server (no download)")
    p.add_argument("bildid")
    p.add_argument("--subpath", default="", help="Sub-directory inside the dataset, e.g. raw/")
    p.add_argument("--max-entries", type=_bounded(1, 5000), default=500)

    p = sub.add_parser("group-doi", help="A BIL collection (group) DOI: creators, title, grouped datasets")
    p.add_argument("group_id", help="e.g. g.8 or 10.35077/g.8")

    p = sub.add_parser("read-result", help="Read a saved search result: all ids, all rows, or full breakdowns")
    p.add_argument("result_id", help="result_id from a `bil search` reply")
    p.add_argument("--part", choices=["bildids", "datasets", "breakdowns"], default="bildids")
    p.add_argument("--offset", type=_bounded(0), default=0)
    p.add_argument("--limit", type=_bounded(1))

    sub.add_parser("fields", help="All filter keys with descriptions and example values")
    return parser


# ------------------------------------------------------------ commands
async def run(args: argparse.Namespace, client: BILClient) -> Any:
    """Run one parsed command and return its result (a pydantic model, dict or list)."""
    s = client.s
    cmd = args.command
    if cmd == "fields":
        return ops.field_catalog()
    if cmd == "read-result":
        return read_page(ResultStore.from_settings(s).load(args.result_id), args.part, args.offset, args.limit)
    if cmd == "get":
        return await ops.get_dataset(client, args.bildid, args.doi, args.section)
    if cmd == "access":
        return await ops.access_info(client, args.bildid)
    if cmd == "group-doi":
        return await ops.group_doi(client, args.group_id)
    if cmd == "files":
        return await list_files(client, args.bildid.strip(), args.subpath, args.max_entries)
    if cmd == "related":
        return await related_datasets(client, args.bildid.strip(), args.level)

    tax = Taxonomy.load()
    filters = parse_filters(args.filter)
    if cmd == "search":
        return await search(client, filters, args.text, args.text_mode, args.fetch_all, tax,
                            ResultStore.from_settings(s))
    if cmd == "summaries":
        if args.bildid and len(args.bildid) > 200:
            raise ValueError("Give at most 200 --bildid values per call.")
        if not (args.bildid or filters or args.text):
            raise ValueError("Give --bildid, or --filter/--text to page through a search.")
        return await dataset_summaries(client, args.bildid, filters, args.text, args.text_mode, args.fetch_all,
                                       args.limit, args.offset, args.detail, tax)
    if cmd == "count":
        if not (filters or args.text or args.bildid):
            raise ValueError("Give --filter, --text, or --bildid to define the set to count.")
        return await count_by_field(client, args.field, filters, args.text, args.bildid, args.top,
                                    args.max_records, args.case_sensitive, tax)
    raise ValueError(f"Unknown command {cmd!r}")  # argparse prevents this


def to_jsonable(result: Any) -> Any:
    if isinstance(result, BaseModel):
        return result.model_dump(mode="json")
    if isinstance(result, list):
        return [to_jsonable(r) for r in result]
    return result


def make_client() -> BILClient:
    """Factory for the client. Tests replace this to inject a fake API."""
    return BILClient(Settings.from_env())


async def _main_async(args: argparse.Namespace) -> Any:
    client = make_client()
    try:
        return await run(args, client)
    finally:
        await client.aclose()


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=args.log_level.upper(), stream=sys.stderr,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    try:
        result = asyncio.run(_main_async(args))
    except Exception as e:
        msg = ops.error_message(e)
        if isinstance(e, UnknownFieldError):
            msg += " On the command line, list them with: bil fields"
        print(f"error: {msg}", file=sys.stderr)
        return 1
    try:
        json.dump(to_jsonable(result), sys.stdout, indent=1, ensure_ascii=False)
        sys.stdout.write("\n")
        sys.stdout.flush()
    except BrokenPipeError:
        # The reader stopped early (e.g. `bil search ... | head`): not an error.
        sys.stdout = open(os.devnull, "w")
    return 0


if __name__ == "__main__":
    sys.exit(main())
