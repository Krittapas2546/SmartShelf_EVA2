import time
from smbus2 import SMBus
from pi5neo import Pi5Neo

# ==== LED Strip ====
# Using SPI0.0, 16 LEDs, 800kHz WS281x timing
neo = Pi5Neo('/dev/spidev0.0', 16, 800)

# ==== PCF8574 Boards ====
I2C_BUS = 1
PCF_ADDRS = [0x20, 0x22, 0x27]   # 3 PCF8574 boards → 18 switches
bus = SMBus(I2C_BUS)

NUM_ROWS = len(PCF_ADDRS)   # 3 boards
NUM_COLS = 6                # 6 switches per board
TOTAL = NUM_ROWS * NUM_COLS # 18 total switches

# ==== State Storage ====
indexState = [[False] * NUM_COLS for _ in range(NUM_ROWS)]
lastChangeTime = [[0] * NUM_COLS for _ in range(NUM_ROWS)]
DEBOUNCE_MS = 30   # debounce time (ms)


# -------------------------------------------------------------
# Read PCF8574: Press = LOW  (PCF8574 internal pull-up)
# -------------------------------------------------------------
def read_pcf8574(address):
    try:
        val = bus.read_byte(address)
    except OSError:
        print(f"Cannot read PCF8574 at 0x{address:02X}")
        return [False] * NUM_COLS

    # Press = LOW → invert bit
    return [not bool(val & (1 << i)) for i in range(NUM_COLS)]


# -------------------------------------------------------------
# Task when a switch changes (row=1..3, col=1..6)
# -------------------------------------------------------------
def checkTask(row, col, state):
    idx = (row - 1) * NUM_COLS + (col - 1)  # convert to LED index

    # ---- Ignore last 2 switches (17 and 18) ----
    if idx >= neo.num_leds:  # neo.num_leds = 16
        return

    # LED ON = red, LED OFF = off
    if state:
        neo.set_led_color(idx, 255, 0, 0)
    else:
        neo.set_led_color(idx,   0, 0, 0)


# -------------------------------------------------------------
# Scan all switches with debounce
# -------------------------------------------------------------
def scanSwitches():
    now = time.time() * 1000  # ms

    for row in range(NUM_ROWS):
        states = read_pcf8574(PCF_ADDRS[row])

        for col in range(NUM_COLS):
            current = states[col]
            previous = indexState[row][col]

            if current != previous:
                # debounce
                if now - lastChangeTime[row][col] >= DEBOUNCE_MS:
                    lastChangeTime[row][col] = now
                    indexState[row][col] = current
                    checkTask(row + 1, col + 1, current)


# -------------------------------------------------------------
# MAIN LOOP
# -------------------------------------------------------------
try:
    print("Running switch scanner...")
    while True:
        scanSwitches()
        neo.update_strip()  # update LEDs once per frame
        time.sleep(0.01)

except KeyboardInterrupt:
    print("Exiting...")

    # Turn off all LEDs
    for i in range(neo.num_leds):
        neo.set_led_color(i, 0, 0, 0)
    neo.update_strip()

    bus.close() 