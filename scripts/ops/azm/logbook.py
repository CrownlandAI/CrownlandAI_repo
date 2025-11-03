import datetime

def log_event(msg, path="/var/log/azm/azm.log"):
    timestamp = datetime.datetime.now().isoformat()
    with open(path, "a") as f:
        f.write(f"[{timestamp}] {msg}\n")