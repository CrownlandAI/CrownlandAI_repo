# /home/ubuntu/CrownlandAI_new/scripts/ws_test.py
import asyncio, json
import websockets

async def run():
    uri = "ws://127.0.0.1:8002/api/thevoice/stream"
    async with websockets.connect(uri, ping_interval=None, max_queue=None) as ws:
        await ws.send(json.dumps({"type":"hello","session_id":"m3-test"}))
        # Wait for hello ack
        while True:
            msg = json.loads(await ws.recv())
            if msg.get("type") == "hello":
                print(json.dumps(msg, separators=(",",":")))
                break
        # Echo test
        await ws.send(json.dumps({"type":"echo","data":"ping"}))
        while True:
            msg = json.loads(await ws.recv())
            if msg.get("type") == "echo":
                print(json.dumps(msg, separators=(",",":")))
                return

if __name__ == "__main__":
    asyncio.run(run())
