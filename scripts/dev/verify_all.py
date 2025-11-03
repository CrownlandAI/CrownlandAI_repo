import requests

print("\n🧪 Verify: /health")
print(requests.get("http://127.0.0.1:8002/api/thevoice/health").text)

print("\n🧪 Verify: /persona")
print(requests.post("http://127.0.0.1:8002/api/thevoice/persona", json={"persona": "altman"}).text)

print("\n🧪 Verify: /interrupt")
print(requests.post("http://127.0.0.1:8002/api/thevoice/interrupt").text)

print("\n🧪 Verify: /state")
print(requests.get("http://127.0.0.1:8002/api/thevoice/state").text)