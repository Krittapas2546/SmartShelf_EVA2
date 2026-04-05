
import httpx
import asyncio
import socket
import sys
import os

# Add src to path to import gateway_client if needed, but we'll copy the ip logic for standalone test
def get_actual_local_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            local_ip = s.getsockname()[0]
            return local_ip
    except Exception as e:
        return "127.0.0.1"

async def debug_shelf_id():
    ip = get_actual_local_ip()
    print(f"Detected Local IP: {ip}")
    
    url = "http://localhost:8080/IoTManagement/shelf/requestID"
    print(f"Querying: {url}")
    
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            resp = await client.post(url, json={"shelf_ip": ip})
            print(f"Response Status: {resp.status_code}")
            print(f"Response Body: {resp.json()}")
    except Exception as e:
        print(f"Request failed: {e}")

if __name__ == "__main__":
    asyncio.run(debug_shelf_id())
