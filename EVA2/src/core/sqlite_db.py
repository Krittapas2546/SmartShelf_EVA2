import sqlite3
import json
import os
import contextlib
from typing import List, Dict, Any, Optional, Generator
from core.logger import logger

DB_PATH = os.path.join(os.path.dirname(__file__), "data", "smartshelf.db")

def ensure_db_dir():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)

def get_connection():
    ensure_db_dir()
    conn = sqlite3.connect(DB_PATH, timeout=20.0) # Increased timeout further
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.row_factory = sqlite3.Row
    return conn

@contextlib.contextmanager
def db_context() -> Generator[sqlite3.Cursor, None, None]:
    """
    Safe database context manager.
    Yields a cursor and ensures connection is committed/closed.
    """
    conn = get_connection()
    try:
        cursor = conn.cursor()
        yield cursor
        conn.commit()
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        conn.close()

def init_db():
    """Initialize the database schema."""
    with db_context() as cursor:
        # Table for all jobs (idempotent storage)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS jobs (
            key TEXT PRIMARY KEY,
            biz TEXT,
            lot_no TEXT,
            level INTEGER,
            block INTEGER,
            place_flg TEXT,
            tray_count INTEGER,
            raw_json TEXT
        )
        """)

        # Table for current shelf state (inventory)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS shelf_state (
            level INTEGER,
            block INTEGER,
            lots_json TEXT,
            PRIMARY KEY (level, block)
        )
        """)

        # Table for sync retries (failed gateway updates)
        # key: lot_no
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS sync_queue (
            lot_no TEXT PRIMARY KEY,
            payload_json TEXT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
        )
        """)

        # Table for telemetry retries
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS telemetry_queue (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_type TEXT,
            shelf_id TEXT,
            lot_no TEXT,
            payload_json TEXT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
        )
        """)

        # Table for persistent system logs (Errors/Critical)
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            level TEXT,
            module TEXT,
            message TEXT
        )
        """)

        # --- Auto-Migration for telemetry_queue ---
        try:
            cursor.execute("SELECT event_type FROM telemetry_queue LIMIT 1")
        except sqlite3.OperationalError:
            # Columns don't exist, add them
            try:
                cursor.execute("ALTER TABLE telemetry_queue ADD COLUMN event_type TEXT")
                cursor.execute("ALTER TABLE telemetry_queue ADD COLUMN shelf_id TEXT")
                cursor.execute("ALTER TABLE telemetry_queue ADD COLUMN lot_no TEXT")
                logger.info("Migrated telemetry_queue schema (added meta columns)")
            except Exception as e:
                logger.warning(f"Telemetry migration skipped or failed: {e}")

    logger.info(f"Database initialized at {DB_PATH}")

# --- Jobs ---

def save_job(job_key: str, job_data: Dict[str, Any]):
    with db_context() as cursor:
        cursor.execute("""
        INSERT OR REPLACE INTO jobs (key, biz, lot_no, level, block, place_flg, tray_count, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            job_key,
            job_data.get("biz"),
            job_data.get("lot_no"),
            int(job_data.get("level", 0)),
            int(job_data.get("block", 0)),
            job_data.get("place_flg"),
            int(job_data.get("tray_count", 0)),
            json.dumps(job_data)
        ))

def load_all_jobs() -> List[Dict[str, Any]]:
    # For SELECT, we can use the same context manager (auto-commit is harmless for reads)
    with db_context() as cursor:
        cursor.execute("SELECT raw_json FROM jobs")
        rows = cursor.fetchall()
        return [json.loads(row['raw_json']) for row in rows]

def delete_jobs_by_lot(lot_no: str):
    with db_context() as cursor:
        cursor.execute("DELETE FROM jobs WHERE lot_no = ?", (lot_no,))

# --- Shelf State ---

def save_shelf_cell(level: int, block: int, lots: List[Dict[str, Any]]):
    with db_context() as cursor:
        cursor.execute("""
        INSERT OR REPLACE INTO shelf_state (level, block, lots_json)
        VALUES (?, ?, ?)
        """, (level, block, json.dumps(lots)))

def load_shelf_state() -> List[Dict[str, Any]]:
    with db_context() as cursor:
        cursor.execute("SELECT level, block, lots_json FROM shelf_state")
        rows = cursor.fetchall()
        return [
            {"level": row['level'], "block": row['block'], "lots": json.loads(row['lots_json'])}
            for row in rows
        ]

# --- Sync Queue (Failed Jobs) ---

def add_to_sync_queue(lot_no: str, payload: Dict[str, Any]):
    with db_context() as cursor:
        cursor.execute("""
        INSERT OR REPLACE INTO sync_queue (lot_no, payload_json)
        VALUES (?, ?)
        """, (lot_no, json.dumps(payload)))

def remove_from_sync_queue(lot_no: str):
    with db_context() as cursor:
        cursor.execute("DELETE FROM sync_queue WHERE lot_no = ?", (lot_no,))

def load_sync_queue() -> Dict[str, Any]:
    with db_context() as cursor:
        cursor.execute("SELECT lot_no, payload_json FROM sync_queue")
        rows = cursor.fetchall()
        return {row['lot_no']: json.loads(row['payload_json']) for row in rows}

# --- Telemetry Queue ---

def add_to_telemetry_queue(payload: Dict[str, Any]):
    # Extract meta fields and remove from payload
    event_type = payload.pop("event_type", None)
    shelf_id = payload.pop("shelf_id", None)
    lot_no = payload.pop("lot_no", None)

    with db_context() as cursor:
        cursor.execute("""
            INSERT INTO telemetry_queue (event_type, shelf_id, lot_no, payload_json) 
            VALUES (?, ?, ?, ?)
        """, (event_type, shelf_id, lot_no, json.dumps(payload)))

def load_telemetry_queue() -> List[Dict[str, Any]]:
    with db_context() as cursor:
        cursor.execute("SELECT id, event_type, shelf_id, lot_no, payload_json FROM telemetry_queue")
        rows = cursor.fetchall()
        
        results = []
        for row in rows:
            payload = json.loads(row['payload_json'])
            # Reconstruct for the sender, but keeping the "clean" data in DB
            payload["event_type"] = row["event_type"]
            payload["shelf_id"] = row["shelf_id"]
            payload["lot_no"] = row["lot_no"]
            results.append({"id": row['id'], "payload": payload})
        return results

def remove_from_telemetry_queue(record_id: int):
    with db_context() as cursor:
        cursor.execute("DELETE FROM telemetry_queue WHERE id = ?", (record_id,))

def clear_telemetry_queue():
    with db_context() as cursor:
        cursor.execute("DELETE FROM telemetry_queue")

def save_all_telemetry(data: list):
    """Batch save telemetry for compatibility with existing code."""
    clear_telemetry_queue()
    with db_context() as cursor:
        for item in data:
            # Re-use the point-wise logic or implement batch here
            # For simplicity, we pop if they exist
            event_type = item.get("event_type")
            shelf_id = item.get("shelf_id")
            lot_no = item.get("lot_no")
            
            # Create a clean version for storage
            clean_payload = {k: v for k, v in item.items() if k not in ("event_type", "shelf_id", "lot_no")}
            
            cursor.execute("""
                INSERT INTO telemetry_queue (event_type, shelf_id, lot_no, payload_json) 
                VALUES (?, ?, ?, ?)
            """, (event_type, shelf_id, lot_no, json.dumps(clean_payload)))

# --- Logs ---

def save_log_entry(level: str, module: str, message: str):
    with db_context() as cursor:
        cursor.execute("""
        INSERT INTO logs (level, module, message)
        VALUES (?, ?, ?)
        """, (level, module, message))

def load_logs(limit: int = 100, start_date: str = None, end_date: str = None) -> List[Dict[str, Any]]:
    with db_context() as cursor:
        query = "SELECT * FROM logs"
        params = []
        where_clauses = []
        
        if start_date:
            where_clauses.append("timestamp >= ?")
            params.append(start_date)
        if end_date:
            where_clauses.append("timestamp <= ?")
            params.append(end_date)
            
        if where_clauses:
            query += " WHERE " + " AND ".join(where_clauses)
            
        query += " ORDER BY timestamp DESC LIMIT ?"
        params.append(limit)
        
        cursor.execute(query, params)
        rows = cursor.fetchall()
        return [dict(row) for row in rows]

# --- Maintenance ---

def prune_logs(days_to_keep: int = 7):
    """Delete logs older than N days."""
    import datetime
    cutoff = (datetime.datetime.now() - datetime.timedelta(days=days_to_keep)).strftime("%Y-%m-%d %H:%M:%S")
    with db_context() as cursor:
        cursor.execute("DELETE FROM logs WHERE timestamp < ?", (cutoff,))
        # logger.info(f"Pruned logs older than {days_to_keep} days. Deleted {cursor.rowcount} rows.")

def optimize_db():
    """Run database optimization tasks (WAL checkpoint, etc)."""
    conn = get_connection()
    try:
        # TRUNCATE ensures the WAL file doesn't grow indefinitely
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        
        # Optimize query planner
        conn.execute("PRAGMA optimize;")
        conn.commit()
    except Exception as e:
        logger.error(f"DB Optimization failed: {e}")
    finally:
        conn.close()
