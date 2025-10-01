import httpx

r = httpx.post("http://127.0.0.1:8002/api/thevoice/replay", json={"persona": "anand"})
print("REPLAY:", r.status_code, r.text)
import httpx

# 1. Persona Altman setzen
httpx.post("http://127.0.0.1:8002/api/thevoice/persona", json={"persona": "altman"})

# 2. Frage auslösen (speichert Prompt intern via WebSocket-Aufruf)
# Achtung: Muss vorher geschehen – hier simulieren wir das durch vorherige Tests mit /stream

# 3. Replay durch andere Persona (z. B. anand)
r = httpx.post("http://127.0.0.1:8002/api/thevoice/replay", json={"persona": "anand"})

print("REPLAY:", r.status_code, r.text)
