# core/logger.py
import os
import sys
from loguru import logger

# Ensure log directory exists
LOG_DIR = os.path.join(os.path.dirname(__file__), "data", "logs")
os.makedirs(LOG_DIR, exist_ok=True)
LOG_FILE = os.path.join(LOG_DIR, "system.log")

def sqlite_sink(message):
    """Custom sink to save Error/Critical logs to SQLite."""
    record = message.record
    level = record["level"].name
    module = record["name"]
    text = record["message"]
    
    # Only save ERROR and CRITICAL to DB
    if record["level"].no >= 40: # 40 is ERROR, 50 is CRITICAL
        try:
            from core.sqlite_db import save_log_entry
            save_log_entry(level, module, text)
        except Exception:
            # Don't let logging to DB crash the app
            pass

def setup_logger():
    """Configure Loguru with Console, File, and SQLite sinks."""
    # 1. Remove default handler
    logger.remove()

    # 2. Console Sink (Colorful)
    logger.add(
        sys.stderr, 
        format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level: <8}</level> | <cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - <level>{message}</level>",
        level="INFO"
    )

    # 3. File Sink (Rotating)
    logger.add(
        LOG_FILE,
        rotation="10 MB",
        retention="1 month",
        format="{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {name}:{function}:{line} - {message}",
        level="DEBUG",
        encoding="utf-8"
    )

    # 4. SQLite Sink (Error/Critical only)
    logger.add(
        sqlite_sink,
        level="ERROR"
    )

    logger.info("Logging system initialized (Console, File, SQLite)")

# Auto-setup on import
setup_logger()

# Export logger and file path for easy use
__all__ = ["logger", "LOG_FILE"]
