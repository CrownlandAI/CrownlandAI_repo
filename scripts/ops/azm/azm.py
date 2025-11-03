from scripts.ops.azm.configloader import load_config
from scripts.ops.azm.scanner import scan_ports
from scripts.ops.azm.enforcer import evaluate_and_act
from scripts.ops.azm.logbook import log_event
import time

CONFIG = load_config()

if __name__ == "__main__":
    log_event("AZM gestartet.")
    while True:
        port_status = scan_ports(CONFIG['allowed_ports'])
        evaluate_and_act(port_status, CONFIG)
        time.sleep(CONFIG.get("scan_interval", 5))
