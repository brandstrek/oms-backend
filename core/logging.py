import json
import logging
from contextvars import ContextVar
from datetime import UTC, datetime

from .tenancy import current_brand

request_id: ContextVar[str] = ContextVar("request_id", default="")


class ContextFilter(logging.Filter):
    def filter(self, record):
        record.brand, record.request_id = current_brand() or "", request_id.get()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record):
        data = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "brand": getattr(record, "brand", ""),
            "request_id": getattr(record, "request_id", ""),
        }
        if record.exc_info:
            data["error"] = self.formatException(record.exc_info)
        return json.dumps(data, ensure_ascii=False)
