import asyncio
import json
import time
from core.database import DB
from core.lot_complete import send_shelf_complete_to_gateway
from core.recovery import save_failed_jobs
from core.logger import logger

async def retry_job_logic():
    """
    Iterate over failed jobs and try to resend them.
    If successful, remove from DB and save disk state.
    """
    retry_map = DB.get("retry_complete", {})
    if not retry_map:
        return

    logger.info(f"Retrying {len(retry_map)} failed jobs...")
    
    # Snapshot keys to iterate safely while modifying
    lots_to_retry = list(retry_map.keys())
    changed = False

    for lot_no in lots_to_retry:
        data = retry_map[lot_no] # {"pending_items": [...], ...}
        items = data.get("pending_items", [])
        
        # Try to send all items
        # If any fail, we keep the lot in retry_map with remaining items (or all if we want simple logic)
        # Simple logic: Try to send all. If all success, remove lot.
        
        success_count = 0
        failed_items = []
        send_count = 0
        
        for item in items:
            # Reconstruct payload (similar to LotComplete)
            payload = {**item, "jobId": None, "status": "success"}
            try:
                ok = await send_shelf_complete_to_gateway(payload)
                if ok:
                    success_count += 1
                else:
                    failed_items.append(item)
                    send_count += 1
            except Exception as e:
                logger.error(f"Retry error for lot {lot_no}: {e}")
                failed_items.append(item)
        
        if len(failed_items) == 0:
            logger.info(f"Lot {lot_no} retry COMPLETE.")
            
            # [NEW] Log telemetry that we recovered this lot
            try:
                from core.telemetry import log_failed_send
                # Extract place_flg from the first item (all items in lot should have same mode)
                first_item = items[0] if items else {}
                place_flg = str(first_item.get("place_flg", "1"))
                # Log the number of items we just successfully sent
                await log_failed_send(lot_no, place_flg, send_count)
                
                # [Ghost Prevention] Refresh the timer so we ignore this job if Gateway echoes it back
                from core.database import mark_job_completed_recently
                mark_job_completed_recently(lot_no, place_flg)
                
            except Exception as e:
                logger.error(f"Telemetry/Ghost log failed for lot {lot_no}: {e}")

            del retry_map[lot_no]
            changed = True
        else:
            # Update pending items to only those that failed
            if len(failed_items) != len(items):
                data["pending_items"] = failed_items
                logger.info(f"Lot {lot_no} partial success ({success_count} sent, {len(failed_items)} remain).")
                changed = True

    if changed:
        save_failed_jobs(retry_map)
        
        # [NEW] Sync inventory to Gateway since we just recovered jobs 
        # that likely modified the shelf state locally
        try:
            from api.gateway_client import sync_shelf_state_to_gateway
            logger.info("Syncing recovered shelf state to Gateway...")
            await sync_shelf_state_to_gateway(DB.get("shelf_state", []))
        except Exception as e:
            logger.error(f"Failed to sync shelf state: {e}")

async def perform_system_refresh():
    """
    Refresh system state (Pending Jobs & Inventory) from Gateway.
    This also serves as a connection health check.
    """
    from api.gateway_client import get_pending_jobs_from_gateway, restore_shelf_state_from_gateway, GLOBAL_SHELF_INFO
    from core.database import sync_jobs_from_list, update_inventory_from_list
    
    try:
        # 1. Sync Jobs (Queue)
        pending_resp = await get_pending_jobs_from_gateway()
        
        # [Phase 6] Check for remote deploy signal
        if GLOBAL_SHELF_INFO.get("update_available"):
            logger.warning("[Scheduler] Remote update signal detected! triggering system update...")
            # Clear flag to prevent double-trigger before restart
            GLOBAL_SHELF_INFO["update_available"] = False
            
            try:
                # Dynamic import to avoid circular dependency at top-level
                from api.routes.system import update_system
                await update_system()
                return # Stop refresh updates as we are restarting
            except Exception as e:
                logger.error(f"[Scheduler] Auto-update failed: {e}")

        if isinstance(pending_resp, dict) and pending_resp.get("status") == "success":
            jobs_list = pending_resp.get("data", [])
            added = sync_jobs_from_list(jobs_list)
            if added > 0:
                logger.info(f"System refresh: Sync'd {len(jobs_list)} jobs from Gateway ({added} new).")
                
            # [Fix] Check if active lot was removed during sync
            from core.lot_session import manager as lot_manager
            active_no = lot_manager.active_lot
            if active_no:
                # Check if it still exists in the authoritative index
                if not DB.get("lot_index", {}).get(active_no):
                    logger.warning(f"Active lot {active_no} removed during sync. Force clearing session & LEDs.")
                    lot_manager.clear(active_no)
                    
                    try:
                        from core.led_controller import clear_all_leds
                        clear_all_leds()
                        # Also broadcast to ensure UI clears any leftover state
                        from api.dependencies import build_snapshot
                        from api.websockets import manager as ws_manager
                        await ws_manager.broadcast(json.dumps(build_snapshot()))
                    except Exception as e:
                        logger.error(f"Failed to clear LEDs after sync removal: {e}")

        # 2. Sync Inventory (Shelf State)
        inventory_list = await restore_shelf_state_from_gateway()
        if inventory_list is not None:
            updated = update_inventory_from_list(inventory_list)
            logger.debug(f"System refresh: Sync'd {updated} inventory positions from Gateway.")
            
    except Exception as e:
        logger.error(f"System refresh failed: {e}")

async def perform_hardware_check():
    """Check hardware connectivity and broadcast to UI for the error popup."""
    try:
        from api.dependencies import get_hardware_health
        from api.websockets import manager as ws_manager
        
        health = get_hardware_health()
        
        # Broadcast the health status specifically for the hardware error popup
        await ws_manager.broadcast(json.dumps({
            "type": "hardware:health",
            "payload": health
        }))
        
        # If there's a critical failure or missing boards, log it periodically
        missing = [b for b in health.get("boards", []) if b["status"] != "online"]
        if missing:
            logger.warning(f"Hardware Health Alert: {len(missing)} board(s) offline/missing.")
            
    except Exception as e:
        logger.error(f"Hardware health check failed: {e}")

async def retry_telemetry_logic():
    """
    Iterate over failed telemetry events and try to resend them.
    If successful, remove from failed_telemetry.json.
    """
    from core.recovery import load_failed_telemetry, save_failed_telemetry
    from api.gateway_client import send_telemetry_batch_to_gateway
    
    failed_events = load_failed_telemetry()
    if not failed_events:
        return
    
    # Check if online before trying (saving network/load)
    if not DB.get("gateway_online"):
        return

    logger.debug(f"Retrying {len(failed_events)} failed telemetry events...")
    
    # Try to send all events
    success = await send_telemetry_batch_to_gateway(failed_events)
    
    if success:
        logger.info(f"All telemetry events sent successfully.")
        save_failed_telemetry([])  # Clear the file
    else:
        # send_telemetry_batch_to_gateway already updated the file with remaining failures
        remaining = load_failed_telemetry()
        logger.info(f"{len(remaining)} telemetry events still pending retry.")

async def start_scheduler():
    """Background task loop"""
    logger.info("Starting background tasks pipeline...")
    iteration = 0
    while True:
        try:
            start_t = time.perf_counter()
            
            # 1. System Refresh & Health Check (Every Minute)
            if iteration % 6 == 0:
                await perform_system_refresh()
            
            # 2. Hardware Heartbeat (Every 60 seconds)
            await perform_hardware_check()
            
            # 3. Retry Logic (Only if online)
            if DB.get("gateway_online"):
                await retry_job_logic()
                await retry_telemetry_logic()
            
            cycle_time_ms = (time.perf_counter() - start_t) * 1000
            
            # 4. Telemetry Heartbeat (Every 30 iterations ~ 30 mins)
            if iteration % 30 == 0:
                try:
                    from core.telemetry import log_hardware_heartbeat
                    await log_hardware_heartbeat(scheduler_cycle_ms=cycle_time_ms)
                except Exception as e:
                    logger.error(f"Heartbeat failed: {e}")

            # 4. Database Maintenance (every 60 iterations ~ 1 hour)
            if iteration % 60 == 0:
                try:
                    from core.sqlite_db import prune_logs, optimize_db
                    await asyncio.to_thread(prune_logs, 7)
                    await asyncio.to_thread(optimize_db)
                    logger.debug("Database maintenance (prune/optimize) completed.")
                except Exception as e:
                    logger.error(f"DB maintenance failed: {e}")
            
            iteration += 1
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            logger.info("Scheduler task cancelled.")
            break
        except Exception as e:
            logger.error(f"Scheduler loop error: {e}")
            await asyncio.sleep(10)
