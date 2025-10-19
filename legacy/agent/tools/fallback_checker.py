from pathlib import Path
from agent.constants import PATHS
from agent.tools.runbook_md_loader import load_runbook_md_section

def check_fallbacks(botname, system_map=None):
    runbook_info = load_runbook_md_section("V2")
    results = [f"[FALLBACK/PRELOAD – {botname}]"]

    # Fallback: Top-Level im globalen Pfad
    fallback_dir = Path(PATHS["fallbacks"])
    fallback_files = list(fallback_dir.glob("*.mp3"))

    if fallback_files:
        results.append(f"✅ {len(fallback_files)} Fallback-Audio(s) gefunden")
    else:
        results.append("❌ Fallback-Audio fehlt: keine .mp3-Dateien im Fallback-Verzeichnis")

    # Preload: Nur über system_map.yaml
    preload_files = []
    preload_path = None

    if system_map and isinstance(system_map, dict):
        bots = system_map.get("bots", [])
        for b in bots:
            if isinstance(b, dict) and b.get("name") == botname:
                preload_path = b.get("preloads_path")
                break

    if preload_path:
        preload_root = Path(preload_path)
        if preload_root.exists():
            preload_files = list(preload_root.rglob("*.mp3"))

    if preload_files:
        results.append(f"✅ {len(preload_files)} Preload-Audio(s) gefunden")
    else:
        results.append("❌ Preload-Audio fehlt: keine .mp3-Dateien im Preload-Verzeichnis")

    results.append("\n📘 Runbook-Vorgabe (MODUL V2):\n" + runbook_info)
    return "\n".join(results)
