import asyncio, websockets, sys
async def go():
    uri="ws://127.0.0.1:8002/api/thevoice/stream"
    async with websockets.connect(uri) as ws:
        msg = await ws.recv()
        print(msg)
asyncio.get_event_loop().run_until_complete(go())
