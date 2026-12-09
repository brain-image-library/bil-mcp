"""Result files: every search saves everything it found to a JSON file.

The search reply stays small (counts, breakdowns, 20 rows), so the agent's context is not filled
with ids it may not need. The full result goes to a file instead:

* every matching bildid
* a brief row per dataset (title, species, technique, date, specimen sex), newest first
* breakdowns with ALL values (the reply lists only the top few)
* the search itself: arguments, the BIL queries sent, the species report, notes

The agent reads the file (or calls ``read_result``) only when the user's question needs it, e.g.
"give me the full list" or "save the ids". A result above the automatic record limit is marked
``partial``: its ids are those BIL's queries matched, but the records were not read.

Files live in ``BIL_RESULTS_DIR`` (default ``~/.cache/bil-mcp/results``) and are deleted after
``BIL_RESULTS_TTL_DAYS`` (default 7) when the next result is saved.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import __version__
from .config import Settings
from .models import ResultPage

RESULT_ID = re.compile(r"^r-\d{8}-\d{6}-[0-9a-f]{6}$")


def default_dir() -> Path:
    return Path.home() / ".cache" / "bil-mcp" / "results"


class ResultNotFound(ValueError):
    pass


class ResultStore:
    def __init__(self, directory: Path, ttl_days: float = 7.0):
        self.dir = Path(directory).expanduser()
        self.ttl_s = ttl_days * 86400

    @classmethod
    def from_settings(cls, s: Settings) -> "ResultStore":
        return cls(Path(s.results_dir) if s.results_dir else default_dir(), s.results_ttl_days)

    def path(self, result_id: str) -> Path:
        # Only ids this store made: never a path the caller chose.
        if not RESULT_ID.match(result_id or ""):
            raise ResultNotFound(f"{result_id!r} is not a result id (they look like 'r-20261209-145501-ab12cd').")
        return self.dir / f"{result_id}.json"

    def save(self, payload: dict[str, Any]) -> tuple[str, Path]:
        """Write the payload under a new result id; returns (result_id, path)."""
        self.dir.mkdir(parents=True, exist_ok=True)
        now = datetime.now(timezone.utc)
        result_id = f"r-{now:%Y%m%d-%H%M%S}-{secrets.token_hex(3)}"
        path = self.path(result_id)
        doc = {"result_id": result_id, "created": now.isoformat(timespec="seconds"),
               "server_version": __version__, **payload}
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, indent=1, default=str))
        os.replace(tmp, path)   # readers never see a half-written file
        self._prune()
        return result_id, path

    def load(self, result_id: str) -> dict[str, Any]:
        path = self.path(result_id)
        if not path.exists():
            raise ResultNotFound(f"No saved result {result_id!r} in {self.dir}. Results are kept "
                                 f"{self.ttl_s / 86400:g} days; run the search again.")
        return json.loads(path.read_text())

    def _prune(self) -> None:
        cutoff = time.time() - self.ttl_s
        for p in self.dir.glob("r-*.json"):
            try:
                if p.stat().st_mtime < cutoff:
                    p.unlink()
            except OSError:
                pass   # another process removed it, or no permission: not worth failing a search over


PARTS = ("bildids", "datasets", "breakdowns")
MAX_ITEMS = {"bildids": 2000, "datasets": 100, "breakdowns": 10}


def read_page(doc: dict[str, Any], part: str, offset: int = 0, limit: int | None = None) -> ResultPage:
    """One page of a saved result: ids (up to 2000 per call), brief rows (100), or breakdowns."""
    if part not in PARTS:
        raise ValueError(f"part must be one of {', '.join(PARTS)}, not {part!r}.")
    items = doc.get(part) or []
    cap = MAX_ITEMS[part]
    n = min(limit or cap, cap)
    page = items[offset:offset + n]
    notes = []
    if offset + len(page) < len(items):
        notes.append(f"More items: call read_result again with offset={offset + len(page)}.")
    if not items and part != "bildids" and doc.get("partial"):
        notes.append("This result is partial, so it has no " + part + ". See partial_reason.")
    return ResultPage(result_id=doc["result_id"], part=part, total=len(items), offset=offset,
                      returned=len(page), partial=bool(doc.get("partial")),
                      partial_reason=doc.get("partial_reason"), search=doc.get("search") or {},
                      items=page, notes=notes)
