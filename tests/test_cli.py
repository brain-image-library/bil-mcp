"""The command-line front end (cli.py), offline against the fake BIL API.

Each test runs `bil ...` through cli.main() and reads the JSON it prints, exactly as an agent
running the bil-cli skill would.
"""

import json

import httpx
import pytest
from mcp.client import Client

import bil_mcp.cli as cli
import bil_mcp.server as srv
from bil_mcp.client import BILClient
from bil_mcp.config import Settings


@pytest.fixture
def bil(fake, monkeypatch, capsys):
    """Returns `bil(*args) -> (exit_code, parsed_stdout_or_None, stderr)`."""
    monkeypatch.setattr(cli, "make_client", lambda: BILClient(Settings(max_retries=0),
                                                              transport=httpx.MockTransport(fake)))

    def run(*args: str):
        code = cli.main(list(args))
        out, err = capsys.readouterr()
        return code, (json.loads(out) if out.strip() else None), err
    return run


async def test_every_mcp_tool_has_a_command():
    async with Client(srv.mcp) as c:
        tools = {t.name for t in (await c.list_tools()).tools}
    assert set(cli.TOOL_COMMANDS) == tools
    assert set(cli.COMMANDS) == set(cli.build_parser()._subparsers._group_actions[0].choices)


def test_search_same_result_as_the_tool(bil):
    code, out, _ = bil("search", "--filter", "technique=MERFISH")
    assert code == 0
    assert out["total"] == 5 and out["result_id"].startswith("r-")


def test_same_key_twice_is_or(bil):
    _, one, _ = bil("search", "--filter", "technique=MERFISH")
    _, both, _ = bil("search", "--filter", "technique=MERFISH", "--filter", "technique=fMOST")
    assert both["total"] >= one["total"]
    assert both["filters"][0]["filter"].count("MERFISH") == 1


def test_read_result_works_across_commands(bil):
    _, s, _ = bil("search", "--filter", "technique=MERFISH")
    code, page, _ = bil("read-result", s["result_id"], "--part", "bildids")
    assert code == 0 and page["total"] == 5 and len(page["items"]) == 5


def test_access_get_group_fields(bil):
    _, a, _ = bil("access", "ace-ban-win")
    assert a["https_url"] == "https://download.brainimagelibrary.org/cf/1c/cf1c1a431ef8d021/"
    _, g, _ = bil("get", "--bildid", "rut", "--section", "Specimen")
    assert list(g) == ["Specimen"]
    _, grp, _ = bil("group-doi", "g.8")
    assert "Zhuang, Xiaowei" in grp["creators"]
    _, f, _ = bil("fields")
    assert any(x["key"] == "species" for x in f)


def test_count(bil):
    code, c, _ = bil("count", "consortium", "--filter", "technique=MERFISH")
    assert code == 0 and c["datasets_considered"] == 5


def test_errors_go_to_stderr_with_exit_1(bil):
    code, out, err = bil("search", "--filter", "nosuchfield=x")
    assert code == 1 and out is None
    assert err.startswith("error: Unknown filter field") and "bil fields" in err
    code, _, err = bil("access", "zzz-zzz-zzz")
    assert code == 1 and "No BIL dataset with id 'zzz-zzz-zzz'" in err
    code, _, err = bil("summaries")
    assert code == 1 and "--bildid" in err


def test_bad_filter_syntax(bil):
    code, _, err = bil("search", "--filter", "species")
    assert code == 1 and "KEY=VALUE" in err


def test_unknown_option_is_rejected(bil):
    with pytest.raises(SystemExit) as e:
        bil("search", "--filtr", "species=Mouse")
    assert e.value.code == 2


def test_bounds_match_the_tool_schema(bil):
    with pytest.raises(SystemExit):
        bil("summaries", "--filter", "technique=MERFISH", "--limit", "101")
