#!/bin/bash

# Crownland AI Anti-Zombie Modul – Starter
# Führt azm.py kontrolliert im Root-Kontext aus

# Setze das Projekt-Root (ggf. anpassen)
PROJECT_ROOT="$(dirname "$(realpath "$0")")/../../.."

# Setze Python-Path explizit
export PYTHONPATH="$PROJECT_ROOT"

# Starte das Modul
python3 "$PROJECT_ROOT/scripts/ops/azm/azm.py"
