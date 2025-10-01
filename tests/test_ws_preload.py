import asyncio
import websockets

async def test_ws():
    uri = "ws://127.0.0.1:8002/api/thevoice/preload"
    try:
        async with websockets.connect(uri) as websocket:
            print("✅ WebSocket-Verbindung erfolgreich hergestellt")
            data = await websocket.recv()
            print(f"✅ Daten empfangen ({len(data)} Bytes)")
    except Exception as e:
        print("❌ Verbindung fehlgeschlagen:", e)

asyncio.run(test_ws())
