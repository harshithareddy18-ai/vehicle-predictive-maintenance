"""HTTP client the dashboard uses for every platform feature.

The dashboard never queries the platform tables directly: all reads and
writes go through the FastAPI backend, so the backend's authentication,
role checks and ownership rules apply to the UI too.

VPM_API_URL         backend base URL (default http://127.0.0.1:8000)
VPM_DASHBOARD_INPROCESS=1   call the FastAPI app in-process (tests / demo
                    without a separate API server); same code path, same rules.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import httpx

DEFAULT_API_URL = "http://127.0.0.1:8000"
TIMEOUT = httpx.Timeout(60.0, connect=5.0)


@dataclass
class ApiError(Exception):
    status: int
    message: str
    details: object = None

    def __str__(self) -> str:
        return self.message


_inprocess_client = None


def _transport_client() -> httpx.Client:
    global _inprocess_client
    if os.getenv("VPM_DASHBOARD_INPROCESS") == "1":
        if _inprocess_client is None:
            from fastapi.testclient import TestClient

            from backend.main import app
            _inprocess_client = TestClient(app, raise_server_exceptions=False)
        return _inprocess_client
    return httpx.Client(base_url=api_url(), timeout=TIMEOUT)


def api_url() -> str:
    return os.getenv("VPM_API_URL", DEFAULT_API_URL).rstrip("/")


def _message(response: httpx.Response) -> tuple[str, object]:
    try:
        body = response.json()
    except ValueError:
        return f"Request failed (HTTP {response.status_code}).", None
    detail = body.get("detail") if isinstance(body, dict) else body
    if isinstance(detail, list):  # pydantic validation errors
        parts = []
        for item in detail:
            field = ".".join(str(x) for x in item.get("loc", [])[1:]) or "input"
            parts.append(f"{field}: {item.get('msg', 'invalid value')}")
        return "; ".join(parts), detail
    if isinstance(detail, dict):
        return str(detail.get("message", detail)), detail
    return str(detail or f"Request failed (HTTP {response.status_code})."), body


class ApiClient:
    def __init__(self, token: str | None = None):
        self.token = token

    def request(self, method: str, path: str, *, json=None, params=None, files=None, raw: bool = False):
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        client = _transport_client()
        try:
            response = client.request(method, path, json=json, params=params, files=files, headers=headers)
        except httpx.HTTPError:
            raise ApiError(0, f"The backend API is not reachable at {api_url()}. "
                              "Start it with `uvicorn backend.main:app` and refresh.") from None
        finally:
            if client is not _inprocess_client:
                client.close()
        if response.status_code >= 400:
            message, details = _message(response)
            raise ApiError(response.status_code, message, details)
        if raw:
            return response.content
        if response.status_code == 204 or not response.content:
            return None
        return response.json()

    def get(self, path, **params):
        return self.request("GET", path, params={k: v for k, v in params.items() if v not in (None, "")})

    def post(self, path, json=None):
        return self.request("POST", path, json=json)

    def patch(self, path, json=None):
        return self.request("PATCH", path, json=json)

    def put(self, path, json=None):
        return self.request("PUT", path, json=json)

    def delete(self, path):
        return self.request("DELETE", path)

    def upload(self, path, filename: str, content: bytes):
        return self.request("POST", path, files={"file": (filename, content, "text/csv")})

    def download(self, path, **params):
        return self.request("GET", path, params=params, raw=True)
