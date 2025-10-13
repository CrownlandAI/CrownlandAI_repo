import yaml
import json
from agent.constants import PATHS
from agent.tools.structure_checker import check_structure
from agent.tools.api_checker import check_api
from agent.tools.ws_checker import check_websocket as check_ws
from agent.tools.policy_checker import check_policy_m7
from agent.tools.fallback_checker import check_fallbacks
from agent.tools.iomode_checker import check_io_mode
from agent.tools.tts_checker import check_tts_stream
from agent.tools.replay_checker import check_replay_logic as check_replay
from agent.tools.deployment_checker import check_deployment
from agent.tools.preload_checker import check_preloads
from agent.tools.voice_checker import check_voice_consistency
from agent.tools.sessionlog_checker import check_session_logs
from agent.tools.frontend_checker import check_frontend
from agent.tools.runbook_md_loader import load_runbook_md_section

from agent.gpt_interface import generate_response


def load_system_map():
    system_map_path = PATHS.get("system_map")
    if not system_map_path:
        raise ValueError("system_map path not set in PATHS.")
    with open(system_map_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


class CrownlandAgent:
    def __init__(self, botname: str, system_map=None):
        self.botname = botname
        self.system_map = system_map or load_system_map()

    def run_task(self, task_id: str):
        if task_id == "M1":
            result = check_structure(self.botname)
        elif task_id == "M2":
            result = check_api(self.botname)
        elif task_id == "M3":
            result = check_ws(self.botname)
        elif task_id == "M4":
            result = check_deployment(self.botname)
        elif task_id == "M5":
            result = check_preloads(self.botname)
        elif task_id == "M6":
            result = check_voice_consistency(self.botname)
        elif task_id == "M7":
            result = check_policy_m7(self.botname)
        elif task_id == "M8":
            result = check_frontend(self.botname)
        elif task_id == "M9":
            result = check_session_logs(self.botname)
        elif task_id == "M10":
            result = check_session_logs(self.botname)
        elif task_id == "V1":
            result = check_tts_stream(self.botname)
        elif task_id == "V2":
            result = check_fallbacks(self.botname, system_map=self.system_map)
        elif task_id == "V3":
            result = check_replay(self.botname)
        elif task_id == "V4":
            result = "[V4] Automatisierte Prüfung noch nicht implementiert."
        elif task_id == "V5":
            result = "[V5] Automatisierte Prüfung noch nicht implementiert."
        elif task_id == "V6":
            result = check_io_mode(self.botname, system_map=self.system_map)
        else:
            result = f"[UNKNOWN MODULE] Kein Task bekannt für {task_id}"

        # GPT-Feedback ergänzen
        try:
            runbook_text = load_runbook_md_section(task_id)
            task_context = json.dumps(result, ensure_ascii=False, indent=2) if isinstance(result, dict) else str(result)
            gpt = generate_response(
                task_id=task_id,
                botname=self.botname,
                runbook_text=runbook_text or "",
                task_context=task_context
            )
            result = {
                "result": result,
                "gpt_feedback": {
                    "ok": gpt.get("ok"),
                    "text": gpt.get("text"),
                    "code": gpt.get("python_code"),
                    "data": gpt.get("data"),
                    "model": gpt.get("model"),
                    "tokens": {
                        "prompt": gpt.get("prompt_tokens"),
                        "completion": gpt.get("completion_tokens")
                    },
                    "finish_reason": gpt.get("finish_reason")
                }
            }
        except Exception as e:
            result = {
                "result": result,
                "gpt_feedback": {
                    "ok": False,
                    "error": f"GPT call failed: {str(e)}"
                }
            }

        return result

    def run_full_deployment(self):
        module_ids = [
            "M1", "M2", "M3", "M4", "M5", "M6",
            "M7", "M8", "M9", "M10",
            "V1", "V2", "V3", "V4", "V5", "V6"
        ]
        results = []
        for task_id in module_ids:
            task_result = self.run_task(task_id)
            results.append(task_result)
        return results
