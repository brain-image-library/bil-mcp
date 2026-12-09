"""Saved search results: the full result goes to a file, the reply stays small."""

import json
import os
import time

import httpx
import pytest

from bil_mcp.client import BILClient
from bil_mcp.config import Settings
from bil_mcp.results import ResultNotFound, ResultStore, read_page
from bil_mcp.search import search


@pytest.fixture
def store(results_dir):
    return ResultStore(results_dir)


async def test_search_saves_everything_it_found(client, store):
    r = await search(client, {"technique": "MERFISH"}, store=store)
    assert r.result_id and not r.partial
    doc = json.loads(open(r.result_file).read())
    assert doc["result_id"] == r.result_id
    assert doc["search"] == {"filters": {"technique": "MERFISH"}, "text": None, "text_mode": "all",
                             "fetch_all": False}
    assert len(doc["bildids"]) == r.total == len(doc["datasets"])
    assert doc["bildids"] == sorted(doc["bildids"])
    assert [d["bildid"] for d in doc["datasets"][:len(r.datasets)]] == [d.bildid for d in r.datasets]
    assert {b["filter_key"] for b in doc["breakdowns"]} == {b.filter_key for b in r.breakdowns}
    assert any(r.result_id in n and "only" in n for n in r.notes)   # the agent is told when to read it


async def test_breakdowns_in_file_keep_every_value(client, store):
    r = await search(client, {"bildate": "20"}, store=store)   # every fixture record
    doc = store.load(r.result_id)
    for short, full in zip(r.breakdowns, doc["breakdowns"]):
        assert full["distinct_values"] == short.distinct_values
        assert len(full["top"]) == full["distinct_values"]
        assert len(short.top) <= 5


async def test_zero_hits_are_saved_too(client, store):
    r = await search(client, {"species": "Human", "technique": "nothing-here"}, store=store)
    assert r.total == 0 and store.load(r.result_id)["bildids"] == []


async def test_above_limit_is_saved_as_partial(fake, store):
    c = BILClient(Settings(max_retries=0, stats_limit=3), transport=httpx.MockTransport(fake))
    try:
        r = await search(c, {"technique": "MERFISH"}, store=store)
        assert r.partial and not r.records_fetched
        assert "above the automatic limit" in r.notes[0]
        doc = store.load(r.result_id)
        assert doc["partial"] and len(doc["bildids"]) == r.total == 5
        assert doc["datasets"] == [] and doc["breakdowns"] == []
        assert "upper bound" not in doc["partial_reason"]          # no sex filter: the ids are right

        sex = await search(c, {"sex": "Male"}, store=store)
        assert sex.partial and "upper bound" in store.load(sex.result_id)["partial_reason"]

        full = await search(c, {"technique": "MERFISH"}, fetch_all=True, store=store)
        assert not full.partial and len(store.load(full.result_id)["datasets"]) == 5
    finally:
        await c.aclose()


async def test_read_page_pages_through_ids(client, store):
    r = await search(client, {"bildate": "20"}, store=store)
    doc = store.load(r.result_id)
    first = read_page(doc, "bildids", limit=2)
    assert first.items == doc["bildids"][:2] and first.total == r.total
    assert "offset=2" in first.notes[0]
    rest = read_page(doc, "bildids", offset=2)
    assert first.items + rest.items == doc["bildids"] and not rest.notes
    rows = read_page(doc, "datasets", limit=1000)
    assert rows.returned == min(r.total, 100)
    with pytest.raises(ValueError, match="part must be"):
        read_page(doc, "everything")


def test_result_ids_cannot_name_other_files(store):
    for bad in ["../secrets", "/etc/passwd", "r-1", "r-20261209-145501-ab12cd/../../x"]:
        with pytest.raises(ResultNotFound):
            store.load(bad)
    with pytest.raises(ResultNotFound, match="run the search again"):
        store.load("r-20000101-000000-abcdef")


def test_old_results_are_removed_on_save(store):
    old_id, old = store.save({"bildids": []})
    past = time.time() - 8 * 86400
    os.utime(old, (past, past))
    new_id, new = store.save({"bildids": []})
    assert not old.exists() and new.exists()


def test_results_dir_from_settings(tmp_path):
    s = Settings(results_dir=str(tmp_path / "x"), results_ttl_days=1)
    st = ResultStore.from_settings(s)
    assert st.dir == tmp_path / "x" and st.ttl_s == 86400


async def test_reply_says_when_to_read_each_part(client, store):
    r = await search(client, {"bildate": "20"}, store=store)
    note = r.notes[-1]
    for part in ("part='bildids'", "part='datasets'", "part='breakdowns'"):
        assert part in note


async def test_more_rows_come_from_the_file_not_bil(fake, store, monkeypatch):
    monkeypatch.setattr("bil_mcp.search.ROWS_SHOWN", 2)
    c = BILClient(Settings(max_retries=0), transport=httpx.MockTransport(fake))
    try:
        r = await search(c, {"bildate": "20"}, store=store)
    finally:
        await c.aclose()
    steps = " ".join(r.next_steps)
    assert f"read_result(result_id='{r.result_id}', part='datasets', offset=2)" in steps
    assert "get_dataset_summaries using the same filters" not in steps
