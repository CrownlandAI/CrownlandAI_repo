import importlib
import os
import sys
from contextlib import contextmanager

from starlette.testclient import TestClient


@contextmanager
def _reload_gateway_asgi(*, token: str | None = None, allow_unauth: bool = False):
    """
    Reload the gateway ASGI module with a fresh view of the metrics env vars.
    """

    env_backup = {
        "PROMETHEUS_METRICS_TOKEN": os.environ.get("PROMETHEUS_METRICS_TOKEN"),
        "PROMETHEUS_METRICS_ALLOW_UNAUTH": os.environ.get("PROMETHEUS_METRICS_ALLOW_UNAUTH"),
    }
    try:
        if token is None:
            os.environ.pop("PROMETHEUS_METRICS_TOKEN", None)
        else:
            os.environ["PROMETHEUS_METRICS_TOKEN"] = token
        if allow_unauth:
            os.environ["PROMETHEUS_METRICS_ALLOW_UNAUTH"] = "1"
        else:
            os.environ.pop("PROMETHEUS_METRICS_ALLOW_UNAUTH", None)

        sys.modules.pop("apps.gateway.asgi", None)
        module = importlib.import_module("apps.gateway.asgi")
        yield module
    finally:
        for key, value in env_backup.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        sys.modules.pop("apps.gateway.asgi", None)
        importlib.import_module("apps.gateway.asgi")


def test_metrics_requires_token_when_configured():
    with _reload_gateway_asgi(token="test-token") as module, TestClient(module.app) as client:
        response = client.get("/metrics")
        assert response.status_code == 401
        assert response.headers.get("www-authenticate") == 'Bearer realm="metrics"'


def test_metrics_accepts_valid_bearer_token():
    with _reload_gateway_asgi(token="another-token") as module, TestClient(module.app) as client:
        response = client.get("/metrics", headers={"Authorization": "Bearer another-token"})
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/plain")
        assert "crownland_asr_latency_seconds" in response.text


def test_metrics_returns_503_when_token_missing_and_not_allowed():
    with _reload_gateway_asgi(token=None, allow_unauth=False) as module, TestClient(module.app) as client:
        response = client.get("/metrics")
        assert response.status_code == 503


def test_metrics_can_be_disabled_without_token_in_dev_mode():
    with _reload_gateway_asgi(token=None, allow_unauth=True) as module, TestClient(module.app) as client:
        response = client.get("/metrics")
        assert response.status_code == 200
