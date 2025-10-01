# test_ws.py

import asyncio
import websockets

async def test():
    uri = "ws://127.0.0.1:8002/api/thevoice/stream"
    async with websockets.connect(uri) as ws:
        first = await ws.recv()
        print("Handshake:", first)
        await ws.send("test")
        echo = await ws.recv()
        print("Echo:", echo)

asyncio.run(test())
