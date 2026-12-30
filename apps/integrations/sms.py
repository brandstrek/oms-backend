"""Customer text messages. An SMS service connects here; until then messages stay unsent."""

from typing import Protocol


class SmsGateway(Protocol):
    def send(self, phone: str, text: str) -> None:
        """Send one message. Raise an exception when the service refuses it."""
        ...


def sms_gateway() -> SmsGateway | None:
    """The connected service. None means that nothing is sent."""
    return None
