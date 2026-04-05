#core/services.py
from datetime import datetime, timezone, timedelta

def get_thailand_now() -> datetime:
    """Get current time in Thailand (GMT+7)"""
    return datetime.now(timezone(timedelta(hours=7)))

def utc_now_str() -> str:
    """Returns Thailand current time as formatted date string (YYYY-MM-DD HH:MM:SS)"""
    return get_thailand_now().strftime("%Y-%m-%d %H:%M:%S")

def gateway_base_url() -> str:
    # Import from gateway_client to use single source of truth
    from api.gateway_client import GATEWAY_BASE_URL
    return GATEWAY_BASE_URL

def get_shelf_id() -> str:
    from api.gateway_client import GLOBAL_SHELF_INFO
    sid = GLOBAL_SHELF_INFO.get("shelf_id")
    if not sid:
        return "UNKNOWN"
    return sid

def get_global_shelf_info() -> dict:
    from api.gateway_client import GLOBAL_SHELF_INFO
    return GLOBAL_SHELF_INFO