import asyncio
import websockets
import httpx

async def main():
    # Persona setzen (Altman)
    r = httpx.post("http://127.0.0.1:8002/api/thevoice/persona", json={"persona": "altman"})
    print("POST /persona:", r.status_code, r.text)

    # WebSocket öffnen und erste Nachricht empfangen
    async with websockets.connect("ws://127.0.0.1:8002/api/thevoice/stream") as ws:
        msg = await ws.recv()
        print("WS Message:", msg)

asyncio.run(main())
