from apps.gateway.fastapi import app

for route in app.routes:
    print(f"{route.path} [{', '.join(route.methods)}]")
