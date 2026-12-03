"""HTTP API: /health, CORS, and the guard on the temporary debug endpoint."""

import json

import httpx
from fastapi.testclient import TestClient

from app.main import create_app
from app.settings import load_settings
from tests.conftest import (
    OPENROUTER,
    FakeEmbedder,
    FakeProviders,
    confidence_model,
    knn_index,
    make_env,
    ok,
)


def _client(tmp_path, fake: FakeProviders | None = None, **env) -> TestClient:
    settings = load_settings(env=make_env(tmp_path, **env))
    http = httpx.AsyncClient(transport=httpx.MockTransport((fake or FakeProviders()).handler))
    app = create_app(
        settings,
        http_client=http,
        embedder=FakeEmbedder(),
        knn=knn_index(),
        confidence=confidence_model(),
    )
    return TestClient(app)


def test_health(tmp_path):
    with _client(tmp_path, render_git_commit="abcdef1234") as api:
        response = api.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["version"] == "0.1.0"
    assert body["commit"] == "abcdef1"
    assert "memory_mb" in body and "peak_memory_mb" in body  # null where /proc is missing


def test_cors_allows_the_configured_origin_only(tmp_path):
    with _client(tmp_path, allowed_origins="https://ui.example") as api:
        allowed = api.get("/health", headers={"Origin": "https://ui.example"})
        other = api.get("/health", headers={"Origin": "https://evil.example"})
    assert allowed.headers["access-control-allow-origin"] == "https://ui.example"
    assert "X-NeuroRoute-Trace" in allowed.headers["access-control-expose-headers"]
    assert "access-control-allow-origin" not in other.headers


def test_debug_endpoint_does_not_exist_without_a_token(tmp_path):
    with _client(tmp_path) as api:
        response = api.post("/v1/debug/complete", json={"role": "S", "prompt": "hi"})
    assert response.status_code == 404


def test_debug_endpoint_rejects_a_wrong_token(tmp_path):
    with _client(tmp_path, debug_token="right") as api:
        missing = api.post("/v1/debug/complete", json={"role": "S", "prompt": "hi"})
        wrong = api.post(
            "/v1/debug/complete",
            json={"role": "S", "prompt": "hi"},
            headers={"X-Debug-Token": "wrong"},
        )
    assert missing.status_code == 401
    assert wrong.status_code == 401


def test_debug_endpoint_calls_one_role(tmp_path):
    fake = FakeProviders()
    fake.add(OPENROUTER, ok(prompt_tokens=20, completion_tokens=30, reasoning_tokens=10))
    with _client(tmp_path, fake, debug_token="right") as api:
        response = api.post(
            "/v1/debug/complete",
            json={"role": "S", "prompt": "hi"},
            headers={"X-Debug-Token": "right"},
        )
    assert response.status_code == 200
    body = response.json()
    assert body["model"] == "openrouter/openai/gpt-oss-20b"
    assert body["tokens_in"] == 20
    assert body["tokens_out"] == 30
    assert body["reasoning_tokens"] == 10
    assert body["cost_usd"] > 0
    assert body["cached"] is False


def test_debug_endpoint_reports_provider_failure_as_502(tmp_path):
    fake = FakeProviders()
    fake.add(OPENROUTER, httpx.Response(400, json={"error": {"message": "bad"}}))
    with _client(tmp_path, fake, debug_token="right") as api:
        response = api.post(
            "/v1/debug/complete",
            json={"role": "S", "prompt": "hi"},
            headers={"X-Debug-Token": "right"},
        )
    assert response.status_code == 502


def test_benchmark_serves_the_committed_results(tmp_path, monkeypatch):
    from app.api import benchmark

    accuracy = {"value": 0.9, "label": "measured"}
    results = {"schema": 1, "configs": {"fixed_L_rag": {"accuracy": accuracy}}}
    path = tmp_path / "results.json"
    path.write_text(json.dumps(results), encoding="utf-8")
    monkeypatch.setattr(benchmark, "RESULTS_PATH", path)
    with _client(tmp_path) as api:
        assert api.get("/v1/benchmark").json() == results
    monkeypatch.setattr(benchmark, "RESULTS_PATH", tmp_path / "missing.json")
    with _client(tmp_path) as api:
        response = api.get("/v1/benchmark")
    assert response.status_code == 404 and "analyze.py" in response.json()["detail"]
