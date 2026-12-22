---
title: Exergy Factor API
emoji: ⚡
colorFrom: green
colorTo: blue
sdk: docker
app_port: 7860
license: mit
---

# Exergy Factor API

Public, deterministic HTTP access to the
[`quantity-and-quality`](https://pypi.org/project/quantity-and-quality/) calculation
kernel used by [exergyfactor.com](https://www.exergyfactor.com/).

- Interactive OpenAPI documentation: `/docs`
- Health check: `/v1/health`
- API base URL: `https://api.exergyfactor.com/v1`
- Advisor readiness: `https://api.exergyfactor.com/v1/advisor/status`

The deterministic HTTP endpoints do not require an API key. Results retain the
package's units, reference conditions, basis, boundary, Fidelity Tier,
assumptions, and warnings.

## Render deployment

The repository root contains a `render.yaml` Blueprint for a free Render web
service. Connect this repository in Render with **New → Blueprint**, review the
single `exergy-factor-api` web service, and deploy it on the selected plan.
Render will build the Docker image from this directory and expose the health
check at `/v1/health`. The service is intended for low-volume public use; the
calculator remains available without the hosted API.

The public custom domain is:

```text
https://api.exergyfactor.com/v1
```

Use only `api.exergyfactor.com` in public clients. The legacy Render hostname
redirects to it with HTTP 308, except for the liveness probe at `/v1/health`.
The image does not expose Streamable HTTP MCP; use the packages' stdio commands.

## Advisor release checks

Configure `OPENROUTER_API_KEY` in the host's secret settings for the browser's
no-user-key chat. Programmatic clients can supply a provider key as a Bearer or
`X-OpenRouter-Key` header; the website does not offer BYOK. Never put secrets in
the image, public frontend, or status request.

Set `ADVISOR_BUILD_ID` to the full commit SHA being deployed as a build argument.
On Render, `RENDER_GIT_COMMIT` is the fallback when there is no override. Do
not set an override to the base of a dirty checkout or leave a stale override
when rolling back. A missing or malformed commit ID is not release-ready.
Status is HTTP 200 only when the build is identified, the pinned
package versions and the 51-direct/60-total catalog match, the loaded Ledger
matches the published `v0.4.3` SQLite checksum and row count, and a server key is
configured. Otherwise status returns 503 with the failed checks. This is local
readiness, not credential validity or live-chat acceptance. After an authorized
deployment, verify status on the public host, then separately run a controlled
tool-backed browser turn, attachment/download and actionable provider error.
Do not infer chat acceptance from a 200 status or a successful mocked turn.

For an unpublished release candidate, build with BuildKit and
`--build-arg ADVISOR_LOCAL_WHEELS=1` after placing the five verified server
wheels in `wheelhouse/` under this Docker build context. The five exact wheel
files are required; only their dependencies are installed from the index.
Leave the flag off only when the exact pins are available in the intended
index. The loaded Ledger SQLite is pinned and verified in both build modes.
Keep `fonts/` (including the redistribution notice) in the Docker context.

Engineering recipes calculate and return results without writing artifacts.
Advisor workspace tools generate requested downloads separately. Live data
tools may contact public providers and populate local caches. New uploads and
carried files share a limit of 28,000,000 base64 characters, with at most 8
uploads, 16 workspace files, and 10 MiB of decoded data per file.
