import asyncio
import websockets
from agent.tools.runbook_md_loader import load_runbook_md_section

def check_websocket(botname):
    runbook_info = load_runbook_md_section("M3")
    result = [f"[WEBSOCKET-CHECK – {botname}]"]

    ws_url = f"ws://localhost:8002/api/{botname}/stream"

    async def test_ws():
        try:
            async with websockets.connect(ws_url) as ws:
                await ws.send("PING")
                response = await ws.recv()
                result.append(f"✅ Verbindung geöffnet – Antwort: {response[:50]}")
        except Exception as e:
            result.append(f"❌ WebSocket-Fehler: {str(e)}")

    try:
        asyncio.run(test_ws())
    except Exception as e:
        result.append(f"❌ Async-Fehler beim WebSocket-Test: {str(e)}")

    result.append("\n📘 Runbook-Vorgabe (MODUL M3):\n" + runbook_info)
    return "\n".join(result)
