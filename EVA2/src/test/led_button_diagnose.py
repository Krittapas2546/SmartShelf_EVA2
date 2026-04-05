# led_button_diagnose.py
import time
from smbus2 import SMBus
from pi5neo import Pi5Neo

# ====== CONFIG ======
SPI_DEV = '/dev/spidev0.0'
LED_COUNT = 18

# บางชุดนิ่งกว่าเมื่อใช้ 400kHz (WS281x) ลองสลับดูได้ 400 หรือ 800
WS_FREQ = 800  # kHz

I2C_BUS = 1
PCF_ADDRS = [0x20, 0x22, 0x27]   # 3 boards => 18 switches
NUM_COLS = 6

MODE = "buttons"             # "solid_cycle" | "solid_first" | "buttons"
FPS_LIMIT = 50               # cap frame rate (buttons mode)

# ฟิลเตอร์ฝั่งปุ่ม (กัน ghost)
DEBOUNCE_MS = 80             # debounce ที่แข็งขึ้น
MAJORITY_WIN = 5             # จำนวนตัวอย่างสำหรับ majority filter

# รีเซ็ต/ย้ำเฟรม เพื่อลดอาการ “บิตเลื่อนไปดวงข้าง ๆ”
WARMUP_ZERO_FRAMES = 4       # ส่งเฟรมดับช่วงเริ่มต้น
RESET_DELAY_MS = 1.0         # หน่วงหลัง update_strip (>=0.08ms) — ให้เยอะไว้ 1ms
DOUBLE_UPDATE = True         # ย้ำเฟรมเดิม 2 ครั้งเมื่อเรนเดอร์ (นิ่งขึ้นบนบางบอร์ด)

# ปรับทดสอบแมปสี/บิตเลื่อน (ค่าเริ่มต้นไม่แตะ ถ้าดวงเป้าหมายสีถูกอยู่)
COLOR_ORDER = "RGB"          # เปลี่ยนเป็น "GRB" ถ้าต้อง remap สี
INDEX_SHIFT = 0              # +1 หรือ -1 ถ้าพบว่ามีการเลื่อน 1 ดวงสม่ำเสมอ

# โหมดบังคับให้มีได้แค่ 0 หรือ 1 ดวงตอนปุ่ม (กันไฟหลายดวงติดถ้า ghost)
SINGLE_HOT = True            # True = มีได้มากสุด 1 ดวงต่อเฟรมในโหมด buttons


# ====== INIT ======
bus = SMBus(I2C_BUS)

# Force PCF8574 to input+pull-up (เขียน 1 ทุกบิต)
for a in PCF_ADDRS:
    try:
        bus.write_byte(a, 0xFF)
    except OSError:
        print(f"[WARN] Cannot init PCF8574 at 0x{a:02X}")

neo = Pi5Neo(SPI_DEV, LED_COUNT, WS_FREQ)


# ====== UTIL: LED ======
def _remap_rgb(r, g, b):
    """remap สีตาม COLOR_ORDER (เช่น GRB)"""
    m = {'R': r, 'G': g, 'B': b}
    return (m[COLOR_ORDER[0]], m[COLOR_ORDER[1]], m[COLOR_ORDER[2]])

def _apply_index_shift(i):
    """ชดเชย index ถ้าพบอาการเลื่อนไปคงที่"""
    j = i + INDEX_SHIFT
    return j if 0 <= j < LED_COUNT else None

def led_set_color(idx, r, g, b):
    j = _apply_index_shift(idx)
    if j is None:
        return
    rr, gg, bb = _remap_rgb(r, g, b)
    neo.set_led_color(j, rr, gg, bb)

def clear_all():
    for i in range(LED_COUNT):
        neo.set_led_color(i, 0, 0, 0)
    neo.update_strip()
    # รอ reset/latch ให้เสถียร
    time.sleep(RESET_DELAY_MS / 1000.0)

def render_frame(apply_fn):
    """
    apply_fn คือฟังก์ชันที่เขียนค่าลง buffer ด้วย led_set_color(...)
    เราจะอัปเดต/ย้ำเฟรม พร้อมเคลียร์ก่อนเริ่ม เพื่อลด “คราบบิต”
    """
    # เคลียร์ก่อนวาดเฟรมใหม่ (กันเศษบิตจากรอบก่อน)
    for k in range(LED_COUNT):
        neo.set_led_color(k, 0, 0, 0)

    apply_fn()          # เขียนค่าดวงที่ต้องการ

    # ย้ำเฟรมเดิม (บางบอร์ดนิ่งขึ้นเมื่อส่งซ้ำ 2 ครั้ง)
    if DOUBLE_UPDATE:
        neo.update_strip()
        time.sleep(RESET_DELAY_MS / 1000.0)

    neo.update_strip()
    time.sleep(RESET_DELAY_MS / 1000.0)


# warmup a few blank frames to stabilize
for _ in range(WARMUP_ZERO_FRAMES):
    clear_all()

# ====== UTIL: TIME/PCF ======
def now_ms():
    return time.monotonic() * 1000.0

def to_led_index(row, col):
    idx = (row - 1) * NUM_COLS + (col - 1)
    return idx if idx < LED_COUNT else None

def read_pcf8574(address):
    try:
        val = bus.read_byte(address)
    except OSError:
        return [False] * NUM_COLS
    # ใช้เฉพาะบิต 0..5 เท่านั้น กัน “บิตลอย” 6–7
    val &= 0b00111111
    # LOW=pressed
    return [not bool(val & (1 << i)) for i in range(NUM_COLS)]


# ====== MODE 1: SOLID CYCLE (no buttons) ======
def solid_cycle():
    print("Mode: solid_cycle (no buttons)")
    try:
        while True:
            for i in range(LED_COUNT):
                def apply_pixel():
                    led_set_color(i, 0, 0, 255)   # น้ำเงินจริง
                render_frame(apply_pixel)
                time.sleep(0.25)
    except KeyboardInterrupt:
        pass
    finally:
        clear_all()
        bus.close()


# ====== MODE 2: SOLID FIRST (hold only first led) ======
def solid_first():
    print("Mode: solid_first -> LED[0] ON (blue) for 10s, then OFF")
    try:
        t0 = time.time()
        while time.time() - t0 < 10:
            def apply_first():
                led_set_color(0, 0, 0, 255)  # น้ำเงิน
            render_frame(apply_first)
            time.sleep(0.05)
    except KeyboardInterrupt:
        pass
    finally:
        clear_all()
        bus.close()


# ====== MODE 3: BUTTONS (with strong filtering) ======
NUM_ROWS = len(PCF_ADDRS)
# rolling window per key
history = [[[False]*MAJORITY_WIN for _ in range(NUM_COLS)] for _ in range(NUM_ROWS)]
hist_idx = [[0]*NUM_COLS for _ in range(NUM_ROWS)]
stable_state = [[False]*NUM_COLS for _ in range(NUM_ROWS)]
last_change = [[0.0]*NUM_COLS for _ in range(NUM_ROWS)]

def push_history(r, c, val):
    history[r][c][hist_idx[r][c]] = val
    hist_idx[r][c] = (hist_idx[r][c] + 1) % MAJORITY_WIN
    # majority
    num_true = sum(1 for v in history[r][c] if v)
    return (num_true > MAJORITY_WIN//2)

def buttons():
    print("Mode: buttons (majority + debounce + optional single-hot + frame reset)")
    frame_interval = 1.0 / FPS_LIMIT
    try:
        last_frame = time.monotonic()
        while True:
            # --- scan & filter ---
            t = now_ms()
            changed_any = False
            for r in range(NUM_ROWS):
                states = read_pcf8574(PCF_ADDRS[r])
                for c in range(NUM_COLS):
                    maj = push_history(r, c, states[c])
                    if maj != stable_state[r][c] and (t - last_change[r][c]) >= DEBOUNCE_MS:
                        last_change[r][c] = t
                        stable_state[r][c] = maj
                        changed_any = True

            # --- สร้างเฟรมจากสถานะปุ่ม ---
            if changed_any or not DOUBLE_UPDATE:
                # รวบรวมปุ่มที่ถูกกด (ที่แมปเข้า 0..15 เท่านั้น)
                pressed_leds = []
                for r in range(NUM_ROWS):
                    for c in range(NUM_COLS):
                        if stable_state[r][c]:
                            led_idx = to_led_index(r+1, c+1)
                            if led_idx is not None:
                                pressed_leds.append(led_idx)

                def apply_buttons():
                    if SINGLE_HOT:
                        # 0 ปุ่ม = ดับหมด, 1 ปุ่ม = จุดดวงเดียว, >1 ปุ่ม = ดับหมด (กัน ghost)
                        if len(pressed_leds) == 1:
                            led_set_color(pressed_leds[0], 255, 0, 0)  # แดงเพื่อเห็นชัด
                        else:
                            # ดับหมด (ไม่ต้องทำอะไร เพราะเราจะเคลียร์ก่อนอยู่แล้ว)
                            pass
                    else:
                        # เปิดทุกปุ่มที่กด แต่เราจะเคลียร์เฟรมก่อนทุกครั้งเพื่อลด residual
                        for idx in pressed_leds:
                            led_set_color(idx, 255, 0, 0)

                render_frame(apply_buttons)

            # frame cap
            now_t = time.monotonic()
            dt = now_t - last_frame
            if dt < frame_interval:
                time.sleep(frame_interval - dt)
            last_frame = now_t

    except KeyboardInterrupt:
        pass
    finally:
        clear_all()
        bus.close()


# ====== MAIN ======
if __name__ == "__main__":
    if MODE == "solid_cycle":
        solid_cycle()
    elif MODE == "solid_first":
        solid_first()
    else:
        buttons()
