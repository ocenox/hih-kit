"""Minimal JSON client for the hih-server REST API (`/api/v1`) on top of urllib.

Errors follow the server's envelope `{error, guard?, conflicting_hih?, message, details?}`:
422 rule violation, 409 `stale_version`, 412 missing or wrong `If-Match`, 403 policy or scope,
404 not found, 401 key missing/invalid. Network problems raise `ServerUnreachable`.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from . import __version__, spec
from .credentials import mask
from .store.common import RuleError, ServerUnreachable, StoreError

API_PREFIX = "/api/v1"
TIMEOUT = 20.0


@dataclass
class Response:
    status: int
    data: object
    headers: dict[str, str]

    @property
    def etag(self) -> str | None:
        return self.headers.get("etag")


class ApiError(StoreError):
    """Unexpected HTTP error (CLI exit code 3)."""

    def __init__(self, message: str, status: int, body: dict | None = None):
        super().__init__(message)
        self.status = status
        self.body = body or {}


def _known_code(code: str) -> bool:
    return spec.error_text(code) != code


def unwrap(data):
    """Laravel resources wrap payloads in `data`; HIH documents never have a top-level `data` key."""
    if isinstance(data, dict) and "data" in data and "id" not in data:
        return data["data"]
    return data


class Client:
    def __init__(self, base_url: str, key: str | None, timeout: float = TIMEOUT):
        self.base_url = base_url.rstrip("/")
        self.key = key
        self.timeout = timeout

    def url(self, path: str, query: dict | None = None) -> str:
        url = f"{self.base_url}{API_PREFIX}{path}"
        if query:
            q = {k: v for k, v in query.items() if v is not None and v != ""}
            if q:
                url += "?" + urllib.parse.urlencode(q)
        return url

    def request(
        self,
        method: str,
        path: str,
        body=None,
        query: dict | None = None,
        if_match: str | None = None,
    ) -> Response:
        if not self.key:
            raise StoreError(f"No API key for {self.base_url}: run `hih login` or set HIH_API_KEY.")
        headers = {
            "Accept": "application/json",
            "Authorization": f"Bearer {self.key}",
            "User-Agent": f"hih-kit/{__version__}",
        }
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if if_match:
            headers["If-Match"] = if_match
        req = urllib.request.Request(self.url(path, query), data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return Response(resp.status, _decode(resp.read()), _headers(resp.headers))
        except urllib.error.HTTPError as e:
            raise self._error(e.code, _decode(e.read()), method, path) from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            reason = getattr(e, "reason", e)
            raise ServerUnreachable(
                f"Server {self.base_url} not reachable ({reason}). In server mode you cannot write offline; "
                "there is no local copy and no write cache."
            ) from None

    def get(self, path: str, query: dict | None = None) -> Response:
        return self.request("GET", path, query=query)

    def post(self, path: str, body=None, if_match: str | None = None) -> Response:
        return self.request("POST", path, body=body if body is not None else {}, if_match=if_match)

    def put(self, path: str, body) -> Response:
        return self.request("PUT", path, body=body)

    def patch(self, path: str, body, if_match: str | None = None) -> Response:
        return self.request("PATCH", path, body=body, if_match=if_match)

    def _error(self, status: int, body, method: str, path: str) -> Exception:
        env = body if isinstance(body, dict) else {}
        code = str(env.get("error") or "")
        message = str(env.get("message") or "").replace(self.key or "\0", mask(self.key))
        details = env.get("details")
        if isinstance(details, (dict, list)):
            details = json.dumps(details, ensure_ascii=False)
        result: dict = {"error": code or f"http_{status}"}
        for k in ("guard", "conflicting_hih"):
            if env.get(k):
                result[k] = env[k]
        extra = details or ("" if _known_code(code) else message)
        if extra:
            result["details"] = extra
        if status == 401:
            return ApiError(
                f"Server rejects the API key ({mask(self.key)}): {message or 'not logged in'}. "
                "Log in again with `hih login`.",
                status,
                env,
            )
        if status == 404:
            return ApiError(f"Not found: {method} {path}" + (f" ({message})" if message else ""), status, env)
        if status in (403, 409, 422) or (status == 412 and code):
            if status == 403 and not code:
                result["error"] = "forbidden"
            return RuleError(result)
        if status == 412:
            return ApiError(f"Version check failed (If-Match): {message or 'HTTP 412'}", status, env)
        return ApiError(
            f"Server error on {method} {path}: HTTP {status}" + (f" ({message})" if message else ""), status, env
        )


def _decode(raw: bytes):
    if not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {"message": raw.decode("utf-8", "replace")[:500]}


def _headers(msg) -> dict[str, str]:
    return {k.lower(): v for k, v in msg.items()}
