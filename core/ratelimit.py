from datetime import timedelta

from django.db import connections
from django.utils import timezone

from .errors import check


def limit(key: str, maximum: int, seconds: int) -> None:
    """Count one attempt in a fixed window. The control database keeps it across rollbacks."""
    now = timezone.now()
    with connections["default"].cursor() as c:
        c.execute(
            """INSERT INTO accounts_ratebucket AS b (key, hits, expires_at) VALUES (%s, 1, %s)
               ON CONFLICT (key) DO UPDATE SET
                 hits = CASE WHEN b.expires_at <= %s THEN 1 ELSE b.hits + 1 END,
                 expires_at = CASE WHEN b.expires_at <= %s
                                   THEN excluded.expires_at ELSE b.expires_at END
               RETURNING hits""",
            [key[:200], now + timedelta(seconds=seconds), now, now],
        )
        row = c.fetchone()
    check(row[0] <= maximum, "Please wait before trying again.")
