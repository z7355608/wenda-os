import json
import logging as std_logging
from datetime import datetime, timezone

from backend.app.core.config import settings


class JsonFormatter(std_logging.Formatter):
    def format(self, record: std_logging.LogRecord) -> str:
        payload = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def get_logger(name: str) -> std_logging.Logger:
    logger = std_logging.getLogger(name)
    if not logger.handlers:
        handler = std_logging.StreamHandler()
        if settings.deployment_profile in {"intranet", "prod", "production"}:
            formatter = JsonFormatter()
        else:
            formatter = std_logging.Formatter(
                "%(asctime)s %(levelname)s [%(name)s] %(message)s"
            )
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    logger.setLevel(getattr(std_logging, settings.log_level.upper(), std_logging.INFO))
    return logger
