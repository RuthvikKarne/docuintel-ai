"""Run daily database backups from the Compose backup service."""
import logging
import os
import time

from app.backup import backup_database, backup_documents
from app.config import get_settings
from app.retention import purge_expired_documents


def run() -> None:
    interval = max(int(os.getenv("DOCUINTEL_BACKUP_INTERVAL_SECONDS", "86400")), 3600)
    logging.basicConfig(level=get_settings().log_level)
    logger = logging.getLogger("docuintel.backup")
    while True:
        try:
            database_path = backup_database()
            files_path = backup_documents()
            logger.info("Database backup created at %s", database_path)
            logger.info("Document backup created at %s", files_path)
            removed = purge_expired_documents(get_settings().document_retention_days)
            if removed:
                logger.info("Document retention removed %s expired documents", removed)
        except Exception:
            logger.exception("Database backup failed; will retry at the next interval")
        time.sleep(interval)


if __name__ == "__main__":
    run()
