"""
Official Python client for the Packet email deliverability API.

Quick start:

    from packet_sdk import PacketClient

    packet = PacketClient(api_key=os.environ["PACKET_API_KEY"])

    packet.messages.send(
        hostname="mail.acme.com",
        local_part="noreply",
        subject="Welcome to Acme",
        body_html="<p>Hi there!</p>",
        to=["customer@example.com"],
    )
"""

from .client import PacketClient
from .errors import PacketApiError

__all__ = ["PacketClient", "PacketApiError"]
__version__ = "0.1.0"
