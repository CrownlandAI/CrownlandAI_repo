import os, sys
root="/home/ubuntu/CrownlandAI_new"
bots=["thevoice","veritas-one","neurotrust","canada-entrycoach","clearaccess","suvpilot","crowncare","bot8","bot9","bot10"]
miss=[]
for b in bots:
    for p in [f"{root}/bots/{b}/prompts", f"{root}/data/embeddings/{b}"]:
        if not os.path.isdir(p):
            miss.append(p)
if miss:
    print("HOLD — fehlend: " + ", ".join(miss))
    sys.exit(2)
print("OK — M1 Bots-Ordner vorhanden")
