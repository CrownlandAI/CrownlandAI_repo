import os, sys, glob, json
root="/home/ubuntu/CrownlandAI_new"
core=f"{root}/prompts"
tvp=f"{root}/bots/thevoice/prompts"
tve=f"{root}/data/embeddings/thevoice"
req = [
    f"{core}/CAB_1.2_EN.txt",
    f"{core}/Crownbot-Behaviour_1.2_EN.txt",
    f"{core}/crownland-ethics-core_EN.txt",
    f"{tvp}/thevoice_1.0_systemprompt.md",
    f"{tvp}/thevoice_1.0_persona-profile.md",
    f"{tvp}/thevoice_1.0_botprofile.yaml",
    f"{tve}/embedding_index.yaml",
]
missing=[p for p in req if not (os.path.isfile(p) and os.path.getsize(p)>0)]
zips=sorted(glob.glob(f"{tve}/*.zip"))
if len(zips)==0:
    missing.append(f"{tve}/*.zip")
if missing:
    print("HOLD — fehlend: " + ", ".join(missing))
    sys.exit(2)
print(json.dumps({"M1":"ok","zips":zips}, ensure_ascii=False))
