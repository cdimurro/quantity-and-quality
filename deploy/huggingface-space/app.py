"""Production wrapper for the public Exergy Factor API & Energy Advisor deployment."""

import os
from urllib.parse import quote

# quantity-and-quality >=0.14 uses a stdio-only MCP server without streamable_http_app.
os.environ["QQ_MCP_HTTP_ENABLED"] = "0"

from advisor_release import CANONICAL_API_ORIGIN
from advisor_router import router as advisor_router
from fastapi import Request
from fastapi.responses import RedirectResponse

from quantity_quality.api_server import app

_LEGACY_API_HOST = "exergy-factor-api.onrender.com"

_DISABLED_PUBLIC_BETA_PATHS = {
    "/health",
    "/v1/registry",
    "/v1/tiers",
    "/v1/reference-examples",
    "/v1/reference-examples/{reference_id}",
    "/v1/schema",
    "/v1/report",
    "/v1/parse",
    "/v1/calc/thermal",
    "/v1/calc/cooling",
    "/v1/calc/solar",
    "/v1/calc/fuel",
    "/v1/calc/fission",
    "/v1/compare",
    "/v1/validate",
    "/v1/export/web-data",
    "/v1/api-keys/request",
    "/v1/api-keys/revoke",
}

# This deployment is intentionally keyless and exposes one small, stable
# contract. Keep the reusable package surface intact while removing legacy
# compatibility routes and optional key-management routes from this public
# process. The package's local API can still expose those routes for migrations.
app.router.routes = [
    route
    for route in app.router.routes
    if getattr(route, "path", None) not in _DISABLED_PUBLIC_BETA_PATHS
]

app.include_router(advisor_router)


@app.middleware("http")
async def canonical_api_host(request: Request, call_next):
    if (
        request.url.hostname == _LEGACY_API_HOST
        and request.url.path != "/v1/health"
        and request.method != "OPTIONS"
    ):
        query = "?" + request.url.query if request.url.query else ""
        raw_path = request.scope.get("raw_path")
        path = raw_path.decode("ascii") if raw_path else quote(request.url.path)
        return RedirectResponse(CANONICAL_API_ORIGIN + path + query, status_code=308)
    return await call_next(request)


@app.get("/", include_in_schema=False)
def service_root() -> dict[str, str]:
    return {
        "service": "exergy-factor-api",
        "status": "ok",
        "documentation": "/docs",
        "health": "/v1/health",
        "advisor": "/v1/advisor/status",
        "api_base": "/v1",
        "authentication": "none (public beta)",
        "source": "https://github.com/cdimurro/quantity-and-quality",
    }
