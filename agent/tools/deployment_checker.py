import os
import glob

def check_deployment(botname: str) -> dict:
    result = {
        "module": "M4",
        "bot": botname,
        "status": "UNKNOWN",
        "details": [],
    }

    # Check 1: Prompts
    prompt_dir = f"bots/{botname}/prompts"
    required_files = {
        "botprofile": "*_botprofile.yaml",
        "embedding_plan": "*_embedding_plan.yaml",
        "persona": "*_persona-profile.md",
        "systemprompt": "*_systemprompt.md",
    }

    missing = []
    for label, pattern in required_files.items():
        path = os.path.join(prompt_dir, pattern)
        matches = glob.glob(path)
        if not matches:
            missing.append(label)
        else:
            result["details"].append(f"✅ Prompt-Datei '{label}' vorhanden: {os.path.basename(matches[0])}")

    if missing:
        result["status"] = "ERROR"
        result["details"].append(f"❌ Fehlende Prompt-Dateien: {', '.join(missing)}")
        return result

    # Check 2: Embeddings
    embed_dir = f"data/embeddings/{botname}"
    zip_files = glob.glob(os.path.join(embed_dir, "*.zip"))
    md_files = glob.glob(os.path.join(embed_dir, "*.md"))

    if zip_files:
        result["details"].append(f"✅ {len(zip_files)} ZIP-Datei(en) im Embedding-Verzeichnis vorhanden.")
        result["status"] = "OK"
    elif md_files:
        result["details"].append("⚠️ Keine ZIP-Datei im Embedding-Verzeichnis, aber .md-Chunks vorhanden.")
        result["status"] = "WARN"
    else:
        result["details"].append("❌ Weder ZIP noch .md-Dateien im Embedding-Verzeichnis.")
        result["status"] = "ERROR"

    return result
