# core/telemetry.py
"""
Telemetry collection and transmission module
Sends telemetry events immediately to Gateway with retry mechanism for failures
"""

import asyncio
from datetime import datetime, timezone
from typing import Optional
from core.services import get_shelf_id

# Import will be done at runtime to avoid circular dependencies
# from api.gateway_client import send_telemetry_to_gateway
import os
import psutil
import socket
import time
from core.logger import logger

# Metrics storage
LAST_UI_BOOT_TIME = 0.0
BUTTON_PRESS_COUNT = 0

def set_ui_boot_time(ms: float):
    global LAST_UI_BOOT_TIME
    LAST_UI_BOOT_TIME = float(ms)

def increment_button_press():
    global BUTTON_PRESS_COUNT
    BUTTON_PRESS_COUNT += 1


def utc_now_iso() -> str:
    """Get current Thailand timestamp (GMT+7) in format YYYY-MM-DD HH:MM:SS"""
    from core.services import get_thailand_now
    return get_thailand_now().strftime("%Y-%m-%d %H:%M:%S")


async def log_wrong_button_press(
    lot_no: str,
    place_flg: str,
    press_count: int
) -> None:
    """
    Log wrong button press telemetry event
    
    Args:
        lot_no: Lot number being processed
        place_flg: "0" for pick, "1" for place
        press_count: Number of wrong presses for this instruction
    """
    shelf_id = get_shelf_id()
    event = {
        "event_type": "wrong_button_press",
        "shelf_id": shelf_id,
        "timestamp": utc_now_iso(),
        "lot_no": lot_no,
        "place_flg": str(place_flg),
        "press_count": int(press_count)
    }
    
    await _send_telemetry_event(event)


async def log_instruction_time(
    lot_no: str,
    place_flg: str,
    status: str,
    duration_sec: float
) -> None:
    """
    Log instruction time usage telemetry event
    
    Args:
        lot_no: Lot number being processed
        place_flg: "0" for pick, "1" for place
        status: "complete" or "cancel"
        duration_sec: Duration in seconds
    """
    shelf_id = get_shelf_id()
    event = {
        "event_type": "instruction_time",
        "shelf_id": shelf_id,
        "timestamp": utc_now_iso(),
        "lot_no": lot_no,
        "place_flg": str(place_flg),
        "status": status,
        "duration_sec": float(duration_sec)
    }
    
    await _send_telemetry_event(event)


async def log_failed_send(
    lot_no: str,
    place_flg: str,
    send_count: int
) -> None:
    """
    Log failed send count telemetry event
    
    Args:
        lot_no: Lot number that failed to send
        place_flg: "0" for pick, "1" for place
        send_count: Number of positions that failed to send
    """
    shelf_id = get_shelf_id()
    event = {
        "event_type": "failed_send",
        "shelf_id": shelf_id,
        "timestamp": utc_now_iso(),
        "lot_no": lot_no,
        "place_flg": str(place_flg),
        "send_count": int(send_count)
    }
    
    await _send_telemetry_event(event)


async def log_hardware_error(error_msg: str) -> None:
    """
    Log hardware error telemetry event
    
    Args:
        error_msg: Description of the hardware error
    """
    shelf_id = get_shelf_id()
    event = {
        "event_type": "hardware_error",
        "shelf_id": shelf_id,
        "timestamp": utc_now_iso(),
        "error_msg": str(error_msg)
    }
    
    await _send_telemetry_event(event)


async def log_hardware_heartbeat(scheduler_cycle_ms: float = 0.0) -> None:
    """
    Log hardware heartbeat telemetry event (CPU, Disk, Mem, Uptime, etc.)
    """
    try:
        shelf_id = get_shelf_id()
        
        # System Health
        cpu_usage = psutil.cpu_percent()
        mem = psutil.virtual_memory()
        disk = psutil.disk_usage('/')
        uptime = int(time.time() - psutil.boot_time())
        
        # I2C status from current button reader if available
        from api.hardware import button_reader
        i2c_status = "unknown"
        if button_reader:
            status = button_reader.get_status()
            i2c_status = {
                "detected": status.get("detected_addrs", []),
                "expected": status.get("i2c_addrs", [])
            }

        event = {
            "event_type": "hardware_heartbeat",
            "shelf_id": shelf_id,
            "lot_no": "",
            "timestamp": utc_now_iso(),
            "cpu_temp": get_cpu_temp(),
            "cpu_usage": cpu_usage,
            "memory_usage": mem.percent,
            "disk_usage": disk.percent,
            "uptime": uptime,
            "ui_boot_time_ms": int(LAST_UI_BOOT_TIME),
            "scheduler_cycle_ms": int(scheduler_cycle_ms),
            "total_presses": BUTTON_PRESS_COUNT,
            "i2c_status": i2c_status
        }
        
        await _send_telemetry_event(event)
    except Exception as e:
        from core.logger import logger
        logger.error(f"Error gathering hardware telemetry: {e}")

def get_cpu_temp() -> float:
    """Get CPU temperature on Raspberry Pi"""
    try:
        if os.path.exists("/sys/class/thermal/thermal_zone0/temp"):
            with open("/sys/class/thermal/thermal_zone0/temp", "r") as f:
                return float(f.read()) / 1000.0
        return 0.0
    except:
        return 0.0

async def _send_telemetry_event(event: dict) -> None:
    """
    Internal function to send telemetry event to Gateway
    If send fails, event is saved to failed_telemetry.json for retry
    """
    try:
        # Import here to avoid circular dependency
        from api.gateway_client import send_telemetry_to_gateway
        
        success = await send_telemetry_to_gateway(event)
        
        if success:
            logger.info(f"Sent {event['event_type']} event successfully")
        else:
            logger.info(f"Failed to send {event['event_type']} event, saved for retry")
            
    except Exception as e:
        logger.error(f"Error sending {event.get('event_type', 'unknown')} event: {e}")
        # Error is already handled in gateway_client (saves to JSON)
