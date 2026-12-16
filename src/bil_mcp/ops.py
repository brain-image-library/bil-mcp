"""Operations shared by every front end: the MCP server (server.py) and the command line (cli.py).

search.py already holds the multi-step operations (search, summaries, counts, related datasets).
This module holds the small ones that used to live inside server.py's tool functions, so the
command line runs exactly the same code as the MCP tools. Nothing here imports ``mcp``.

Errors: ``NotFound`` (and any other ``ValueError``) carries a message written for the agent;
each front end turns it into its own error (a ToolError, or a message on stderr).
"""

from __future__ import annotations

from typing import Any

from .client import BILAPIError, BILClient
from .fields import FIELDS
from .models import AccessInfo, https_url_for, summarize


class NotFound(ValueError):
    """The id or DOI does not exist in BIL. The message says which."""


def error_message(e: Exception) -> str:
    """The message an agent sees for an error, the same from every front end.

    ValueError and its subclasses (SearchError, UnknownFieldError, NotFound, ResultNotFound)
    already carry a message written for the agent; API and unexpected errors get a prefix.
    """
    if isinstance(e, ValueError):
        return str(e)
    if isinstance(e, BILAPIError):
        return f"BIL API problem: {e}"
    return f"Unexpected error: {type(e).__name__}: {e}"


async def get_dataset(client: BILClient, bildid: str | None = None, doi: str | None = None,
                      sections: list[str] | None = None) -> dict[str, Any]:
    """Full metadata record for one dataset (by bildid or DOI), optionally only some sections."""
    if not bildid and not doi:
        raise ValueError("Give a bildid or a doi.")
    rec = await client.retrieve(bildid.strip()) if bildid else await client.retrieve_by_doi(doi.strip())  # type: ignore[union-attr]
    if rec is None:
        raise NotFound(f"No BIL dataset found for {bildid or doi!r}.")
    if sections:
        wanted = {s.lower() for s in sections}
        rec = {k: v for k, v in rec.items() if k.lower() in wanted}
    return rec


async def access_info(client: BILClient, bildid: str) -> AccessInfo:
    """How to get a dataset's files: HTTPS URL, wget command, Bridges-2 path, viewer link, license."""
    bildid = bildid.strip()
    rec = await client.retrieve(bildid)
    if rec is None:
        raise NotFound(f"No BIL dataset with id {bildid!r}.")
    ds = (rec.get("Dataset") or [{}])[0]
    s = summarize(bildid, rec, client.s)
    url = https_url_for(ds.get("bildirectory"), client.s)
    return AccessInfo(
        bildid=bildid,
        title=s.title,
        bildirectory=ds.get("bildirectory") or None,
        https_url=url,
        wget_command=f"wget -r -np -nH --cut-dirs=3 {url}" if url else None,
        globus_note="BIL data are also available through Globus; see https://www.brainimagelibrary.org/download.html",
        viewer_url=s.viewer_url,
        doi=s.doi,
        rights=s.rights,
        dataset_size=s.dataset_size,
        number_of_files=s.number_of_files,
    )


async def group_doi(client: BILClient, group_id: str) -> dict[str, Any]:
    """A BIL collection (group) DOI: creators, title, and the datasets it groups."""
    doc = await client.group_doi(group_id)
    if doc is None:
        raise NotFound(f"No BIL group DOI {group_id!r}.")
    attrs = ((doc.get("datacite") or {}).get("data") or {}).get("attributes") or {}
    return {
        "doi": attrs.get("doi") or doc.get("dataid"),
        "titles": [t.get("title") for t in attrs.get("titles") or []],
        "creators": [c.get("name") for c in attrs.get("creators") or []],
        "publication_year": attrs.get("publicationYear"),
        "url": attrs.get("url"),
        "related_identifiers": attrs.get("relatedIdentifiers") or [],
        "bil_relations": (doc.get("public") or {}).get("relatedmap") or [],
    }


def field_catalog() -> list[dict[str, Any]]:
    """All filter keys usable in searches and counts, with descriptions and example values."""
    return [
        {"key": f.key, "section": f.section, "description": f.description, "examples": list(f.examples)}
        for f in FIELDS
    ]
