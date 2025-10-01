import asyncio
import websockets
import httpx

async def test_ws(persona):
    print(f"\n--- Testing Persona: {persona} ---")
    r = httpx.post("http://127.0.0.1:8002/api/thevoice/persona", json={"persona": persona})
    print("POST /persona:", r.status_code, r.text)

    async with websockets.connect("ws://127.0.0.1:8002/api/thevoice/stream") as ws:
        msg = await ws.recv()
        print("WS Message:", msg)

async def main():
    for persona in ["altman", "anand", "young"]:
        await test_ws(persona)

asyncio.run(main())
