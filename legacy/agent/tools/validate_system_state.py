#!/usr/bin/env python3

import os
import subprocess

def validate_paths(system_map):
    results = []
    required_paths = system_map.get("paths", [])
    for path in required_paths:
        if os.path.exists(path):
            results.append({"path": path, "status": "OK"})
        else:
            results.append({"path": path, "status": "MISSING"})
    return results

def validate_services(system_map):
    results = []
    services = system_map.get("services", {})

    for service_id, config in services.items():
        expected_active = config.get("must_be_active", False)
        systemctl_unit = config.get("systemctl_unit")
        actual_active = None

        if systemctl_unit:
            try:
                output = subprocess.check_output(
                    ["systemctl", "is-active", systemctl_unit],
                    stderr=subprocess.DEVNULL
                )
                actual_active = output.strip() == b"active"
            except subprocess.CalledProcessError:
                actual_active = False
        else:
            actual_active = None  # Kein systemctl-Prüfziel

        if actual_active is None:
            status = "SKIPPED"
        else:
            status = "OK" if expected_active == actual_active else "MISMATCH"

        results.append({
            "service": service_id,
            "unit": systemctl_unit,
            "expected_active": expected_active,
            "actual_active": actual_active,
            "status": status
        })

    return results

def validate_ports(system_map):
    results = []
    expected_ports = system_map.get("ports_required", [])

    try:
        output = subprocess.check_output(["ss", "-tuln"], stderr=subprocess.DEVNULL).decode()
        open_ports = set()
        for line in output.splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 5:
                local_address = parts[4]
                if ":" in local_address:
                    port = local_address.split(":")[-1]
                    if port.isdigit():
                        open_ports.add(int(port))

        for port in expected_ports:
            results.append({
                "port": port,
                "open": port in open_ports,
                "status": "OK" if port in open_ports else "CLOSED"
            })

    except Exception as e:
        results.append({"error": str(e)})

    return results

def run_system_validation(system_map):
    return {
        "paths": validate_paths(system_map),
        "services": validate_services(system_map),
        "ports": validate_ports(system_map)
    }


