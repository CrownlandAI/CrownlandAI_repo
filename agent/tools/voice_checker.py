import os
import yaml

def check_voice_consistency(botname: str) -> dict:
    result = {
        "module": "M6",
        "bot": botname,
        "status": "UNKNOWN",
        "details": [],
    }

    map_path = f"bots/{botname}/voice_map.yaml"
    if not os.path.exists(map_path):
        result["status"] = "ERROR"
        result["details"].append(f"❌ voice_map.yaml fehlt unter {map_path}")
        return result

    try:
        with open(map_path, "r", encoding="utf-8") as f:
            voice_map = yaml.safe_load(f)
    except Exception as e:
        result["status"] = "ERROR"
        result["details"].append(f"❌ Fehler beim Parsen von voice_map.yaml: {str(e)}")
        return result

    # 1. Greeter prüfen
    greeter = voice_map.get("greeter", {})
    greeter_id = greeter.get("voice_id")
    greeter_provider = greeter.get("provider")

    if not greeter_id or not greeter_provider:
        result["details"].append("❌ Greeter-Konfiguration unvollständig.")
    else:
        result["details"].append("✅ Greeter-Stimme korrekt definiert.")

    # 2. Personas prüfen
    personas = voice_map.get("personas", {})
    if not personas:
        result["status"] = "ERROR"
        result["details"].append("❌ Keine Personas definiert.")
        return result

    missing_voices = []
    for name, config in personas.items():
        vid = config.get("voice_id")
        required = config.get("required", False)
        if required and not vid:
            missing_voices.append(name)
        else:
            result["details"].append(f"✅ Persona '{name}' → Stimme definiert.")

    if missing_voices:
        result["details"].append(f"❌ Fehlende Stimmen für Personas: {', '.join(missing_voices)}")
        result["status"] = "ERROR"
        return result

    # 3. Defaults prüfen
    defaults = voice_map.get("defaults", {})
    if defaults.get("strict", False):
        if defaults.get("persona") or defaults.get("voice_id"):
            result["details"].append("❌ Defaults sind gesetzt, obwohl strict:true aktiv ist.")
            result["status"] = "ERROR"
            return result
        else:
            result["details"].append("✅ strict:true ohne Defaults – korrekt.")

    # Wenn alle Checks bestanden
    if result["status"] == "UNKNOWN":
        result["status"] = "OK"

    return result
