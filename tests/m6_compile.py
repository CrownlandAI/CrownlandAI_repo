import py_compile
for f in [
"/home/ubuntu/CrownlandAI_new/backend/core/paths.py",
"/home/ubuntu/CrownlandAI_new/backend/core/embeddings.py",
"/home/ubuntu/CrownlandAI_new/backend/api/thevoice/routes.py",
]:
    py_compile.compile(f, doraise=True)
print("OK — M6 Kompilierung")
