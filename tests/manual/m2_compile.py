import py_compile, sys

files = [
    "/home/ubuntu/CrownlandAI_new/apps/gateway/fastapi.py",
    "/home/ubuntu/CrownlandAI_new/apps/gateway/asgi.py",
    "/home/ubuntu/CrownlandAI_new/backend/api/thevoice/routes.py",
]
for f in files:
    py_compile.compile(f, doraise=True)
print("OK — M2 Kompilierung")
