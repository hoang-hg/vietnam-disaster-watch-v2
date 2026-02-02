"""Logging utilities including audit logging and log rotation."""

import logging
import os
from pathlib import Path

# Use structured logging if available
try:
    from .structured_logging import get_logger

    logger = get_logger(__name__)
except ImportError:
    logger = logging.getLogger(__name__)

from collections import deque


def truncate_jsonl(file_path: Path, max_lines: int = 5000):
    """Keep only the last max_lines in a jsonl file."""
    if not file_path.exists() or file_path.stat().st_size == 0:
        return

    try:
        # Read only the last max_lines using deque efficiently
        # This keeps memory usage low even if the file is gigabytes in size
        with open(file_path, "r", encoding="utf-8") as f:
            last_lines = deque(f, maxlen=max_lines)

        # Write back only if we have lines
        if last_lines:
            with open(file_path, "w", encoding="utf-8") as f:
                f.writelines(last_lines)

        logger.info(f"Truncated {file_path.name} to last {len(last_lines)} lines.")
    except Exception as e:
        logger.error(f"Failed to truncate {file_path}: {e}")


def rotate_logs():
    """Main entry point to cleanup all log files."""
    logs_dir = Path(__file__).resolve().parents[1] / "logs"
    if not logs_dir.exists():
        return

    # 1. crawl_log.jsonl: Keep last 1000 entries (it grows fast)
    truncate_jsonl(logs_dir / "crawl_log.jsonl", max_lines=1000)

    # 2. review_potential_disasters.jsonl: Keep 5000 entries
    truncate_jsonl(logs_dir / "review_potential_disasters.jsonl", max_lines=15000)

    # 3. sse_buffer.jsonl: Broadcaster already manages it, but let's ensure it's not massive
    truncate_jsonl(logs_dir / "sse_buffer.jsonl", max_lines=500)


from datetime import datetime, timezone
import json


def log_audit(
    action: str,
    user_id: int,
    email: str,
    event_id: int | None = None,
    article_id: int | None = None,
    details: dict | None = None,
):
    """Logs administrative actions for audit trailing."""
    try:
        logs_dir = Path(__file__).resolve().parents[1] / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        audit_file = logs_dir / "audit_log.jsonl"
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "admin_id": user_id,
            "admin_email": email,
            "action": action,
            "event_id": event_id,
            "article_id": article_id,
            "details": details or {},
        }
        with audit_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception as e:
        logger.error(f"Failed to write audit log: {e}")
