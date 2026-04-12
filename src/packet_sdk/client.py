"""
The PacketClient class — main entry point for the Python SDK.

Designed to do exactly three things well: serialize requests, retry on
transient failures, and surface errors as PacketApiError instances the
caller can switch on.
"""

from __future__ import annotations

import time
from typing import Any, Mapping
from urllib.parse import quote

import httpx

from .errors import PacketApiError

DEFAULT_BASE_URL = "https://packetmail.app/api"
MAX_BACKOFF_SECONDS = 8
USER_AGENT = "packet-sdk-python/0.1.0"


class PacketClient:
    """
    Synchronous Packet API client.

    Example:

        from packet_sdk import PacketClient

        packet = PacketClient(api_key="pk_...")
        packet.messages.send(
            hostname="mail.acme.com",
            local_part="noreply",
            subject="Welcome",
            body_html="<p>Hi!</p>",
            to=["user@example.com"],
        )
    """

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = DEFAULT_BASE_URL,
        max_retries: int = 3,
        timeout_seconds: float = 30.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("PacketClient: api_key is required.")

        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._max_retries = max_retries
        self._timeout = timeout_seconds
        self._http = http_client or httpx.Client()
        self._owns_http = http_client is None

        self.messages = MessagesResource(self)
        self.analytics = AnalyticsResource(self)
        self.domains = DomainsResource(self)
        self.suppressions = SuppressionsResource(self)
        self.webhooks = WebhooksResource(self)

    def __enter__(self) -> "PacketClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying httpx client if we created it."""
        if self._owns_http:
            self._http.close()

    # ── Internal request layer ──────────────────────────────────────────────

    def _request(
        self,
        method: str,
        path: str,
        *,
        json: Mapping[str, Any] | None = None,
    ) -> Any:
        last_error: PacketApiError | None = None

        for attempt in range(1, self._max_retries + 1):
            try:
                return self._execute(method, path, json)
            except PacketApiError as error:
                last_error = error
                if error.is_unauthorized:
                    raise
                if attempt == self._max_retries:
                    raise

                # 429: respect Retry-After. Otherwise exponential backoff.
                if error.is_rate_limited and error.retry_after is not None:
                    delay = float(error.retry_after)
                else:
                    delay = min(2 ** (attempt - 1) * 0.5, MAX_BACKOFF_SECONDS)
                time.sleep(delay)
            except httpx.RequestError as e:
                if attempt == self._max_retries:
                    raise PacketApiError(
                        f"Could not reach Packet API: {e}", status=0
                    ) from e
                time.sleep(min(2 ** (attempt - 1) * 0.5, MAX_BACKOFF_SECONDS))

        # Defensive — the loop above always returns or raises.
        raise last_error or PacketApiError("Unknown error", status=0)

    def _execute(
        self,
        method: str,
        path: str,
        json_body: Mapping[str, Any] | None,
    ) -> Any:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }

        response = self._http.request(
            method,
            f"{self._base_url}{path}",
            json=json_body if json_body is not None else None,
            headers=headers,
            timeout=self._timeout,
        )

        if response.status_code == 204:
            return None

        # Best-effort parse — never fail if the body isn't JSON.
        try:
            parsed = response.json()
        except ValueError:
            parsed = response.text or None

        if 200 <= response.status_code < 300:
            return parsed

        retry_after_header = response.headers.get("Retry-After")
        retry_after = int(retry_after_header) if retry_after_header and retry_after_header.isdigit() else None

        message = "Unknown error"
        if isinstance(parsed, dict) and "message" in parsed:
            message = str(parsed["message"])
        else:
            message = f"{response.status_code} response from Packet API"

        raise PacketApiError(
            message,
            status=response.status_code,
            retry_after=retry_after,
            body=parsed,
        )


# ── Resource classes ──────────────────────────────────────────────────────


class MessagesResource:
    def __init__(self, client: PacketClient) -> None:
        self._client = client

    def send(self, **input: Any) -> dict[str, Any]:
        """Queue an outbound message. See the OpenAPI spec for the input schema."""
        return self._client._request("POST", "/v1/messages", json=input) or {}


class AnalyticsResource:
    def __init__(self, client: PacketClient) -> None:
        self._client = client

    def summary(self) -> dict[str, Any]:
        """Returns event counts grouped by type for the configured retention window."""
        return self._client._request("GET", "/v1/analytics/summary") or {}


class DomainsResource:
    def __init__(self, client: PacketClient) -> None:
        self._client = client

    def list(self) -> list[dict[str, Any]]:
        return self._client._request("GET", "/v1/domains") or []

    def create(self, *, hostname: str, dkim_selector: str | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {"hostname": hostname}
        if dkim_selector:
            body["dkim_selector"] = dkim_selector
        return self._client._request("POST", "/v1/domains", json=body) or {}

    def get(self, id: int) -> dict[str, Any]:
        return self._client._request("GET", f"/v1/domains/{id}") or {}

    def delete(self, id: int) -> None:
        self._client._request("DELETE", f"/v1/domains/{id}")


class SuppressionsResource:
    def __init__(self, client: PacketClient) -> None:
        self._client = client

    def add(self, email: str, reason: str = "manual") -> dict[str, Any]:
        return self._client._request(
            "POST", "/v1/suppressions", json={"email": email, "reason": reason}
        ) or {}

    def bulk(self, emails: list[str], reason: str = "bulk_import") -> dict[str, int]:
        result = self._client._request(
            "POST", "/v1/suppressions/bulk", json={"emails": emails, "reason": reason}
        ) or {}
        return {
            "added": int(result.get("added", 0)),
            "total": int(result.get("total", 0)),
        }

    def check(self, email: str) -> dict[str, Any]:
        return self._client._request(
            "GET", f"/v1/suppressions/check?email={quote(email)}"
        ) or {"email": email, "suppressed": False}

    def remove(self, email: str) -> None:
        self._client._request("DELETE", f"/v1/suppressions/{quote(email, safe='')}")


class WebhooksResource:
    def __init__(self, client: PacketClient) -> None:
        self._client = client

    def list(self) -> list[dict[str, Any]]:
        return self._client._request("GET", "/v1/webhooks") or []

    def create(self, **input: Any) -> dict[str, Any]:
        return self._client._request("POST", "/v1/webhooks", json=input) or {}

    def delete(self, id: int) -> None:
        self._client._request("DELETE", f"/v1/webhooks/{id}")

    def test(self, id: int) -> dict[str, Any]:
        return self._client._request("POST", f"/v1/webhooks/{id}/test") or {}

    def rotate_secret(self, id: int) -> dict[str, Any]:
        """
        Generate a new HMAC signing secret. Returns the new plaintext value
        and the timestamp at which the previous secret stops being valid.
        The previous secret stays usable for 24 hours so you can roll your
        verifier code without dropping events.
        """
        return self._client._request("POST", f"/v1/webhooks/{id}/rotate-secret") or {}
