# core/database.py
# =========================================================
# Smart Shelf - In-memory DB & Layout helpers
# - รองรับ shelf_state เป็นอ็อบเจ็กต์: {"lots":[...], "block": X, "level": Y}
# - LOT-FIRST: รวมงานหลายตำแหน่งต่อ lot ผ่าน lot_index (positions/remaining)
# - ไม่มีการใช้ jobId อีกต่อไป (ใช้ natural key กันซ้ำ)
# =========================================================

from typing import List, Dict, Any, Optional, Tuple
import core.sqlite_db as sqlite
from core.logger import logger
from core.config import IS_PI, FALLBACK_SHELF_CONFIG, DEFAULT_CELL_CAPACITY

# Hardware detection and fallback config moved to core.config

# Moved to core.config

# SHELF_CONFIG = FALLBACK_SHELF_CONFIG.copy() # Moved initialization below imports

# --------------------------
# Utilities / Builders
# --------------------------


# === Dynamic Configuration (Primary Source: Gateway) ===
SHELF_CONFIG = FALLBACK_SHELF_CONFIG.copy()

# CELL_CAPACITIES - ความจุรายช่อง (จะถูกอัปเดตจาก Gateway)
CELL_CAPACITIES: Dict[str, int] = {
    '1-1': DEFAULT_CELL_CAPACITY, '1-2': DEFAULT_CELL_CAPACITY, '1-3': DEFAULT_CELL_CAPACITY, 
    '1-4': DEFAULT_CELL_CAPACITY, '1-5': DEFAULT_CELL_CAPACITY, '1-6': DEFAULT_CELL_CAPACITY
}

# DYNAMIC_LAYOUT - เก็บข้อมูล layout จาก Gateway (key: "L{level}-B{block}")
DYNAMIC_LAYOUT: Dict[str, Dict[str, Any]] = {}

def _make_cell(level: int, block: int, lots: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """สร้าง cell โดยคงลำดับคีย์เป็น lots → block → level เสมอ"""
    if lots is None:
        lots = []
    return {"lots": lots, "block": block, "level": level}

def _extract_existing_lots(old_state: List[Any], level: int, block: int) -> List[Dict[str, Any]]:
    """
    ดึง lots เดิมของตำแหน่ง (level, block) จาก shelf_state เดิม
    รองรับรูปแบบเก่า [level, block, lots] และรูปแบบใหม่ {"lots":[], "block":, "level":}
    """
    for cell in old_state or []:
        if isinstance(cell, dict):
            if cell.get("level") == level and cell.get("block") == block:
                return list(cell.get("lots", []))
        elif isinstance(cell, (list, tuple)) and len(cell) >= 3:
            if cell[0] == level and cell[1] == block:
                return list(cell[2])
    return []

# --------------------------
# Public Config Helpers
# --------------------------

def get_shelf_config() -> Dict[int, int]:
    """Return dict: level -> blocks (สำหรับ LED)"""
    return SHELF_CONFIG.copy()

def update_layout_from_gateway(gateway_layout: Dict[str, Dict[str, Any]]) -> bool:
    """
    อัปเดต local configuration จากข้อมูล layout ที่ได้จาก Gateway
    gateway_layout: key = "L{level}-B{block}", value: {"capacity": int, "active": bool, "level": "1", "block": "1", ...}
    """
    try:
        global CELL_CAPACITIES, SHELF_CONFIG, DYNAMIC_LAYOUT

        DYNAMIC_LAYOUT = gateway_layout.copy()

        new_capacities: Dict[str, int] = {}
        new_shelf_config: Dict[int, int] = {}

        for _, slot_info in gateway_layout.items():
            if not slot_info.get("active", True):
                continue
            try:
                level = int(slot_info.get("level", "1"))
                block = int(slot_info.get("block", "1"))
            except Exception:
                continue

            capacity = int(slot_info.get("capacity", DEFAULT_CELL_CAPACITY))
            cell_key = f"{level}-{block}"
            new_capacities[cell_key] = capacity

            if level not in new_shelf_config:
                new_shelf_config[level] = 0
            new_shelf_config[level] = max(new_shelf_config[level], block)

        CELL_CAPACITIES.update(new_capacities)

        if new_shelf_config:
            old_config = SHELF_CONFIG.copy()
            if old_config != new_shelf_config:
                SHELF_CONFIG.clear()
                SHELF_CONFIG.update(new_shelf_config)
                logger.debug(f"SHELF_CONFIG updated from Gateway: {old_config} -> {SHELF_CONFIG}")
                
                try:
                    from core.led_controller import refresh_led_config
                    refresh_led_config()
                    logger.debug("LED configuration refreshed for new layout")
                except Exception as led_error:
                    logger.error(f"LED refresh failed: {led_error}")
            else:
                logger.debug("Layout received from Gateway is identical to current. Skipping LED refresh.")
        else:
            logger.warning(f"Ignoring empty layout sync from Gateway (Keeping existing config)")

        # rebuild shelf_state โดยคง lots เดิม
        current_state = DB.get("shelf_state", [])
        new_state: List[Dict[str, Any]] = []
        for level in sorted(new_shelf_config.keys()):
            for block in range(1, new_shelf_config.get(level, 0) + 1):
                existing_lots = _extract_existing_lots(current_state, level, block)
                new_state.append(_make_cell(level, block, existing_lots))
        DB["shelf_state"] = new_state

        logger.debug(f"Layout updated from Gateway: {len(new_capacities)} positions, {len(new_state)} cells")

        log_current_layout()

        return True
    except Exception as e:
        logger.error(f"Failed to update layout from Gateway: {e}")
        return False

def get_layout_info() -> Dict[str, Any]:
    return {
        "shelf_config": SHELF_CONFIG,
        "cell_capacities": CELL_CAPACITIES,
        "dynamic_layout": DYNAMIC_LAYOUT,
        "total_positions": len(CELL_CAPACITIES),
        "default_capacity": DEFAULT_CELL_CAPACITY
    }

def create_initial_shelf_state() -> List[Dict[str, Any]]:
    shelf_state: List[Dict[str, Any]] = []
    for level, num_blocks in SHELF_CONFIG.items():
        for block in range(1, num_blocks + 1):
            shelf_state.append(_make_cell(level, block, []))
    return shelf_state

# --------------------------
# In-memory DB
# --------------------------

import threading

# Global Re-entrant Lock for DB access
DB_LOCK = threading.RLock()

DB: Dict[str, Any] = {
    "jobs": [],              # flat list สำหรับ compat/debug
    "jobs_index": set(),     # natural keys กันซ้ำ
    "shelf_state": [],

    # LOT-FIRST index:
    # lot_index[lot_no] = {
    #   "mode": "place" | "pick",
    #   "biz": Optional[str],
    #   "positions": set[(l,b)],        # value เป็น tuple ได้ (JSON-safe เป็น list ใน payload)
    #   "remaining": set[(l,b)],
    #   "tray_count_by_pos": { "LxBy": int }  # ← JSON-safe keys
    # }
    "lot_index": {},
    "active_lots": set(),
    "job_counter": 0,
    "processing_lots": set(),
    "gateway_online": False,
    "RECENTLY_COMPLETED": {}, # Key: "lot_no|place_flg", Value: timestamp (float)
    "config": {
        "shelf_id": None,
        "shelf_name": None,
        "local_ip": None
    },
    "RECENTLY_CANCELLED": {} # Key: lot_no, Value: timestamp (float)
}

# init shelf_state ตอนโหลดโมดูล
DB["shelf_state"] = create_initial_shelf_state()

def init_database_persistence():
    """Initialize SQLite and load existing data into memory."""
    sqlite.init_db()
    
    # Load jobs
    stored_jobs = sqlite.load_all_jobs()
    if stored_jobs:
        for j in stored_jobs:
            # We use a simplified version of upsert logic to hydrate memory
            key = make_job_key(j)
            DB["jobs"].append(j)
            DB["jobs_index"].add(key)
        rebuild_lot_index_from_jobs()
        logger.info(f"Hydrated {len(stored_jobs)} jobs from SQLite")

    # Load shelf state
    stored_state = sqlite.load_shelf_state()
    if stored_state:
        updated = update_inventory_from_list(stored_state)
        logger.info(f"Hydrated {updated} shelf positions from SQLite")

# --------------------------
# Ghost Job Prevention
# --------------------------

def mark_job_completed_recently(lot_no: str, place_flg: str) -> None:
    """
    Mark a job as recently completed to prevent 'ghost' re-adds from Gateway.
    TTL: 120 seconds.
    """
    import time
    key = f"{lot_no}|{place_flg}"
    DB["RECENTLY_COMPLETED"][key] = time.time()
    # Optional: Lazy cleanup could happen here or in a periodic task, 
    # but map size is likely negligible for this use case.

def is_job_recently_completed(lot_no: str, place_flg: str) -> bool:
    """
    Check if a job was completed within the last 120 seconds OR is currently pending retry.
    """
    # 1. Check if it's in the retry queue (Long disconnection protection)
    # If it's in retry_complete, we consider it 'done' locally and waiting for sync.
    # Therefore we should ignore any 'pending' echo from Gateway.
    retry_map = DB.get("retry_complete", {})
    if lot_no in retry_map:
        return True

    # 2. Check the time-based cache (Short race condition protection)
    import time
    key = f"{lot_no}|{place_flg}"
    last_time = DB["RECENTLY_COMPLETED"].get(key)
    if not last_time:
        return False
    
    if (time.time() - last_time) < 120.0: # 2 minutes
        return True
    
    # Expired
    del DB["RECENTLY_COMPLETED"][key]
    return False

# --------------------------
# Shelf / Lots Helpers
# --------------------------

def get_cell_capacity(level: int, block: int) -> int:
    return CELL_CAPACITIES.get(f"{level}-{block}", DEFAULT_CELL_CAPACITY)

def get_cell(level: int, block: int) -> Optional[Dict[str, Any]]:
    for cell in DB["shelf_state"]:
        if cell.get("level") == level and cell.get("block") == block:
            return cell
    return None

def get_lots_in_position(level: int, block: int) -> List[Dict[str, Any]]:
    cell = get_cell(level, block)
    return cell.get("lots", []) if cell else []

def add_lot_to_position(level: int, block: int, lot_no: str, tray_count: int, biz: str = "Unknown") -> bool:
    cell = get_cell(level, block)
    if not cell:
        return False
    lots = cell.setdefault("lots", [])

    total_tray = sum(int(l.get("tray_count", 0)) for l in lots) + int(tray_count)
    max_capacity = get_cell_capacity(level, block)
    if total_tray > max_capacity:
        logger.warning(f"Cell L{level}B{block} overflow: {total_tray} > {max_capacity}")
        return False

    for l in lots:
        if l.get("lot_no") == lot_no:
            l["tray_count"] = int(l.get("tray_count", 0)) + int(tray_count or 0)
            if not l.get("biz") or l["biz"] == "Unknown":
                l["biz"] = biz
            return True

    lots.append({"lot_no": lot_no, "tray_count": int(tray_count or 0), "biz": biz})
    
    # Persist to SQLite
    sqlite.save_shelf_cell(level, block, lots)
    return True

def remove_lot_from_position(level: int, block: int, lot_no: str) -> bool:
    cell = get_cell(level, block)
    if not cell:
        return False
    lots = cell.get("lots", [])
    for i, l in enumerate(lots):
        if l.get("lot_no") == lot_no:
            lots.pop(i)
            # Persist to SQLite
            sqlite.save_shelf_cell(level, block, lots)
            return True
    return False

def update_lot_quantity(level: int, block: int, lot_no: str, new_tray_count: int) -> bool:
    cell = get_cell(level, block)
    if not cell:
        return False
    for l in cell.get("lots", []):
        if l.get("lot_no") == lot_no:
            l["tray_count"] = int(new_tray_count)
            # Persist to SQLite
            sqlite.save_shelf_cell(level, block, cell.get("lots", []))
            return True
    return False

def find_lot_locations(lot_no: str) -> List[tuple]:
    locs: List[tuple] = []
    for cell in DB["shelf_state"]:
        lots = cell.get("lots", [])
        if any(l.get("lot_no") == lot_no for l in lots):
            locs.append((cell.get("level"), cell.get("block")))
    return locs

def update_lot_biz(lot_no: str, biz: str) -> int:
    updated_count = 0
    for cell in DB["shelf_state"]:
        for l in cell.get("lots", []):
            if l.get("lot_no") == lot_no:
                l["biz"] = biz
                updated_count += 1
    return updated_count

def migrate_existing_lots_add_biz() -> int:
    updated_count = 0
    for cell in DB["shelf_state"]:
        for l in cell.get("lots", []):
            if 'biz' not in l:
                l['biz'] = "Unknown"
                updated_count += 1
    if updated_count > 0:
        logger.info(f"Migrated {updated_count} existing lots to include biz field")
    return updated_count

# --------------------------
# LOT-FIRST Index (aggregate)
# --------------------------

def _mode_from_job(job: Dict[str, Any]) -> str:
    pf = str(job.get("place_flg", "")).strip()
    if pf == "1": return "place"
    if pf == "0": return "pick"
    return "place"

def upsert_lot_from_job(job: Dict[str, Any]) -> None:
    """
    รวม job (หนึ่งตำแหน่งจาก Gateway) เข้า lot_index:
    - บันทึก mode/biz/trn_status/place_flg
    - เพิ่ม (level,block) เข้า positions และ remaining (ไม่ซ้ำ)
    - เก็บ tray_count ต่อจุด (ใช้ key สตริง "LxBy")
    """
    lot_no = str(job.get("lot_no", "")).strip()
    if not lot_no:
        return

    try:
        level = int(job.get("level"))
        block = int(job.get("block"))
    except Exception:
        return

    trn_status = str(job.get("trn_status", "0"))
    place_flg = str(job.get("place_flg", "1"))
    tray_count = int(job.get("tray_count", 1))
    biz = job.get("biz")
    mode = _mode_from_job(job)

    # validate position จาก layout ก่อน ถ้ามี
    try:
        if not validate_position(level, block):
            logger.debug(f"Ignore invalid L{level}B{block} for lot {lot_no}")
            return
    except Exception:
        pass

    li = DB["lot_index"].setdefault(lot_no, {
        "lot_no": lot_no,
        "mode": mode,
        "trn_status": trn_status,
        "place_flg": place_flg,
        "biz": biz,
        "positions": set(),
        "remaining": set(),
        "tray_count_by_pos": {}
    })
    
    # Update fields in case they changed or entry was partial
    li["mode"] = mode
    li["trn_status"] = trn_status
    li["place_flg"] = place_flg
    if biz: li["biz"] = biz

    key_tuple = (level, block)
    key_str = f"L{level}B{block}"

    # กันซ้ำใน positions/remaining
    if key_tuple not in li["positions"]:
        li["positions"].add(key_tuple)
        li["remaining"].add(key_tuple)

    # อัพเดต tray count (จะทับค่าล่าสุด หรืออยาก sum ก็เปลี่ยนเป็น +=)
    li["tray_count_by_pos"][key_str] = int(tray_count)

def register_lot_positions(lot_no: str, positions: List[Tuple[int, int]], mode: Optional[str] = None, biz: Optional[str] = None) -> None:
    lot_no = str(lot_no).strip()
    if not lot_no:
        return
    li = DB["lot_index"].setdefault(lot_no, {
        "mode": mode or "place",
        "biz": biz,
        "positions": set(),
        "remaining": set(),
        "tray_count_by_pos": {}
    })
    if mode: li["mode"] = mode
    if biz:  li["biz"] = biz
    for (l, b) in positions or []:
        li["positions"].add((int(l), int(b)))
        li["remaining"].add((int(l), int(b)))

def mark_position_done(lot_no: str, level: int, block: int) -> None:
    li = DB["lot_index"].get(str(lot_no))
    if not li: return
    try:
        # 1. Update remaining set
        li["remaining"].discard((int(level), int(block)))
        
        # 2. Update occupancy immediately (Snappy UI)
        mode = li.get("mode", "place")
        if mode == "place":
            tray_count_map = li.get("tray_count_by_pos", {})
            pos_key = f"L{level}B{block}"
            # Fallback to 1 if not in map
            tc = int(tray_count_map.get(pos_key, 1))
            biz = li.get("biz", "Unknown")
            add_lot_to_position(level, block, lot_no, tc, biz)
        else: # pick
            remove_lot_from_position(level, block, lot_no)
            
    except Exception as e:
        logger.error(f"Failed to update occupancy in mark_position_done: {e}")

def is_lot_complete(lot_no: str) -> bool:
    li = DB["lot_index"].get(str(lot_no))
    if not li: return True
    return len(li.get("remaining") or ()) == 0

def reset_lot_remaining(lot_no: str) -> None:
    """Reset lot progress by refilling 'remaining' from 'positions'."""
    li = DB["lot_index"].get(str(lot_no))
    if not li: return
    li["remaining"] = set(li.get("positions") or [])

def clear_lot_index(lot_no: str) -> None:
    DB["lot_index"].pop(str(lot_no), None)
    DB["active_lots"].discard(str(lot_no))

# --------------------------
# Jobs ingestion (idempotent)
# --------------------------

def make_job_key(job: Dict[str, Any]) -> str:
    """
    สร้างคีย์ธรรมชาติแบบ idempotent สำหรับ 'งาน 1 จุด'
    biz|lot_no|level-block|place_flg
    """
    biz = str(job.get("biz", "Unknown")).strip()
    lot_no = str(job.get("lot_no", "")).strip()
    level = int(job.get("level"))
    block = int(job.get("block"))
    place_flg = str(job.get("place_flg", "1")).strip()
    return f"{biz}|{lot_no}|{level}-{block}|{place_flg}"

def normalize_job_fields(job: Dict[str, Any]) -> Dict[str, Any]:
    """ทำให้ฟิลด์หลักมีชนิด/ฟอร์แมตคงที่ (กัน type drift จาก Gateway)"""
    out = dict(job)
    out["biz"] = str(job.get("biz", "Unknown"))
    out["lot_no"] = str(job.get("lot_no", ""))
    out["level"] = str(int(job.get("level")))
    out["block"] = str(int(job.get("block")))
    out["place_flg"] = str(job.get("place_flg", "1"))
    out["tray_count"] = str(int(job.get("tray_count", 1)))
    out["source"] = out.get("source") or "gateway_recovery"
    out.pop("jobId", None)  # เลิกใช้
    out.pop("status", None) # No longer needed locally
    return out

def upsert_job_from_gateway(job: Dict[str, Any]) -> bool:
    """
    ใส่งานเดี่ยว (จาก Gateway) แบบ idempotent:
    - กันซ้ำด้วย jobs_index + natural key
    Return: True = insert ใหม่, False = ซ้ำ
    """
    try:
        _ = int(job.get("level")); _ = int(job.get("block"))
        lot_no = str(job.get("lot_no") or "").strip()
        if not lot_no: return False
    except Exception:
        return False

    j = normalize_job_fields(job)
    
    # [Ghost Prevention] Check if we just completed this job
    place_flg = j.get("place_flg", "1")
    if is_job_recently_completed(lot_no, place_flg):
        logger.debug(f"Ignoring ghost job {lot_no} ({'Place' if place_flg=='1' else 'Pick'}) - Recently completed.")
        return False
        
    # [Race Condition Fix] Check if we recently cancelled this lot locally
    limit = 20.0 # seconds validity
    import time
    cancelled_ts = DB.get("RECENTLY_CANCELLED", {}).get(lot_no)
    if cancelled_ts:
        if (time.time() - cancelled_ts) < limit:
            logger.debug(f"Ignoring ghost job {lot_no} - Recently cancelled locally.")
            return False
        else:
            # Expired
            DB["RECENTLY_CANCELLED"].pop(lot_no, None)

    key = make_job_key(j)
    idx: set = DB.setdefault("jobs_index", set())
    
    if key in idx:
        return False

    DB["jobs"].append(j)
    idx.add(key)
    upsert_lot_from_job(j)
    
    # Persist to SQLite
    sqlite.save_job(key, j)
    return True

def remove_jobs_of_lot(lot_no: str) -> None:
    """ลบงานทั้งหมดของ lot_no ออกจาก DB['jobs'] และ index กันซ้ำ"""
    lot_no = str(lot_no)
    
    # [Race Condition Fix] Mark as recently cancelled to prevent immediate re-sync from Gateway
    import time
    DB["RECENTLY_CANCELLED"][lot_no] = time.time()
    
    DB["jobs"] = [j for j in DB.get("jobs", []) if str(j.get("lot_no")) != lot_no]

    idx: set = DB.setdefault("jobs_index", set())
    to_remove = set()
    for k in list(idx):
        parts = k.split("|", 3)  # biz|lot_no|L-B|place_flg
        if len(parts) == 4 and parts[1] == lot_no:
            to_remove.add(k)
    idx.difference_update(to_remove)
    
    # Persist to SQLite
    sqlite.delete_jobs_by_lot(lot_no)

def rebuild_lot_index_from_jobs() -> None:
    """ล้างแล้วประกอบ lot_index จาก DB['jobs'] ใหม่ ใช้ตอนบูต/รีโหลด"""
    # Backup existing state to preserve progress
    old_index = DB.get("lot_index", {})
    progress_map = {} # lot_no -> set of DONE positions
    
    for lot_no, entry in old_index.items():
        try:
            old_pos = entry.get("positions", set())
            old_rem = entry.get("remaining", set())
            # Done = Positions - Remaining
            done = old_pos - old_rem
            if done:
                progress_map[lot_no] = done
        except Exception:
            pass

    DB["lot_index"] = {}
    for j in DB.get("jobs", []):
        try:
            upsert_lot_from_job(j)
        except Exception:
            pass
            
    # Restore progress (remove done positions from new remaining)
    for lot_no, done_set in progress_map.items():
        new_entry = DB["lot_index"].get(lot_no)
        if new_entry:
            # We only remove positions that exist in the new entry
            # (In case the job changed entirely, though unlikely to overlap in a bad way)
            new_entry["remaining"] -= done_set

# --------------------------
# Validation & Layout Info
# --------------------------

def validate_position(level: int, block: int) -> bool:
    """
    ตรวจสอบว่าตำแหน่งที่กำหนดมีอยู่จริงในชั้นวางหรือไม่
    ใช้ข้อมูลจาก Gateway Layout หาก available, ไม่งั้นใช้ SHELF_CONFIG
    """
    if DYNAMIC_LAYOUT:
        position_key = f"L{level}B{block}"
        if position_key in DYNAMIC_LAYOUT:
            slot_data = DYNAMIC_LAYOUT[position_key]
            return slot_data.get("active", True)
    
    # Fallback to SHELF_CONFIG
    is_valid = level in SHELF_CONFIG and 1 <= block <= SHELF_CONFIG[level]
    if not is_valid:
        logger.warning(f"Rejecting L{level}B{block} - Config: {SHELF_CONFIG}")
    return is_valid

def get_shelf_info() -> Dict[str, Any]:
    return {
        "config": SHELF_CONFIG,
        "total_levels": len(SHELF_CONFIG),
        "max_blocks": max(SHELF_CONFIG.values()) if SHELF_CONFIG else 0,
        "cell_capacities": CELL_CAPACITIES,
        "dynamic_layout": DYNAMIC_LAYOUT
    }

def is_layout_loaded_from_gateway() -> bool:
    return bool(DYNAMIC_LAYOUT)

def get_active_positions() -> List[tuple]:
    active_positions: List[tuple] = []
    for _, slot_info in DYNAMIC_LAYOUT.items():
        if slot_info.get("active", True):
            try:
                level = int(slot_info.get("level", "1"))
                block = int(slot_info.get("block", "1"))
                active_positions.append((level, block))
            except Exception:
                continue
    return active_positions

def get_layout_status() -> Dict[str, Any]:
    total_cells = len(DB.get("shelf_state", []))
    occupied_cells = len([cell for cell in DB.get("shelf_state", []) if isinstance(cell, dict) and cell.get("lots")])
    return {
        "shelf_config": SHELF_CONFIG,
        "cell_capacities_count": len(CELL_CAPACITIES),
        "dynamic_layout_count": len(DYNAMIC_LAYOUT),
        "gateway_loaded": bool(DYNAMIC_LAYOUT),
        "total_cells": total_cells,
        "occupied_cells": occupied_cells,
        "default_capacity": DEFAULT_CELL_CAPACITY
    }

def serialize_shelf_state_as_objects() -> List[Dict[str, Any]]:
    """คืน shelf_state เป็น list ของ object {level, block, lots} เสมอ (รองรับกรณีหลงเหลือ tuple เก่า)"""
    out = []
    for cell in DB.get("shelf_state", []):
        if isinstance(cell, dict):
            out.append({
                "level": int(cell.get("level")),
                "block": int(cell.get("block")),
                "lots": list(cell.get("lots") or []),
            })
        elif isinstance(cell, (list, tuple)) and len(cell) >= 3:
            l, b, lots = cell[0], cell[1], cell[2]
            out.append({"level": int(l), "block": int(b), "lots": list(lots or [])})
    return out

def log_current_layout() -> None:
    '''print("\n" + "=" * 50)
    print("CURRENT LAYOUT SUMMARY")
    print("=" * 50)

    #print(f"CELL_CAPACITIES ({len(CELL_CAPACITIES)} positions):")
    if CELL_CAPACITIES:
        try:
            levels = sorted(set(int(k.split('-')[0]) for k in CELL_CAPACITIES.keys()))
        except Exception:
            levels = []
        for level in levels:
            level_capacities = {k: v for k, v in CELL_CAPACITIES.items() if k.startswith(f"{level}-")}
            #print(f"   Level {level}: {level_capacities}")
    else:
        print("   (Empty)")

    print(f"DATABASE SHELF_STATE ({len(DB.get('shelf_state', []))} cells):")'''
    """Log a condensed summary of the current layout to DEBUG level."""
    shelf_state = DB.get("shelf_state", [])

    '''if shelf_state:
        occupied_cells = [cell for cell in shelf_state if isinstance(cell, dict) and cell.get("lots")]
        occupied_count = len(occupied_cells)
        print(f"   Total cells: {len(shelf_state)}")
        print(f"   Occupied cells: {occupied_count}")
        print(f"   Empty cells: {len(shelf_state) - occupied_count}")
        if occupied_count > 0:
            print("   Occupied positions:")
            for cell in occupied_cells:
                level, block = cell.get("level"), cell.get("block")
                lots = cell.get("lots", [])
                total_trays = sum(int(l.get("tray_count", 0)) for l in lots)
                capacity = get_cell_capacity(level, block)
                usage_pct = round((total_trays / capacity) * 100, 1) if capacity > 0 else 0
                print(f"     L{level}B{block}: {len(lots)} lots, {total_trays}/{capacity} trays ({usage_pct}%)")
    else:
        print("   (Empty)")'''
    occupied = [c for c in shelf_state if isinstance(c, dict) and c.get("lots")]
    gateway_loaded = bool(DYNAMIC_LAYOUT)
    
    msg = (
        f"Layout: Source={'Gateway' if gateway_loaded else 'Fallback'}, "
        f"Cells={len(shelf_state)}, Occupied={len(occupied)}"
    )
    logger.debug(msg)

def update_inventory_from_list(restored_state: list) -> int:
    """
    Updates DB['shelf_state'] from a list of {level, block, lots}.
    Returns the number of positions updated.
    """
    total_updated = 0
    with DB_LOCK:
        # 1. Initialize DB structure if empty
        if not DB.get("shelf_state"):
            from core.database import SHELF_CONFIG
            DB["shelf_state"] = []
            for level, num_blocks in SHELF_CONFIG.items():
                for block in range(1, num_blocks + 1):
                    DB["shelf_state"].append({"level": level, "block": block, "lots": []})

        # 2. Reset all cells to empty first (Authoritative sync from Gateway)
        # Any local cell not in 'restored_state' should be empty
        for cell in DB["shelf_state"]:
            cell["lots"] = []

        # 3. Apply restored state
        for cell_data in restored_state:
            try:
                level = int(cell_data.get("level"))
                block = int(cell_data.get("block"))
                lots = cell_data.get("lots", [])
            except (ValueError, TypeError):
                continue
                
            for cell in DB["shelf_state"]:
                if cell.get("level") == level and cell.get("block") == block:
                    cell["lots"] = lots
                    total_updated += 1
                    # Persist to SQLite
                    sqlite.save_shelf_cell(level, block, lots)
                    break
    return total_updated

def sync_jobs_from_list(new_jobs: list) -> int:
    """
    Reconciles local jobs with authoritative list from Gateway.
    - Adds new jobs found on Gateway.
    - Removes local jobs that are NOT on Gateway (unless they are recently completed/in retry).
    """
    added = 0
    removed = 0
    
    with DB_LOCK:
        # 1. Prepare Gateway keys
        nw_keys = set()
        gw_jobs_by_key = {}
        for j in new_jobs:
            try:
                # Mock Gateway/Gateway usually returns raw fields
                # normalize_job_fields handles str/int conversion
                norm = normalize_job_fields(j)
                key = make_job_key(norm)
                nw_keys.add(key)
                gw_jobs_by_key[key] = norm
            except Exception:
                continue

        # 2. Identify local jobs to remove (In local but NOT on Gateway)
        local_keys = set(DB.get("jobs_index", set()))
        keys_to_remove = local_keys - nw_keys
        
        for k in keys_to_remove:
            # Check if this job was recently completed (Ghost Prevention)
            # parts: biz|lot_no|L-B|place_flg
            parts = k.split("|")
            if len(parts) >= 4:
                lot_no = parts[1]
                place_flg = parts[3]
                # If recently completed, we DON'T remove it yet from index/jobs because it's locally 'handled'
                # but if Gateway doesn't have it, and it's NOT in RECENTLY_COMPLETED, it's a 'ghost' or cancelled.
                if not is_job_recently_completed(lot_no, place_flg):
                    # Truly gone from Gateway
                    keys_to_remove.add(k)
                else:
                    # Keep it locally for a bit (grace period)
                    continue

        if keys_to_remove:
            DB["jobs"] = [j for j in DB["jobs"] if make_job_key(j) not in keys_to_remove]
            DB["jobs_index"].difference_update(keys_to_remove)
            # SQLite cleanup for batches
            for k in keys_to_remove:
                parts = k.split("|")
                if len(parts) >= 2:
                    sqlite.delete_jobs_by_lot(parts[1]) # Simple lot-based cleanup
            removed = len(keys_to_remove)

        # 3. Add new jobs from Gateway (In Gateway but NOT in local)
        for k in nw_keys:
            if k not in local_keys:
                # upsert_job_from_gateway handles ghost check internally
                if upsert_job_from_gateway(gw_jobs_by_key[k]):
                    added += 1

        if added > 0 or removed > 0:
            rebuild_lot_index_from_jobs()
            
    return added
