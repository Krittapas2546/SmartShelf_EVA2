
import httpx
import asyncio
import os
from pathlib import Path
from dotenv import load_dotenv

# Load .env from EVA2/ root
_env_path = Path(__file__).resolve().parent.parent.parent / ".env"
load_dotenv(dotenv_path=_env_path, override=False)

APP_HOST = os.getenv("APP_HOST", "localhost")
APP_PORT = os.getenv("DEFAULT_PORT", "8000")

async def check_api_config():
    url = f"http://{APP_HOST}:{APP_PORT}/api/shelf/config"
    print(f"Querying Main App: {url}")
    
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            resp = await client.get(url)
            print(f"Status: {resp.status_code}")
            print(f"Body: {resp.json()}")
    except Exception as e:
        print(f"Failed to connect to Main App at {url}: {e}")
        print("Is the server running?")

if __name__ == "__main__":
    asyncio.run(check_api_config())
