"""Exercise independent MCP/REST startup without Docker or external requests."""

import importlib.util
from pathlib import Path

import httpx
import pytest


def verifier():
    path = Path(__file__).resolve().parents[2] / "scripts/verify_container.py"
    spec = importlib.util.spec_from_file_location("container_verifier", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_waits_for_rest_after_mcp_is_ready(monkeypatch):
    module = verifier()
    rest_responses = iter([502, 503, 200])
    calls, waits = [], []

    def respond(request):
        calls.append(request.url.path)
        status = next(rest_responses) if request.url.path == "/api/ready" else 200
        # nginx returns HTML, not JSON, while its REST upstream starts.
        return httpx.Response(status, text="<html>Bad Gateway</html>")

    monkeypatch.setattr(module, "sleep", waits.append)
    with httpx.Client(
        base_url="http://synthetic.test", transport=httpx.MockTransport(respond)
    ) as client:
        module.wait_for_ready(client, attempts=3)
    assert calls == ["/readyz", "/api/ready"] * 3
    assert waits == [0.5, 0.5]


def test_waits_for_mcp_as_well(monkeypatch):
    module = verifier()
    responses = iter([503, 200, 200])
    calls = []

    def respond(request):
        calls.append(request.url.path)
        return httpx.Response(next(responses))

    monkeypatch.setattr(module, "sleep", lambda _: None)
    with httpx.Client(
        base_url="http://synthetic.test", transport=httpx.MockTransport(respond)
    ) as client:
        module.wait_for_ready(client, attempts=2)
    assert calls == ["/readyz", "/readyz", "/api/ready"]


def test_timeout_fails_closed_without_response_or_credentials(monkeypatch):
    module = verifier()
    calls = []

    def respond(request):
        calls.append(request.url.path)
        if request.url.path == "/api/ready":
            raise httpx.ConnectError("private provider details", request=request)
        return httpx.Response(200)

    monkeypatch.setattr(module, "sleep", lambda _: None)
    with (
        httpx.Client(
            base_url="http://synthetic.test", transport=httpx.MockTransport(respond)
        ) as client,
        pytest.raises(RuntimeError, match="^MCP and REST readiness timed out$"),
    ):
        module.wait_for_ready(client, attempts=2)
    assert calls == ["/readyz", "/api/ready"] * 2
