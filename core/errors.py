class OmsError(Exception):
    """A business rule stopped the operation. The message is safe to show to users."""


def check(value: object, message: str) -> None:
    if not value:
        raise OmsError(message)
