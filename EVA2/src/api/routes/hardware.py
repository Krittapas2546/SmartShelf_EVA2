from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from api.hardware import (
    init_button_reader, stop_button_reader, 
    get_button_reader_status, BUTTON_READER_AVAILABLE
)

router = APIRouter(prefix="/api/button", tags=["Hardware Integration"])

@router.post("/press", summary="Simulate Hardware Button Press")
async def simulate_button_press(request: Request):
    """
    Manually trigger the button callback logic via API.
    Useful for testing or remote control without physical access.
    """
    try:
        data = await request.json()
        button_index = data.get("button_index", 0)
        position = data.get("position", "")
        
        if not position:
            return JSONResponse(status_code=400, content={"error": "Missing position"})
            
        # We need to reach into the hardware manager's callback if possible, 
        # but the callback is local to init_button_reader.
        # For simulation, we can just re-implement the logic or expose the callback.
        # Actually, let's just trigger it if button_reader is running.
        from api.hardware import button_reader
        if button_reader and hasattr(button_reader, 'callback'):
            button_reader.callback(button_index, position)
            return {"status": "success", "message": f"Simulated press at {position}"}
        
        return JSONResponse(status_code=503, content={"error": "Button reader not running"})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})

@router.post("/start")
def start_button_monitoring():
    """Start the physical button reader monitoring thread."""
    if init_button_reader():
        return {"status": "success", "message": "Monitoring started"}
    return JSONResponse(status_code=503, content={"error": "Failed to start hardware reader"})

@router.post("/stop")
def stop_button_monitoring():
    """Stop the physical button reader monitoring thread."""
    stop_button_reader()
    return {"status": "success", "message": "Monitoring stopped"}

@router.get("/status")
def get_button_status():
    """Check the health and mapping of the button reader."""
    return get_button_reader_status()

@router.post("/simulate_board")
async def simulate_board(payload: dict):
    """
    Toggle a board's simulated online/offline state. 
    Payload: {"address": 0x20, "online": false}
    """
    from api.hardware import button_reader
    addr = payload.get("address")
    online = payload.get("online", True)
    
    if not button_reader:
        return JSONResponse(status_code=503, content={"error": "Button reader not initialized"})
    
    try:
        # Support hex string or int
        if isinstance(addr, str) and addr.startswith("0x"):
            addr = int(addr, 16)
        else:
            addr = int(addr)
            
        button_reader.toggle_board_simulation(addr, online)
        return {"status": "success", "address": hex(addr), "online": online}
    except Exception as e:
        return JSONResponse(status_code=400, content={"error": str(e)})
