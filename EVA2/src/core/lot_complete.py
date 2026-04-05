# core/lot_complete.py
from typing import Dict, Any, List, Tuple
import httpx

from core.services import utc_now_str, gateway_base_url, get_shelf_id
from core.database import (
    DB, remove_jobs_of_lot, 
    add_lot_to_position, remove_lot_from_position
)
from core.lot_session import manager as lot_manager

# ----------------------------
# helpers
# ----------------------------

def _find_job_like_for(lot_no: str, level: int, block: int) -> dict:
    """
    ดึงข้อมูลอ้างอิงของงานเพื่อส่ง Gateway:
    พยายามหาจาก DB["jobs"] ก่อน → ไม่เจอใช้ get_shelf_id เป็น fallback
    """
    shelf_id = get_shelf_id()
    for j in DB.get("jobs", []):
        try:
            if j.get("lot_no") == lot_no and int(j.get("level")) == int(level) and int(j.get("block")) == int(block):
                # Prefer a non-UNKNOWN shelf_id
                job_sid = j.get("shelf_id")
                final_sid = job_sid if (job_sid and job_sid != "UNKNOWN") else shelf_id
                
                return {
                    "lot_no": lot_no,
                    "shelf_id": final_sid,
                    "level": str(level),
                    "block": str(block),
                    "place_flg": str(j.get("place_flg", "1")),
                    "trn_status": str(j.get("trn_status", "0")),
                    "tray_count": str(int(j.get("tray_count", 1))),
                    "biz": j.get("biz"),
                    "jobId": None,  # เลิกใช้ jobId
                }
        except Exception:
            continue
    # fallback
    return {
        "lot_no": lot_no,
        "shelf_id": shelf_id,
        "level": str(level),
        "block": str(block),
        "place_flg": "1",
        "trn_status": "0",
        "tray_count": "1",
        "biz": "UNKNOWN",
        "jobId": None,
    }

def _positions_from_lot_index(entry: dict) -> List[Tuple[int, int]]:
    """
    รองรับ 2 รูปแบบ:
    - ชุดใหม่: positions = set((l,b), ...)
    - รูปแบบเก่า/ประยุกต์: positions = [{"level":..,"block":..}, ...]
    """
    pos_raw = entry.get("positions")
    out: List[Tuple[int, int]] = []
    if not pos_raw:
        return out
    if isinstance(pos_raw, set):
        for t in pos_raw:
            try:
                L, B = int(t[0]), int(t[1])
                out.append((L, B))
            except Exception:
                pass
    else:
        # รองรับ list ของ dict
        try:
            out = [(int(p["level"]), int(p["block"])) for p in pos_raw]
        except Exception:
            out = []
    return out

def build_complete_array_for_lot(lot_no: str) -> List[dict]:
    """
    คืนรายการที่จะส่งให้ Gateway ต่อจุดใน lot นั้น
    แหล่งข้อมูล: lot_index → fallback: DB['jobs']
    """
    entry = DB.get("lot_index", {}).get(lot_no, {}) or {}
    positions: List[Tuple[int, int]] = _positions_from_lot_index(entry)

    # fallback จากคิว (กรณี lot_index ว่าง)
    if not positions:
        for j in DB.get("jobs", []):
            if j.get("lot_no") == lot_no:
                try:
                    positions.append((int(j["level"]), int(j["block"])))
                except Exception:
                    pass

    positions = sorted({(L, B) for (L, B) in positions}, key=lambda x: (x[0], x[1]))
    items = [_find_job_like_for(lot_no, L, B) for (L, B) in positions]

    if not items:
        print(f"build_complete_array_for_lot: no positions for lot {lot_no}")
        print(f"   lot_index keys: {list(DB.get('lot_index', {}).keys())}")
        print(f"   queue has {sum(1 for j in DB.get('jobs', []) if j.get('lot_no')==lot_no)} jobs for this lot")

    return items

from core.logger import logger
from api.gateway_client import set_gateway_online

async def send_shelf_complete_to_gateway(job: dict) -> bool:
    """
    ส่งข้อมูล ShelfComplete ไป Gateway (ภายนอกคุม idempotent)
    """
    try:
        if not job.get("biz"):
            logger.warning(f"Missing biz for lot {job.get('lot_no')} L{job.get('level')}B{job.get('block')}")
            return False

        shelf_complete_data = {
            "job_id": job.get("jobId"),        # None (เลิกใช้)
            "biz": job["biz"],
            "shelf_id": job.get("shelf_id", "UNKNOWN"),
            "lot_no": job["lot_no"],
            "level": str(job["level"]),
            "block": str(job["block"]),
            "place_flg": str(job["place_flg"]),
            "trn_status": str(job.get("trn_status", "1")),
            "tray_count": str(job.get("tray_count", 1)),
            "status": "success",
        }

        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        url = f"{gateway_base_url()}/shelf/complete"
        logger.debug(f"Sending ShelfComplete for lot {job['lot_no']} to {url}")

        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(url, json=shelf_complete_data, headers=headers)

        if response.status_code == 200:
            try:
                body = response.json()
                if body.get("status") == "success":
                    await set_gateway_online(True)
                    logger.debug(f"ShelfComplete accepted for lot {job['lot_no']}")
                    return True
                
                logger.warning(f"ShelfComplete rejected: {body.get('message')}")
                return False
            except ValueError:
                logger.error("Gateway ShelfComplete: invalid JSON response")
                return False
        else:
            logger.error(f"Gateway ShelfComplete HTTP error: {response.status_code}")
            await set_gateway_online(False)
            return False

    except Exception as e:
        logger.error(f"ShelfComplete Gateway connection error: {e}")
        await set_gateway_online(False)
        return False

# ----------------------------
# ฟังก์ชันจบลอต (เรียกได้จาก WS/HTTP)
# ----------------------------

_IN_PROGRESS_LOTS: set[str] = set()

async def complete_lot_internal(lot_no: str) -> Dict[str, Any]:
    """
    รวมรายการตำแหน่งของ lot แล้วส่งผลไป Gateway แบบ idempotent
    ใช้ร่วมได้ทั้งจาก WS และ HTTP endpoint
    """
    if not lot_no:
        return {"status": "error", "message": "lot_no required", "server_ts": utc_now_str()}

    if lot_no in _IN_PROGRESS_LOTS:
        return {"status": "accepted", "message": "already in progress", "lot_no": lot_no, "server_ts": utc_now_str()}

    _IN_PROGRESS_LOTS.add(lot_no)
    try:
        items = build_complete_array_for_lot(lot_no)
        
        # [NEW] Clear active lot session immediately
        if lot_manager.active_lot == lot_no:
            lot_manager.active_lot = None
            
        # [IMMEDIATE PURGE] Remove from DB['jobs'] and mark for ghost prevention 
        # BEFORE any slow network calls. This ensures snapshots are clean immediately.
        try:
            from core.database import remove_jobs_of_lot, mark_job_completed_recently
            
            # Use fallback "1" if no items found (already in purge mode)
            pf_val = str(items[0].get("place_flg", "1")) if items else "1"
            
            # 1. Mark as recently completed (blocks re-adds from background scheduler)
            mark_job_completed_recently(lot_no, pf_val)
            
            # 2. Hard remove from current memory (ensures next build_snapshot is clean)
            remove_jobs_of_lot(lot_no)
            
            # 2.5 Broadcast snapshot IMMEDIATELY to all clients (Snappy UI)
            from api.websockets import manager as ws_manager
            from api.dependencies import build_snapshot
            asyncio.create_task(ws_manager.broadcast(json.dumps(build_snapshot())))
            
        except Exception as e:
            logger.error(f"Early cleanup failed for lot {lot_no}: {e}")

        try:
            from core.led_controller import clear_all_leds
            clear_all_leds()
        except: pass

        if not items:
            DB.get("lot_index", {}).pop(lot_no, None)
            DB.get("active_lots", set()).discard(lot_no)
            return {
                "status": "error",
                "code": 404,
                "message": f"No positions found for lot {lot_no}. State cleared locally anyway.",
                "data": [],
                "lot_no": lot_no,
                "sent_count": 0,
                "success_count": 0,
                "failure_count": 0,
                "gateway_success": False,
                "server_ts": utc_now_str(),
            }

        success, failures = 0, []
        for jp in items:
            payload_for_gateway = {**jp, "jobId": None, "status": "success"}
            try:
                ok = await send_shelf_complete_to_gateway(payload_for_gateway)
                if ok:
                    success += 1
                else:
                    failures.append({"item": jp, "reason": "gateway_false"})
            except Exception as e:
                failures.append({"item": jp, "reason": f"exception:{type(e).__name__}", "error": str(e)})

        ok_all = (len(failures) == 0)

        # ----- Update Local Shelf State -----
        # This ensures the UI "shelf layout" is updated immediately
        lot_entry = DB.get("lot_index", {}).get(lot_no, {})
        if lot_entry:
            mode = lot_entry.get("mode", "place")
            biz = lot_entry.get("biz", "Unknown")
            tray_count_map = lot_entry.get("tray_count_by_pos", {})
            
            for item in items:
                L, B = int(item["level"]), int(item["block"])
                if mode == "place":
                    # Get tray count for this specific position if available
                    pos_key = f"L{L}B{B}"
                    tc = int(tray_count_map.get(pos_key, item.get("tray_count", 1)))
                    add_lot_to_position(L, B, lot_no, tc, biz)
                else: # pick
                    remove_lot_from_position(L, B, lot_no)

            # Persistent sync back to Gateway now that local state is updated
            from api.gateway_client import sync_shelf_state_to_gateway, restore_shelf_state_from_gateway, get_pending_jobs_from_gateway
            await sync_shelf_state_to_gateway(DB.get("shelf_state", []))

            # 🔄 NEW: Refresh everything from Gateway to ensure perfect sync (User Request)
            try:
                # 1. Refresh Inventory
                restored_state = await restore_shelf_state_from_gateway()
                if restored_state and isinstance(restored_state, list):
                    from core.database import update_inventory_from_list
                    update_inventory_from_list(restored_state)
                    print(f"[Lot Complete] Inventory refreshed from Gateway.")

                # 2. Refresh Job Queue (Trust Server State)
                pending_data = await get_pending_jobs_from_gateway()
                if pending_data.get("status") == "success":
                    from core.database import upsert_job_from_gateway
                    
                    server_jobs = pending_data.get("data", [])
                    server_job_ids = set()
                    new_jobs_count = 0
                    
                    # A. Upsert server jobs
                    for job in server_jobs:
                        # Use lot_no as key if job_id missing? Or construct unique key?
                        # upsert_job_from_gateway handles internal logic.
                        # We just track what we saw to prune later.
                        if upsert_job_from_gateway(job):
                            new_jobs_count += 1
                        
                        # Track key for pruning: job_id is explicit, fallback to lot_no
                        jid = job.get("job_id") or job.get("lot_no")
                        if jid: server_job_ids.add(jid)

                    # B. Prune local jobs not in server list (Sync Cancelled)
                    # We only prune 'pending' jobs. Active or completed are safely ignored here?
                    # "trust server state first" -> if server says pending list is X, Y, Z
                    # We should remove any pending job A that is NOT in X, Y, Z.
                    
                    local_jobs = DB.get("jobs", [])
                    # Rebuild list keeping only valid ones
                    valid_jobs = []
                    removed_count = 0
                    
                    for j in local_jobs:
                        # Only prune if it's supposed to be pending
                        if j.get("status") == "pending":
                            # Match logic: try job_id first, then lot_no
                            jid = j.get("job_id") or j.get("lot_no")
                            if jid in server_job_ids:
                                valid_jobs.append(j)
                            else:
                                # Not in server list -> REMOVE
                                removed_count += 1
                                print(f"[Lot Complete] Pruning cancelled job locally: {j.get('lot_no')}")
                        else:
                            # Keep non-pending (completed/cancelled locally)
                            valid_jobs.append(j)
                    
                    DB["jobs"] = valid_jobs

                    if new_jobs_count > 0 or removed_count > 0:
                        print(f"[Lot Complete] Sync result: {new_jobs_count} new, {removed_count} removed.")
            except Exception as e:
                print(f"[Lot Complete] Refresh from Gateway failed: {e}")

        if not ok_all:
            retry_bucket = DB.setdefault("retry_complete", {})
            retry_bucket[lot_no] = {
                "pending_items": [f["item"] for f in failures],
                "last_success": success,
                "server_ts": utc_now_str()
            }
            
            # Save to disk for durability
            try:
                from core.recovery import save_failed_jobs
                save_failed_jobs(DB["retry_complete"])
            except ImportError:
                print("[WARN] recovery module not found, skipping disk save")
            except Exception as e:
                print(f"[WARN] Failed to save retry bucket: {e}")

        # Telemetry: Finalize instruction time usage (complete)
        lot_manager.finalize_telemetry(lot_no, status="complete")

        # ----- Cleanup -----
        DB.get("lot_index", {}).pop(lot_no, None)
        DB.get("active_lots", set()).discard(lot_no)

        # ----- คืนผลให้ caller -----
        

        http_code = 200 if ok_all else (207 if success > 0 else 502)
        status_txt = "success" if ok_all else ("partial" if success > 0 else "fail")
        message = "Send complete successfully" if ok_all else ("Send partially complete" if success > 0 else "Send failed")

        return {
            "status": status_txt,
            "code": http_code,
            "message": message,
            "data": [{
                "biz": it.get("biz", "Unknown"),
                "shelf_id": it["shelf_id"],
                "lot_no": it["lot_no"],
                "level": str(it["level"]),
                "block": str(it["block"]),
                "place_flg": str(it["place_flg"]),
                "trn_status": str(it["trn_status"]),
                "tray_count": str(it["tray_count"]),
            } for it in items],
            "lot_no": lot_no,
            "sent_count": len(items),
            "success_count": success,
            "failure_count": len(failures),
            "gateway_success": ok_all,
            "server_ts": utc_now_str(),
        }
    finally:
        _IN_PROGRESS_LOTS.discard(lot_no)
