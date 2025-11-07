from fastapi import FastAPI
import uvicorn
from fastapi.staticfiles import StaticFiles
import pathlib
import socket
import os
import signal
import subprocess
import json
import httpx
import asyncio
from contextlib import asynccontextmanager
# --- Import Routers จากไฟล์ที่เราสร้าง ---
from api import jobs, websockets

@asynccontextmanager
async def lifespan(app: FastAPI):
    """FastAPI lifespan event handler (แทนที่ on_event ที่ deprecated)"""
    # Startup events
    await asyncio.sleep(1)
    
    # Migration: เพิ่ม biz field ให้กับ lots ที่มีอยู่แล้ว
    from core.database import migrate_existing_lots_add_biz
    migrate_existing_lots_add_biz()
    
    # Initialize with fallback configuration
    shelf_init_success = await initialize_shelf_info_with_fallback()
    print(f"🔍 DEBUG: Shelf init success = {shelf_init_success}")
    
    # Initialize layout (ใช้ fallback config ถ้า Gateway ไม่สามารถใช้งานได้)
    layout_init_success = await initialize_shelf_layout_with_fallback()
    print(f"🔍 DEBUG: Layout init success = {layout_init_success}")
    
    # Initialize shelf state
    await initialize_shelf_state()
    
    # แสดงสถานะการ initialization
    print("=" * 50)
    print("🚀 System Initialization Summary:")
    print(f"   📋 Shelf Info: {'✅' if shelf_init_success else '✅ (Fallback)'}")
    print(f"   🏗️  Layout: {'✅' if layout_init_success else '✅ (Fallback)'}")
    print(f"   📦 State: ✅ Ready")
    print("=" * 50)
    
    yield  # Application is running
    
    # Shutdown events (ถ้ามี)
    print("🛑 Shutting down Smart Shelf server...")

# สร้างแอปพลิเคชัน FastAPI หลัก (ใช้ lifespan แทน on_event)
app = FastAPI(
    title="Smart Shelf API (Refactored)",
    description="A professional, well-structured server for the Smart Shelf system.",
    version="3.0.0",
    lifespan=lifespan
)

# ฟังก์ชันเรียกใช้ตอนเริ่มต้นระบบ
async def initialize_shelf_info():
    """เรียกใช้ฟังก์ชัน get_shelf_info_endpoint โดยตรงแทนการเรียก HTTP"""
    try:
        print("🔄 Initializing shelf information...")
        # Import ฟังก์ชันที่จำเป็น
        from api.jobs import get_shelf_info_endpoint
        
        # เรียกฟังก์ชันโดยตรงแทนการเรียก HTTP
        result = await get_shelf_info_endpoint()
        
        if result.get("success"):
            shelf_id = result.get("shelf_id")
            print(f"✅ Shelf initialized: {shelf_id}")
            return True
        else:
            print(f"⚠️ Failed to initialize shelf info: {result.get('error', 'Unknown error')}")
            return False
    except Exception as e:
        print(f"❌ Error initializing shelf info: {e}")
        return False

async def initialize_shelf_info_with_fallback():
    """เรียก initialize_shelf_info พร้อม fallback configuration"""
    try:
        # ลองเรียก Gateway จริงก่อน
        success = await initialize_shelf_info()
        if success:
            return True
            
        # ถ้าไม่สำเร็จ ใช้ fallback configuration
        print("🔄 Gateway not available, using fallback configuration...")
        
        from api.jobs import GLOBAL_SHELF_INFO
        from core.database import SHELF_CONFIG, CELL_CAPACITIES
        
        # ตั้งค่า fallback
        GLOBAL_SHELF_INFO["shelf_id"] = "SHELF001"
        GLOBAL_SHELF_INFO["local_ip"] = "192.168.1.54"
        
        # กำหนด SHELF_CONFIG (4 levels x 6 blocks)
        SHELF_CONFIG.clear()
        SHELF_CONFIG.update({
            1: 6,  # Level 1 มี 6 blocks
            2: 6,  # Level 2 มี 6 blocks  
            3: 6,  # Level 3 มี 6 blocks
            4: 6   # Level 4 มี 6 blocks
        })
        
        # กำหนด CELL_CAPACITIES (ความจุ 24 tray ทุกช่อง)
        CELL_CAPACITIES.clear()
        for level in range(1, 5):  # 1-4
            for block in range(1, 7):  # 1-6
                key = f"{level}-{block}"
                CELL_CAPACITIES[key] = 24
                
        print("✅ Fallback configuration applied:")
        print(f"   📋 Shelf ID: {GLOBAL_SHELF_INFO['shelf_id']}")
        print(f"   🏗️ Layout: 4 levels x 6 blocks")
        print(f"   📦 Capacity: 24 trays per cell")
        
        return True
        
    except Exception as e:
        print(f"❌ Failed to initialize with fallback: {e}")
        return False

async def initialize_shelf_layout():
    """ดึง layout configuration จาก Gateway เมื่อเริ่มต้นระบบ"""
    try:
        print("🔄 Initializing shelf layout from Gateway...")
        
        # Import ฟังก์ชันที่จำเป็น
        from api.jobs import fetch_layout_from_gateway, GLOBAL_SHELF_INFO
        from core.database import update_layout_from_gateway
        
        # ตรวจสอบว่ามี shelf_id แล้วหรือไม่
        shelf_id = GLOBAL_SHELF_INFO.get("shelf_id")
        if not shelf_id:
            print("⚠️ No shelf_id available from Gateway, skipping layout initialization")
            return False
            
        # ดึง layout จาก Gateway
        layout_data = await fetch_layout_from_gateway(shelf_id)
        
        if layout_data and layout_data.get("status") == "success":
            gateway_layout = layout_data.get("layout", {})
            
            if gateway_layout:
                # อัปเดต local database configuration
                update_success = update_layout_from_gateway(gateway_layout)
                
                if update_success:
                    print(f"✅ Layout initialized from Gateway: {len(gateway_layout)} positions")
                    return True
                else:
                    print("⚠️ Failed to update local database with Gateway layout")
                    return False
            else:
                print("📝 Empty layout from Gateway, using default configuration")
                return False
        else:
            print("❌ Failed to fetch layout from Gateway")
            return False
            
    except Exception as e:
        print(f"❌ Error initializing layout: {e}")
        return False

async def initialize_shelf_layout_with_fallback():
    """เรียก layout initialization พร้อม fallback"""
    try:
        # ลองดึงจาก Gateway ก่อน
        success = await initialize_shelf_layout()
        if success:
            return True
            
        # ใช้ fallback layout
        print("🔄 Using fallback layout configuration...")
        
        from core.database import update_layout_from_gateway, SHELF_CONFIG, CELL_CAPACITIES
        
        # สร้าง mock layout data
        fallback_layout = {}
        for level in range(1, 5):  # 1-4
            for block in range(1, 7):  # 1-6
                position_name = f"L{level}-B{block}"
                fallback_layout[position_name] = {
                    "capacity": 24,
                    "active": True,
                    "level": str(level),
                    "block": str(block),
                    "position_name": position_name
                }
        
        # อัปเดต layout ใน database
        update_layout_from_gateway(fallback_layout, force_gateway=True)
        
        print("✅ Fallback layout configuration applied")
        return True
        
    except Exception as e:
        print(f"❌ Failed to initialize layout with fallback: {e}")
        return False

async def initialize_shelf_state():
    """กู้คืน shelf state จาก Gateway เมื่อเริ่มต้นระบบ"""
    try:
        print("🔄 Initializing shelf state from Gateway...")
        
        # Import ฟังก์ชันที่จำเป็น
        from api.jobs import restore_shelf_state_from_gateway, GLOBAL_SHELF_INFO
        from core.database import DB
        
        # ตรวจสอบว่ามี shelf_id แล้วหรือไม่
        if not GLOBAL_SHELF_INFO.get("shelf_id"):
            print("⚠️ No shelf_id available, skipping shelf state restore")
            return False
            
        # กู้คืนจาก Gateway
        restored_state = await restore_shelf_state_from_gateway()
        
        if restored_state and isinstance(restored_state, dict):
            print(f"✅ Shelf state restored from Gateway: {len(restored_state)} positions")
            
            # แปลง Gateway format เป็น local DB format
            # สมมติว่า restored_state = {"L1B1": {...}, "L1B2": {...}}
            restored_count = 0
            for position_key, position_data in restored_state.items():
                # Parse position (L1B1 -> level=1, block=1)
                import re
                match = re.match(r'L(\d+)B(\d+)', position_key)
                if match:
                    level = int(match.group(1))
                    block = int(match.group(2))
                    lots = position_data.get("lots", [])
                    
                    # อัปเดต local DB
                    for cell in DB["shelf_state"]:
                        if cell[0] == level and cell[1] == block:
                            cell[2] = lots
                            restored_count += 1
                            break
            
            print(f"📦 Updated {restored_count} positions in local database")
            return True
            
        else:
            print("📝 No shelf state data from Gateway, using current local state")
            return True
            
    except Exception as e:
        print(f"❌ Error initializing shelf state: {e}")
        return False


STATIC_PATH = pathlib.Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_PATH), name="static")


app.include_router(jobs.router)
app.include_router(websockets.router)



# --- Main ---
if __name__ == "__main__":
    # --- Kill any existing process on port 8000 before starting ---
    def kill_port_process(port=8000):
        """Kill process using specified port (optimized for Linux)"""
        try:
            import platform
            system = platform.system().lower()
            
            if system == "linux" or system == "darwin":  # Linux/macOS
                print(f"� Checking for processes on port {port} (Linux/Unix)...")
                
                # Method 1: Try lsof (most reliable)
                try:
                    result = subprocess.run(f"lsof -t -i:{port}", shell=True, 
                                         capture_output=True, text=True, timeout=5)
                    pids = [p.strip() for p in result.stdout.strip().split() if p.strip().isdigit()]
                    
                    if pids:
                        for pid in pids:
                            try:
                                print(f"🔌 Found process {pid} on port {port}. Terminating...")
                                os.kill(int(pid), signal.SIGTERM)
                                print(f"🔪 Process {pid} terminated successfully.")
                            except (ValueError, ProcessLookupError) as e:
                                print(f"⚠️ Process {pid} already terminated: {e}")
                    else:
                        print(f"✅ No processes found on port {port}")
                        
                except (subprocess.TimeoutExpired, FileNotFoundError):
                    # Method 2: Fallback to netstat + kill
                    print("� Using netstat fallback method...")
                    result = subprocess.run(f"netstat -tlnp | grep :{port}", shell=True,
                                         capture_output=True, text=True)
                    if result.stdout:
                        print(f"� Found service on port {port}, attempting graceful shutdown...")
                        subprocess.run(f"sudo fuser -k {port}/tcp", shell=True)
                        print(f"🔪 Port {port} cleared.")
                    else:
                        print(f"✅ No processes found on port {port}")
                        
            elif system == "windows":
                # Windows fallback (simplified)
                print(f"🪟 Checking for processes on port {port} (Windows)...")
                result = subprocess.run(f'netstat -ano | findstr ":{port}"', 
                                      shell=True, capture_output=True, text=True)
                
                pids = set()
                for line in result.stdout.strip().split('\n'):
                    if line.strip() and f":{port}" in line:
                        parts = line.split()
                        if len(parts) >= 5 and parts[-1].isdigit():
                            pids.add(parts[-1])
                
                if pids:
                    for pid in pids:
                        try:
                            print(f"🔌 Terminating Windows process {pid}...")
                            subprocess.run(f"taskkill /F /PID {pid}", shell=True, check=True)
                            print(f"🔪 Process {pid} terminated.")
                        except subprocess.CalledProcessError as e:
                            print(f"⚠️ Could not terminate process {pid}: {e}")
                else:
                    print(f"✅ No processes found on port {port}")
                    
        except Exception as e:
            print(f"❌ Error while checking port {port}: {e}")
    
    # Kill any existing process on port 8000
    kill_port_process(8000)

    def get_local_ip():
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("8.8.8.8", 8000))
                return s.getsockname()[0]
        except:
            return "localhost"
    
    local_ip = get_local_ip()
    
    print("🚀 Starting RFID Smart Shelf Server (v2.0 Refactored)...")
    print(f"📱 Smart Shelf UI: http://localhost:8000")
    print(f"python /home/pi/Documents/GitHub/RFID-smart-shelf/RFID-smart-shelf/src/main.py")
    print(f"🎮 Event Simulator: http://localhost:8000/simulator")
    print(f"📄 API Docs:       http://localhost:8000/docs")
    print(f"🌐 Network API:    http://{local_ip}:8000") 
    print(f"📱 Pi Access:      http://{local_ip}:8000")  
    uvicorn.run(app, host="0.0.0.0", port=8000)