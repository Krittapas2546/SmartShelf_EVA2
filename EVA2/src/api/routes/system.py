import json
import subprocess
import os
import signal
import asyncio
import pathlib
from fastapi import APIRouter, Header
from core.logger import logger
from fastapi.responses import JSONResponse
from core.models import LayoutRequest, ShelfState
from core.database import (
    SHELF_CONFIG, get_shelf_info, log_current_layout, 
    get_layout_status, serialize_shelf_state_as_objects, DB
)
from core.config import LOCAL_IP, RESET_API_KEY
from api.gateway_client import (
    GLOBAL_SHELF_INFO, 
    fetch_layout_from_gateway, sync_layout_to_gateway,
    restore_shelf_state_from_gateway, sync_shelf_state_to_gateway,
    ask_correct_shelf_internal, send_update_status_to_gateway,
    push_logs_to_gateway
)
from api.websockets import manager as ws_manager

router = APIRouter(tags=["System & Layout"])

@router.get("/api/shelf/config")
def get_shelf_config_api():
    """Retrieve current shelf configuration and IP info."""
    try:
        shelf_info = get_shelf_info()
        return {
            "status": "success",
            "shelf_id": GLOBAL_SHELF_INFO.get("shelf_id", "UNKNOWN"),
            "local_ip": GLOBAL_SHELF_INFO.get("local_ip", LOCAL_IP),
            "layout": SHELF_CONFIG,
            "capabilities": shelf_info
        }
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})

@router.get("/api/shelf/state")
def get_shelf_state():
    """Get the current state of every position (stacked lots)."""
    return {"shelf_state": serialize_shelf_state_as_objects()}

@router.get("/api/shelf/layout/status")
def get_layout_status_api():
    """Check if current layout is from Gateway or Fallback."""
    log_current_layout()
    status = get_layout_status()
    return {
        "status": "success",
        "layout_status": status,
        "source": "Gateway" if status.get("gateway_loaded") else "Fallback"
    }

@router.post("/api/shelf/layout")
async def manage_shelf_layout(layout_request: LayoutRequest):
    """Fetch layout from Gateway (0) or Sync to Gateway (1)."""
    try:
        # 1. Use shelf_id from request if provided, otherwise fallback to global
        shelf_id = GLOBAL_SHELF_INFO.get("shelf_id", "UNKNOWN")
        mode = layout_request.update_flg
        
        from api.gateway_client import GATEWAY_BASE_URL
        logger.debug(f"[LAYOUT] Syncing Mode {mode} | Shelf: {shelf_id} | URL: {GATEWAY_BASE_URL}")

        if mode == "0": # Read
            data = await fetch_layout_from_gateway(shelf_id)
            if data and data.get("status") == "success":
                from core.database import update_layout_from_gateway
                gateway_layout = data.get("layout", {})
                if update_layout_from_gateway(gateway_layout):
                    await ws_manager.broadcast(json.dumps({
                        "type": "layout_updated",
                        "payload": {"shelf_id": shelf_id, "layout": gateway_layout}
                    }))
                return {"status": "success", "layout": gateway_layout}
            return JSONResponse(status_code=502, content={"error": "Gateway fetch failed"})
        
        elif mode == "1": # Write/Sync
            # data will now contain the response JSON (or None)
            data = await sync_layout_to_gateway(layout_request.slots, shelf_id)
            
            if data and (data.get("status") == "success" or data.get("ok")):
                # SUCCESS: Update local state using GATEWAY'S returned/normalized layout
                confirmed_layout = data.get("layout") or layout_request.slots
                
                from core.database import update_layout_from_gateway
                if update_layout_from_gateway(confirmed_layout):
                    await ws_manager.broadcast(json.dumps({
                        "type": "layout_updated",
                        "payload": {"shelf_id": shelf_id, "layout": confirmed_layout}
                    }))
                return {"status": "success", "layout": confirmed_layout}
            
            return JSONResponse(status_code=502, content={"error": "Gateway sync failed"})
            
        return JSONResponse(status_code=400, content={"error": "Invalid update_flg"})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})

@router.post("/api/shelf/shelfItem", tags=["Shelf State Management"])
async def manage_shelf_state(request: ShelfState):
    """Manage shelf inventory state - Sync (1) or Restore (0)."""
    try:
        shelf_id = request.shelf_id or GLOBAL_SHELF_INFO.get("shelf_id", "UNKNOWN")
        mode = request.update_flg
        
        if mode == "0": # Restore from Gateway
            restored = await restore_shelf_state_from_gateway()
            if restored is not None:
                # Create a map for fast lookup in shelf_state
                from core.database import serialize_shelf_state_as_objects
                current_objects = serialize_shelf_state_as_objects()
                state_map = {(c["level"], c["block"]): i for i, c in enumerate(current_objects)}
                
                for cell in restored:
                    l, b, lots = cell.get("level"), cell.get("block"), cell.get("lots", [])
                    idx = state_map.get((l, b))
                    if idx is not None:
                        current_objects[idx]["lots"] = lots
                
                DB["shelf_state"] = current_objects
                
                await ws_manager.broadcast(json.dumps({
                    "type": "shelf_state_restored",
                    "payload": {"shelf_id": shelf_id, "shelf_state": restored}
                }))
                return {"status": "success", "shelf_state": restored}
            return JSONResponse(status_code=502, content={"error": "Restore failed"})
            
        elif mode == "1": # Sync to Gateway
            state_to_sync = []
            for item in request.shelf_state:
                state_to_sync.append(item.dict() if hasattr(item, "dict") else item)
            
            success = await sync_shelf_state_to_gateway(state_to_sync)
            if success:
                # Also update local DB if new state was sent in payload
                if state_to_sync:
                    # (Simplified update logic similar to Restore)
                    pass
                await ws_manager.broadcast(json.dumps({
                    "type": "shelf_state_updated",
                    "payload": {"shelf_id": shelf_id, "source": "manual_sync"}
                }))
            return {"status": "success" if success else "error"}
            
        return JSONResponse(status_code=400, content={"error": "Invalid update_flg"})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})

@router.post("/api/system/reset")
async def reset_system(x_api_key: str = Header(None)):
    """Reset all jobs and clear shelf state (debug only). Requires API Key."""
    if x_api_key != RESET_API_KEY:
        return JSONResponse(status_code=403, content={"error": "Unauthorized. Missing or invalid API Key."})

    DB["jobs"] = []
    DB["shelf_state"] = []
    # Re-initialize empty state
    for level, num_blocks in SHELF_CONFIG.items():
        for block in range(1, num_blocks + 1):
            DB["shelf_state"].append({"level": level, "block": block, "lots": []})
    DB["job_counter"] = 0
    await ws_manager.broadcast(json.dumps({"type": "system_reset"}))
    return {"status": "success"}

@router.get("/ShelfName")
async def get_shelf_info_endpoint():
    """Endpoint for Gateway to detect shelf by IP and return ID/Name."""
    import httpx
    from api.gateway_client import GATEWAY_BASE_URL
    try:
        local_ip = LOCAL_IP
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.post(
                f"{GATEWAY_BASE_URL}/IoTManagement/shelf/requestID",
                json={"shelf_ip": local_ip}
            )
            if resp.status_code == 200:
                data = resp.json()
                sid = data.get("shelf_id") or data.get("data", {}).get("shelf_id")
                sname = data.get("shelf_name") or data.get("data", {}).get("shelf_name") or sid
                if sid: 
                    logger.debug(f"Shelf ID resolved from Gateway: {sid}")
                    GLOBAL_SHELF_INFO["shelf_id"] = sid
                else:
                    logger.warning(f"No shelf_id in Gateway response: {data}")
                
                if sname: GLOBAL_SHELF_INFO["shelf_name"] = sname
                GLOBAL_SHELF_INFO["local_ip"] = local_ip
                return {"success": True, "shelf_id": sid, "shelf_name": sname, "local_ip": local_ip}
        logger.error(f"Gateway /requestID failed with status {resp.status_code}")
        return {"success": False, "error": f"Gateway communication failed ({resp.status_code})"}
    except Exception as e:
        return {"success": False, "error": str(e)}

@router.post("/api/shelf/askCorrectShelf")
async def ask_correct_shelf_api(payload: dict):
    """Bridge for UI to ask LMS where a lot should be placed."""
    try:
        lot_no = payload.get("lot_no")
        if not lot_no:
            return JSONResponse(status_code=400, content={"error": "Missing lot_no"})
        
        resp = await ask_correct_shelf_internal(lot_no)
        return resp.json()
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})
@router.post("/api/system/update")
async def update_system(remote: str = None, branch: str = None, force: bool = False):
    """Execute the update script and restart the application."""
    try:
        # Fallback to stored deploy info if not explicitly provided
        remote = remote or GLOBAL_SHELF_INFO.get("deploy_remote", "origin")
        branch = branch or GLOBAL_SHELF_INFO.get("deploy_branch") or "main"
        
        # Move to project root (system.py is in EVA2/src/api/routes)
        root_dir = pathlib.Path(__file__).parent.parent.parent.parent.parent
        script_path = root_dir / "scripts" / "update.sh"
        
        logger.info(f"Running update script at {script_path} (Remote: {remote}, Branch: {branch}, Force: {force})")
        
        # Report "started" to Gateway
        await send_update_status_to_gateway("started", f"Update initiated: {remote}/{branch}")
        
        if not script_path.exists():
            error_msg = f"Update script not found at {script_path}"
            await send_update_status_to_gateway("failed", error_msg)
            return JSONResponse(status_code=404, content={"error": error_msg})
        
        # Prepare arguments
        args = ["bash", str(script_path), "--remote", remote, "--branch", branch]
        if force:
            args.append("--force")
            
        # Run the update script
        process = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        stdout, stderr = await process.communicate()
        
        return_code = process.returncode
        logger.debug(f"Update script exit code: {return_code}")
        
        if return_code == 0:
            msg = "Already up to date"
            await send_update_status_to_gateway("success", msg)
            return {"status": "success", "message": msg, "output": stdout.decode()}
        elif return_code == 1:
            # Update performed. Need to restart.
            message = "Update installed successfully. System will restart in 3 seconds."
            logger.info(message)
            await send_update_status_to_gateway("success", "Update installed. Restarting.")
            asyncio.create_task(restart_after_delay(3))
            return {"status": "success", "message": message, "output": stdout.decode()}
        else:
            error_msg = stderr.decode() or "Unknown error"
            logger.error(f"Update failed: {error_msg}")
            await send_update_status_to_gateway("failed", f"Script failed (code {return_code}): {error_msg}")
            return JSONResponse(status_code=500, content={"error": f"Update failed: {error_msg}"})
            
    except Exception as e:
        print(f"[SYSTEM] Update exception: {e}")
        return JSONResponse(status_code=500, content={"error": str(e)})

async def restart_after_delay(seconds: int):
    """Wait and then terminate the process, relying on systemd to restart it."""
    await asyncio.sleep(seconds)
    logger.info("Restarting now...")
    # This will kill the process. If running under systemd with Restart=always, it will come back.
    os.kill(os.getpid(), signal.SIGTERM)

@router.post("/api/system/report_boot")
async def report_ui_boot(payload: dict):
    """Receive boot time metric from the frontend."""
    ms = payload.get("boot_time_ms", 0)
    from core.telemetry import set_ui_boot_time
    set_ui_boot_time(ms)
    from core.logger import logger
    logger.info(f"UI Boot Time reported: {ms}ms")
    return {"status": "success"}

@router.get("/api/system/logs")
async def get_system_logs(source: str = "db", lines: int = 200, start: str = None, end: str = None):
    """
    Get system logs remotely.
    - source="db": Returns last N ERROR/CRITICAL logs from SQLite (JSON).
    - source="file": Returns last N lines from the full system.log (Text).
    - start/end: Optional ISO-like strings (e.g., "2026-01-13 08:30")
    """
    try:
        if source == "db":
            from core.sqlite_db import load_logs
            logs = load_logs(limit=lines, start_date=start, end_date=end)
            return {"status": "success", "source": "db", "logs": logs}
        
        elif source == "file":
            from core.logger import LOG_FILE
            if not os.path.exists(LOG_FILE):
                return JSONResponse(status_code=404, content={"error": "Log file not found"})
            
            # Read last N lines safely
            with open(LOG_FILE, "r", encoding="utf-8") as f:
                content = f.readlines()
                
                # Simple prefix-based filter for the file source (YYYY-MM-DD HH:mm:ss)
                if start or end:
                    filtered = []
                    for line in content:
                        ts_prefix = line[:19] # Potential timestamp
                        if start and ts_prefix < start:
                            continue
                        if end and ts_prefix > end:
                            continue
                        filtered.append(line)
                    content = filtered

                last_lines = content[-lines:] if len(content) > lines else content
                return {
                    "status": "success", 
                    "source": "file", 
                    "lines": len(last_lines),
                    "content": "".join(last_lines)
                }
        
        return JSONResponse(status_code=400, content={"error": "Invalid source. Use 'db' or 'file'."})
    except Exception as e:
        logger.error(f"Failed to retrieve logs: {e}")
        return JSONResponse(status_code=500, content={"error": str(e)})

@router.post("/api/system/logs/push")
async def push_logs_to_gateway_api(start: str = None, end: str = None):
    """Manually push current system.log to Gateway with optional date filtering."""
    try:
        from core.logger import LOG_FILE
        if not os.path.exists(LOG_FILE):
            return JSONResponse(status_code=404, content={"error": "Log file not found locally"})
        
        with open(LOG_FILE, "r", encoding="utf-8") as f:
            content = f.readlines()
            
            # Filter by date if start/end provided
            if start or end:
                filtered = []
                for line in content:
                    ts_prefix = line[:19] # Potential timestamp
                    if start and ts_prefix < start:
                        continue
                    if end and ts_prefix > end:
                        continue
                    filtered.append(line)
                content = filtered

            # Take last 1000 lines of what's left
            recent = content[-1000:] if len(content) > 1000 else content
            payload_str = "".join(recent)
            
        success = await push_logs_to_gateway(os.path.basename(LOG_FILE), payload_str, start=start, end=end)
        if success:
            return {"status": "success", "message": f"Successfully pushed {len(recent)} lines to Gateway"}
        return JSONResponse(status_code=502, content={"error": "Gateway rejected log push"})
    except Exception as e:
        logger.error(f"Manual log push failed: {e}")
        return JSONResponse(status_code=500, content={"error": str(e)})
