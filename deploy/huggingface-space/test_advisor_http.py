"""Local HTTP contract checks with a fixed, non-network provider transport."""

import base64
import io
import json

import httpx
from fastapi.testclient import TestClient
from pypdf import PdfReader
from test_advisor import app


def _frames(response):
    return [
        (lines[0][7:], json.loads(lines[1][6:]))
        for frame in response.text.strip().split("\n\n")
        if (lines := frame.splitlines()) and len(lines) == 2
    ]


def _tool(name, args):
    return {
        "tool_calls": [
            {
                "index": 0,
                "id": f"controlled-{name}",
                "function": {"name": name, "arguments": json.dumps(args)},
            }
        ]
    }


def test_http_upload_then_request_pdf_using_prior_workspace(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "local-controlled-key")
    original = httpx.AsyncClient
    body_lines = [f"Record {i:02}: pressure and temperature." for i in range(70)]
    pdf_text = "# Bilan d’énergie — ΔT\n\n## Résultats\nCO₂e; 80 °C; €41/MWh\n" + "\n".join(
        body_lines
    )
    responses = iter(
        [
            _tool("read_workspace_file", {"filename": "plant.csv"}),
            {"content": "The boiler is listed at 90 °C."},
            _tool("read_workspace_file", {"filename": "plant.csv"}),
            _tool("create_file", {"filename": "brief.pdf", "content": pdf_text}),
            {"content": "[Download brief.pdf](artifact://brief.pdf)"},
        ]
    )
    seen = []

    def provider(request):
        seen.append(json.loads(request.content))
        assert request.headers["Authorization"] == "Bearer local-controlled-key"
        outgoing = next(responses)
        finish = "tool_calls" if "tool_calls" in outgoing else "stop"
        body = json.dumps({"choices": [{"delta": outgoing, "finish_reason": finish}]})
        return httpx.Response(200, text=f"data: {body}\n\ndata: [DONE]\n\n")

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(provider), **kwargs),
    )
    client = TestClient(app, base_url="https://api.exergyfactor.com")
    file = {
        "name": "plant.csv",
        "mime_type": "text/csv",
        "content_base64": base64.b64encode(b"stream,temp_c\nBoiler,90\n").decode("ascii"),
    }
    user = {"role": "user", "content": "Read this CSV."}
    first = client.post("/v1/advisor/chat", json={"messages": [user], "attachments": [file]})
    assert first.status_code == 200
    assert first.headers["content-type"].startswith("text/event-stream")
    assert any(name == "tool_result" and data["ok"] for name, data in _frames(first))
    assert "Boiler,90" in json.dumps(seen[1]["messages"])

    second = client.post(
        "/v1/advisor/chat",
        json={
            "messages": [
                user,
                {"role": "assistant", "content": "The boiler is listed at 90 °C."},
                {"role": "user", "content": "Export my prior readings to a PDF."},
            ],
            "workspace_files": [file],
        },
    )
    assert second.status_code == 200
    frames = _frames(second)
    assert all(data["ok"] for name, data in frames if name == "tool_result")
    assert "Boiler,90" in json.dumps(seen[3]["messages"])
    artifact = next(data for name, data in frames if name == "artifact")
    assert artifact["filename"] == "brief.pdf"
    assert artifact["mime_type"] == "application/pdf"
    reader = PdfReader(io.BytesIO(base64.b64decode(artifact["content_base64"])))
    assert len(reader.pages) == 2
    assert "\n".join(page.extract_text() for page in reader.pages).splitlines() == [
        "Bilan d’énergie — ΔT",
        "Résultats",
        "CO₂e; 80 °C; €41/MWh",
        *body_lines,
    ]
    assert frames[-1][0] == "done"


def test_http_attachment_limits_missing_key_and_provider_error(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    client = TestClient(app, base_url="https://api.exergyfactor.com")
    payload = {"messages": [{"role": "user", "content": "Controlled test."}]}
    missing = client.post("/v1/advisor/chat", json=payload)
    assert missing.status_code == 503
    assert "Settings" not in missing.text

    current = {"name": "current.bin", "content_base64": "A" * 9_333_336}
    prior = {"name": "prior.bin", "content_base64": "A" * 9_333_336}
    oversize = client.post(
        "/v1/advisor/chat",
        json={**payload, "attachments": [current], "workspace_files": [prior, prior]},
    )
    assert oversize.status_code == 413
    assert "workspace files" in oversize.json()["detail"]
    big_file = client.post(
        "/v1/advisor/chat",
        json={**payload, "attachments": [{"name": "big.bin", "content_base64": "A" * 13_981_016}]},
    )
    assert big_file.status_code == 413
    assert "10 MiB" in big_file.json()["detail"]

    monkeypatch.setenv("OPENROUTER_API_KEY", "local-controlled-key")
    original = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: original(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(401, text=request.headers["Authorization"])
            ),
            **kwargs,
        ),
    )
    failed = client.post("/v1/advisor/chat", json=payload)
    assert failed.status_code == 200
    assert dict(_frames(failed))["error"]["code"] == "upstream_401"
    assert "local-controlled-key" not in failed.text
