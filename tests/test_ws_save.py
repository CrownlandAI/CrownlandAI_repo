import asyncio
import websockets

async def test_ws():
    async with websockets.connect("ws://127.0.0.1:8002/api/thevoice/stream") as ws:
        msg = await ws.recv()
        print("WS Message:", msg)

asyncio.run(test_ws())
