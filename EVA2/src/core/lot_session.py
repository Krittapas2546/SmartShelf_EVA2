# core/lot_session.py
from typing import Optional, Tuple, List
from core.database import DB, upsert_lot_from_job, mark_position_done, is_lot_complete, reset_lot_remaining, DB_LOCK

class LotSessionManager:
    """
    ตัวกลางคุม lot-level session:
    - รวมงาน /command → lot_index
    - คำนวน target ตำแหน่งถัดไป (คงลำดับ determinisitic)
    - ยืนยันตำแหน่งจาก 'ปุ่มจริง' หรือ 'scan' ฝั่ง server ภายใน
    """
    def __init__(self):
        self.active_lot: Optional[str] = None

    # ==== Build / Update from /command ====
    def enqueue_from_job(self, job: dict):
        with DB_LOCK:
            upsert_lot_from_job(job)  # รวมเข้า lot_index
            return DB["lot_index"][job["lot_no"]]

    # ==== Target helpers ====
    def next_target(self, lot_no: str) -> Optional[Tuple[int, int]]:
        with DB_LOCK:
            entry = DB["lot_index"].get(lot_no)
            if not entry: return None
            remain = list(entry.get("remaining") or [])
            if not remain: return None
            remain.sort()
            return remain[0]  # (level, block)

    def auto_pick_lot_for(self, level: int, block: int) -> Optional[str]:
        """
        เลือก lot ที่ 'target ปัจจุบัน' ตรงกับ (level,block)
        - ถ้ามี active_lot และ match → ใช้ active_lot ก่อน
        - ไม่งั้นหาจากทุก lot ที่ target == (level,block)
        """
        with DB_LOCK:
            if self.active_lot:
                t = self.next_target(self.active_lot)
                if t == (level, block):
                    return self.active_lot
            # scan ทั้งหมด
            for lot_no, entry in DB["lot_index"].items():
                t = self.next_target(lot_no)
                if t == (level, block):
                    return lot_no
            return None

    def activate(self, lot_no: str) -> Optional[Tuple[int, int]]:
        self.active_lot = lot_no
        # Ensure progress is reset on activation (as if never done before)
        reset_lot_remaining(lot_no)
        
        # Telemetry: Record activation time and reset wrong press count
        import time
        entry = DB["lot_index"].get(lot_no)
        if entry:
            entry["start_time"] = time.time()
            entry["wrong_press_count"] = 0
            
        return self.next_target(lot_no)

    # ==== Confirm position (server-internal) ====
    def confirm(self, lot_no: str, level: int, block: int):
        """
        คืนผลลัพธ์: ("error", correct:(l,b)) | ("ok", next:(l,b)) | ("done", None)
        """
        entry = DB["lot_index"].get(lot_no)
        if not entry:
            return ("done", None)
            
        remaining = entry.get("remaining") or set()
        if not remaining:
            return ("done", None)
            
        # ALLOW OUT-OF-ORDER: Check if (level, block) is in remaining set
        if (level, block) not in remaining:
            # Telemetry: Increment wrong press count
            entry["wrong_press_count"] = entry.get("wrong_press_count", 0) + 1
            # If wrong, suggest the "official" next target
            return ("error", self.next_target(lot_no))
            
        # Target hit (order-independent) → mark done
        mark_position_done(lot_no, level, block)
        if is_lot_complete(lot_no):
            return ("done", None)
        return ("ok", self.next_target(lot_no))

    def clear(self, lot_no: str):
        # Telemetry: Log cancellation before clearing
        self.finalize_telemetry(lot_no, status="cancel")
        
        DB["lot_index"].pop(lot_no, None)
        DB["active_lots"].discard(lot_no)
        if self.active_lot == lot_no:
            self.active_lot = None

    def finalize_telemetry(self, lot_no: str, status: str = "complete"):
        """
        Calculate duration and log instruction time telemetry.
        Called just before a lot is removed from the active session.
        """
        entry = DB["lot_index"].get(lot_no)
        if not entry or "start_time" not in entry:
            return
            
        import time
        from core.telemetry import log_instruction_time, log_wrong_button_press
        import asyncio
        
        duration = time.time() - entry["start_time"]
        place_flg = entry.get("place_flg", "1")
        wrong_count = entry.get("wrong_press_count", 0)
        
        # Fire and forget telemetry log
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                # 1. Instruction Time
                asyncio.run_coroutine_threadsafe(
                    log_instruction_time(lot_no, place_flg, status, duration),
                    loop
                )
                
                # 2. Wrong Button Press (only if > 0 to save bandwidth, or always if desired? User implied accumulation)
                # Logging always to be safe/consistent with user request "count then send"
                if wrong_count > 0:
                     asyncio.run_coroutine_threadsafe(
                        log_wrong_button_press(lot_no, place_flg, wrong_count),
                        loop
                    )
        except Exception as e:
            print(f"[TELEMETRY-ERROR] Finalize failed: {e}")

manager = LotSessionManager()
