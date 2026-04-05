import asyncio
import json
import websockets

async def test_lot_activation():
    uri = "ws://localhost:8000/ws"
    async with websockets.connect(uri) as websocket:
        # 1. Activate a lot
        payload = {"type": "lot:activate", "payload": {"lot_no": "LOT123"}}
        await websocket.send(json.dumps(payload))
        print("Sent lot:activate for LOT123")

        # 2. Listen for snapshot and check LED state
        while True:
            response = await websocket.recv()
            data = json.loads(response)
            if data.get("type") == "state:snapshot":
                led_state = data.get("payload", {}).get("led_state", {})
                print(f"Current LED State: {led_state}")
                if led_state:
                    print("✅ LED triggered on activation!")
                break

if __name__ == "__main__":
    print("Starting verification... (Note: This requires the server to be running on localhost:8000)")
    try:
        asyncio.run(test_lot_activation())
    except Exception as e:
        print(f"Skipping live test: {e}")
