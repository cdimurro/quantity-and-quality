"""Defensive sandbox, SSRF, and read-only SQLite helpers for Energy Advisor."""

from __future__ import annotations

import ast
import ipaddress
import re
import socket
import sqlite3
import time
from typing import Any
from urllib.parse import urljoin, urlparse, urlunparse

import httpx

ALLOWED_AST_IMPORTS = (
    "math",
    "cmath",
    "statistics",
    "json",
    "decimal",
    "fractions",
    "itertools",
    "functools",
    "collections",
    "operator",
)

# Compiling the AST before installing the audit hook keeps 'exec' as the only
# runtime audit event required by ordinary calculations.
ALLOWED_AUDIT_EVENTS = ("exec",)

# Intentionally omits open/eval/exec/compile/getattr/type/object/__build_class__/format.
SAFE_BUILTIN_NAMES = (
    "abs",
    "all",
    "any",
    "bin",
    "bool",
    "chr",
    "complex",
    "dict",
    "divmod",
    "enumerate",
    "filter",
    "float",
    "frozenset",
    "hex",
    "int",
    "isinstance",
    "iter",
    "len",
    "list",
    "map",
    "max",
    "min",
    "next",
    "oct",
    "ord",
    "pow",
    "print",
    "range",
    "repr",
    "reversed",
    "round",
    "set",
    "slice",
    "sorted",
    "str",
    "sum",
    "tuple",
    "zip",
    "True",
    "False",
    "None",
    "ArithmeticError",
    "AssertionError",
    "Exception",
    "IndexError",
    "KeyError",
    "OverflowError",
    "RuntimeError",
    "StopIteration",
    "TypeError",
    "ValueError",
    "ZeroDivisionError",
)

BLOCKED_CALL_NAMES = frozenset(
    {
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
        "type",
        "object",
        "super",
        "dir",
        "memoryview",
        "format",
        "__builtins__",
        "__build_class__",
    }
)

BLOCKED_ATTR_NAMES = frozenset(
    {
        "format",
        "format_map",
        "mro",
        "subclasses",
        "globals",
        "locals",
        "f_globals",
        "f_builtins",
        "f_locals",
        "f_back",
        "f_code",
        "tb_frame",
        "tb_next",
        "gi_frame",
        "gi_code",
        "cr_frame",
        "cr_code",
        "ag_frame",
        "ag_code",
        "func_globals",
        "func_code",
        "im_func",
        "im_self",
        "im_class",
        "sys",
        "os",
        "io",
        "codecs",
        "random",
        "re",
        "subprocess",
        "socket",
        "builtins",
        "importlib",
        "modules",
        "decoder",
        "encoder",
        "scanner",
    }
)

_MAX_REDIRECTS = 5
_SANDBOX_MEM_BYTES = 256 * 1024 * 1024
_SQL_COMMENT_RE = re.compile(r"/\*.*?\*/|--[^\r\n]*", re.DOTALL)
_SQL_FORBIDDEN_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|ATTACH|DETACH|PRAGMA|VACUUM|REPLACE|CREATE|REINDEX|ANALYZE)\b",
    re.IGNORECASE,
)


def validate_python_ast(code: str) -> str | None:
    """Validate untrusted Python source against a strict calculation allowlist."""
    try:
        tree = ast.parse(code, mode="exec")
    except SyntaxError as exc:
        return f"SyntaxError: {exc}"
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root not in ALLOWED_AST_IMPORTS:
                    return f"Import '{root}' is not permitted in the calculation sandbox."
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            if node.level or root not in ALLOWED_AST_IMPORTS:
                return f"Import from '{root}' is not permitted in the calculation sandbox."
        elif isinstance(node, ast.ClassDef):
            return "Class definitions are not permitted in the calculation sandbox."
        elif isinstance(node, ast.Name) and node.id in BLOCKED_CALL_NAMES:
            return f"Name '{node.id}' is not permitted in the calculation sandbox."
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("_") or node.attr in BLOCKED_ATTR_NAMES:
                return f"Attribute '{node.attr}' is not permitted in the calculation sandbox."
    return None


def build_sandbox_runner(src: str) -> str:
    """Build the isolated child-process runner script with an audit hook and rlimits."""
    return (
        "import ast, builtins as _b, cmath, collections, decimal, fractions, "
        "functools, itertools, json, math, operator, statistics, sys\n"
        "try:\n"
        "    import resource\n"
        "    resource.setrlimit(resource.RLIMIT_CPU, (5, 5))\n"
        f"    resource.setrlimit(resource.RLIMIT_AS, ({_SANDBOX_MEM_BYTES}, {_SANDBOX_MEM_BYTES}))\n"
        "    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))\n"
        "except Exception:\n"
        "    pass\n"
        f"_allowed = {ALLOWED_AST_IMPORTS!r}\n"
        "def _make_imp(real_imp, allow):\n"
        "    def _imp(name, globals=None, locals=None, fromlist=(), level=0):\n"
        "        if level or name.split('.')[0] not in allow:\n"
        "            raise ImportError(name + ' is not permitted in the calculation sandbox')\n"
        "        return real_imp(name, globals, locals, fromlist, level)\n"
        "    return _imp\n"
        f"_safe = {{k: getattr(_b, k) for k in {SAFE_BUILTIN_NAMES!r}}}\n"
        "_safe['__import__'] = _make_imp(_b.__import__, _allowed)\n"
        f"_tree = ast.parse({src!r}, mode='exec')\n"
        "_has_expr = bool(_tree.body and isinstance(_tree.body[-1], ast.Expr))\n"
        "_last_code = compile(ast.Expression(_tree.body.pop().value), '<sandbox>', 'eval') if _has_expr else None\n"
        "_main_code = compile(_tree, '<sandbox>', 'exec')\n"
        "_ns = {'__builtins__': _safe, 'math': math, 'statistics': statistics, 'json': json, "
        "'Decimal': decimal.Decimal, 'Fraction': fractions.Fraction, 'itertools': itertools}\n"
        "_add_hook = sys.addaudithook\n"
        "_exec, _eval = _b.exec, _b.eval\n"
        "del _b, _make_imp, _tree, _safe, _allowed, ast, sys\n"
        "_add_hook(lambda ev, _args: (_ for _ in ()).throw(RuntimeError('not permitted in the calculation sandbox: ' + ev)) if ev not in "
        + repr(ALLOWED_AUDIT_EVENTS)
        + " else None)\n"
        "del _add_hook\n"
        "_exec(_main_code, _ns)\n"
        "_val = _eval(_last_code, _ns) if _last_code is not None else None\n"
        "if _val is not None:\n"
        "    print('__RESULT__:' + repr(_val))\n"
    )


def _is_global_ip(ip_str: str) -> bool:
    ip = ipaddress.ip_address(ip_str)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    # ip.is_global catches RFC 6598 CGNAT (100.64.0.0/10) where is_private is False.
    return ip.is_global


def resolve_public_url(url: str) -> tuple[bool, str, str | None, str | None]:
    """Validate an HTTP(S) URL and return one resolved public IP for DNS pinning."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        return False, "Only http:// and https:// URLs are allowed.", None, None
    if parsed.username or parsed.password:
        return False, "URLs with embedded credentials are not allowed.", None, None
    host = (parsed.hostname or "").strip().lower()
    if not host or host in {"localhost", "0.0.0.0"} or host.endswith((".local", ".internal")):
        return False, "Blocked local or internal hostname.", None, None
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return False, f"Could not resolve hostname: {host}", None, None
    if not infos:
        return False, f"Could not resolve hostname: {host}", None, None
    pinned_ip: str | None = None
    for info in infos:
        ip_str = info[4][0]
        if not _is_global_ip(ip_str):
            return False, f"Blocked non-public IP address for host {host}.", None, None
        if pinned_ip is None:
            pinned_ip = ip_str
    return True, "", host, pinned_ip


def _pinned_target_url(url: str, pinned_ip: str) -> tuple[str, str]:
    parsed = urlparse(url)
    host = (parsed.hostname or "").strip()
    default_port = 443 if parsed.scheme == "https" else 80
    host_header = f"{host}:{parsed.port}" if parsed.port and parsed.port != default_port else host
    ip_host = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
    netloc = f"{ip_host}:{parsed.port}" if parsed.port else ip_host
    pinned_url = urlunparse(
        (parsed.scheme, netloc, parsed.path or "/", parsed.params, parsed.query, "")
    )
    return pinned_url, host_header


def safe_http_get_text(
    url: str,
    *,
    headers: dict[str, str],
    timeout: float = 12.0,
    max_bytes: int = 250_000,
    max_redirects: int = _MAX_REDIRECTS,
) -> dict[str, Any]:
    """Fetch a public HTTP(S) resource with hop-by-hop SSRF validation, IP pinning, and byte cap."""
    current = url
    with httpx.Client(timeout=timeout, follow_redirects=False) as client:
        for _ in range(max_redirects + 1):
            safe, reason, host, pinned_ip = resolve_public_url(current)
            if not safe or not host or not pinned_ip:
                return {"ok": False, "url": url, "error": reason}
            pinned_url, host_header = _pinned_target_url(current, pinned_ip)
            req_headers = {**headers, "Host": host_header}
            extensions = {"sni_hostname": host} if urlparse(current).scheme == "https" else {}
            with client.stream(
                "GET", pinned_url, headers=req_headers, extensions=extensions
            ) as resp:
                if resp.status_code in {301, 302, 303, 307, 308}:
                    location = resp.headers.get("location", "").strip()
                    if not location:
                        return {
                            "ok": False,
                            "url": url,
                            "error": "Redirect missing Location header.",
                        }
                    current = urljoin(current, location)
                    continue
                chunks: list[bytes] = []
                total = 0
                for chunk in resp.iter_bytes():
                    remaining = max_bytes - total
                    if remaining <= 0:
                        break
                    chunks.append(chunk[:remaining])
                    total += min(len(chunk), remaining)
                    if total >= max_bytes:
                        break
                raw_bytes = b"".join(chunks)
                encoding = resp.encoding or "utf-8"
                try:
                    text = raw_bytes.decode(encoding, errors="replace")
                except LookupError:
                    text = raw_bytes.decode("utf-8", errors="replace")
                return {
                    "ok": True,
                    "url": current,
                    "status_code": resp.status_code,
                    "content_type": (resp.headers.get("content-type") or "").lower(),
                    "text": text,
                }
    return {"ok": False, "url": url, "error": f"Exceeded maximum redirects ({max_redirects})."}


def validate_readonly_sql(sql: str) -> tuple[str | None, str | None]:
    """Return (cleaned_sql, error_message) for a single read-only SQLite query."""
    cleaned = (sql or "").strip().rstrip(";").strip()
    if not cleaned:
        return None, "SQL query must not be empty."
    stripped = _SQL_COMMENT_RE.sub(" ", cleaned).strip()
    if ";" in stripped:
        return None, "Only a single SELECT statement is allowed."
    if not re.match(r"^(SELECT|WITH)\b", stripped, re.IGNORECASE):
        return None, "Only read-only SELECT / WITH queries are permitted."
    if _SQL_FORBIDDEN_RE.search(stripped):
        return None, "Write or pragma SQL statements are not permitted."
    return cleaned, None


def install_readonly_sql_guards(conn: sqlite3.Connection, *, max_seconds: float = 2.0) -> None:
    """Restrict SQLite actions to reads and abort long-running queries."""
    allowed_actions = {
        sqlite3.SQLITE_SELECT,
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_FUNCTION,
    }

    def _authorizer(action: int, _arg1: Any, _arg2: Any, _db: Any, _trigger: Any) -> int:
        return sqlite3.SQLITE_OK if action in allowed_actions else sqlite3.SQLITE_DENY

    deadline = time.monotonic() + max_seconds
    conn.set_authorizer(_authorizer)
    conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
