import json
import time
import asyncio
import threading
from core.database import SHELF_CONFIG, IS_PI, DB
from core.config import ERROR_RESTORE_DELAY, ERROR_LED_DURATION
from core.lot_session import manager as lot_manager
from core.lot_complete import complete_lot_internal
from api.websockets import manager as ws_manager
from core.logger import logger

# Global button reader instance
button_reader = None
BUTTON_READER_AVAILABLE = False
PushButtonReader = None
MAIN_LOOP = None 
restore_timer = None 

# Always import PushButtonReader (it handles simulation mode internally)
try:
    from core.pushbutton_reader import PushButtonReader
    BUTTON_READER_AVAILABLE = True
except ImportError as e:
    logger.error(f"Button reader module error: {e}")
    BUTTON_READER_AVAILABLE = False

# Event Queue for serialized button processing
EVENT_QUEUE = None
WORKER_TASK = None

async def _button_event_worker():
    """Consumes button events from the queue one-by-one to prevent race conditions."""
    global EVENT_QUEUE
    logger.info("Button Event Worker started.")
    
    from api.dependencies import build_snapshot, get_lot_payload
    from core.led_controller import set_led, set_led_targets_batch, clear_all_leds, show_error_feedback

    while True:
        try:
            event = await EVENT_QUEUE.get()
            button_index = event["button_index"]
            position = event["position"]
            level = event["level"]
            block = event["block"]
            
            logger.info(f"Worker processing: L{level}B{block} (BTN {button_index})")

            # 1. Informational Event
            await ws_manager.broadcast(json.dumps({
                "type": "button:press",
                "payload": {
                    "button_index": button_index,
                    "position": position.upper().strip(),
                    "level": level, "block": block,
                    "timestamp": time.time(),
                    "source": "hardware_button"
                }
            }))

            # 2. Lot Required Check
            lot_no = lot_manager.active_lot
            if not lot_no:
                logger.error("No active lot. Sending warning.")
                
                # Show error LED according to config
                show_error_feedback(level, block)
                
                await ws_manager.broadcast(json.dumps({
                    "type": "lot:required",
                    "payload": {"message": "Please select lot first"}
                }))

                # Clear error LED after duration
                def clear_error_led():
                    logger.info("Clearing error feedback LED(s)")
                    clear_all_leds()
                
                # We can reuse the restore_timer logic or just fire-and-forget a timer here
                t = threading.Timer(ERROR_LED_DURATION, clear_error_led)
                t.start()

                EVENT_QUEUE.task_done()
                continue

            # 3. Confirm Position
            status, tgt = lot_manager.confirm(lot_no, level, block)
            logger.info(f"Confirm Status: {status}, Tgt: {tgt}")

            if status == "error":
                logger.error("Status ERROR - Flashing RED")
                
                # Flash RED on the wrong button
                set_led(level, block, 255, 0, 0)
                
                payload = get_lot_payload(lot_no)
                payload.update({
                    "ok": False, "reason": "wrong_position",
                    "position": position.upper().strip(),
                    "target": f"L{tgt[0]}B{tgt[1]}" if tgt else None,
                    "done": False
                })
                await ws_manager.broadcast(json.dumps({
                    "type": "lot:progress", "payload": payload
                }))
                
                # --- Debounced Restore Logic ---
                global restore_timer
                if restore_timer:
                    try:
                        restore_timer.cancel()
                    except: pass

                def restore_state_func():
                    # [Guard] Stop timer leak if lot was cancelled/changed
                    if lot_manager.active_lot != lot_no:
                        return

                    logger.info("Timer expired. Restoring state...")
                    try:
                        clear_all_leds()
                        current_payload = get_lot_payload(lot_no)
                        remaining = current_payload.get("remaining", [])
                        mode = current_payload.get("mode", "pick")
                        color = "green" if mode == "place" else "blue"
                        
                        if remaining:
                            set_led_targets_batch(remaining, color, clear_first=False)

                        # Restore UI State (Run via loop)
                        if MAIN_LOOP and MAIN_LOOP.is_running():
                            asyncio.run_coroutine_threadsafe(
                                ws_manager.broadcast(json.dumps(build_snapshot())), 
                                MAIN_LOOP
                            )
                    except Exception as e:
                        logger.error(f"Restore State Failed: {e}")

                restore_timer = threading.Timer(ERROR_RESTORE_DELAY, restore_state_func)
                restore_timer.start()
                
            elif status == "ok":
                logger.info("Status OK - Updating progress")
                set_led(level, block, 0, 0, 0)
                
                payload = get_lot_payload(lot_no)
                payload.update({
                    "ok": True, "reason": "ok",
                    "position": position.upper().strip(), "done": False
                })
                await ws_manager.broadcast(json.dumps({
                    "type": "lot:progress", "payload": payload
                }))
                await ws_manager.broadcast(json.dumps(build_snapshot()))

            elif status == "done":
                logger.info("Status DONE - Completing lot")
                clear_all_leds()

                payload = get_lot_payload(lot_no)
                payload.update({
                    "ok": True, "reason": "done",
                    "position": position.upper().strip(), "done": True
                })
                await ws_manager.broadcast(json.dumps({
                    "type": "lot:progress", "payload": payload
                }))
                await ws_manager.broadcast(json.dumps({
                    "type": "lot:completed", "payload": {"lot_no": lot_no}
                }))

                # Gateway Notification
                try:
                    logger.info("Syncing with Gateway...")
                    result = await complete_lot_internal(lot_no)
                    logger.info(f"Gateway Result: {result}")

                    await ws_manager.broadcast(json.dumps({
                        "type": "lot:complete:result", "payload": result
                    }))
                except Exception as e:
                    logger.error(f"Gateway sync failed: {e}")

                await ws_manager.broadcast(json.dumps(build_snapshot()))

            EVENT_QUEUE.task_done()

        except Exception as e:
            logger.error(f"Worker Loop Error: {e}")
            import traceback
            traceback.print_exc()
            await asyncio.sleep(0.1)

def init_button_reader(app_loop=None):
    """Build and start the pushbutton reader with full WebSocket and business logic integration."""
    global button_reader, MAIN_LOOP, EVENT_QUEUE, WORKER_TASK
    
    if not BUTTON_READER_AVAILABLE:
        logger.error("Button reader hardware support not found.")
        return False

    if button_reader and getattr(button_reader, "running", False):
        logger.error("Button reader already running.")
        return True
    
    # Capture/Set event loop
    if app_loop:
        MAIN_LOOP = app_loop
    else:
        try:
            MAIN_LOOP = asyncio.get_running_loop()
        except RuntimeError:
            logger.error("init_button_reader must be called from an async context.")
            return False

    # Initialize Event Queue and Worker Task in the loop
    EVENT_QUEUE = asyncio.Queue()
    WORKER_TASK = MAIN_LOOP.create_task(_button_event_worker())

    def button_callback(button_index: int, position: str):
        """Hardware callback: puts events into the queue for ordered processing."""
        from api.dependencies import parse_position
        parsed = parse_position(position)
        if not parsed:
            return
        
        level, block = parsed
        event = {
            "button_index": button_index,
            "position": position,
            "level": level,
            "block": block
        }
        
        # Safely put into the async queue from a hardware thread
        try:
            MAIN_LOOP.call_soon_threadsafe(EVENT_QUEUE.put_nowait, event)
        except Exception as e:
            logger.error(f"Failed to queue button event: {e}")

    # Start hardware reader
    button_reader = PushButtonReader(callback=button_callback)
    button_reader.start_monitoring()
    
    update_button_mapping()
    return True

def update_button_mapping():
    """Dynamic mapping based on the latest SHELF_CONFIG."""
    global button_reader
    if not button_reader:
        return
    try:
        button_reader.auto_map_to_shelf(SHELF_CONFIG)
        logger.info("Button mapping updated.")
    except Exception as e:
        logger.error(f"Mapping update error: {e}")

def stop_button_reader():
    """Graceful shutdown of button hardware threads."""
    global button_reader
    if button_reader:
        button_reader.stop_monitoring()
        logger.info("Button reader stopped.")

def get_button_reader_status():
    """Report hardware state."""
    global button_reader
    if not button_reader:
        return {"available": False, "message": "Not initialized"}
    return {"available": True, **button_reader.get_status()}

def broadcast_hardware_status():
    """Broadcast current hardware health to all connected clients."""
    if not ws_manager:
        return
    
    from api.dependencies import get_hardware_health, build_snapshot
    health = get_hardware_health()
    
    # Run broadcast in a thread-safe way if called from hardware thread
    try:
        loop = MAIN_LOOP
        if loop and loop.is_running():
            asyncio.run_coroutine_threadsafe(
                ws_manager.broadcast(json.dumps({
                    "type": "hardware:health",
                    "payload": health
                })),
                loop
            )
            # Also send full snapshot to ensure grid updates (dead cells)
            asyncio.run_coroutine_threadsafe(
                ws_manager.broadcast(json.dumps(build_snapshot())),
                loop
            )
        else:
            logger.warning("Cannot broadcast hardware status: MAIN_LOOP not running.")
    except Exception as e:
        logger.error(f"Failed to broadcast hardware status: {e}")
