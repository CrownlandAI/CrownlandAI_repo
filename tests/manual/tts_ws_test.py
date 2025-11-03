# /home/ubuntu/CrownlandAI_new/tests/manual/tts_ws_test.py
import asyncio
import websockets
import json
import random
import string

async def run_one(i):
    uri = f"ws://127.0.0.1:8002/api/thevoice/ws/dialog?sid=test-{i}"
    try:
        async with websockets.connect(
            uri,
            ping_interval=None
        ) as ws:

            # 1) "ready" empfangen
            raw = await ws.recv()
            m = json.loads(raw)
            sid = m.get("sid", "?")

            # 2) Prompt senden
            prompt = f"test-{i}-{random.choice(string.ascii_letters)}"
            await ws.send(prompt)

            # 3) Antwort abwarten
            msg = await ws.recv()
            if isinstance(msg, (bytes, bytearray)):
                print(f"[{i}] audio bytes: {len(msg)}")
            else:
                try:
                    j = json.loads(msg)
                    if j.get("type") == "fallback":
                        print(f"[{i}] fallback: {j.get('reason', '?')}")
                    else:
                        print(f"[{i}] json: {j}")
                except:
                    print(f"[{i}] text: {msg}")
    except Exception as e:
        print(f"[{i}] error: {e}")

async def main():
    await asyncio.gather(*[run_one(i) for i in range(20)])

if __name__ == "__main__":
    asyncio.run(main())
