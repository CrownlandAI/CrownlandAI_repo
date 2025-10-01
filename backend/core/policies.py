from backend.core.paths import CORE

_loaded = False  # Globaler Status-Cache


def ensure_core_loaded(force: bool = False) -> dict:
    global _loaded
    if _loaded and not force:
        return {"status": "cached"}

    cab_path = CORE.cab_doc
    ethics_path = CORE.ethics_core
    rules_path = CORE.behaviour_rules

    missing = [
        str(p) for p in (cab_path, ethics_path, rules_path)
        if not (p.exists() and p.stat().st_size > 0)
    ]
    if missing:
        raise RuntimeError("HOLD — fehlend: " + ", ".join(missing))

    _loaded = True
    return {
        "cab_doc_exists": cab_path.exists(),
        "ethics_core_exists": ethics_path.exists(),
        "rules_exists": rules_path.exists(),
        "status": "loaded",
    }
