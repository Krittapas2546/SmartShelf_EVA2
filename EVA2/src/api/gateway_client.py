import httpx
import os
from core.logger import logger
from core.config import GATEWAY_BASE_URL, LOCAL_IP
from core.database import DB

# Global shelf information (aliased to DB["config"])
GLOBAL_SHELF_INFO = DB["config"]

# Sync initial env var if present
if os.getenv("SHELF_ID"):
    GLOBAL_SHELF_INFO["shelf_id"] = os.getenv("SHELF_ID")

async def ping_gateway() -> bool:
    """Check if Gateway is reachable using requestID (POST) which is lightweight."""
    try:
        url = f"{GATEWAY_BASE_URL}/IoTManagement/shelf/requestID"
        # We can send an empty body or minimal IP; Gateway handles it or returns error, both imply connectivity
        # But to be safe and "valid", let's send a dummy IP or the one we have
        local_ip = LOCAL_IP
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.post(
                url, 
                json={"shelf_ip": local_ip},
                headers={"Content-Type": "application/json"}
            )
            # 200 = Success, 400 = Bad Request (still reachable), etc.
            # Real gateway returns 200 if IP found, maybe 200 with new ID if not.
            return resp.status_code in (200, 201)
    except Exception:
        return False

async def set_gateway_online(is_online: bool):
    """
    Update the global gateway status and notify the UI if it changed.
    Called by both active API calls and the passive health check.
    """
    from core.database import DB
    
    # Broadcast if changed OR if we want to ensure UI is updated (e.g. at startup)
    status_changed = (is_online != DB.get("gateway_online"))
    DB["gateway_online"] = is_online
    
    if status_changed:
        msg = f"Gateway status changed to: {'CONNECTED' if is_online else 'DISCONNECTED'}"
        if is_online: logger.info(msg)
        else: logger.warning(msg)
    
    # Always broadcast to clear "Checking..." on late connections
    try:
        from api.websockets import manager, build_snapshot
        import json
        await manager.broadcast(json.dumps(build_snapshot()))
    except Exception as e:
        logger.error(f"Gateway status broadcast failed: {e}")

def get_actual_local_ip():
    """Returns the pre-detected local IP from config."""
    return LOCAL_IP

async def fetch_layout_from_gateway(shelf_id: str = None):
    """Fetch layout configuration (capacity and slots) from Gateway."""
    try:
        # Use provided shelf_id if available, otherwise fallback to global
        if not shelf_id:
            shelf_id = GLOBAL_SHELF_INFO.get("shelf_id") or "UNKNOWN"
        
        gateway_payload = {
            "shelf_id": shelf_id,
            "update_flg": "0"
        }
        
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        
        logger.debug(f"Fetching layout from Gateway: {GATEWAY_BASE_URL}/IoTManagement/shelf/layout")
        
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                f"{GATEWAY_BASE_URL}/IoTManagement/shelf/layout",
                json=gateway_payload,
                headers=headers
            )
            
            if response.status_code == 200:
                logger.debug(f"Layout fetched successfully")
                await set_gateway_online(True)
                return response.json()
            else:
                logger.error(f"Gateway layout fetch failed: {response.status_code}")
                return None
    except Exception as e:
        logger.error(f"Layout fetch error: {e}")
        await set_gateway_online(False)
        return None

async def sync_layout_to_gateway(layout_data: dict, shelf_id: str = None):
    """Sync local layout data to the Gateway."""
    try:
        if not shelf_id:
            shelf_id = GLOBAL_SHELF_INFO.get("shelf_id", "UNKNOWN")
        
        gateway_payload = {
            "shelf_id": shelf_id,
            "update_flg": "1",
            "slots": layout_data
        }
        
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                f"{GATEWAY_BASE_URL}/IoTManagement/shelf/layout",
                json=gateway_payload,
                headers=headers
            )
            if response.status_code == 200:
                await set_gateway_online(True)
                return response.json()
            return None
    except Exception as e:
        logger.error(f"Layout sync error: {e}")
        await set_gateway_online(False)
        return False

async def log_to_gateway(event_type: str, event_data: dict, shelf_id: str = None):
    """Gateway logging proxy (Local log only currently)."""
    logger.debug(f"Gateway log proxy: {event_type} - {event_data}")
    return True

async def get_logs_from_gateway(limit: int = 20, event_type: str = None):
    """Fetch logs from Gateway endpoint which auto-detects shelf by IP."""
    try:
        params = {"limit": limit}
        if event_type:
            params["event_type"] = event_type
            
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                f"{GATEWAY_BASE_URL}/IoTManagement/shelf/requestID",
                params=params
            )
            if response.status_code == 200:
                return response.json()
            else:
                return {"error": f"Gateway returned {response.status_code}"}
    except Exception as e:
        return {"error": str(e)}

async def get_pending_jobs_from_gateway():
    """Fetch pending jobs from Gateway for power-loss recovery."""
    try:
        shelf_id = GLOBAL_SHELF_INFO.get("shelf_id")
        if not shelf_id:
            local_ip = get_actual_local_ip()
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    f"{GATEWAY_BASE_URL}/IoTManagement/shelf/requestID",
                    headers={"Accept": "application/json", "Content-Type": "application/json"},
                    json={"shelf_ip": local_ip},
                )
            if resp.status_code != 200:
                # Unable to get shelf ID -> Likely server issue or misconfiguration
                await set_gateway_online(False)
                return {"status": "gateway_error", "message": "Cannot get shelf_id"}
            
            data = resp.json()
            shelf_id = data.get("shelf_id")
            GLOBAL_SHELF_INFO["shelf_id"] = shelf_id
            GLOBAL_SHELF_INFO["local_ip"] = LOCAL_IP
            
            # [Phase 6] Check for remote deploy signal
            if data.get("update_available"):
                GLOBAL_SHELF_INFO["update_available"] = True
                GLOBAL_SHELF_INFO["deploy_version"] = data.get("deploy_version")
                GLOBAL_SHELF_INFO["deploy_remote"] = data.get("deploy_remote", "origin")
                GLOBAL_SHELF_INFO["deploy_branch"] = data.get("deploy_branch", "main")
                logger.info(f"Remote update detected! {GLOBAL_SHELF_INFO['deploy_remote']}/{GLOBAL_SHELF_INFO['deploy_branch']} (Version: {data.get('deploy_version')})")

        pending_url = f"{GATEWAY_BASE_URL}/IoTManagement/shelf/pending/{shelf_id}"
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(pending_url, headers={"Accept": "application/json"})

        if resp.status_code == 200:
            await set_gateway_online(True)
            return resp.json()
        
        # Non-200 response -> Consider Disconnected/Error
        await set_gateway_online(False)
        return {"status": "gateway_error", "code": resp.status_code}
    except Exception as e:
        logger.error(f"Pending jobs fetch error: {e}")
        await set_gateway_online(False)
        return {"status": "error", "message": str(e)}

async def ask_correct_shelf_internal(lot_no: str):
    """Forward correct shelf inquiry to Gateway/LMS."""
    gateway_url = f"{GATEWAY_BASE_URL}/shelf/askCorrectShelf"
    try:
        async with httpx.AsyncClient(timeout=7.0) as client:
            response = await client.post(gateway_url, json={"lot_no": lot_no})
            return response
    except Exception as e:
        raise e

async def restore_shelf_state_from_gateway():
    """Fetch the full shelf inventory state from Gateway."""
    try:
        shelf_id = GLOBAL_SHELF_INFO.get("shelf_id")
        if not shelf_id:
            return None
            
        payload = {"shelf_id": shelf_id, "update_flg": "0", "shelf_state": []}
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{GATEWAY_BASE_URL}/IoTManagement/shelf/shelfItem",
                json=payload
            )
            if resp.status_code == 200:
                await set_gateway_online(True)
                data = resp.json()
                return data.get("data", [])
        return None
    except Exception as e:
        logger.error(f"Restore state failed: {e}")
        await set_gateway_online(False)
        return None

async def sync_shelf_state_to_gateway(shelf_state_data: list):
    """Save the full local shelf inventory state to Gateway."""
    try:
        shelf_id = GLOBAL_SHELF_INFO.get("shelf_id")
        if not shelf_id:
            return False
            
        payload = {"shelf_id": shelf_id, "update_flg": "1", "shelf_state": shelf_state_data}
        logger.info(f"Syncing {len(shelf_state_data)} cells to Gateway ({shelf_id})...")
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{GATEWAY_BASE_URL}/IoTManagement/shelf/shelfItem",
                json=payload
            )
            ok = (resp.status_code == 200)
            if ok: 
                await set_gateway_online(True)
                logger.debug(f"Shelf state synced successfully.")
            else: 
                logger.warning(f"Shelf state sync failed with status {resp.status_code}")
            return ok
    except Exception as e:
        logger.error(f"Sync state failed: {e}")
        await set_gateway_online(False)
        return False

# === Telemetry Functions ===
async def send_telemetry_to_gateway(event: dict) -> bool:
    """
    Send a single telemetry event to Gateway using Query Params for meta fields
    and clean JSON for details.
    """
    try:
        # Extract meta fields for query params
        params = {
            "event_type": event.get("event_type"),
            "shelf_id": event.get("shelf_id"),
            "lot_no": event.get("lot_no")
        }
        # Create a clean payload (don't modify original yet in case of retry)
        clean_payload = {k: v for k, v in event.items() if k not in ("event_type", "shelf_id", "lot_no")}

        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        url = f"{GATEWAY_BASE_URL}/IoTManagement/shelf/telemetry"
        
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(url, json=clean_payload, params=params, headers=headers)
        
        if response.status_code == 200:
            await set_gateway_online(True)
            return True
        else:
            logger.warning(f"Gateway returned {response.status_code} for telemetry {params['event_type']}")
            _save_failed_telemetry_event(event)
            return False
            
    except Exception as e:
        logger.error(f"Failed to send telemetry: {e}")
        await set_gateway_online(False)
        _save_failed_telemetry_event(event)
        return False


async def send_telemetry_batch_to_gateway(events: list) -> bool:
    """
    Send multiple telemetry events to Gateway in batch.
    Used by scheduler retry logic.
    
    Args:
        events: List of telemetry event dicts
    
    Returns:
        bool: True if all sent successfully, False otherwise
    """
    if not events:
        return True
        
    try:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        url = f"{GATEWAY_BASE_URL}/IoTManagement/shelf/telemetry"
        
        failed_events = []
        for event in events:
            try:
                params = {
                    "event_type": event.get("event_type"),
                    "shelf_id": event.get("shelf_id"),
                    "lot_no": event.get("lot_no")
                }
                clean_payload = {k: v for k, v in event.items() if k not in ("event_type", "shelf_id", "lot_no")}
                
                async with httpx.AsyncClient(timeout=10.0) as client:
                    response = await client.post(url, json=clean_payload, params=params, headers=headers)
                
                if response.status_code != 200:
                    failed_events.append(event)
            except Exception:
                failed_events.append(event)
        
        if failed_events:
            from core.recovery import save_failed_telemetry
            save_failed_telemetry(failed_events)
            return False
        
        return True
        
    except Exception as e:
        logger.error(f"Telemetry batch send error: {e}")
        return False


def _save_failed_telemetry_event(event: dict) -> None:
    """Save a single failed telemetry event to the retry file."""
    try:
        from core.recovery import load_failed_telemetry, save_failed_telemetry
        
        failed_events = load_failed_telemetry()
        failed_events.append(event)
        save_failed_telemetry(failed_events)
        
    except Exception as e:
        logger.error(f"Failed to save telemetry for retry: {e}")

# === Maintenance Reporting ===
async def send_update_status_to_gateway(status: str, message: str = None) -> bool:
    """Report software update progress to Gateway."""
    try:
        shelf_id = GLOBAL_SHELF_INFO.get("shelf_id", "UNKNOWN")
        payload = {
            "shelf_id": shelf_id,
            "status": status,
            "message": message
        }
        
        url = f"{GATEWAY_BASE_URL}/api/system/update"
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, json=payload)
            if resp.status_code == 200:
                await set_gateway_online(True)
                return True
            logger.warning(f"Update report failed: {resp.status_code}")
            return False
    except Exception as e:
        logger.error(f"Update report error: {e}")
        await set_gateway_online(False)
        return False

async def push_logs_to_gateway(filename: str, content: str, start: str = None, end: str = None) -> bool:
    """Send local log file content to Gateway."""
    try:
        shelf_id = GLOBAL_SHELF_INFO.get("shelf_id", "UNKNOWN")
        payload = {
            "shelf_id": shelf_id,
            "filename": filename,
            "content": content,
            "start": start,
            "end": end
        }
        
        url = f"{GATEWAY_BASE_URL}/IoTManagement/shelf/logPull"
        async with httpx.AsyncClient(timeout=15.0) as client: # Longer timeout for logs
            resp = await client.post(url, json=payload)
            if resp.status_code == 200:
                await set_gateway_online(True)
                return True
            logger.warning(f"Log push failed: {resp.status_code}")
            return False
    except Exception as e:
        logger.error(f"Log push error: {e}")
        await set_gateway_online(False)
        return False
