import asyncio, json, websockets, requests, time, random, string

URI = "ws://127.0.0.1:8002/api/thevoice/ws/dialog"
PERSONA = "Young"

async def one(i):
    try:
        async with websockets.connect(URI, ping_interval=None) as ws:
            # ready
            ready = json.loads(await ws.recv())
            sid = ready.get("sid")

            # persona bind
            r = requests.post(
                "http://127.0.0.1:8002/api/thevoice/persona",
                headers={"Content-Type":"application/json","X-Session-ID": sid},
                json={"persona": PERSONA}
            )
            r.raise_for_status()

            # prompt
            await ws.send(f"alpha-test-{i}-{random.choice(string.ascii_letters)}")

            # frames
            t0 = time.time()
            while time.time() - t0 < 12.0:  # etwas großzügiger als vorher
                frame = await ws.recv()
                if isinstance(frame, (bytes, bytearray)):
                    print(f"[{i}] audio {len(frame)}")
                    return "audio"
                j = json.loads(frame)
                if j.get("type") == "interrupt":
                    continue
                if j.get("type") == "diagnostic":
                    print(f"[{i}] diag {j.get('detail')}")
                    return "diag"
                if all(k in j for k in ("headline","subheadline","body")):
                    print(f"[{i}] sun")
                    return "sun"
            print(f"[{i}] timeout")
            return "timeout"
    except Exception as e:
        print(f"[{i}] error {e}")
        return "error"

async def main():
    rs = await asyncio.gather(*[one(i) for i in range(5)])
    print("SUM", {k: rs.count(k) for k in set(rs)})

if __name__ == "__main__":
    asyncio.run(main())
