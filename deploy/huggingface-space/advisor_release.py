"""Inspect local release prerequisites without contacting a model provider."""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
from functools import lru_cache
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

CANONICAL_API_ORIGIN = "https://api.exergyfactor.com"
EXPECTED_PACKAGES = {
    "exergy-lab": "0.6.0",
    "quantity-and-quality": "0.15.1",
    "exergy-ledger": "0.5.1",
    "exergy-imperative": "0.12.1",
    "information-physics": "1.2.0",
    "fpdf2": "2.9.0",
}
EXPECTED_COUNTS = {
    "qq": 14,
    "ledger": 18,
    "imperative": 18,
    "infophys": 10,
    "economics": 2,
    "environment": 2,
    "policy": 2,
    "standard": 4,
}
LEDGER_DATA_VERSION = "v0.4.3"
LEDGER_SHA256 = "932dfe814c1ce82cb9b66bee95c3bf523a41415c53cf995f808ed1b3a4579775"
LEDGER_ROWS = 20_113


def _build_id() -> str | None:
    candidate = os.environ.get("ADVISOR_BUILD_ID") or os.environ.get("RENDER_GIT_COMMIT", "")
    return (
        candidate.lower()
        if re.fullmatch(r"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})", candidate)
        else None
    )


def _packages() -> dict[str, str | None]:
    installed = {}
    for name in EXPECTED_PACKAGES:
        try:
            installed[name] = version(name)
        except PackageNotFoundError:
            installed[name] = None
    return installed


@lru_cache(maxsize=4)
def _inspect_ledger(
    path: Path, fingerprint: tuple[int, int, int, int, int]
) -> tuple[int, str | None]:
    try:
        with path.open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
        try:
            count = int(conn.execute("SELECT COUNT(*) FROM records").fetchone()[0])
        finally:
            conn.close()
        if _file_fingerprint(path) != fingerprint:
            return 0, None
        return count, digest
    except (OSError, sqlite3.Error):
        return 0, None


def _file_fingerprint(path: Path) -> tuple[int, int, int, int, int]:
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def inspect_ledger(path: Path) -> dict[str, Any]:
    try:
        path = path.resolve()
        count, digest = _inspect_ledger(path, _file_fingerprint(path))
    except OSError:
        count, digest = 0, None
    verified = digest == LEDGER_SHA256 and count == LEDGER_ROWS
    return {
        "available": digest is not None,
        "records": count,
        "version": LEDGER_DATA_VERSION if verified else None,
        "sha256": digest,
        "verified": verified,
    }


def inspect_release(catalog: dict[str, Any], has_key: bool) -> dict[str, Any]:
    build_id = _build_id()
    packages = _packages()
    layers = catalog["layers"]
    catalog_matches = (
        catalog["direct_tool_count"] == 51
        and catalog["total_exergy_lab_tools"] == 60
        and all(
            layers.get(name, {}).get("available") and layers[name].get("tool_count") == count
            for name, count in EXPECTED_COUNTS.items()
        )
    )
    checks = {
        "build_identified": build_id is not None,
        "package_versions_match": packages == EXPECTED_PACKAGES,
        "ledger_data_verified": catalog["ledger_data"]["verified"],
        "catalog_matches": catalog_matches,
        "server_key_configured": has_key,
    }
    return {
        "ok": all(checks.values()),
        "readiness": "ready" if all(checks.values()) else "not_ready",
        "readiness_checks": checks,
        "build_id": build_id,
        "package_versions": packages,
        "canonical_api_origin": CANONICAL_API_ORIGIN,
        "provider_verified": False,
    }
