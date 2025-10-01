import py_compile
for f in [
"/home/ubuntu/CrownlandAI_new/backend/api/thevoice/ws_stream.py",
"/home/ubuntu/CrownlandAI_new/backend/api/thevoice/routes.py",
]:
    py_compile.compile(f, doraise=True)
print("OK — M3 Kompilierung")
