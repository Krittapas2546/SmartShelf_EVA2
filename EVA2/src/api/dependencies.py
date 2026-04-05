import re
import json
from typing import List, Dict, Any, Optional
from core.database import DB, get_layout_info, IS_PI
from core.lot_session import manager as lot_manager
from core.led_controller import get_current_led_state

_POS_RE = re.compile(r"^L(\d+)B(\d+)$", re.IGNORECASE)

def parse_position(pos: str) -> Optional[tuple]:
    """Parse 'L1B1' format to (level, block) tuple."""
    if not pos:
        return None
    m = _POS_RE.match(pos.strip())
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))

def get_hardware_health() -> Dict[str, Any]:
    """Gather detailed hardware health status."""
    from api.hardware import button_reader
    if not button_reader:
        return {"available": not IS_PI, "boards": [], "simulation_mode": not IS_PI}
    
    status = button_reader.get_status()
    is_simulation = bool(status.get("simulation_mode", not IS_PI))
    
    expected = status.get("i2c_addrs", [])
    detected = status.get("detected_addrs", [])
    failing = status.get("failing_addrs", [])
    sim_offline = status.get("simulated_offline_addrs", []) # List of strings like '0x20'
    
    # Normalize expected/detected to ints for reliable comparison
    expected_ints = [int(a, 16) if isinstance(a, str) else a for a in expected]
    detected_ints = [int(a, 16) if isinstance(a, str) else a for a in detected]
    failing_ints = [int(a, 16) if isinstance(a, str) else a for a in failing]
    sim_ints = [int(a, 16) if isinstance(a, str) else a for a in sim_offline]
    
    boards = []
    for addr_int in expected_ints:
        is_detected = addr_int in detected_ints
        is_failing = addr_int in failing_ints
        is_sim_offline = addr_int in sim_ints
        
        if is_sim_offline:
            status_msg = "simulated_offline"
        elif is_failing:
            status_msg = "error"
        elif not is_detected:
            if is_simulation:
                status_msg = "online" # Treat as online in simulation
            else:
                status_msg = "missing"
        else:
            status_msg = "online"
            
        boards.append({
            "address": hex(addr_int),
            "status": status_msg,
            "detected": is_detected,
            "simulated_offline": is_sim_offline
        })

    # Calculate offline positions
    offline_positions = []
    if sim_ints or len(detected_ints) < len(expected_ints):
        pos_mapping = status.get("position_mapping", {})
        keys = status.get("keys", []) # List of [addr, pin]
        
        for btn_idx_str, pos in pos_mapping.items():
            btn_idx = int(btn_idx_str)
            if btn_idx < len(keys):
                addr, pin = keys[btn_idx]
                if addr in sim_ints or addr not in detected_ints or addr in failing_ints:
                    offline_positions.append(pos)



    is_available = status.get("hardware_available", False) or is_simulation
    
    # Critical failure if no boards are online UNLESS we are in simulation mode
    is_critical = len([b for b in boards if b["status"] == "online"]) == 0
    if is_simulation:
        is_critical = False

    from core.led_controller import get_led_health
    return {
        "available": is_available,
        "boards": boards,
        "led_health": get_led_health(),
        "offline_positions": offline_positions,
        "critical_failure": is_critical,
        "simulation_mode": is_simulation
    }

def to_pos_list(pos_data) -> List[str]:
    """Convert set or list of (level, block) tuples into sorted 'LxBy' strings."""
    out: List[str] = []
    try:
        if isinstance(pos_data, set):
            for (L, B) in pos_data:
                out.append(f"L{int(L)}B{int(B)}")
        else:
            for (L, B) in (pos_data or []):
                out.append(f"L{int(L)}B{int(B)}")
    except Exception:
        pass

    def sort_key(x: str):
        nums = re.findall(r"\d+", x)
        return (int(nums[0]), int(nums[1])) if len(nums) >= 2 else (999, 999)

    out.sort(key=sort_key)
    return out

def get_lot_payload(lot_no: str) -> Dict[str, Any]:
    """Build detailed payload for a specific lot."""
    lot_index = DB.get("lot_index", {}) or {}
    entry = lot_index.get(lot_no, {}) or {}
    
    # Calculate mode based on place_flg if not explicitly set
    mode = entry.get("mode")
    if not mode:
        mode = "place" if str(entry.get("place_flg", "")) == "1" else "pick"
        
    return {
        "lot_no": lot_no,
        "trn_status": str(entry.get("trn_status", "0")),
        "place_flg": str(entry.get("place_flg", "")),
        "mode": mode,
        "positions": to_pos_list(entry.get("positions") or set()),
        "remaining": to_pos_list(entry.get("remaining") or set()),
    }

def build_snapshot() -> Dict[str, Any]:
    """Build the unified state snapshot for the entire system."""
    lot_index = DB.get("lot_index", {}) or {}
    active_lot = lot_manager.active_lot

    lots = []
    for lot_no, entry in lot_index.items():
        rem = entry.get("remaining") or set()
        rem_count = len(rem) if isinstance(rem, set) else len(list(rem))
        lots.append({
            "lot_no": lot_no,
            "trn_status": str(entry.get("trn_status", "0")),
            "remaining_count": rem_count,
        })
    lots.sort(key=lambda x: x["lot_no"])

    payload: Dict[str, Any] = {
        "active_lot": active_lot,
        "lots": lots,
        "led_state": get_current_led_state(),
        "jobs": DB.get("jobs", []),
        "shelf_state": DB.get("shelf_state", []), # Added for full UI consistency
        "gateway_online": DB.get("gateway_online", False),
        "config": DB.get("config", {}), # Include config (shelf_name, etc)
        "layout_info": get_layout_info(), # Include full layout (capacities, config, etc)
        "hardware_health": get_hardware_health()
    }
    
    if active_lot:
        payload["active"] = get_lot_payload(active_lot)

    return {"type": "state:snapshot", "payload": payload}
