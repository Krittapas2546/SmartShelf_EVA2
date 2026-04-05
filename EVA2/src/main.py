from fastapi import FastAPI
import uvicorn
from fastapi.staticfiles import StaticFiles
import pathlib
import socket
import os
import signal
import subprocess
import asyncio
from contextlib import asynccontextmanager
# --- Import Routers จากไฟล์ที่เราสร้าง ---
# --- Import Modular Routes ---
from api.routes import ui, led, hardware, system, jobs as job_routes
from api import websockets, gateway_client, hardware as hardware_manager
from core.config import LOCAL_IP, DEFAULT_PORT
from core.logger import logger

# สร้างแอปพลิเคชัน FastAPI หลัก
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifecycle management for the FastAPI application."""
    # --- Startup Logic ---
    # รอสักครู่ให้เซิร์ฟเวอร์เริ่มต้นเสร็จก่อน
    await asyncio.sleep(0.5)
    
    # Initialize SQLite and load cached data (Jobs/Inventory)
    from core.database import init_database_persistence
    init_database_persistence()
    
    # Initialize shelf info first
    shelf_init_success = await initialize_shelf_info()
    
    # Initialize layout configuration from Gateway (only if shelf info succeeded)
    layout_init_success = False
    if shelf_init_success:
        layout_init_success = await initialize_shelf_layout()
    
    # Then initialize shelf state (requires shelf_id and layout)
    if shelf_init_success:
        await initialize_shelf_state()
    else:
        logger.error("Skipping shelf state initialization due to shelf info failure")
        
    # Summary of initialization status
    logger.debug(f"Initialization Summary: Shelf={shelf_init_success}, Layout={layout_init_success}")
    
    # Start hardware button reader once
    # Start hardware button reader once (Simulation or Real)
    try:
        ok = hardware_manager.init_button_reader(app_loop=asyncio.get_running_loop())
        st = hardware_manager.get_button_reader_status()
        logger.info(f"Button reader autostart: {ok} | status={st}")
    except Exception as e:
        logger.error(f"Button reader autostart failed: {e}")

    try:
        from core.recovery import load_failed_jobs
        from core.database import DB
        failed = load_failed_jobs()
        if failed:
            DB["retry_complete"] = failed
            logger.info(f"Restored {len(failed)} failed jobs from previous session")
    except Exception as e:
        logger.error(f"Failed to restore jobs: {e}")

    # NEW: Start Background Scheduler
    try:
        from core.scheduler import start_scheduler
        asyncio.create_task(start_scheduler())
    except Exception as e:
        logger.error(f"Failed to start scheduler: {e}")
    
    # LED controller warm-up + clear once
    # On Pi: clears hardware strips. On PC: clears mock state.
    try:
        from core.led_controller import clear_all_leds
        res = clear_all_leds()
        logger.info(f"LED controller init/clear: {res}")
    except Exception as e:
        logger.error(f"LED controller init/clear failed: {e}")

    yield
    # --- Shutdown Logic (if any) ---
    logger.info("Shutting down system...")

app = FastAPI(
    title="Smart Shelf API",
    lifespan=lifespan)

# ฟังก์ชันเรียกใช้ตอนเริ่มต้นระบบ
async def initialize_shelf_info():
    """เรียกใช้ฟังก์ชัน get_shelf_info_endpoint โดยตรงแทนการเรียก HTTP"""
    try:
        logger.debug("Initializing shelf information...")
        # Import ฟังก์ชันที่จำเป็น
        from api.routes.system import get_shelf_info_endpoint
        
        # เรียกฟังก์ชันโดยตรงแทนการเรียก HTTP
        result = await get_shelf_info_endpoint()
        
        if result.get("success"):
            shelf_id = result.get("shelf_id")
            logger.debug(f"Shelf initialized: {shelf_id}")
            return True
        else:
            logger.error(f"Failed to initialize shelf info: {result.get('error', 'Unknown error')}")
            return False
    except Exception as e:
        logger.error(f"Error initializing shelf info: {repr(e)}")
        return False

async def initialize_shelf_layout():
    """ดึง layout configuration จาก Gateway เมื่อเริ่มต้นระบบ"""
    try:
        logger.debug("Initializing shelf layout from Gateway...")
        
        # Import ฟังก์ชันที่จำเป็น
        from api.gateway_client import fetch_layout_from_gateway, GLOBAL_SHELF_INFO
        from core.database import update_layout_from_gateway
        
        # ตรวจสอบว่ามี shelf_id แล้วหรือไม่
        shelf_id = GLOBAL_SHELF_INFO.get("shelf_id")
        if not shelf_id:
            logger.warning("No shelf_id available from Gateway, skipping layout initialization")
            return False
            
        # ดึง layout จาก Gateway
        layout_data = await fetch_layout_from_gateway(shelf_id)
        
        if layout_data and layout_data.get("status") == "success":
            gateway_layout = layout_data.get("layout", {})
            
            if gateway_layout:
                # อัปเดต local database configuration
                update_success = update_layout_from_gateway(gateway_layout)
                
                if update_success:
                    logger.debug(f"Layout fetched successfully from Gateway: {len(gateway_layout)} positions")
                    return True
                else:
                    logger.error("Failed to update local database with Gateway layout")
                    return False
            else:
                logger.warning("Empty layout from Gateway, using default configuration")
                return False
        else:
            logger.error("Failed to fetch layout from Gateway")
            return False
            
    except Exception as e:
        logger.error(f"Error initializing layout: {e}")
        return False

async def initialize_shelf_state():
    """กู้คืน shelf state จาก Gateway เมื่อเริ่มต้นระบบ"""
    try:
        logger.debug("Initializing shelf state from Gateway...")
        
        # Import ฟังก์ชันที่จำเป็น
        from api.gateway_client import restore_shelf_state_from_gateway, GLOBAL_SHELF_INFO
        from core.database import DB, SHELF_CONFIG
        
        # ตรวจสอบว่ามี shelf_id แล้วหรือไม่
        if not GLOBAL_SHELF_INFO.get("shelf_id"):
            logger.warning("No shelf_id available, skipping shelf state restore")
            return False
            
        # กู้คืนจาก Gateway
        restored_state = await restore_shelf_state_from_gateway()
        
        # ✅ ตอนนี้ restored_state เป็น list ของ {level, block, lots}
        if restored_state and isinstance(restored_state, list):
            from core.database import update_inventory_from_list
            restored_count = update_inventory_from_list(restored_state)
            logger.debug(f"Shelf state restored from Gateway: {restored_count} positions updated")
            return True
            
        else:
            logger.info("No shelf state data from Gateway, using current local state")
            return True
            
    except Exception as e:
        logger.error(f"Error initializing shelf state: {e}")
        return False

STATIC_PATH = pathlib.Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_PATH), name="static")

app.include_router(ui.router)
app.include_router(led.router)
app.include_router(hardware.router)
app.include_router(system.router)
app.include_router(job_routes.router)
app.include_router(websockets.router)

# --- Main ---
if __name__ == "__main__":
    # --- Kill any existing process on port 8000 before starting ---
    def kill_port_process(port=8000):
        """Kill process using specified port (optimized for Linux)"""
        try:
            import platform
            system = platform.system().lower()
            
            if system == "linux" or system == "darwin": # Linux/macOS
                logger.debug(f"Checking for processes on port {port} (Linux/Unix)...")
                
                # Method 1: Try lsof (most reliable)
                try:
                    result = subprocess.run(f"lsof -t -i:{port}", shell=True, 
                                         capture_output=True, text=True, timeout=5)
                    pids = [p.strip() for p in result.stdout.strip().split() if p.strip().isdigit()]
                    
                    if pids:
                        for pid in pids:
                            try:
                                logger.debug(f"Found process {pid} on port {port}. Terminating...")
                                os.kill(int(pid), signal.SIGTERM)
                                logger.debug(f"Process {pid} terminated successfully.")
                            except (ValueError, ProcessLookupError) as e:
                                logger.debug(f"Process {pid} already terminated: {e}")
                    else:
                        logger.debug(f"No processes found on port {port}")
                        
                except (subprocess.TimeoutExpired, FileNotFoundError):
                    # Method 2: Fallback to netstat + kill
                    logger.debug("Using netstat fallback method...")
                    result = subprocess.run(f"netstat -tlnp | grep :{port}", shell=True,
                                         capture_output=True, text=True)
                    if result.stdout:
                        logger.debug(f"Found service on port {port}, attempting graceful shutdown...")
                        subprocess.run(f"sudo fuser -k {port}/tcp", shell=True)
                        logger.debug(f"Port {port} cleared.")
                    else:
                        logger.debug(f"No processes found on port {port}")
                        
            elif system == "windows":
                # Windows fallback (simplified)
                logger.debug(f"Checking for processes on port {port} (Windows)...")
                result = subprocess.run(f'netstat -ano | findstr ":{port}"', 
                                      shell=True, capture_output=True, text=True)
                
                pids = set()
                for line in result.stdout.strip().split('\n'):
                    # Only kill LISTENING processes, skip TIME_WAIT/CLOSE_WAIT
                    if line.strip() and f":{port}" in line and "LISTENING" in line:
                        parts = line.split()
                        if len(parts) >= 5 and parts[-1].isdigit():
                            pid = parts[-1]
                            if pid != "0":  # Skip system/kernel PID 0
                                pids.add(pid)
                
                if pids:
                    for pid in pids:
                        try:
                            logger.debug(f"Terminating Windows process {pid}...")
                            subprocess.run(f"taskkill /F /PID {pid}", shell=True, check=True)
                            logger.debug(f"Process {pid} terminated.")
                        except subprocess.CalledProcessError as e:
                            logger.error(f"Could not terminate process {pid}: {e}")
                else:
                    logger.debug(f"No processes found on port {port}")
                    
        except Exception as e:
            logger.error(f"Error while checking port {port}: {e}")
    
    # Kill any existing process on port 8000
    kill_port_process(DEFAULT_PORT)

    # get_local_ip removed, using LOCAL_IP from config
    local_ip = LOCAL_IP
    
    logger.info(f"Smart Shelf started. UI: http://{local_ip}:{DEFAULT_PORT} | Sim: http://{local_ip}:{DEFAULT_PORT}/static/simulation.html")
    uvicorn.run(app, host="0.0.0.0", port=DEFAULT_PORT, log_level="warning")