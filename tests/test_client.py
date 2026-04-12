"""Tests for the Packet Python SDK. Uses pytest-httpx for mocking."""

from __future__ import annotations

import json

import httpx
import pytest

from packet_sdk import PacketApiError, PacketClient


def make_client(
    handler,
    *,
    base_url: str = "https://api.test/api",
    max_retries: int = 3,
) -> PacketClient:
    """Build a client wired against an httpx MockTransport."""
    transport = httpx.MockTransport(handler)
    return PacketClient(
        api_key="pk_test",
        base_url=base_url,
        max_retries=max_retries,
        http_client=httpx.Client(transport=transport),
    )


# ── Constructor ──────────────────────────────────────────────────────────


def test_constructor_rejects_empty_api_key() -> None:
    with pytest.raises(ValueError, match="api_key is required"):
        PacketClient(api_key="")


# ── Auth header on every request ─────────────────────────────────────────


def test_sends_bearer_token_and_user_agent() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json={"since": "now", "events_by_type": {}})

    client = make_client(handler)
    client.analytics.summary()

    assert len(captured) == 1
    assert captured[0].headers["authorization"] == "Bearer pk_test"
    assert captured[0].headers["user-agent"].startswith("packet-sdk-python/")


# ── messages.send body serialization ─────────────────────────────────────


def test_messages_send_serializes_json_body() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            201,
            json={
                "id": 42,
                "status": "queued",
                "recipient_count": 1,
                "created_at": "now",
            },
        )

    client = make_client(handler)
    result = client.messages.send(
        hostname="example.com",
        local_part="noreply",
        subject="Hi",
        to=["user@example.com"],
    )

    assert result["id"] == 42
    sent = json.loads(captured[0].content)
    assert sent["hostname"] == "example.com"
    assert sent["to"] == ["user@example.com"]


# ── 204 responses ────────────────────────────────────────────────────────


def test_returns_none_for_204_responses() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(204)

    client = make_client(handler, max_retries=1)
    # Should not raise.
    client.domains.delete(1)


# ── 401 short-circuits without retries ───────────────────────────────────


def test_throws_packet_api_error_on_401_without_retrying() -> None:
    call_count = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        call_count["n"] += 1
        return httpx.Response(401, json={"message": "Unauthorized"})

    client = make_client(handler, max_retries=5)

    with pytest.raises(PacketApiError) as exc_info:
        client.domains.list()

    assert exc_info.value.status == 401
    assert exc_info.value.is_unauthorized is True
    assert call_count["n"] == 1, "Auth failures must not be retried"


# ── 5xx retries and eventually succeeds ──────────────────────────────────


def test_retries_5xx_and_eventually_succeeds() -> None:
    call_count = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        call_count["n"] += 1
        if call_count["n"] < 3:
            return httpx.Response(503, json={"message": "try again"})
        return httpx.Response(200, json={"since": "now", "events_by_type": {"delivered": 1}})

    client = make_client(handler, max_retries=5)
    result = client.analytics.summary()

    assert result["events_by_type"]["delivered"] == 1
    assert call_count["n"] == 3


# ── 429 surfaces retry_after and is_rate_limited ─────────────────────────


def test_429_surfaces_retry_after(monkeypatch) -> None:
    # Patch sleep so the test doesn't actually wait.
    monkeypatch.setattr("packet_sdk.client.time.sleep", lambda *_: None)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            json={"message": "slow down", "retry_after": 1},
            headers={"Retry-After": "1"},
        )

    client = make_client(handler, max_retries=2)

    with pytest.raises(PacketApiError) as exc_info:
        client.analytics.summary()

    assert exc_info.value.is_rate_limited is True
    assert exc_info.value.retry_after == 1


# ── URL encoding for path params with @ and + ────────────────────────────


def test_url_encodes_special_characters_in_path_params() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(204)

    client = make_client(handler, max_retries=1)
    client.suppressions.remove("user+test@example.com")

    url = str(captured[0].url)
    assert "user%2Btest%40example.com" in url


# ── Custom base_url ──────────────────────────────────────────────────────


def test_uses_configured_base_url() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json={"since": "now", "events_by_type": {}})

    client = make_client(handler, base_url="https://staging.packetmail.app/api/")
    client.analytics.summary()

    url = str(captured[0].url)
    assert url.startswith("https://staging.packetmail.app/api/v1/")


# ── webhooks.rotate_secret ───────────────────────────────────────────────


def test_rotate_secret_returns_new_value() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": 7,
                "secret": "whsec_new_value",
                "previous_secret_expires_at": "2026-04-13T18:00:00Z",
                "grace_hours": 24,
            },
        )

    client = make_client(handler)
    result = client.webhooks.rotate_secret(7)

    assert result["secret"] == "whsec_new_value"
    assert result["grace_hours"] == 24
