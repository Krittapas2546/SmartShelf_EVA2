# core/led_controller.py

import time
from core.database import get_shelf_config, IS_PI
from core.logger import logger
from core.config import LED_SPI_BUS, LED_FREQ_HZ, ERROR_LED_STYLE

# ---------- Hardware LED Mapping (ตามข้อกำหนด hardware จริง) ----------
def _total_pixels(cfg: dict) -> int:
    """คำนวณจำนวน LED ทั้งหมดจาก shelf configuration"""
    return sum(int(v) for v in cfg.values())

def idx(level: int, block: int) -> int:
    """
    แปลง (level, block) -> LED index
    - เริ่มที่ L<top> B1 = 0
    - ซ้าย→ขวาในชั้น, แล้วลงชั้นถัดไป
    - ตัวอย่าง: L4B1=0, L4B2=1, ..., L3B1=6, L3B2=7, ..., L1B6=23
    """
    cfg = get_shelf_config()
    # ตรวจสอบตำแหน่งมีจริง
    if level not in cfg or not (1 <= block <= int(cfg[level])):
        return -1

    # ลำดับชั้นจากบนลงล่าง: 4,3,2,1, ...
    order = sorted(cfg.keys(), reverse=True)

    # offset = รวมจำนวนบล็อกจากทุกชั้นที่อยู่ "เหนือ" ชั้นเป้าหมาย
    offset = 0
    for lv in order:
        if lv == level:
            break
        offset += int(cfg[lv])

    # index ภายในชั้น = block เริ่มที่ 1
    return offset + (block - 1)

# ---------- State / Hardware ----------
NUM_PIXELS = _total_pixels(get_shelf_config())
_led_state = [(0, 0, 0)] * max(1, NUM_PIXELS)

hardware_available = False
last_hw_error = None
last_error_time = 0

def get_led_health():
    """Returns the current health status of the LED controller."""
    if not IS_PI:
        return {"status": "online", "error": None, "simulation": True}
    
    # If we had an error in the last 60 seconds, report it
    if last_hw_error and (time.time() - last_error_time < 60):
        return {"status": "error", "error": last_hw_error, "simulation": False}
    
    return {"status": "online", "error": None, "simulation": False}

import threading

# Lock to prevent concurrent SPI writes
LED_LOCK = threading.Lock()

if IS_PI:
    try:
        import pi5neo
        neo = pi5neo.Pi5Neo(LED_SPI_BUS, NUM_PIXELS, LED_FREQ_HZ // 1000)

        def refresh_led_config():
            with LED_LOCK:
                global neo, NUM_PIXELS, _led_state
                cfg = get_shelf_config()
                new_pixels = _total_pixels(cfg)
                if new_pixels != NUM_PIXELS:
                    NUM_PIXELS = new_pixels
                    _led_state = [(0, 0, 0)] * max(1, NUM_PIXELS)
                    neo = pi5neo.Pi5Neo(LED_SPI_BUS, NUM_PIXELS, LED_FREQ_HZ // 1000)
                    
                    # Only clear and update if pixels actually changed
                    neo.fill_strip(0, 0, 0)
                    neo.update_strip()
                    logger.info(f"LED reinit: {NUM_PIXELS} pixels")

        def set_led(level, block, r, g, b):
            with LED_LOCK:
                i = idx(level, block)
                if i < 0 or i >= NUM_PIXELS:
                    return {"ok": False, "error": f"Invalid L{level}B{block}"}
                try:
                    _led_state[i] = (r, g, b)
                    neo.set_led_color(i, r, g, b)
                    neo.update_strip()
                    time.sleep(0.002)
                    return {"ok": True, "index": i}
                except Exception as e:
                    global last_hw_error, last_error_time
                    last_hw_error = str(e)
                    last_error_time = time.time()
                    logger.error(f"set_led failed: {e}")
                    try:
                        from core.telemetry import log_hardware_error
                        import asyncio
                        loop = asyncio.get_event_loop()
                        if loop.is_running():
                            asyncio.run_coroutine_threadsafe(log_hardware_error(f"LED set_led error: {e}"), loop)
                    except: pass
                    return {"ok": False, "error": str(e)}

        def set_led_batch(leds, clear_first: bool = True):
            with LED_LOCK:
                errors, count = [], 0
                try:
                    if clear_first:
                        neo.fill_strip(0, 0, 0)
                    for led in leds:
                        lv = int(led.get('level', 0))
                        bk = int(led.get('block', 0))
                        r  = int(led.get('r', 0)); g = int(led.get('g', 0)); b = int(led.get('b', 0))
                        i = idx(lv, bk)
                        if 0 <= i < NUM_PIXELS:
                            _led_state[i] = (r, g, b)
                            neo.set_led_color(i, r, g, b)
                            count += 1
                        else:
                            errors.append(f"L{lv}B{bk}: invalid")
                    neo.update_strip()
                    time.sleep(0.003)
                    out = {"ok": True, "count": count, "total_requested": len(leds), "clear_first": clear_first}
                    if errors:
                        out["errors"] = errors
                    return out
                except Exception as e:
                    logger.error(f"set_led_batch failed: {e}")
                    try:
                        from core.telemetry import log_hardware_error
                        import asyncio
                        loop = asyncio.get_event_loop()
                        if loop.is_running():
                            asyncio.run_coroutine_threadsafe(log_hardware_error(f"LED set_led_batch error: {e}"), loop)
                    except: pass
                    return {"ok": False, "error": str(e)}

        def clear_all_leds():
            with LED_LOCK:
                global _led_state
                try:
                    _led_state = [(0, 0, 0)] * NUM_PIXELS
                    neo.fill_strip(0, 0, 0)
                    neo.update_strip()
                    time.sleep(0.01)
                    return {"ok": True, "pixels_cleared": NUM_PIXELS}
                except Exception as e:
                    logger.error(f"clear_all_leds failed: {e}")
                    try:
                        from core.telemetry import log_hardware_error
                        import asyncio
                        loop = asyncio.get_event_loop()
                        if loop.is_running():
                            asyncio.run_coroutine_threadsafe(log_hardware_error(f"LED clear_all_leds error: {e}"), loop)
                    except: pass
                    return {"ok": False, "error": str(e)}
            
        hardware_available = True
    except ImportError:
        logger.error("pi5neo not found, falling back to MOCK")

if not hardware_available:
    # -------- MOCK fallback (ไม่มีฮาร์ดแวร์) --------
    def refresh_led_config():
        with LED_LOCK:
            global NUM_PIXELS, _led_state
            new_pixels = _total_pixels(get_shelf_config())
            if new_pixels != NUM_PIXELS:
                NUM_PIXELS = new_pixels
                _led_state = [(0, 0, 0)] * max(1, NUM_PIXELS)
                logger.info(f"LED reinit: {NUM_PIXELS} pixels")

    def set_led(level, block, r, g, b):
        with LED_LOCK:
            i = idx(level, block)
            if 0 <= i < len(_led_state):
                _led_state[i] = (r, g, b)
                logger.debug(f"set i={i} -> ({r},{g},{b})")
                return {"ok": True, "index": i, "mock": True}
            return {"ok": False, "error": "invalid index", "mock": True}

    def set_led_batch(leds, clear_first: bool = True):
        with LED_LOCK:
            if clear_first:
                for i in range(len(_led_state)):
                    _led_state[i] = (0, 0, 0)
            ok = 0; errs = []
            for led in leds:
                i = idx(int(led.get('level',0)), int(led.get('block',0)))
                if 0 <= i < len(_led_state):
                    _led_state[i] = (int(led.get('r',0)), int(led.get('g',0)), int(led.get('b',0)))
                    ok += 1
                else:
                    errs.append(str(led))
            logger.debug(f"batch set {ok}/{len(leds)} clear_first={clear_first}")
            return {"ok": True, "count": ok, "errors": errs, "mock": True, "clear_first": clear_first}

    def clear_all_leds():
        with LED_LOCK:
            global _led_state
            _led_state = [(0, 0, 0)] * len(_led_state)
            logger.debug(f"clear {len(_led_state)}")
            return {"ok": True}

# ---------- Debug Functions ----------
def debug_mapping():
    """Debug function สำหรับตรวจสอบ LED mapping แบบ sequential python -c "from core.led_controller import debug_mapping; debug_mapping()" """
    cfg = get_shelf_config()
    total = _total_pixels(cfg)
    
    logger.info(f"LED Sequential Mapping Debug")
    logger.info(f"Shelf Config: {cfg}")
    logger.info(f"Total Pixels: {total}")
    logger.info(f"Wire Pattern: Top-Left (L4B1=0) -> Left-to-Right per level -> Jump to next level left")
    logger.info(f"{'Level':<6} {'Block':<6} {'Index':<6} {'Position':<12}")
    logger.info("-" * 40)
    
    # แสดงตามลำดับชั้นจากบนลงล่าง
    for level in sorted(cfg.keys(), reverse=True):
        for block in range(1, int(cfg[level]) + 1):
            index = idx(level, block)
            position = f"L{level}B{block}"
            logger.info(f"{level:<6} {block:<6} {index:<6} {position:<12}")
    
    return {"config": cfg, "total_pixels": total}

def validate_expected_mapping(): #test
    """ตรวจสอบ mapping ตามที่คาดหวัง - ตรงกับการเดินสายจริง"""
    # ตัวอย่างตรวจที่สอดคล้องลวดจริง (4×6)
    expected = {
        (4,1): 0,   # ชั้น 4 เริ่มต้น
        (4,6): 5,   # ชั้น 4 จบ
        (3,1): 6,   # ชั้น 3 เริ่มต้น
        (3,6): 11,  # ชั้น 3 จบ
        (2,1): 12,  # ชั้น 2 เริ่มต้น
        (2,6): 17,  # ชั้น 2 จบ
        (1,1): 18,  # ชั้น 1 เริ่มต้น
        (1,6): 23,  # ชั้น 1 จบ
    }
    
    logger.info("Validating Expected Mapping:")
    all_correct = True
    
    for (level, block), expected_idx in expected.items():
        actual_idx = idx(level, block)
        status = "OK" if actual_idx == expected_idx else "ERROR"
        logger.info(f"{status} L{level}B{block} -> {actual_idx} (expected {expected_idx})")
        if actual_idx != expected_idx:
            all_correct = False
    
    return all_correct

# ---------- Helper Functions ----------
def get_led_range_for_level(level: int) -> tuple:
    """
    ส่งกลับ (start_index, end_index) สำหรับชั้นที่ระบุ
    ใช้สำหรับการควบคุม LED ทั้งชั้น
    """
    cfg = get_shelf_config()
    if level not in cfg:
        return (-1, -1)
    
    start_idx = idx(level, 1)  # Block แรกของชั้น
    end_idx = idx(level, int(cfg[level]))  # Block สุดท้ายของชั้น
    
    return (start_idx, end_idx)

def create_level_led_batch(level: int, r: int, g: int, b: int) -> list:
    """
    สร้าง LED batch command สำหรับจุดไฟทั้งชั้น
    """
    cfg = get_shelf_config()
    if level not in cfg:
        return []
    
    batch = []
    for block in range(1, int(cfg[level]) + 1):
        batch.append({
            'level': level,
            'block': block, 
            'r': r,
            'g': g,
            'b': b
        })
    
    return batch

# ---------- Convenience API (WS-centric usage) ----------

_COLOR_NAME_MAP = {
    "red": (255, 0, 0),
    "green": (0, 255, 0),
    "blue": (0, 0, 255),
    "off": (0, 0, 0),
    "black": (0, 0, 0),
}

def color_name_to_rgb(color: str) -> tuple[int, int, int]:
    if not color:
        return (255, 255, 255)
    return _COLOR_NAME_MAP.get(str(color).lower(), (255, 255, 255))

def set_led_color(level: int, block: int, color: str):
    """Set single LED by color name (red/green/blue/off)."""
    r, g, b = color_name_to_rgb(color)
    return set_led(level, block, r, g, b)

def off_led(level: int, block: int):
    """Turn off a single LED."""
    return set_led(level, block, 0, 0, 0)

def set_led_targets_batch(targets, color: str, clear_first: bool = False):
    """
    Set many LEDs from targets list.
    targets can be:
      - ["L1B1", "L2B3", ...]
      - [(1,1), (2,3), ...]
      - [{"level":1,"block":1}, ...]
    """
    r, g, b = color_name_to_rgb(color)
    leds = []
    import re
    for t in targets or []:
        lv = bk = None
        if isinstance(t, str):
            m = re.match(r"^L(\d+)B(\d+)$", t.upper().replace("-", ""))
            if m:
                lv, bk = int(m.group(1)), int(m.group(2))
        elif isinstance(t, (list, tuple)) and len(t) == 2:
            try:
                lv, bk = int(t[0]), int(t[1])
            except Exception:
                lv = bk = None
        elif isinstance(t, dict):
            try:
                lv, bk = int(t.get("level")), int(t.get("block"))
            except Exception:
                lv = bk = None

        if lv is None or bk is None:
            continue

        leds.append({"level": lv, "block": bk, "r": r, "g": g, "b": b})

    if clear_first:
        clear_all_leds()
    if not leds:
        return {"ok": False, "error": "no_valid_targets"}
    return set_led_batch(leds)

def show_error_feedback(level: int, block: int, color: str = "red"):
    """
    Shows error feedback based on ERROR_LED_STYLE:
    - 'dot': One LED at (level, block)
    - 'row': All LEDs in the level
    - 'shelf': All LEDs in the shelf
    """
    r, g, b = color_name_to_rgb(color)
    cfg = get_shelf_config()
    
    style = ERROR_LED_STYLE.lower()
    leds = []
    
    if style == "dot":
        leds.append({"level": level, "block": block, "r": r, "g": g, "b": b})
    elif style == "row":
        if level in cfg:
            for bk in range(1, int(cfg[level]) + 1):
                leds.append({"level": level, "block": bk, "r": r, "g": g, "b": b})
    elif style == "shelf":
        for lv, num_blocks in cfg.items():
            for bk in range(1, int(num_blocks) + 1):
                leds.append({"level": lv, "block": bk, "r": r, "g": g, "b": b})
    else:
        # Fallback to dot if style is unknown
        leds.append({"level": level, "block": block, "r": r, "g": g, "b": b})

    if not leds:
        return {"ok": False, "error": "no_targets"}
        
    return set_led_batch(leds, clear_first=True)

def get_current_led_state() -> dict[str, dict[str, int]]:
    """
    Return current LED state as map of "LxBy": {r,g,b}
    """
    cfg = get_shelf_config()
    state = {}
    for level in cfg:
        for block in range(1, int(cfg[level]) + 1):
            i = idx(level, block)
            if 0 <= i < len(_led_state):
                r, g, b = _led_state[i]
                if r > 0 or g > 0 or b > 0:
                    state[f"L{level}B{block}"] = {"r": r, "g": g, "b": b}
    return state
