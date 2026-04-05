from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from typing import List, Dict, Any, Optional
import json
import re

from core.database import DB
from core.lot_session import manager as lot_manager
from core.lot_complete import complete_lot_internal
from core.led_controller import get_current_led_state, set_led_targets_batch
from core.logger import logger

# --- Connection Manager ---
class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: str):
        dead: List[WebSocket] = []
        for conn in self.active_connections:
            try:
                await conn.send_text(message)
            except Exception:
                dead.append(conn)
        for d in dead:
            self.disconnect(d)

manager = ConnectionManager()
router = APIRouter()

from api.dependencies import parse_position as _parse_position, build_snapshot, get_lot_payload as _entry_payload

async def _broadcast(obj: Dict[str, Any]):
    await manager.broadcast(json.dumps(obj))

async def _emit_lot_required(message: str = "Please select lot first"):
    await _broadcast({"type": "lot:required", "payload": {"message": message}})

async def _confirm_and_emit(lot_no: str, level: int, block: int, position: str, source: str):
    # informational
    await _broadcast({"type": "button:press", "payload": {"position": position, "source": source}})

    status, tgt = lot_manager.confirm(lot_no, level, block)

    if status == "error":
        payload = _entry_payload(lot_no)
        payload.update({
            "ok": False,
            "reason": "wrong_position",
            "position": position,
            "target": f"L{tgt[0]}B{tgt[1]}" if tgt else None,
            "done": False,
        })
        await _broadcast({"type": "lot:progress", "payload": payload})
        return

    if status == "ok":
        payload = _entry_payload(lot_no)
        payload.update({
            "ok": True,
            "reason": "ok",
            "position": position,
            "done": False,
        })
        await _broadcast({"type": "lot:progress", "payload": payload})
        return

    # done
    payload = _entry_payload(lot_no)
    payload.update({
        "ok": True,
        "reason": "done",
        "position": position,
        "done": True,
    })
    await _broadcast({"type": "lot:progress", "payload": payload})
    await _broadcast({"type": "lot:completed", "payload": {"lot_no": lot_no}})

    # complete to gateway + cleanup (idempotent)
    try:
        result = await complete_lot_internal(lot_no)
        await _broadcast({"type": "lot:complete:result", "payload": result})
    except Exception as e:
        await _broadcast({"type": "lot:complete:result", "payload": {"status": "error", "message": str(e), "lot_no": lot_no}})

    await _broadcast(build_snapshot())

@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    
    # Trigger instant health check on connection (refresh)
    # Trigger instant snapshot on connection
    try:
        await websocket.send_text(json.dumps(build_snapshot()))
    except (WebSocketDisconnect, Exception):
        manager.disconnect(websocket)
        return

    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except Exception:
                continue

            msg_type = msg.get("type")
            payload = msg.get("payload") or {}

            if msg_type == "ui:request_snapshot":
                # Just return the current authoritative local state.
                # Redundant Gateway syncs here cause "ghost job flicker" because Gateway is slow.
                await websocket.send_text(json.dumps(build_snapshot()))
                continue

            if msg_type == "lot:activate":
                lot_no = payload.get("lot_no")
                if not lot_no or lot_no not in (DB.get("lot_index", {}) or {}):
                    await websocket.send_text(json.dumps({"type": "lot:error", "payload": {"message": "lot_no not found", "lot_no": lot_no}}))
                    continue
                lot_manager.activate(lot_no)
                DB.setdefault("active_lots", set()).add(lot_no)
                
                # --- NEW: Trigger LED for the activated lot ---
                entry = DB.get("lot_index", {}).get(lot_no, {})
                targets = entry.get("remaining") or entry.get("positions") or []
                if targets:
                    mode = entry.get("mode") or ("place" if str(entry.get("place_flg", "")) == "1" else "pick")
                    color = "green" if mode == "place" else "blue"
                    set_led_targets_batch(list(targets), color, clear_first=True)
                # ----------------------------------------------

                await _broadcast({"type": "lot:activated", "payload": _entry_payload(lot_no)})
                await _broadcast(build_snapshot())
                continue

            if msg_type == "lot:cancel":
                cur = lot_manager.active_lot
                lot_manager.active_lot = None
                if cur:
                    DB.setdefault("active_lots", set()).discard(cur)
                    # --- NEW: Clear LEDs on cancellation ---
                    from core.led_controller import clear_all_leds
                    clear_all_leds()
                    # --------------------------------------
                await _broadcast({"type": "lot:cancelled", "payload": {"lot_no": cur}})
                await _broadcast(build_snapshot())
                continue

            # debug simulate only
            if msg_type in ("debug:position_hit", "position_hit"):
                pos = payload.get("position")
                parsed = _parse_position(pos or "")
                if not parsed:
                    await websocket.send_text(json.dumps({"type": "lot:error", "payload": {"message": "invalid position", "position": pos}}))
                    continue
                if not lot_manager.active_lot:
                    await _emit_lot_required()
                    continue
                L, B = parsed
                await _confirm_and_emit(lot_manager.active_lot, L, B, f"L{L}B{B}", source="debug_ui")
                continue

            if msg_type == "led:control":
                # payload can be {"position": "L1B1", "color": "blue"}
                # or {"positions": ["L1B1", "L1B2"], "color": "green"}
                # or {"targets": [{"level":1, "block":1}, ...], "color": "red"}
                color = payload.get("color", "off")
                clear_first = payload.get("clear_first", False)
                
                targets = []
                if "position" in payload:
                    targets.append(payload["position"])
                if "positions" in payload:
                    targets.extend(payload["positions"])
                if "targets" in payload:
                    targets.extend(payload["targets"])
                
                if targets:
                    set_led_targets_batch(targets, color, clear_first=clear_first)
                    await _broadcast(build_snapshot())
                continue

    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception as e:
        # Suppress logging for common closure codes (1000: Normal, 1001: Going Away)
        err_msg = str(e)
        if "1001" in err_msg or "1000" in err_msg:
            logger.info(f"WebSocket closed gracefully: {err_msg}")
        else:
            logger.error(f"WebSocket error: {e}")
        manager.disconnect(websocket)
