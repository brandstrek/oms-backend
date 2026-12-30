import secrets
import uuid


def order_token() -> str:
    return secrets.token_hex(24)


def document_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12].upper()}"
