# mockup_gateway.py
from __future__ import annotations

from fastapi import FastAPI, HTTPException
from typing import Any, Dict, Optional
from pydantic import BaseModel, Field
import sqlite3, json, time, uuid, os
import re
from datetime import datetime, timezone, timedelta

from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.openapi.docs import get_swagger_ui_html
from swagger_ui_bundle import swagger_ui_path

# ✅ Ensure DB is created in the same directory as this script
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.getenv("MOCK_GATEWAY_DB", os.path.join(SCRIPT_DIR, "mock_gateway.db"))
DEFAULT_SHELF_ID = os.getenv("DEFAULT_SHELF_ID", "UNBOUND_SHELF")
DEFAULT_SHELF_NAME = os.getenv("DEFAULT_SHELF_NAME", "UNBOUND_SHELF")

app = FastAPI(
    title="Mock Gateway (SQLite)",
    version="1.1.0",
    description="Mock Gateway/LMS for SmartShelf. OpenAPI at /docs and /openapi.json",
    docs_url=None,
    redoc_url=None,
    openapi_version="3.0.2",
)
app.openapi_version = "3.0.2" # Force override

# ✅ Serve Swagger UI assets locally (no internet/DNS needed)
app.mount("/static/swagger", StaticFiles(directory=swagger_ui_path), name="swagger_static")

# ✅ Override /docs to use local swagger files
@app.get("/docs", include_in_schema=False)
def custom_docs():
    return get_swagger_ui_html(
        openapi_url="/openapi.json",
        title="Mock Gateway (Offline Docs)",
        swagger_js_url="/static/swagger/swagger-ui-bundle.js",
        swagger_css_url="/static/swagger/swagger-ui.css",
        swagger_favicon_url="/static/swagger/favicon-32x32.png",
    )

@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse(url="/docs")

@app.get("/health")
def health():
    return {"ok": True, "service": "mock_gateway"}

# -----------------------
# Pydantic models (ยึดตาม Gateway จริง)
# -----------------------
class ShelfIDRequest(BaseModel):
    # ✅ tolerant: บางฝั่งส่ง shelf_ip, บางฝั่งส่ง ip/device_ip
    shelf_ip: Optional[str] = Field(None, example="192.168.10.195")
    ip: Optional[str] = Field(None, example="192.168.10.195")
    device_ip: Optional[str] = Field(None, example="192.168.10.195")

class ShelfAskCorrect(BaseModel):
    lot_no: str = Field(..., example="Y533453TL.01")

class LMSCommandRequest(BaseModel):
    biz: str = Field(..., example="IS")
    shelf_id: str = Field(..., example="DESI-001")
    lot_no: str = Field(..., example="Y531146TL.28")
    level: str = Field(..., example="1")
    block: str = Field(..., example="2")
    place_flg: str = Field(..., example="1")
    trn_status: str = Field(..., example="1")
    tray_count: str = Field(..., example="20")

class ShelfComplete(BaseModel):
    biz: str = Field(..., example="IS")
    shelf_id: str = Field(..., example="DESI-001")
    lot_no: str = Field(..., example="Y531146TL.28")
    level: str = Field(..., example="1")
    block: str = Field(..., example="2")
    place_flg: str = Field(..., example="1")
    trn_status: str = Field(..., example="1")
    message: Optional[str] = None
    tray_count: Optional[str] = None

class UpdateStatus(BaseModel):
    shelf_id: str = Field(..., example="DESI-001")
    status: str = Field(..., example="started") # started, success, failed
    message: Optional[str] = None

class LogPush(BaseModel):
    shelf_id: str = Field(..., example="DESI-001")
    filename: str = Field(..., example="system.log")
    content: str = Field(..., example="Log content...")
    start: Optional[str] = None # Optional date filter start
    end: Optional[str] = None   # Optional date filter end

# -----------------------
# SQLite helpers
# -----------------------
def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout = 8000;")
    except Exception:
        pass
    return conn


def init_db():
    with _db() as conn:
        conn.executescript("""
        PRAGMA journal_mode=WAL;

        CREATE TABLE IF NOT EXISTS shelves (
            shelf_ip   TEXT PRIMARY KEY,
            shelf_id   TEXT NOT NULL,
            shelf_name TEXT NOT NULL,
            created_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS shelf_state (
            shelf_id   TEXT PRIMARY KEY,
            state_json TEXT NOT NULL,
            updated_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS layout (
            shelf_id    TEXT PRIMARY KEY,
            layout_json TEXT NOT NULL,
            updated_at  REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS jobs (
            id          TEXT PRIMARY KEY,
            shelf_id     TEXT NOT NULL,
            job_id       TEXT,   -- gateway job id (optional)
            biz          TEXT NOT NULL DEFAULT 'Unknown',
            lot_no       TEXT NOT NULL,
            level        TEXT NOT NULL,
            block        TEXT NOT NULL,
            place_flg    TEXT NOT NULL DEFAULT '1',
            trn_status   TEXT NOT NULL DEFAULT '1',
            tray_count   TEXT NOT NULL DEFAULT '1',
            status       TEXT NOT NULL DEFAULT 'pending', -- pending/completed/cancelled
            create_date  TEXT,
            created_at   REAL NOT NULL,
            completed_at REAL
        );
        CREATE INDEX IF NOT EXISTS idx_jobs_shelf_status ON jobs(shelf_id, status);

        CREATE TABLE IF NOT EXISTS events (
            id         TEXT PRIMARY KEY,
            event_type TEXT NOT NULL,
            payload    TEXT NOT NULL,
            ts         REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS telemetry (
            id         TEXT PRIMARY KEY,
            event_type TEXT NOT NULL,
            shelf_id   TEXT,
            lot_no     TEXT,
            payload    TEXT NOT NULL,
            ts         REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS global_config (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """)

def log_event(event_type: str, payload: Any):
    """
    Best-effort logging.
    IMPORTANT: must NEVER crash API handlers (especially on Windows SQLite locks).
    """
    try:
        # Use Thailand Time (GMT+7)
        th_now = datetime.now(timezone(timedelta(hours=7)))
        with _db() as conn:
            conn.execute(
                "INSERT INTO events(id,event_type,payload,ts) VALUES(?,?,?,?)",
                (str(uuid.uuid4()), event_type, json.dumps(payload, ensure_ascii=False), th_now.timestamp())
            )
    except sqlite3.OperationalError as e:
        # ✅ swallow lock errors so API won't 500
        if "locked" in str(e).lower():
            print(f"⚠️ log_event skipped (db locked): {event_type}")
            return
        print(f"⚠️ log_event sqlite error: {e}")
        return
    except Exception as e:
        print(f"⚠️ log_event error: {e}")
        return


def _normalize_layout_keys(layout_obj: Dict[str, Any]) -> Dict[str, Any]:
    """
    ✅ Normalize layout keys to 'L{level}B{block}' (no hyphen)
    Accepts both 'L1B2' and 'L1-B2'
    """
    out: Dict[str, Any] = {}
    for k, v in (layout_obj or {}).items():
        kk = str(k).strip().upper()
        m = re.match(r"^L(\d+)\-?B(\d+)$", kk)  # L1B2 or L1-B2
        if m:
            kk = f"L{m.group(1)}B{m.group(2)}"
        out[kk] = v
    return out

def ensure_default_layout(conn: sqlite3.Connection, shelf_id: str):
    row = conn.execute("SELECT layout_json FROM layout WHERE shelf_id=?", (shelf_id,)).fetchone()
    if row:
        return

    # ✅ ใช้ key แบบเดียวกับฝั่ง Shelf: L{level}B{block}
    # ✅ ใช้ key แบบเดียวกับฝั่ง Shelf: L{level}B{block}
    # default_layout = {
    #     "L1B1": {"level": "1", "block": "1", "capacity": 24, "active": True},
    #     "L1B2": {"level": "1", "block": "2", "capacity": 24, "active": True},
    #     "L1B3": {"level": "1", "block": "3", "capacity": 24, "active": True},
    # }
    # conn.execute(
    #     "INSERT OR IGNORE INTO layout(shelf_id,layout_json,updated_at) VALUES(?,?,?)",
    #     (shelf_id, json.dumps(default_layout, ensure_ascii=False), time.time())
    # )
    pass

# -----------------
# Helper for deploy flag
# -----------------
def set_deploy_flag(version: str, remote: str = "origin", branch: str = "main"):
    with _db() as conn:
        conn.execute(
            "INSERT INTO global_config(key,value) VALUES('deploy_version', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (version,)
        )
        conn.execute(
            "INSERT INTO global_config(key,value) VALUES('deploy_remote', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (remote,)
        )
        conn.execute(
            "INSERT INTO global_config(key,value) VALUES('deploy_branch', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (branch,)
        )

def get_deploy_flag() -> Optional[str]:
    with _db() as conn:
        row = conn.execute("SELECT value FROM global_config WHERE key='deploy_version'").fetchone()
        return row["value"] if row else None

# -----------------

@app.on_event("startup")
def _startup():
    init_db()

# ----------------------------
# 1. requestID: shelf_ip -> shelf_id (สำคัญสุดเพื่อให้ Shelf ขึ้น)
# ----------------------------
@app.post("/IoTManagement/shelf/requestID")
def request_id(req: ShelfIDRequest):
    shelf_ip = (req.shelf_ip or req.ip or req.device_ip or "").strip()
    if not shelf_ip:
        raise HTTPException(400, "missing shelf_ip/ip/device_ip")

    with _db() as conn:
        row = conn.execute(
            "SELECT shelf_id, shelf_name FROM shelves WHERE shelf_ip=?",
            (shelf_ip,)
        ).fetchone()

        if not row:
            # default binding (หรือจะ bind ผ่าน admin ก็ได้)
            shelf_id = DEFAULT_SHELF_ID
            shelf_name = DEFAULT_SHELF_NAME
            conn.execute(
                "INSERT INTO shelves(shelf_ip,shelf_id,shelf_name,created_at) VALUES(?,?,?,?)",
                (shelf_ip, shelf_id, shelf_name, time.time())
            )
        else:
            shelf_id = row["shelf_id"]
            shelf_name = row["shelf_name"]

        ensure_default_layout(conn, shelf_id)

    # Check for deploy flag
    with _db() as conn:
        row_v = conn.execute("SELECT value FROM global_config WHERE key='deploy_version'").fetchone()
        row_r = conn.execute("SELECT value FROM global_config WHERE key='deploy_remote'").fetchone()
        row_b = conn.execute("SELECT value FROM global_config WHERE key='deploy_branch'").fetchone()
        
    deploy_ver = row_v["value"] if row_v else None
    deploy_remote = row_r["value"] if row_r else "origin"
    deploy_branch = row_b["value"] if row_b else "main"

    resp = {
        "shelf_id": shelf_id,
        "shelf_name": shelf_name,
        "update_available": bool(deploy_ver),
        "deploy_version": deploy_ver,
        "deploy_remote": deploy_remote,
        "deploy_branch": deploy_branch,
        "data": {"shelf_id": shelf_id, "shelf_name": shelf_name}
    }
    log_event("requestID", {"in": req.model_dump(), "out": resp})
    return resp

@app.get("/IoTManagement/shelf/requestID")
def get_logs_alias(limit: int = 20, event_type: Optional[str] = None):
    """
    Alias for fetching logs, matching Gateway client behavior.
    """
    query = "SELECT event_type,payload,ts FROM events"
    params = []
    
    if event_type:
        query += " WHERE event_type=?"
        params.append(event_type)
    
    query += " ORDER BY ts DESC LIMIT ?"
    params.append(limit)

    with _db() as conn:
        rows = conn.execute(query, tuple(params)).fetchall()
    
    out = [{"ts": r["ts"], "event_type": r["event_type"], "payload": json.loads(r["payload"])} for r in rows]
    # Gateway behavior: just returns the list or wrapped? 
    # client expects response.json(). usually standard is {"data": ...} or just list.
    # Looking at admin_events, it returns {"count":..., "data":...}
    # But gateway_client.py just does `return response.json()`.
    # Let's match admin_events format to be safe.
    return {"count": len(out), "data": out}

# ----------------------------
# 2. layout read/write (Shelf startup เรียก)
# ----------------------------
@app.post("/IoTManagement/shelf/layout")
def layout(payload: Dict[str, Any]):
    shelf_id = payload.get("shelf_id")
    update_flg = str(payload.get("update_flg", "0"))
    if not shelf_id:
        raise HTTPException(400, "missing shelf_id")

    with _db() as conn:
        ensure_default_layout(conn, shelf_id)

        if update_flg == "0":
            row = conn.execute("SELECT layout_json FROM layout WHERE shelf_id=?", (shelf_id,)).fetchone()
            layout_obj = json.loads(row["layout_json"]) if row else {}

            # ✅ normalize keys to LxBy and write back if different (รองรับ DB เก่า)
            norm = _normalize_layout_keys(layout_obj)
            if norm != layout_obj:
                conn.execute(
                    "UPDATE layout SET layout_json=?, updated_at=? WHERE shelf_id=?",
                    (json.dumps(norm, ensure_ascii=False), time.time(), shelf_id)
                )
            layout_obj = norm

            resp = {"status": "success", "layout": layout_obj}
            log_event("layout_read", {"shelf_id": shelf_id, "keys": len(layout_obj)})
            return resp

        if update_flg == "1":
            slots = payload.get("slots") or {}
            slots = _normalize_layout_keys(slots)  # ✅ keep consistent
            conn.execute(
                "INSERT INTO layout(shelf_id,layout_json,updated_at) VALUES(?,?,?) "
                "ON CONFLICT(shelf_id) DO UPDATE SET layout_json=excluded.layout_json, updated_at=excluded.updated_at",
                (shelf_id, json.dumps(slots, ensure_ascii=False), time.time())
            )
            resp = {"status": "success", "layout": slots}
            log_event("layout_write", {"shelf_id": shelf_id, "keys": len(slots)})
            return resp

    raise HTTPException(400, "update_flg must be '0' or '1'")

# ----------------------------
# 3. shelfItem read/write (Shelf restore/sync state)
# ----------------------------
@app.post("/IoTManagement/shelf/shelfItem")
def shelf_item(payload: Dict[str, Any]):
    shelf_id = payload.get("shelf_id")
    update_flg = str(payload.get("update_flg", "0"))
    if not shelf_id:
        raise HTTPException(400, "missing shelf_id")

    with _db() as conn:
        if update_flg == "0":
            row = conn.execute("SELECT state_json FROM shelf_state WHERE shelf_id=?", (shelf_id,)).fetchone()
            data = json.loads(row["state_json"]) if row else []
            resp = {"status": "success", "data": data}
            log_event("shelfItem_read", {"shelf_id": shelf_id, "len": len(data)})
            return resp

        if update_flg == "1":
            state = payload.get("shelf_state") or []
            conn.execute(
                "INSERT INTO shelf_state(shelf_id,state_json,updated_at) VALUES(?,?,?) "
                "ON CONFLICT(shelf_id) DO UPDATE SET state_json=excluded.state_json, updated_at=excluded.updated_at",
                (shelf_id, json.dumps(state, ensure_ascii=False), time.time())
            )
            resp = {"status": "success", "data": state}
            log_event("shelfItem_write", {"shelf_id": shelf_id, "len": len(state)})
            return resp

    raise HTTPException(400, "update_flg must be '0' or '1'")

# ----------------------------
# 4. pending jobs (Shelf recovery/load queue)
# ----------------------------
@app.get("/IoTManagement/shelf/pending/{shelf_id}")
def pending(shelf_id: str):
    with _db() as conn:
        rows = conn.execute(
            "SELECT job_id, biz, lot_no, level, block, place_flg, trn_status, tray_count, status, create_date "
            "FROM jobs WHERE shelf_id=? AND status='pending' ORDER BY created_at ASC",
            (shelf_id,)
        ).fetchall()

    data = []
    for r in rows:
        data.append({
            "job_id": r["job_id"],
            "biz": r["biz"],
            "lot_no": r["lot_no"],
            "level": r["level"],
            "block": r["block"],
            "place_flg": r["place_flg"],
            "trn_status": r["trn_status"],
            "tray_count": r["tray_count"],
            "status": r["status"],
            "create_date": r["create_date"],
        })

    resp = {"status": "success", "data": data}
    log_event("pending_get", {"shelf_id": shelf_id, "count": len(data)})
    return resp

# ----------------------------
# 5. askCorrectShelf (mock LMS)
# ----------------------------
@app.post("/shelf/askCorrectShelf")
def ask_correct_shelf(req: ShelfAskCorrect):
    lot_no = req.lot_no

    correct = DEFAULT_SHELF_NAME
    with _db() as conn:
        row = conn.execute(
            "SELECT shelf_id FROM jobs WHERE lot_no=? AND status='pending' ORDER BY created_at DESC LIMIT 1",
            (lot_no,)
        ).fetchone()
        if row:
            correct = row["shelf_id"]
            resp = {"status": "success", "lot_no": lot_no, "data": {"lot_no": lot_no, "correct_shelf_name": correct}}
        else:
            resp = {"status": "failed", "message": f"Lot {lot_no} not found in any pending jobs"}
            
    log_event("askCorrectShelf", {"in": req.model_dump(), "out": resp})
    return resp

# ----------------------------
# 6. LMS ส่งงานเข้า Gateway (ให้ใช้ /docs ยิงง่าย)
# ----------------------------
def _push_command_to_shelf(shelf_id: str, data: dict):
    try:
        with _db() as conn:
            row = conn.execute("SELECT shelf_ip FROM shelves WHERE shelf_id=?", (shelf_id,)).fetchone()
        
        if row and row["shelf_ip"]:
            target_ip = row["shelf_ip"]
            if "://" not in target_ip:
                target_url = f"http://{target_ip}:8000/command"
            else:
                target_url = f"{target_ip}/command"
            
            import httpx
            with httpx.Client(timeout=2.0) as client:
                push_resp = client.post(target_url, json=data)
                print(f"✅ Pushed job to {target_url}: {push_resp.status_code}")
    except Exception as e:
        print(f"⚠️ Failed to push job to shelf: {e}")

@app.post("/lms/command")
def lms_command(req: LMSCommandRequest):
    create_date = time.strftime("%Y-%m-%d %H:%M:%S")

    with _db() as conn:
        ensure_default_layout(conn, req.shelf_id)

        # Handle trn_status: 0 = Cancel, 1 = Add/Update
        if str(req.trn_status) == "0":
            conn.execute(
                "UPDATE jobs SET status='cancelled' WHERE lot_no=? AND status='pending'",
                (req.lot_no,)
            )
            resp = {"status": "success", "action": "cancelled", "lot_no": req.lot_no}
            log_event("lms_command_cancel", {"in": req.model_dump(), "out": resp})
            _push_command_to_shelf(req.shelf_id, req.model_dump())
            return resp

        # Normal Add (trn_status=1)
        job_row_id = str(uuid.uuid4())
        gateway_job_id = f"gw_{int(time.time()*1000)}"
        conn.execute(
            "INSERT INTO jobs(id,shelf_id,job_id,biz,lot_no,level,block,place_flg,trn_status,tray_count,status,create_date,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                job_row_id, req.shelf_id, gateway_job_id, req.biz, req.lot_no,
                req.level, req.block, req.place_flg, req.trn_status, req.tray_count,
                "pending", create_date, time.time()
            )
        )

    resp = {"status": "success", "job_id": gateway_job_id}
    log_event("lms_command", {"in": req.model_dump(), "out": resp})
    
    _push_command_to_shelf(req.shelf_id, req.model_dump())

    return resp

# ----------------------------
# 7. Shelf complete callback (Gateway จริงมีโมเดล ShelfComplete)
# ----------------------------
@app.post("/shelf/complete")
def shelf_complete(req: ShelfComplete):
    with _db() as conn:
        # 1. Update the specific job status
        conn.execute(
            "UPDATE jobs SET status='completed', completed_at=? "
            "WHERE shelf_id=? AND lot_no=? AND level=? AND block=? AND status='pending'",
            (time.time(), req.shelf_id, req.lot_no, req.level, req.block)
        )

        # 2. Update the inventory (shelf_state table)
        # Fetch current state
        row = conn.execute("SELECT state_json FROM shelf_state WHERE shelf_id=?", (req.shelf_id,)).fetchone()
        state = json.loads(row["state_json"]) if row else []
        
        # If no state yet, we should initialize it from layout if possible, but for now we'll just handle existing cells
        # Locate the cell
        try:
            L, B = int(req.level), int(req.block)
        except:
            raise HTTPException(400, "Invalid level/block")

        cell_found = False
        for cell in state:
            if cell.get("level") == L and cell.get("block") == B:
                cell_found = True
                lots = cell.setdefault("lots", [])
                
                if str(req.place_flg) == "1":
                    # Place: Add or update
                    matched = False
                    tc = int(req.tray_count or 1)
                    for l in lots:
                        if l.get("lot_no") == req.lot_no:
                            l["tray_count"] = int(l.get("tray_count", 0)) + tc
                            matched = True
                            break
                    if not matched:
                        lots.append({"lot_no": req.lot_no, "tray_count": tc, "biz": req.biz or "Unknown"})
                else:
                    # Pick: Remove
                    cell["lots"] = [l for l in lots if l.get("lot_no") != req.lot_no]
                break
        
        # If cell not found in state, and it's a place, we might need to add it (though usually layout defines it)
        if not cell_found and str(req.place_flg) == "1":
            state.append({
                "level": L,
                "block": B,
                "lots": [{"lot_no": req.lot_no, "tray_count": int(req.tray_count or 1), "biz": req.biz or "Unknown"}]
            })

        # Save back to DB
        conn.execute(
            "INSERT INTO shelf_state(shelf_id, state_json, updated_at) VALUES(?,?,?) "
            "ON CONFLICT(shelf_id) DO UPDATE SET state_json=excluded.state_json, updated_at=excluded.updated_at",
            (req.shelf_id, json.dumps(state, ensure_ascii=False), time.time())
        )

    resp = {"status": "success", "message": "completed and state updated"}
    log_event("shelf_complete", {"in": req.model_dump(), "out": resp})
    return resp

# ----------------------------
# 8. Telemetry (Shelf analytical data)
# ----------------------------
@app.post("/IoTManagement/shelf/telemetry")
def telemetry(
    payload: Dict[str, Any], 
    event_type: Optional[str] = None, 
    shelf_id: Optional[str] = None, 
    lot_no: Optional[str] = None
):
    """
    Accept telemetry events from Shelf. 
    Meta fields can be in Query Params or inside the JSON body.
    They are removed from the body before saving to the 'payload' column.
    """
    # Extract meta fields: Prefer parameters (Query), fallback to Body
    final_event_type = event_type or payload.get("event_type", "unknown")
    final_shelf_id = shelf_id or payload.get("shelf_id")
    final_lot_no = lot_no or payload.get("lot_no")
    
    # Clean the payload of redundant fields
    clean_payload = {k: v for k, v in payload.items() if k not in ("event_type", "shelf_id", "lot_no")}
    
    # Use Thailand Time (GMT+7)
    th_now = datetime.now(timezone(timedelta(hours=7)))
    
    with _db() as conn:
        conn.execute(
            "INSERT INTO telemetry(id, event_type, shelf_id, lot_no, payload, ts) VALUES(?,?,?,?,?,?)",
            (str(uuid.uuid4()), final_event_type, final_shelf_id, final_lot_no, json.dumps(clean_payload), th_now.timestamp())
        )
    
    # Also log to generic events
    log_event(f"telemetry_{final_event_type}", clean_payload)
    
    return {"status": "success", "message": "telemetry accepted"}

# ----------------------------
# 9. Update & Log Management
# ----------------------------
@app.post("/api/system/update")
def github_update(req: UpdateStatus):
    """Receive update status from shelves."""
    log_event("github_update", req.model_dump())
    return {"status": "success", "message": "update status received"}

@app.post("/IoTManagement/shelf/logPull")
def log_pull(req: LogPush):
    """Receive pushed logs from shelves."""
    # Store in events for now
    log_event("log_pull", {
        "shelf_id": req.shelf_id,
        "filename": req.filename,
        "size": len(req.content),
        "start": req.start,
        "end": req.end
    })
    # We could also save to a file or special table if needed
    return {"status": "success", "message": "log received"}

# ----------------------------
# Admin utilities
# ----------------------------
@app.post("/admin/shelves/bind")
def admin_bind_shelf(payload: Dict[str, Any]):
    shelf_ip = payload.get("shelf_ip") or payload.get("ip") or payload.get("device_ip")
    shelf_id = payload.get("shelf_id", DEFAULT_SHELF_ID)
    shelf_name = payload.get("shelf_name", shelf_id)
    if not shelf_ip:
        raise HTTPException(400, "missing shelf_ip")

    with _db() as conn:
        conn.execute(
            "INSERT INTO shelves(shelf_ip,shelf_id,shelf_name,created_at) VALUES(?,?,?,?) "
            "ON CONFLICT(shelf_ip) DO UPDATE SET shelf_id=excluded.shelf_id, shelf_name=excluded.shelf_name",
            (shelf_ip, shelf_id, shelf_name, time.time())
        )
        ensure_default_layout(conn, shelf_id)

    return {"ok": True, "shelf_ip": shelf_ip, "shelf_id": shelf_id, "shelf_name": shelf_name}

@app.get("/admin/events")
def admin_events(limit: int = 200):
    with _db() as conn:
        rows = conn.execute("SELECT event_type,payload,ts FROM events ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
    
    # Format ts as Thailand local time string for display
    out = []
    for r in rows:
        dt = datetime.fromtimestamp(r["ts"], tz=timezone(timedelta(hours=7)))
        out.append({
            "ts_str": dt.strftime("%Y-%m-%d %H:%M:%S"),
            "ts": r["ts"], 
            "event_type": r["event_type"], 
            "payload": json.loads(r["payload"])
        })
    return {"count": len(out), "data": out}

@app.get("/admin/telemetry")
def admin_telemetry(limit: int = 200):
    with _db() as conn:
        rows = conn.execute("SELECT event_type,shelf_id,lot_no,payload,ts FROM telemetry ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
    
    # Format ts as Thailand local time string for display
    out = []
    for r in rows:
        dt = datetime.fromtimestamp(r["ts"], tz=timezone(timedelta(hours=7)))
        out.append({
            "ts_str": dt.strftime("%Y-%m-%d %H:%M:%S"),
            "ts": r["ts"], 
            "event_type": r["event_type"], 
            "shelf_id": r["shelf_id"],
            "lot_no": r["lot_no"],
            "payload": json.loads(r["payload"])
        })
    return {"count": len(out), "data": out}

@app.post("/admin/commands/deploy")
def admin_deploy_command(version: str = "latest", remote: str = "origin", branch: str = "main"):
    """
    Simulate a 'Push to All' command.
    Sets global flags that shelves will pick up on next heartbeat.
    """
    set_deploy_flag(version, remote, branch)
    log_event("admin_deploy", {"version": version, "remote": remote, "branch": branch})
    return {"status": "success", "message": f"Deploy command set for {remote}/{branch} (version '{version}')"}

@app.post("/admin/commands/deploy/clear")
def admin_deploy_clear():
    """Clear the deploy flag."""
    with _db() as conn:
        conn.execute("DELETE FROM global_config WHERE key='deploy_version'")
        conn.execute("DELETE FROM global_config WHERE key='deploy_remote'")
        conn.execute("DELETE FROM global_config WHERE key='deploy_branch'")
    
    log_event("admin_deploy_clear", {})
    return {"status": "success", "message": "Deploy command cleared"}
