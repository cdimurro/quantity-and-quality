"""Sandboxed standard tools (web search, webpage fetch, Python math, read-only SQL)."""

from __future__ import annotations

import ast
import html
import ipaddress
import os
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote_plus, unquote, urlparse

import httpx

_USER_AGENT = "ExergyFactorEnergyAdvisor/1.0 (+https://exergyfactor.com/advisor.html)"
_BLOCKED_AST_IMPORTS = {
    "os",
    "sys",
    "subprocess",
    "socket",
    "shutil",
    "pathlib",
    "http",
    "urllib",
    "httpx",
    "requests",
    "ctypes",
    "multiprocessing",
    "threading",
    "signal",
    "importlib",
    "builtins",
    "inspect",
    "pickle",
    "tempfile",
    "glob",
    "pty",
    "fcntl",
    "resource",
    "webbrowser",
    "sqlite3",
}
_BLOCKED_CALL_NAMES = {
    "open",
    "eval",
    "exec",
    "compile",
    "__import__",
    "input",
    "breakpoint",
    "globals",
    "locals",
    "vars",
    "getattr",
    "setattr",
    "delattr",
}


class _VisibleTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript", "svg", "nav", "footer"}:
            self._skip += 1
        elif tag in {"p", "div", "li", "tr", "br", "h1", "h2", "h3", "h4"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript", "svg", "nav", "footer"} and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip:
            cleaned = data.strip()
            if cleaned:
                self.parts.append(cleaned + " ")


class _DuckDuckGoParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.results: list[dict[str, str]] = []
        self._in_title = False
        self._in_snippet = False
        self._cur_title: list[str] = []
        self._cur_href = ""
        self._cur_snippet: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        cls = attr_map.get("class") or ""
        if tag == "a" and "result__a" in cls:
            self._in_title = True
            self._cur_title = []
            self._cur_href = attr_map.get("href") or ""
        elif "result__snippet" in cls:
            self._in_snippet = True
            self._cur_snippet = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._in_title:
            self._in_title = False
            title = " ".join("".join(self._cur_title).split())
            url = _unwrap_ddg_url(self._cur_href)
            if title and url:
                self.results.append({"title": title, "url": url, "snippet": ""})
        elif self._in_snippet and tag in {"a", "div", "span"}:
            self._in_snippet = False
            snippet = " ".join("".join(self._cur_snippet).split())
            if self.results and snippet and not self.results[-1]["snippet"]:
                self.results[-1]["snippet"] = snippet

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._cur_title.append(data)
        elif self._in_snippet:
            self._cur_snippet.append(data)


def _unwrap_ddg_url(raw: str) -> str:
    if raw.startswith("//"):
        raw = "https:" + raw
    parsed = urlparse(raw)
    if "duckduckgo.com" in (parsed.netloc or "") and parsed.path.startswith("/l/"):
        qs = parse_qs(parsed.query)
        target = qs.get("uddg", [""])[0]
        if target:
            return unquote(target)
    return raw


def _is_safe_public_url(url: str) -> tuple[bool, str]:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        return False, "Only http:// and https:// URLs are allowed."
    host = (parsed.hostname or "").strip().lower()
    if not host or host in {"localhost", "0.0.0.0"} or host.endswith((".local", ".internal")):
        return False, "Blocked local or internal hostname."
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror:
        return False, f"Could not resolve hostname: {host}"
    for info in infos:
        ip_str = info[4][0]
        ip = ipaddress.ip_address(ip_str)
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            return False, f"Blocked non-public IP address for host {host}."
    return True, ""


def web_search(query: str, max_results: int = 6) -> dict[str, Any]:
    """Search the public web for up-to-date energy prices, policies, specs, and research."""
    q = (query or "").strip()
    if not q:
        return {"ok": False, "error": "Query must not be empty."}
    limit = max(1, min(int(max_results or 6), 10))
    headers = {"User-Agent": _USER_AGENT, "Accept-Language": "en-US,en;q=0.9"}
    results: list[dict[str, str]] = []
    source = "duckduckgo"

    try:
        with httpx.Client(timeout=10.0, follow_redirects=True, headers=headers) as client:
            resp = client.post(
                "https://html.duckduckgo.com/html/",
                data={"q": q, "b": ""},
            )
            if resp.status_code == 200 and resp.text:
                parser = _DuckDuckGoParser()
                parser.feed(resp.text)
                results = parser.results[:limit]
    except Exception:
        results = []

    if not results:
        source = "wikipedia"
        try:
            with httpx.Client(timeout=10.0, follow_redirects=True, headers=headers) as client:
                url = (
                    "https://en.wikipedia.org/w/api.php?action=query&list=search"
                    f"&srsearch={quote_plus(q)}&srlimit={limit}&format=json"
                )
                resp = client.get(url)
                if resp.status_code == 200:
                    for item in resp.json().get("query", {}).get("search", [])[:limit]:
                        title = item.get("title", "")
                        snippet = re.sub(r"<[^>]+>", "", html.unescape(item.get("snippet", "")))
                        results.append(
                            {
                                "title": title,
                                "url": f"https://en.wikipedia.org/wiki/{quote_plus(title.replace(' ', '_'))}",
                                "snippet": snippet,
                            }
                        )
        except Exception as exc:
            return {"ok": False, "query": q, "error": f"Web search failed: {exc}"}

    return {"ok": True, "query": q, "source": source, "count": len(results), "results": results}


def fetch_webpage(url: str, max_chars: int = 8000) -> dict[str, Any]:
    """Fetch a public HTTP(S) webpage and extract readable plain text."""
    safe, reason = _is_safe_public_url(url)
    if not safe:
        return {"ok": False, "url": url, "error": reason}
    cap = max(500, min(int(max_chars or 8000), 16000))
    headers = {"User-Agent": _USER_AGENT, "Accept": "text/html,text/plain,application/json"}
    try:
        with httpx.Client(timeout=12.0, follow_redirects=True, headers=headers) as client:
            resp = client.get(url)
            final_safe, final_reason = _is_safe_public_url(str(resp.url))
            if not final_safe:
                return {"ok": False, "url": url, "error": final_reason}
            ctype = (resp.headers.get("content-type") or "").lower()
            raw = resp.text[:250_000]
            if "html" in ctype:
                parser = _VisibleTextParser()
                parser.feed(raw)
                text = re.sub(r"\n{3,}", "\n\n", "".join(parser.parts)).strip()
            else:
                text = raw.strip()
            truncated = len(text) > cap
            return {
                "ok": True,
                "url": str(resp.url),
                "status_code": resp.status_code,
                "truncated": truncated,
                "content": text[:cap],
            }
    except Exception as exc:
        return {"ok": False, "url": url, "error": f"Fetch failed: {exc}"}


def _validate_python_ast(code: str) -> str | None:
    try:
        tree = ast.parse(code, mode="exec")
    except SyntaxError as exc:
        return f"SyntaxError: {exc}"
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in _BLOCKED_AST_IMPORTS:
                    return f"Import '{root}' is not permitted in the calculation sandbox."
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            if root in _BLOCKED_AST_IMPORTS:
                return f"Import from '{root}' is not permitted in the calculation sandbox."
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in _BLOCKED_CALL_NAMES:
                return f"Call '{node.func.id}()' is not permitted in the calculation sandbox."
        elif isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            return f"Dunder attribute '{node.attr}' is not permitted in the calculation sandbox."
    return None


def run_python(code: str) -> dict[str, Any]:
    """Run sandboxed Python code for engineering, financial, and thermodynamic calculations."""
    src = (code or "").strip()
    if not src:
        return {"ok": False, "error": "Code must not be empty."}
    if len(src) > 12_000:
        return {"ok": False, "error": "Code exceeds 12,000 character limit."}
    violation = _validate_python_ast(src)
    if violation:
        return {"ok": False, "error": violation}

    runner = (
        "import json, math, statistics, decimal, fractions, itertools\n"
        "try:\n"
        "    import resource\n"
        "    resource.setrlimit(resource.RLIMIT_CPU, (5, 5))\n"
        "except Exception:\n"
        "    pass\n"
        "import ast\n"
        "user_code = " + repr(src) + "\n"
        "ns = {'math': math, 'statistics': statistics, 'json': json, "
        "'Decimal': decimal.Decimal, 'Fraction': fractions.Fraction, 'itertools': itertools}\n"
        "tree = ast.parse(user_code, mode='exec')\n"
        "last_val = None\n"
        "if tree.body and isinstance(tree.body[-1], ast.Expr):\n"
        "    last_expr = ast.Expression(tree.body.pop().value)\n"
        "    exec(compile(tree, '<sandbox>', 'exec'), ns)\n"
        "    last_val = eval(compile(last_expr, '<sandbox>', 'eval'), ns)\n"
        "else:\n"
        "    exec(compile(tree, '<sandbox>', 'exec'), ns)\n"
        "if last_val is not None:\n"
        "    print('__RESULT__:' + repr(last_val))\n"
    )
    env = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    try:
        with tempfile.TemporaryDirectory(prefix="advisor_py_") as tmpdir:
            proc = subprocess.run(
                [sys.executable, "-I", "-c", runner],
                cwd=tmpdir,
                env=env,
                capture_output=True,
                text=True,
                timeout=6.0,
                check=False,
            )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "Python execution timed out after 6 seconds."}
    except Exception as exc:
        return {"ok": False, "error": f"Sandbox launch failed: {exc}"}

    stdout = proc.stdout or ""
    result_val = None
    lines = []
    for line in stdout.splitlines():
        if line.startswith("__RESULT__:"):
            result_val = line[len("__RESULT__:") :]
        else:
            lines.append(line)
    return {
        "ok": proc.returncode == 0,
        "exit_code": proc.returncode,
        "stdout": "\n".join(lines)[:8000],
        "stderr": (proc.stderr or "")[:2000],
        "result": result_val[:2000] if result_val is not None else None,
    }


def query_ledger_sql(sql: str, db_path: Path, limit: int = 50) -> dict[str, Any]:
    """Run a strictly read-only SELECT query against exergy_ledger.sqlite."""
    if not db_path.exists():
        return {"ok": False, "error": f"Exergy Ledger SQLite database not found at {db_path}."}
    cleaned = (sql or "").strip().rstrip(";").strip()
    if not cleaned:
        return {"ok": False, "error": "SQL query must not be empty."}
    if ";" in cleaned:
        return {"ok": False, "error": "Only a single SELECT statement is allowed."}
    upper = cleaned.upper()
    if not (upper.startswith("SELECT ") or upper.startswith("WITH ")):
        return {"ok": False, "error": "Only read-only SELECT / WITH queries are permitted."}
    forbidden = (
        "INSERT ",
        "UPDATE ",
        "DELETE ",
        "DROP ",
        "ALTER ",
        "ATTACH ",
        "PRAGMA ",
        "VACUUM",
        "REPLACE ",
    )
    if any(tok in upper for tok in forbidden):
        return {"ok": False, "error": "Write or pragma SQL statements are not permitted."}

    max_rows = max(1, min(int(limit or 50), 200))
    uri = db_path.resolve().as_uri() + "?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA query_only = ON")
            cur = conn.execute(cleaned)
            rows = [dict(r) for r in cur.fetchmany(max_rows)]
            columns = [d[0] for d in (cur.description or [])]
        finally:
            conn.close()
        return {"ok": True, "columns": columns, "row_count": len(rows), "rows": rows}
    except sqlite3.Error as exc:
        return {"ok": False, "error": f"SQL error: {exc}"}
