# /home/ubuntu/CrownlandAI_new/scripts/ws_heartbeat.py
import asyncio, json, websockets

async def run():
    uri = "ws://127.0.0.1:8002/api/thevoice/stream"
    async with websockets.connect(uri, ping_interval=None, max_queue=None) as ws:
        while True:
            m = json.loads(await ws.recv())
            if m.get("type") == "heartbeat":
                print(json.dumps(m, separators=(",",":")))
                return

if __name__ == "__main__":
    asyncio.run(run())
