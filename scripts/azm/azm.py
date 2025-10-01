from scripts.azm.configloader import load_config
from scripts.azm.scanner import scan_ports
from scripts.azm.enforcer import evaluate_and_act
from scripts.azm.logbook import log_event
import time

CONFIG = load_config()

if __name__ == "__main__":
    log_event("AZM gestartet.")
    while True:
        port_status = scan_ports(CONFIG['allowed_ports'])
        evaluate_and_act(port_status, CONFIG)
        time.sleep(CONFIG.get("scan_interval", 5))
