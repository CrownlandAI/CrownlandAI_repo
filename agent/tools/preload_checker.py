import os
import yaml

def check_preloads(botname: str) -> dict:
    result = {
        "module": "M5",
        "bot": botname,
        "status": "UNKNOWN",
        "details": [],
    }

    base_path = f"data/preloads/{botname}"
    map_file = os.path.join(base_path, "preload_map.yaml")

    if not os.path.exists(map_file):
        result["status"] = "ERROR"
        result["details"].append(f"❌ preload_map.yaml fehlt in {base_path}")
        return result

    # Lade YAML
    try:
        with open(map_file, "r", encoding="utf-8") as f:
            preload_map = yaml.safe_load(f)
    except Exception as e:
        result["status"] = "ERROR"
        result["details"].append(f"❌ Fehler beim Parsen von preload_map.yaml: {str(e)}")
        return result

    if not isinstance(preload_map, dict):
        result["status"] = "ERROR"
        result["details"].append("❌ preload_map.yaml enthält keine gültige YAML-Struktur.")
        return result

    # Prüfe Pflichtfeld "required"
    required = preload_map.get("required", False)
    if not required:
        result["status"] = "OK"
        result["details"].append("ℹ️ Preloads sind laut preload_map.yaml nicht erforderlich.")
        return result

    # Prüfe Liste der Dateien
    expected_files = preload_map.get("files", [])
    if not expected_files:
        result["status"] = "ERROR"
        result["details"].append("❌ preload_map.yaml setzt required: true, aber keine files angegeben.")
        return result

    missing = []
    for fname in expected_files:
        fpath = os.path.join(base_path, fname)
        if not os.path.isfile(fpath):
            missing.append(fname)

    if not missing:
        result["status"] = "OK"
        result["details"].append(f"✅ Alle {len(expected_files)} Preload-MP3s vorhanden.")
    else:
        result["status"] = "ERROR"
        result["details"].append(f"❌ Fehlende Preload-Dateien: {', '.join(missing)}")

    return result
