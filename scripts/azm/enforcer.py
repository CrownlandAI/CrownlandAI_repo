from logbook import log_event
import os
import signal

def evaluate_and_act(port_status, config):
    for port, processes in port_status.items():
        allowed_parents = config['allowed_ports'][int(port)]['parent_processes']

        for info in processes:
            pid = info.get("pid")
            parent = info.get("parent")

            if not parent:
                log_event(f"[WARN] Keine Parent-Info für PID {pid}")
                continue

            if parent.lower() not in [p.lower() for p in allowed_parents]:
                log_event(f"[VIOLATION] Port {port} von PID {pid} mit parent '{parent}'")
                if "kill" in config['alert']['on_violation']:
                    try:
                        os.kill(pid, signal.SIGKILL)
                        log_event(f"[ACTION] Prozess {pid} beendet.")
                    except Exception as e:
                        log_event(f"[ERROR] Konnte PID {pid} nicht killen: {e}")



