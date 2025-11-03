# /home/ubuntu/CrownlandAI_new/scripts/ws_dialog_probe.py
# Einmaliger Test: WebSocket-Dialog öffnen, Text senden, Audio empfangen.
import asyncio, json, sys
import websockets

URI = "ws://127.0.0.1:8002/api/thevoice/ws/dialog"
TEST_TEXT = "Say one short sentence about Crownland AI architecture."

async def run():
    try:
        async with websockets.connect(URI) as ws:
            # 1) Server-Gruss empfangen
            hello = await ws.recv()
            print("[WS] server:", (hello[:80] + "...") if isinstance(hello, str) and len(hello) > 80 else hello)

            # 2) Test-Text senden
            await ws.send(TEST_TEXT)
            print("[WS] sent:", TEST_TEXT)

            # 3) Antwort empfangen (Binary-Frames werden als bytes geliefert)
            chunks = []
            while True:
                try:
                    msg = await ws.recv()
                except websockets.exceptions.ConnectionClosed:
                    break

                if isinstance(msg, (bytes, bytearray)):
                    chunks.append(msg)
                else:
                    print("[WS] note:", (msg[:120] + "...") if isinstance(msg, str) and len(msg) > 120 else msg)

            total = sum(len(c) for c in chunks)
            print(f"[WS] received binary audio: {total} bytes")
    except Exception as e:
        print("[WS] ERROR:", e)
        sys.exit(2)

if __name__ == "__main__":
    asyncio.run(run())
