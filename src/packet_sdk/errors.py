"""Exception types for the Packet SDK."""

from __future__ import annotations

from typing import Any


class PacketApiError(Exception):
    """
    Raised for any non-2xx response from the Packet API.

    Carries the HTTP status, the parsed body (where available), and the
    ``Retry-After`` value for 429 responses so callers can implement custom
    backoff if they want to override the SDK's automatic retry.
    """

    def __init__(
        self,
        message: str,
        status: int,
        retry_after: int | None = None,
        body: Any = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after
        self.body = body

    @property
    def is_rate_limited(self) -> bool:
        """True when this error was a 429 from per-token rate limiting."""
        return self.status == 429

    @property
    def is_unauthorized(self) -> bool:
        """True when the credential was rejected. Don't retry these."""
        return self.status in (401, 403)

    @property
    def is_validation_error(self) -> bool:
        """True when the request body failed validation."""
        return self.status == 422
