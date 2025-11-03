# 0. 
source venv/bin/activate 

# 1. tree dump und full system dump erstellen

cd systdump
python3 CrownlandAIFullSystemDump.py && python3 CrownlandAITreeDump.py

# 1a. tree dump erstellen
cd systdump
python3 CrownlandAITreeDump.py

# 1a. system dump löschen
sudo rm -rf /home/ubuntu/CrownlandAI_new/systdump/ # CROWNLAND_FULL_SYSTEM_DUMP_20250907_1822 #


# 2. Backup, Befehl (am Stück):
sudo mkdir -p /opt/crownland_env/snapshots/SSOT_$(date +%F)
SNAP=/opt/crownland_env/snapshots/SSOT_$(date +%F)
sudo cp /etc/azm/config.yaml                            $SNAP/azm_config.yaml.bak
sudo cp /etc/systemd/system/crownland@thevoice.service  $SNAP/crownland@thevoice.service.bak
sudo cp /etc/nginx/sites-available/crownland_stand3.conf $SNAP/crownland_stand3.conf.bak 2>/dev/null || true
cp  /home/ubuntu/CrownlandAI_new/env/system_map.yaml    $SNAP/system_map.yaml.bak 2>/dev/null || true
cp  /home/ubuntu/CrownlandAI_new/config/.env            $SNAP/dotenv.bak         2>/dev/null || true




# 3. So öffnet ihr die Datei im grafischen Editor (z. B. VS Code):
code /etc/nginx/sites-available/crownlandai.ca

# 3a. Datei einfach mit cat, less oder nano öffnen. Zum Anzeigen im Terminal reicht zum Beispiel:
cat /etc/nginx/sites-available/crownland_stand3.conf

# 3a. oder mit Scrollmöglichkeit:
less /etc/nginx/sites-available/crownland_stand3.conf

# 3a. Wenn du die Datei editieren willst:
nano /etc/nginx/sites-available/crownland_stand3.conf


# 4. Restart-Befehl (nach UI-/Backend-Änderung)
sudo systemctl daemon-reload
sudo systemctl restart crownland@thevoice.service

# 4a. Systemd neu laden, damit der Dienst erkannt wird
sudo systemctl daemon-reload

# 4b. Status des Dienstes checken
systemctl status crownland@thevoice

# 4c. Crownland-Service neustarten:
sudo systemctl restart crownland@thevoice.service

📡 Log live mitverfolgen:
journalctl -u crownland@thevoice.service -f

# 4d. Logs bei systemd-basiertem Deployment
sudo journalctl -u crownland@thevoice.service
 

# 5. System Restart Bind-Mount, d.h. anzeigen von Logging-Dateien im Root bis zum nächsten Reboot:

mkdir -p ~/CrownlandAI_new/var/sessions/thevoice

sudo mount --bind /data/sessions/thevoice ~/CrownlandAI_new/var/sessions/thevoice


# 6. Suche nach falschen Referenzen
rg -n --hidden -S "manifest.json"  /home/ubuntu/CrownlandAI_new || true
grep -Rni --exclude-dir=.git "manifest.json" /home/ubuntu/CrownlandAI_new || true

# 6a. z.B. Vectorstore-Dateien nachvollziehen
ls -lah /home/ubuntu/CrownlandAI_new/data/vectorstore/thevoice/all/



# 7. systemd‑Unit von „außerhalb des Projekt‑Roots“ ziehen (anzeigen/kopieren)
# 7a. Auf dem Server anzeigen:
sudo systemctl cat crownland@thevoice.service
sudo systemctl show -p FragmentPath,UnitFileState,Description crownland@thevoice.service --no-pager

# 7b. Pfad ermitteln und Datei lokal kopieren (auf dem Server):
UNIT_PATH=$(systemctl show -p FragmentPath crownland@thevoice.service | cut -d= -f2)
sudo cp -v "$UNIT_PATH" ~/crownland@thevoice.service.backup





# 8. prüfen, ob .status exakt "ready" enthält – und nichts sonst Erwartete Ausgabe (korrekt): ready$

cat -A /home/ubuntu/CrownlandAI_new/bots/thevoice/.status


# 9. Datei in Nano öffnen:
sudo nano /etc/azm/config.yaml

# 10. Datei in Editor öffnen:
code /etc/azm/config.yaml
sudo code /etc/nginx/sites-available/crownland_stand3.conf

# 10a.ODER, wenn du nicht speichern kannst: Verwende VS Code Remote SSH + sudo-Rechte

sudo cp /etc/nginx/sites-available/crownland_stand3.conf /tmp/tmp.conf
sudo chmod 666 /tmp/tmp.conf
code /tmp/tmp.conf

# 10a. Bearbeite in VS Code ganz normal
# 10a. Danach zurückkopieren:

sudo cp /tmp/tmp.conf /etc/nginx/sites-available/crownland_stand3.conf


# 11. Mini‑Checks AZM

# 11. Lauscht was auf 8002 und wie heißt es?
PID=$(lsof -t -nP -iTCP:8002 -sTCP:LISTEN); ps -p "$PID" -o comm= → gunicorn erwartet. 

# 11. Gehört der Prozess zur richtigen Unit?
cat /proc/$PID/cgroup | grep 'crownland@thevoice.service' → Treffer erwartet. (AZM prüft das so ähnlich.) 

# 11. Sieht AZM alles sauber?
tail -n 20 /var/log/azm/azm-shell.log → [OK] Port 8002 → PID … = gunicorn in crownland@thevoice.service erlaubt.

# 12. korrekter WS‑Handshake per curl mit OpenSSL
KEY=$(openssl rand -base64 16)
curl --http1.1 -i \
  -H "Connection: Upgrade" \
  -H "Upgrade: websocket" \
  -H "Sec-WebSocket-Key: $KEY" \
  -H "Sec-WebSocket-Version: 13" \
  https://crownlandai.ca/api/thevoice/ws/dialog


