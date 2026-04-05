import json
import os
from typing import Dict, Any
import core.sqlite_db as sqlite
from core.logger import logger

def save_failed_jobs(data: Dict[str, Any]):
    """Save the retry_complete dictionary to SQLite."""
    try:
        # We clear and re-insert to keep it simple and consistent with previous JSON behavior
        # though a incremental sync would be better.
        for lot_no, payload in data.items():
            sqlite.add_to_sync_queue(lot_no, payload)
        logger.info(f"Saved {len(data)} failed jobs to SQLite.")
    except Exception as e:
        logger.error(f"Failed to save jobs: {e}")

def load_failed_jobs() -> Dict[str, Any]:
    """Load the retry_complete dictionary from SQLite."""
    try:
        data = sqlite.load_sync_queue()
        if data:
            logger.info(f"Loaded {len(data)} failed jobs from SQLite.")
        return data
    except Exception as e:
        logger.error(f"Failed to load jobs: {e}")
        return {}

# === Telemetry Recovery ===
def save_failed_telemetry(data: list):
    """Save the failed telemetry list to SQLite."""
    try:
        sqlite.save_all_telemetry(data)
        logger.info(f"Saved {len(data)} failed telemetry events to SQLite.")
    except Exception as e:
        logger.error(f"Failed to save telemetry: {e}")

def load_failed_telemetry() -> list:
    """Load the failed telemetry list from SQLite."""
    try:
        data = sqlite.load_telemetry_queue()
        # Format: list of {"id": row['id'], "payload": json.loads(row['payload_json'])}
        # The telemetry sender expects a flat list of payloads
        payloads = [item['payload'] for item in data]
        if payloads:
            logger.info(f"Loaded {len(payloads)} failed telemetry events from SQLite.")
        return payloads
    except Exception as e:
        logger.error(f"Failed to load telemetry: {e}")
        return []
