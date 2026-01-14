import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.core.llm.prompt_assembly import build_system_message
from backend.core.paths import get_bot_paths, load_core_paths


def test_system_message_contains_full_systemprompt():
    paths = get_bot_paths("thevoice")
    system_text = paths.systemprompt.read_text(encoding="utf-8").strip()

    message = build_system_message("Altman", bot="thevoice")

    # Full systemprompt must be injected without lossy truncation
    assert system_text in message
    assert "PLIM-BASED RUNTIME DIRECTIVES" in message
    assert "END OF SYSTEMPROMPT" in message


def test_system_message_includes_governance_documents():
    core_paths = load_core_paths()
    message = build_system_message("Altman", bot="thevoice")

    governance_paths = [
        core_paths.core_charter,
        core_paths.architecture_blueprint,
        core_paths.ethics_calculus,
        core_paths.behaviour_protocol,
        core_paths.integrity_framework,
    ]

    for path in governance_paths:
        content = path.read_text(encoding="utf-8").strip()
        # We expect at least the first chunk of each governance file to appear
        assert content[:200] in message
