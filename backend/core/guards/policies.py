from backend.core.paths import CORE

_loaded = False  # Globaler Status-Cache


def ensure_core_loaded(force: bool = False) -> dict:
    global _loaded
    if _loaded and not force:
        return {"status": "cached"}

    governance_files = [
        CORE.core_charter,
        CORE.architecture_blueprint,
        CORE.ethics_calculus,
        CORE.behaviour_protocol,
        CORE.integrity_framework,
    ]

    missing = [str(p) for p in governance_files if not (p.exists() and p.stat().st_size > 0)]
    if missing:
        raise RuntimeError("HOLD — fehlend: " + ", ".join(missing))

    _loaded = True
    return {
        "core_charter_exists": CORE.core_charter.exists(),
        "architecture_blueprint_exists": CORE.architecture_blueprint.exists(),
        "ethics_calculus_exists": CORE.ethics_calculus.exists(),
        "behaviour_protocol_exists": CORE.behaviour_protocol.exists(),
        "integrity_framework_exists": CORE.integrity_framework.exists(),
        "status": "loaded",
    }
