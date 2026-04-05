# core/config.py
import os
import socket
import platform
from pathlib import Path
from dotenv import load_dotenv

# Load .env from EVA2/ root (two levels above this file: src/core/ -> src/ -> EVA2/)
_env_path = Path(__file__).resolve().parent.parent.parent / ".env"
load_dotenv(dotenv_path=_env_path, override=False)

from core.logger import logger

# --- System Mode ---
IS_DEV = os.getenv("APP_ENV", "prod").lower() == "dev"

# --- Gateway Configuration ---
if IS_DEV:
    GATEWAY_BASE_URL = os.getenv("GATEWAY_BASE_URL", "http://localhost:8080")
else:
    GATEWAY_BASE_URL = os.getenv("GATEWAY_BASE_URL", "http://localhost:8080")

# --- Security ---
RESET_API_KEY = os.getenv("RESET_API_KEY", "change-me-in-env")

# --- Shelf Configuration ---
DEFAULT_CELL_CAPACITY = 24
FALLBACK_SHELF_CONFIG = {
    1: 6,
    2: 6,
    3: 6,
}

# --- Network Configuration ---
DEFAULT_PORT = 8000

# --- Hardware Configuration ---
LED_SPI_BUS = "/dev/spidev0.0"
LED_FREQ_HZ = 800000
ERROR_RESTORE_DELAY = 60.0  # Seconds
ERROR_LED_STYLE = "shelf"     # Options: "dot", "row", "shelf"
ERROR_LED_DURATION = 2.0    # Seconds to show error LED when no session is active

def get_robust_local_ip():
    """
    Finds the actual local IP address by inspecting network interfaces.
    Prioritizes non-loopback and common private IP ranges.
    """
    try:
        # Method 1: Connect to a dummy socket (most reliable on most systems)
        # We use a DNS server IP just as a target; no packet is actually sent.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            # doesn't even have to be reachable
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except Exception as e:
        logger.debug(f"Socket IP detection failed: {e}")

    try:
        # Method 2: Iterate over interfaces (Fallback for complex setups)
        hostname = socket.gethostname()
        for ip in socket.gethostbyname_ex(hostname)[2]:
            if not ip.startswith("127."):
                return ip
    except Exception as e:
        logger.debug(f"Hostname IP detection failed: {e}")

    # Fallback to localhost if all else fails
    return "127.0.0.1"

# Automatically detect local IP on startup
LOCAL_IP = get_robust_local_ip()

# --- Hardware Detection ---
def _check_is_pi() -> bool:
    if platform.system() != "Linux":
        return False
    pi_models = ["Raspberry Pi", "BCM2708", "BCM2709", "BCM2835", "BCM2836", "BCM2711", "BCM2712"]
    model_paths = ["/sys/firmware/devicetree/base/model", "/proc/device-tree/model"]
    for path in model_paths:
        if os.path.exists(path):
            try:
                with open(path, "r") as f:
                    model = f.read().strip()
                    if any(m in model for m in pi_models):
                        return True
            except Exception:
                pass
    return os.path.exists("/etc/rpi-issue") or os.path.exists("/boot/config.txt")

IS_PI = _check_is_pi()
