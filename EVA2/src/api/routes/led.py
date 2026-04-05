import json
import re
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from core.models import APILEDcommand
from core.database import validate_position
from core.led_controller import set_led, set_led_batch, clear_all_leds
from api.websockets import manager as ws_manager
from api.dependencies import build_snapshot
from core.led_controller import get_current_led_state

router = APIRouter(prefix="/api/led", tags=["LED Control"])

@router.get("/state", summary="Get Current LED State")
def get_led_state():
    """Return the current in-memory LED state."""
    return {"status": "success", "led_state": get_current_led_state()}

@router.post("", summary="Universal LED Control")
async def control_led_universal(request: APILEDcommand):
    """
    Control one or more LEDs. 
    Supports single {position, r, g, b} or batch {positions: []}.
    """
    try:
        positions = request.positions
        clear_first = request.clear_first or False
        
        if not positions:
            return JSONResponse(status_code=400, content={"error": "positions must be non-empty"})
        
        if clear_first:
            clear_all_leds()
        
        led_commands = []
        invalid_positions = []
        
        for i, pos_data in enumerate(positions):
            position = pos_data.position.upper().strip()
            r, g, b = pos_data.r, pos_data.g, pos_data.b
            
            match = re.match(r'^L(\d+)B(\d+)$', position)
            if not match:
                invalid_positions.append(f"Index {i}: Invalid format '{position}'")
                continue
                
            level, block = int(match.group(1)), int(match.group(2))
            
            if not validate_position(level, block):
                invalid_positions.append(f"Index {i}: Position {position} not found")
                continue
            
            led_commands.append({
                "level": level, "block": block, "r": r, "g": g, "b": b,
                "position": position
            })
        
        if not led_commands:
            return JSONResponse(status_code=400, content={
                "error": "no_valid_positions",
                "details": invalid_positions
            })

        result = set_led_batch(led_commands, clear_first=False)
        await ws_manager.broadcast(json.dumps(build_snapshot()))
        
        return {
            "status": "success",
            "processed": len(led_commands),
            "errors": invalid_positions
        }
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})

@router.post("/clear", summary="Clear All LEDs")
async def clear_leds():
    """Turn off all LEDs on the shelf."""
    try:
        clear_all_leds()
        await ws_manager.broadcast(json.dumps(build_snapshot()))
        return {"status": "success", "message": "All LEDs cleared"}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})

@router.post("/debug", summary="Debug LED Sequential Mapping")
async def debug_led_mapping():
    """Flash all configured LEDs blue one by one to verify mapping."""
    from core.database import SHELF_CONFIG
    try:
        results = []
        clear_all_leds()
        
        # Simple loop through config to test each position
        for level in sorted(SHELF_CONFIG.keys(), reverse=True):
            num_blocks = int(SHELF_CONFIG[level])
            for block in range(1, num_blocks + 1):
                set_led(level, block, 0, 0, 255) # Blue
                results.append(f"L{level}B{block}")
        
        return {"status": "success", "tested_positions": results}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})
