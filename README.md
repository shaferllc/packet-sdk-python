# packet-sdk

Official Python client for [Packet](https://packetmail.app) — the deliverability-focused transactional email platform.

```bash
pip install packet-sdk
```

## Quick start

```python
import os
from packet_sdk import PacketClient

packet = PacketClient(api_key=os.environ["PACKET_API_KEY"])

# Send a message
packet.messages.send(
    hostname="mail.acme.com",
    local_part="noreply",
    subject="Welcome to Acme",
    body_html="<p>Hi there!</p>",
    to=["customer@example.com"],
    meta={"campaign": "welcome-2026"},
)
```

The client is a regular synchronous httpx-backed object. Use it as a context manager to clean up the underlying transport:

```python
with PacketClient(api_key=...) as packet:
    packet.messages.send(...)
```

## What's included

- `packet.messages.send(**input)` — queue a transactional or marketing message
- `packet.analytics.summary()` — event counts (delivered, bounced, opened, clicked, …) for the retention window
- `packet.domains.list() / get(id) / create(...) / delete(id)` — manage sending domains
- `packet.suppressions.add(email) / bulk(emails) / check(email) / remove(email)` — recipient consent
- `packet.webhooks.list() / create(...) / delete(id) / test(id) / rotate_secret(id)` — outbound event delivery
- `packet_sdk.PacketApiError` with `.is_rate_limited`, `.is_unauthorized`, `.is_validation_error`, `.retry_after`, `.status`, `.body`

## Behavior

- **Retries.** 5xx and 429 responses are retried up to `max_retries` (default 3) with exponential backoff. 429 responses honor the server's `Retry-After` header. 4xx responses other than 429 are **not** retried — including 401/403, which are surfaced to the caller immediately.
- **Timeouts.** Each request has a default 30-second timeout (`timeout_seconds`).
- **Auth.** Every request carries `Authorization: Bearer <api_key>`. Get a token from **Settings → API keys** in the Packet dashboard.
- **Per-token rate limits.** Packet enforces a per-minute cap on every API key, sized by your plan tier. Exceeding it returns 429 with `Retry-After`. The SDK retries automatically.
- **Custom HTTP client.** Pass your own `httpx.Client` (with whatever transport, headers, or middleware you want) via the `http_client` constructor option for testing or instrumentation.

## Configuration

```python
PacketClient(
    api_key="pk_...",                           # required
    base_url="https://packetmail.app/api",      # default
    max_retries=3,
    timeout_seconds=30.0,
    http_client=my_httpx_client,                # optional
)
```

## Error handling

```python
from packet_sdk import PacketApiError

try:
    packet.messages.send(...)
except PacketApiError as e:
    if e.is_unauthorized:
        ...  # bad API key — fix the credential
    elif e.is_rate_limited:
        ...  # 429 — wait e.retry_after seconds and retry
    elif e.is_validation_error:
        ...  # 422 — inspect e.body for field errors
    else:
        ...  # 4xx / 5xx — log e.status and e.body
```

## Building from source

```bash
cd sdks/python
pip install -e ".[dev]"
pytest
```

## Versioning

This package tracks the Packet API at version `v1`. Breaking API changes will move to `v2` and ship as a major version of this package.
