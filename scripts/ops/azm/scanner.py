import psutil
import subprocess

def scan_ports(allowed_ports):
    result = {}

    for port in allowed_ports:
        port = int(port)
        result[port] = []

        # Versuch 1: psutil
        for conn in psutil.net_connections(kind="inet"):
            if conn.laddr.port == port and conn.status == psutil.CONN_LISTEN:
                pid = conn.pid
                if pid:
                    try:
                        proc = psutil.Process(pid)
                        parent = proc.parent()
                        result[port].append({
                            "pid": pid,
                            "proc": proc.name(),
                            "parent": parent.name() if parent else None
                        })
                    except Exception:
                        continue

        # Versuch 2: lsof fallback
        if not result[port]:
            try:
                output = subprocess.check_output(
                    ["lsof", "-i", f"TCP:{port}", "-sTCP:LISTEN", "-n", "-P"],
                    stderr=subprocess.DEVNULL
                ).decode("utf-8").splitlines()

                for line in output[1:]:
                    parts = line.split()
                    if len(parts) >= 2:
                        pid = int(parts[1])
                        try:
                            proc = psutil.Process(pid)
                            parent = proc.parent()
                            result[port].append({
                                "pid": pid,
                                "proc": proc.name(),
                                "parent": parent.name() if parent else None
                            })
                        except Exception:
                            result[port].append({
                                "pid": pid,
                                "proc": "unknown",
                                "parent": "unknown"
                            })
            except Exception:
                pass

    return result


