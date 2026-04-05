
import time
import threading
from typing import Callable, Dict, Optional, List, Tuple, Set
from dataclasses import dataclass
from concurrent.futures import ThreadPoolExecutor
from core.database import IS_PI

try:
    from smbus2 import SMBus
    HAS_SMBUS = True
except ImportError:
    HAS_SMBUS = False
    SMBus = None
    print("smbus2 not available - running in simulation mode")


def _now() -> float:
    return time.monotonic()


@dataclass
class ButtonState:
    pressed: bool = False
    last_change_t: float = 0.0


class PushButtonReader:
    """
    PCF8574 multi-board reader.
    - Default: 3 boards [0x20, 0x22, 0x27]
    - Each board uses first 6 pins (0..5)
    - button_index = row*NUM_COLS + col  (0..17)
    - Callback signature: callback(button_index:int, position:str)
    """

    def __init__(
        self,
        callback: Optional[Callable[[int, str], None]] = None,
        debug: bool = False,
        i2c_bus: int = 1,
        i2c_addrs: Optional[List[int]] = None,
        pins: Tuple[int, ...] = (0, 1, 2, 3, 4, 5),
        poll_interval: float = 0.01,
        debounce_ms: int = 30,
    ):
        self.callback = callback
        self.debug = debug

        self.I2C_BUS = int(i2c_bus)
        self.I2C_ADDRS = list(i2c_addrs) if i2c_addrs else [0x20, 0x22, 0x27]
        self.PINS = list(pins)  # 0..5 default
        self.POLL_INTERVAL = float(poll_interval)
        self.DEBOUNCE_S = max(0.0, float(debounce_ms) / 1000.0)

        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.running = False

        self.executor = ThreadPoolExecutor(max_workers=1)

        # Status
        self.bus = None
        self.hardware_available = False
        self.detected_addrs: List[int] = []
        self.failing_addrs: Set[int] = set()
        self._simulated_offline_addrs: Set[int] = set()

        # button states by (addr, pin)
        self._keys: List[Tuple[int, int]] = [(addr, pin) for addr in self.I2C_ADDRS for pin in self.PINS]
        self.button_states: Dict[Tuple[int, int], ButtonState] = {k: ButtonState() for k in self._keys}

        # mapping: button_index -> "LxBy"
        # default placeholder mapping; jobs.py can override via update_position_mapping()
        self.position_mapping: Dict[int, str] = {i: f"BTN{i}" for i in range(len(self._keys))}

        # init I2C hardware
        if HAS_SMBUS:
            try:
                self.bus = SMBus(self.I2C_BUS)
                self._detect_pcf_boards()
                self.hardware_available = len(self.detected_addrs) > 0
                if self.hardware_available:
                    self._log(f"PCF detected: {[hex(a) for a in self.detected_addrs]}")
                else:
                    self._log("No PCF8574 detected (simulation mode for buttons)")
            except Exception as e:
                self._log(f"I2C init failed: {e}")
                self.bus = None
                self.hardware_available = False
        else:
            self._log("Running in simulation mode (smbus2 not installed)")
            self.hardware_available = not IS_PI # Available for simulation on Windows

    # ---------- public API expected by jobs.py ----------
    def update_position_mapping(self, mapping: Dict[int, str]):
        """mapping: {button_index: 'L1B1', ...}"""
        if not isinstance(mapping, dict):
            return
        with self._lock:
            for k, v in mapping.items():
                try:
                    self.position_mapping[int(k)] = str(v)
                except Exception:
                    pass
        self._log(f"position_mapping updated: {mapping}")

    def auto_map_to_shelf(self, cfg: dict):
        """
        Calculates position mapping based on shelf configuration (LED-aligned).
        Logic: Top-down, Left-to-right.
        """
        if not cfg:
            return
            
        new_mapping = {}
        button_idx = 0
        total_buttons = len(self._keys)
        
        # Reverse sorted levels (top-down)
        levels = sorted(cfg.keys(), reverse=True)
        
        for lv in levels:
            num_blocks = int(cfg[lv])
            for bk in range(1, num_blocks + 1):
                if button_idx < total_buttons:
                    new_mapping[button_idx] = f"L{lv}B{bk}"
                    button_idx += 1
                else:
                    break
            if button_idx >= total_buttons:
                break
        
        self.update_position_mapping(new_mapping)

    def get_status(self) -> Dict[str, object]:
        return {
            "running": bool(self.running),
            "hardware_available": bool(self.hardware_available),
            "i2c_bus": self.I2C_BUS,
            "i2c_addrs": [hex(a) for a in self.I2C_ADDRS],
            "detected_addrs": [hex(a) for a in self.detected_addrs],
            "failing_addrs": [hex(a) for a in self.failing_addrs],
            "pins": list(self.PINS),
            "poll_interval": self.POLL_INTERVAL,
            "debounce_ms": int(self.DEBOUNCE_S * 1000),
            "mapped_buttons": len(self.position_mapping),
            "simulated_offline_addrs": [hex(a) for a in self._simulated_offline_addrs],
            "simulation_mode": not IS_PI,
            "keys": self._keys,
        }

    def toggle_board_simulation(self, addr: int, online: bool):
        """Override hardware detection for testing."""
        addr = int(addr)
        with self._lock:
            if online:
                self._simulated_offline_addrs.discard(addr)
            else:
                self._simulated_offline_addrs.add(addr)
        self._log(f"Board simulation updated: 0x{addr:02X} is {'ONLINE' if online else 'OFFLINE'}")
        
        # Trigger an immediate broadcast via hardware manager if possible
        try:
            from api.hardware import broadcast_hardware_status
            broadcast_hardware_status()
        except ImportError:
            pass

    def simulate_button_press(self, button_index: int):
        """For testing without hardware."""
        pos = self.position_mapping.get(int(button_index), f"BTN{button_index}")
        self._log(f"[SIM] press {button_index} -> {pos}")
        if self.callback:
            self.executor.submit(self.callback, int(button_index), pos)

    def start_monitoring(self):
        if self.running:
            self._log("Monitoring already running")
            return
        self._stop.clear()
        self.running = True
        self.monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self.monitor_thread.start()
        self._log("Button monitoring started")

    def stop_monitoring(self):
        self._stop.set()
        if getattr(self, "monitor_thread", None):
            self.monitor_thread.join(timeout=2.0)
        self.running = False
        self._log("Button monitoring stopped")

    # ---------- internal ----------
    def _log(self, msg: str):
        if self.debug:
            print(msg)

    def _pcf_init_inputs(self, addr: int):
        # PCF8574: write 1s to set pins as input w/ quasi pull-up
        self.bus.write_byte(addr, 0xFF)

    def _detect_pcf_boards(self):
        self.detected_addrs.clear()
        for addr in self.I2C_ADDRS:
            try:
                self._pcf_init_inputs(addr)
                _ = self.bus.read_byte(addr)
                self.detected_addrs.append(addr)
            except Exception as e:
                self._log(f"PCF not found at 0x{addr:02X}: {e}")

    def _read_addr(self, addr: int) -> int:
        # single read is enough; your test code does single read too
        return self.bus.read_byte(addr) & 0xFF

    def read_buttons(self) -> Dict[int, bool]:
        """
        Returns: {button_index: pressed_bool}
        pressed_bool: True when pressed (active-low)
        """
        total = len(self._keys)
        out: Dict[int, bool] = {i: False for i in range(total)}

        if not self.hardware_available or not self.bus:
            return out

        # read each detected board
        addr_to_val: Dict[int, int] = {}
        for addr in self.detected_addrs:
            try:
                if addr in self._simulated_offline_addrs:
                    raise Exception("Simulated Offline")
                addr_to_val[addr] = self._read_addr(addr)
                # Success: remove from failing if it was there
                with self._lock:
                    self.failing_addrs.discard(addr)
            except Exception as e:
                self._log(f"read error at 0x{addr:02X}: {e}")
                addr_to_val[addr] = 0xFF  # assume no press
                
                # Mark as failing
                with self._lock:
                    self.failing_addrs.add(addr)
                
                # Telemetry: Log hardware error
                try:
                    from core.telemetry import log_hardware_error
                    import asyncio
                    _err_msg = f"PCF8574 Read Error at 0x{addr:02x}: {e}"
                    # Use fire-and-forget logic if in a thread
                    loop = asyncio.get_event_loop()
                    if loop.is_running():
                        asyncio.run_coroutine_threadsafe(log_hardware_error(_err_msg), loop)
                except:
                    pass

        # map (addr,pin) -> index
        for idx, (addr, pin) in enumerate(self._keys):
            v = addr_to_val.get(addr, 0xFF)
            pin_high = bool(v & (1 << pin))
            out[idx] = (not pin_high)  # active-low
        return out

    def _monitor_loop(self):
        self._log("Button monitoring loop running")
        while not self._stop.is_set():
            try:
                now = _now()
                current = self.read_buttons()

                with self._lock:
                    for idx, pressed in current.items():
                        addr, pin = self._keys[idx]
                        st = self.button_states[(addr, pin)]

                        # edge change w/ debounce
                        if pressed != st.pressed and (now - st.last_change_t) >= self.DEBOUNCE_S:
                            st.last_change_t = now
                            st.pressed = pressed

                            if pressed:
                                pos = self.position_mapping.get(idx, f"BTN{idx}")
                                self._log(f"Button press idx={idx} (0x{addr:02X}:{pin}) -> {pos}")
                                
                                # Telemetry: Increment press counter
                                try:
                                    from core.telemetry import increment_button_press
                                    increment_button_press()
                                except:
                                    pass

                                if self.callback:
                                    self.executor.submit(self.callback, idx, pos)
                            else:
                                # release: log only (no callback to avoid spam)
                                self._log(f"Button release idx={idx} (0x{addr:02X}:{pin})")

                time.sleep(self.POLL_INTERVAL)
            except Exception as e:
                self._log(f"monitor loop error: {e}")
                time.sleep(0.1)

        self._log("Button monitoring loop exit")
