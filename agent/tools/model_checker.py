import os
import yaml

def check_model_consistency() -> dict:
    result = {
        "module": "model_check",
        "status": "UNKNOWN",
        "details": [],
    }

    # Erwartetes Modell laden
    target_path = "runbook/model_target.yaml"
    if not os.path.exists(target_path):
        result["status"] = "ERROR"
        result["details"].append("❌ Datei model_target.yaml fehlt.")
        return result

    try:
        with open(target_path, "r", encoding="utf-8") as f:
            target = yaml.safe_load(f)
    except Exception as e:
        result["status"] = "ERROR"
        result["details"].append(f"❌ Fehler beim Laden von model_target.yaml: {str(e)}")
        return result

    expected = target.get("expected_model")
    if not expected:
        result["status"] = "ERROR"
        result["details"].append("❌ expected_model fehlt in model_target.yaml")
        return result

    # ENV prüfen
    configured = os.getenv("OPENAI_MODEL_GPT4O")
    if not configured:
        result["status"] = "ERROR"
        result["details"].append("❌ OPENAI_MODEL_GPT4O ist nicht gesetzt.")
        return result

    if configured.strip() != expected.strip():
        result["status"] = "ERROR"
        result["details"].append(f"❌ Modellabweichung: ENV='{configured}' ≠ TARGET='{expected}'")
    else:
        result["status"] = "OK"
        result["details"].append(f"✅ Modell korrekt gesetzt: '{configured}'")

    return result
