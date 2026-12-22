"""Security regression tests for Energy Advisor sandbox, SSRF, SQL, uploads, and rate limiting."""

from __future__ import annotations

import io
import sqlite3
import zipfile
from types import SimpleNamespace

import httpx
import pytest
from advisor_file_tools import _check_zip_uncompressed_limit
from advisor_router import _client_ip, _rate_buckets
from advisor_security import (
    install_readonly_sql_guards,
    resolve_public_url,
    safe_http_get_text,
    validate_readonly_sql,
)
from advisor_standard_tools import fetch_webpage, query_ledger_sql, run_python


def test_run_python_allows_ordinary_calculations():
    code = (
        "import math, cmath, statistics, json, decimal, fractions, itertools, "
        "functools, collections, operator\n"
        "from decimal import Decimal\n"
        "from fractions import Fraction\n"
        "def npv(rate, cfs):\n"
        "    return sum(cf / ((1 + rate) ** t) for t, cf in enumerate(cfs))\n"
        "res = {\n"
        "    'carnot': round(100 * (1 - 293.15 / 423.15), 3),\n"
        "    'mean': statistics.mean([1, 2, 3]),\n"
        "    'dec': str(Decimal('2.5') * Decimal('4.0')),\n"
        "    'frac': str(Fraction(1, 3) + Fraction(1, 6)),\n"
        "    'sum': functools.reduce(operator.add, list(itertools.islice(itertools.count(1), 4)), 0),\n"
        "    'npv': round(npv(0.08, [-100, 40, 50, 60]), 2),\n"
        "    'counts': dict(collections.Counter(['a', 'a', 'b'])),\n"
        "}\n"
        "print(json.dumps(res))\n"
        "res['carnot']"
    )
    out = run_python(code)
    assert out["ok"] is True, out
    assert out["result"] == "30.722"
    assert '"npv": 27.53' in out["stdout"]


@pytest.mark.parametrize(
    "code",
    [
        "import io",
        "import codecs",
        "import pathlib",
        "import socket",
        "from . import something",
        "f = open; f('/etc/passwd')",
        "fn = eval; fn('1+1')",
        "class Foo:\n    pass",
        "import statistics\nstatistics.sys.modules",
        "import fractions\nfractions.sys.modules",
        "import collections\ncollections._sys.modules",
        "import json\njson.codecs",
        "'{0.__class__}'.format(1)",
        "format(1)",
        "type(1)",
        "getattr(1, 'real')",
        "x = 1\nx.f_globals",
        "x = 1\nx._private",
    ],
)
def test_run_python_blocks_escape_vectors(code):
    out = run_python(code)
    assert out["ok"] is False, f"expected refusal for: {code!r}, got {out}"


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/secret",
        "http://localhost/secret",
        "http://169.254.169.254/latest/meta-data/",
        "http://100.64.0.1/internal",
        "http://[::ffff:127.0.0.1]/secret",
        "http://[::ffff:169.254.169.254]/meta",
        "http://user:pass@example.com/",
        "file:///etc/passwd",
    ],
)
def test_resolve_public_url_blocks_non_public_targets(url):
    safe, reason, _, _ = resolve_public_url(url)
    assert safe is False, f"expected block for {url}"
    assert reason


def test_fetch_webpage_blocks_redirect_to_internal(monkeypatch):
    def fake_resolve(url):
        if "public.example" in url:
            return True, "", "public.example", "93.184.216.34"
        return False, "Blocked non-public IP address for host 169.254.169.254.", None, None

    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data/"})

    original_client = httpx.Client
    monkeypatch.setattr("advisor_security.resolve_public_url", fake_resolve)
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kwargs: original_client(transport=httpx.MockTransport(handler), **kwargs),
    )

    res = safe_http_get_text("https://public.example/start", headers={}, timeout=5.0)
    assert res["ok"] is False
    assert "Blocked non-public" in res["error"]
    assert len(calls) == 1
    assert "93.184.216.34" in calls[0]


def test_fetch_webpage_caps_streamed_bytes(monkeypatch):
    monkeypatch.setattr(
        "advisor_security.resolve_public_url",
        lambda _url: (True, "", "public.example", "93.184.216.34"),
    )
    original_client = httpx.Client
    big_body = b"A" * 400_000
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kwargs: original_client(
            transport=httpx.MockTransport(
                lambda _req: httpx.Response(
                    200, headers={"content-type": "text/plain"}, content=big_body
                )
            ),
            **kwargs,
        ),
    )
    res = fetch_webpage("https://public.example/large", max_chars=5000)
    assert res["ok"] is True
    assert len(res["content"]) == 5000


def test_sql_validation_and_authorizer_guards(tmp_path):
    assert validate_readonly_sql("SELECT/*comment*/1")[0] is not None
    assert validate_readonly_sql("SELECT 1; DROP TABLE x")[1] is not None
    assert validate_readonly_sql("PRAGMA\tuser_version")[1] is not None
    assert validate_readonly_sql("WITH x AS (SELECT 1) DELETE FROM y")[1] is not None

    db = tmp_path / "ledger.sqlite"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE records (id INTEGER PRIMARY KEY, val REAL)")
        conn.execute("INSERT INTO records (val) VALUES (1.5)")
    ok = query_ledger_sql("SELECT val FROM records", db)
    assert ok["ok"] is True and ok["rows"] == [{"val": 1.5}]

    with sqlite3.connect(db.as_uri() + "?mode=ro", uri=True) as conn:
        install_readonly_sql_guards(conn, max_seconds=0.1)
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute("PRAGMA table_info(records)")
        with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
            conn.execute(
                "WITH RECURSIVE r(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM r) SELECT MAX(x) FROM r"
            ).fetchall()


def test_client_ip_uses_rightmost_proxy_hop():
    req = SimpleNamespace(
        headers={"x-forwarded-for": "1.2.3.4, 198.51.100.22"},
        client=SimpleNamespace(host="10.0.0.1"),
    )
    assert _client_ip(req) == "198.51.100.22"
    _rate_buckets.clear()


def test_zip_uncompressed_limit_rejects_oversized_archive():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/sheet1.xml", b"0" * (2 * 1024 * 1024))
    with pytest.raises(ValueError, match="safety limit"):
        _check_zip_uncompressed_limit(buf.getvalue(), limit=1024 * 1024)
