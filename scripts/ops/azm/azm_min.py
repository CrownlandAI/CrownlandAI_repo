import subprocess
import psutil

PORT = "8002"

def get_pids_by_fuser(port):
    try:
        output = subprocess.check_output(
            ["fuser", "-n", "tcp", port],
            stderr=subprocess.DEVNULL
        ).decode().strip()
        return [int(pid) for pid in output.split()]
    except Exception as e:
        return []

def get_process_info(pid):
    try:
        proc = psutil.Process(pid)
        parent = proc.parent()
        return {
            "pid": pid,
            "proc": proc.name(),
            "parent": parent.name() if parent else "unknown"
        }
    except Exception:
        return {
            "pid": pid,
            "proc": "unbekannt",
            "parent": "unbekannt"
        }

if __name__ == "__main__":
    print(f"\n🔍 Scanne Port {PORT} via fuser…\n")
    pids = get_pids_by_fuser(PORT)
    if not pids:
        print("❌ Keine Prozesse gefunden.")
    else:
        for pid in pids:
            info = get_process_info(pid)
            print(f"🔎 PID {info['pid']}: {info['proc']} (Parent: {info['parent']})")


