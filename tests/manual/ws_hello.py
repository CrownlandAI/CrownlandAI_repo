# /home/ubuntu/CrownlandAI_new/tests/manual/ws_hello.py
import asyncio, json, websockets

async def run():
    uri = "ws://127.0.0.1:8002/api/thevoice/ws/dialog"

    async with websockets.connect(uri, ping_interval=None, max_queue=None) as ws:
        # 1) Server sendet zuerst "ready"
        raw = await ws.recv()
        m = json.loads(raw)
        assert m.get("type") == "ready", f"unexpected first message: {m}"
        sid = m.get("sid", "?")
        print(f'{{"type":"ready","sid":"{sid}"}}')

        # 2) Einen simplen Text senden
        await ws.send("hello world")

        # 3) Erstes Folgeevent lesen (Audio-Bytes ODER JSON-Diagnostic)
        msg = await ws.recv()
        if isinstance(msg, (bytes, bytearray)):
            print(f'{{"type":"audio","bytes":{len(msg)}}}')
        else:
            try:
                j = json.loads(msg)
                print(json.dumps(j, separators=(",",":")))
            except Exception:
                print(f'{{"type":"text","len":{len(msg)}}}')

if __name__ == "__main__":
    asyncio.run(run())
