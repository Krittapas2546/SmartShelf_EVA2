import json
from typing import List, Union
from fastapi import APIRouter, Request, Body
from fastapi.responses import JSONResponse
from pydantic import ValidationError, BaseModel

from core.models import JobRequest
from core.database import DB, validate_position, get_lots_in_position, serialize_shelf_state_as_objects
from core.lot_session import manager as lot_manager
from core.lot_complete import complete_lot_internal
from api.websockets import manager as ws_manager
from api.gateway_client import GLOBAL_SHELF_INFO, get_pending_jobs_from_gateway
from core.logger import logger

router = APIRouter(tags=["Jobs & Lots"])

class LotCompleteRequest(BaseModel):
    lot_no: str

def _normalize_jobs(payload: Union[JobRequest, List[JobRequest]]) -> List[JobRequest]:
    if isinstance(payload, list): return payload
    return [payload]

@router.get("/command", summary="List All Active Jobs")
def get_all_jobs():
    """Return all jobs currently in the work queue."""
    return {"jobs": DB.get("jobs", [])}

@router.post("/command", status_code=201, summary="Create New Jobs")
async def create_job(request: Request):
    """
    Queue new pick or place jobs.
    Uses raw request to ensure we capture LOGS even if validation fails.
    """
    try:
        payload = await request.json()
        logger.debug(f"Received /command. Body: {payload}")
    except Exception as e:
        logger.error(f"Failed to parse JSON body: {e}")
        return JSONResponse(status_code=400, content={"error": "Invalid JSON"})

    from pydantic import TypeAdapter
    try:
        # Manually validate using Pydantic
        adapter = TypeAdapter(Union[JobRequest, List[JobRequest]])
        jobs_raw = adapter.validate_python(payload)
        jobs = _normalize_jobs(jobs_raw)
        logger.debug(f"Validation success. Count: {len(jobs)}")
    except ValidationError as e:
        logger.warning(f"Validation error: {e.errors()}")
        return JSONResponse(status_code=422, content={"error": "Invalid payload structure", "details": e.errors()})
    except Exception as e:
        logger.error(f"Unexpected error: {e}")
        return JSONResponse(status_code=500, content={"error": str(e)})

    created_jobs, errors = [], []

    for idx, job in enumerate(jobs):
        if not getattr(job, "biz", None):
            errors.append({"index": idx, "error": "Missing biz field"})
            continue

        shelf_id = GLOBAL_SHELF_INFO.get("shelf_id") or getattr(job, "shelf_id", "UNKNOWN")
        level, block = int(job.level), int(job.block)
        place_flg = str(job.place_flg)
        trn_status = str(getattr(job, "trn_status", "1"))

        if not validate_position(level, block):
            logger.warning(f"Rejecting job {job.lot_no} due to invalid position L{level}B{block}")
            errors.append({"index": idx, "pos": f"L{level}B{block}", "error": "Invalid position"})
            continue
        
        logger.debug(f"Processing job {job.lot_no} | L{level}B{block} | trn_status={trn_status}")

        # Handle trn_status: 0 = Cancel, 1 = Add/Update
        if trn_status == "0":
            # 1. Full database cleanup
            from core.database import remove_jobs_of_lot
            remove_jobs_of_lot(job.lot_no)
            
            # 2. Session manager cleanup
            lot_manager.clear(job.lot_no)
            
            # 2.5 Clear LEDs (Backend Force)
            from core.led_controller import clear_all_leds
            clear_all_leds()
            
            # 3. Notify Frontend
            await ws_manager.broadcast(json.dumps({
                "type": "job:removed",
                "payload": {"lot_no": job.lot_no}
            }))
            
            # 4. Broadcast full state to ensure UI is updated
            from api.dependencies import build_snapshot
            await ws_manager.broadcast(json.dumps(build_snapshot()))
            
            created_jobs.append({"lot_no": job.lot_no, "action": "cancelled"})
            continue

        # Check for duplicates in queue (only for Add)
        if any(j["lot_no"] == job.lot_no and j["level"] == level and j["block"] == block for j in DB["jobs"]):
            errors.append({"index": idx, "lot": job.lot_no, "error": "Duplicate job"})
            continue

        # Business Rule: Pick needs existing lot
        if place_flg == "0":
            if not any(l["lot_no"] == job.lot_no for l in get_lots_in_position(level, block)):
                errors.append({"index": idx, "error": "Pick rejected: lot not in position"})
                continue

        new_job = job.dict()
        new_job.update({"shelf_id": shelf_id, "level": str(level), "block": str(block), "place_flg": place_flg, "trn_status": trn_status})
        
        # Use upsert to handle checks and indexing consistently
        from core.database import upsert_job_from_gateway
        
        # upsert handles "jobs_index" update validation
        if upsert_job_from_gateway(new_job):
            created_jobs.append(new_job)
            await ws_manager.broadcast(json.dumps({"type": "new_job", "payload": new_job}))
        else:
            # If false, it means duplicate (already caught partly above) or invalid
            errors.append({"index": idx, "lot": job.lot_no, "error": "Duplicate or invalid job (upsert failed)"})

    return {
        "status": "success" if created_jobs else "error",
        "created": len(created_jobs),
        "errors": errors,
        "jobs": created_jobs
    }

@router.post("/command/complete", summary="Complete a Lot (Force)")
async def complete_lot(body: LotCompleteRequest):
    """Manually trigger completion logic for a specific lot."""
    lot_no = body.lot_no
    processing = DB.setdefault("processing_lots", set())
    
    if lot_no in processing:
        return JSONResponse(status_code=409, content={"error": "Lot is currently being processed"})
    
    processing.add(lot_no)
    try:
        result = await complete_lot_internal(lot_no)
        
        # ✅ Force Clear LEDs on Completion
        from core.led_controller import clear_all_leds
        clear_all_leds()
        
        from api.dependencies import build_snapshot
        await ws_manager.broadcast(json.dumps(build_snapshot()))
        return JSONResponse(status_code=result.get("code", 200), content=result)
    finally:
        processing.discard(lot_no)

@router.post("/clearCommand", summary="Cancel/Clear Specific Job")
async def clear_command(request: Request):
    """Gateway command to remove a lot from the local queue."""
    try:
        payload = await request.json()
        lot_no = payload.get("lot_no")
        if not lot_no:
            return JSONResponse(status_code=400, content={"error": "Missing lot_no"})

        # Deep Cleanup
        job_to_cancel = next((j for j in DB["jobs"] if j["lot_no"] == lot_no), None)
        
        from core.database import remove_jobs_of_lot
        remove_jobs_of_lot(lot_no)
        lot_manager.clear(lot_no)

        # ✅ Force Clear LEDs
        from core.led_controller import clear_all_leds
        clear_all_leds()

        await ws_manager.broadcast(json.dumps({
            "type": "job:removed",
            "payload": {"lot_no": lot_no, "canceled_job": job_to_cancel}
        }))

        # Broadcast full state to ensure UI is updated
        from api.dependencies import build_snapshot
        await ws_manager.broadcast(json.dumps(build_snapshot()))

        return {"status": "success", "lot_no": lot_no}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})

@router.get("/api/shelf/occupied")
def get_occupied_positions():
    """List all positions currently holding stock."""
    occupied = []
    for cell in serialize_shelf_state_as_objects():
        for lot in cell.get("lots", []):
            occupied.append({
                "position": f"L{cell['level']}B{cell['block']}",
                "lot_no": lot["lot_no"],
                "tray_count": lot.get("tray_count", 0)
            })
    return {"total": len(occupied), "details": occupied}

@router.get("/api/shelf/summary")
def get_shelf_summary():
    """High-level utilization statistics."""
    cells = serialize_shelf_state_as_objects()
    occupied_count = sum(1 for c in cells if c.get("lots"))
    return {
        "total": len(cells),
        "occupied": occupied_count,
        "empty": len(cells) - occupied_count,
        "occupancy_rate": f"{(occupied_count/len(cells))*100:.1f}%"
    }

@router.post("/api/shelf/pending/load")
async def load_pending_jobs():
    """Recover jobs from Gateway (power loss recovery)."""
    try:
        data = await get_pending_jobs_from_gateway()
        if data.get("status") != "success":
            return data
        
        pending_jobs = data.get("data", [])
        loaded = 0
        from core.database import upsert_job_from_gateway
        
        for job in pending_jobs:
            if upsert_job_from_gateway(job):
                loaded += 1
                await ws_manager.broadcast(json.dumps({"type": "new_job", "payload": job}))
        
        return {"status": "success", "loaded": loaded, "total_pending": len(pending_jobs)}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})
