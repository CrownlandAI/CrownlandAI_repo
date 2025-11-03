# /home/ubuntu/CrownlandAI_new/tests/manual/ws_smoke.py
import asyncio, json, websockets, requests, time

URI = "ws://127.0.0.1:8002/api/thevoice/ws/dialog"
PERSONA = "Young"   # oder "Altman"/"Anand" – Voice-Persona

async def run():
    async with websockets.connect(URI, ping_interval=None) as ws:
        # 1) Server schickt zuerst READY
        raw = await ws.recv()
        ready = json.loads(raw)
        assert ready.get("type") == "ready", f"unexpected first frame: {ready}"
        sid = ready.get("sid")
        print(f"[ready] sid={sid}")

        # 2) Persona für genau diese sid per HTTP aktivieren
        r = requests.post(
            "http://127.0.0.1:8002/api/thevoice/persona",
            headers={"Content-Type":"application/json","X-Session-ID": sid},
            json={"persona": PERSONA}
        )
        r.raise_for_status()
        print("[persona]", r.json())

        # 3) Prompt senden
        await ws.send("Kurz: Was ist CrownlandAI?")

        # 4) Frames lesen, bis Audio-Bytes eintreffen oder harter Fehler
        t0 = time.time()
        while time.time() - t0 < 8.0:
            frame = await ws.recv()
            if isinstance(frame, (bytes, bytearray)):
                print(f"[audio] {len(frame)} bytes")
                return
            try:
                j = json.loads(frame)
            except Exception:
                print(f"[text] {frame[:120]!r}")
                continue

            # bekannte Kontroll-/Fehlerframes behandeln
            if j.get("type") == "interrupt":
                print("[signal] interrupt")
                continue
            if j.get("type") == "diagnostic":
                print(f"[diag] {j.get('stage')}:{j.get('detail')}")
                if j.get("detail") in ("no_audio_from_tts","no_fallback_audio","article_failed"):
                    break
            # The Sun-Fall (Textartikel)
            if all(k in j for k in ("headline","subheadline","body")):
                print("[sun] article received")
                return

        raise SystemExit("no audio/text result within timeout")

if __name__ == "__main__":
    asyncio.run(run())
