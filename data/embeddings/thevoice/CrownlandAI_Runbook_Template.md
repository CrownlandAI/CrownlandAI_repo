# **CrownlandAI Runbook -- Template**

**Zweck:**\
Dieses Runbook ist die **universelle Vorlage** für die Erstellung und
Inbetriebnahme eines neuen Crownland AI Bots auf Basis eurer
Architektur.\
Es wird **nicht individuell ausgeführt**, sondern **an jeweils einen Bot
angepasst** (z. B. *neurotrust*, *entrycoach*, *clearaccess* usw.).

Jede Stelle, die angepasst werden muss, ist eindeutig mit *{{\...}}*
markiert.\
Dieses Template wird **niemals verändert**, sondern **kopiert und
konkretisiert**.

## ? BASISPARAMETER

*botname: {{botname}}*

*io_mode: {{T2T \| V2V \| T2V \| V2T}}*

*dialog_mode: {{interactive \| evaluative \| singleturn}}*

*export_format: {{pdf \| md \| none}}*

*phases: {{list of logical steps, e.g. intake → analysis → summary}}*

## ? VERZEICHNISSTRUKTUR (Pflicht)

*/bots/{{botname}}/*

*├── prompts/*

*│ ├── systemprompt.md*

*│ ├── {{botname}}\_persona-profile.md*

*│ └── {{botname}}\_botprofile.yaml*

*/data/embeddings/{{botname}}/*

*/frontend/{{botname}}/*

*/exports/{{botname}}/*

*/data/sessions/{{botname}}/*

*/etc/systemd/system/crownland@{{botname}}.service*

## ? MODULÜBERSICHT

### M1--M10

→ vollständiger CAB-Deployment-Basisaufbau\
→ keine Reduktion gegenüber The Voice

### V1--V6

→ Persona, Voice, TTS, Replay, Interrupt, Embedding

### V6.1--V6.9

→ Latenzverhalten, Rollen, Fallbacks, Export, Shutdown

## ? ANPASSUNGSSTELLEN (Pflicht)

-   *systemprompt.md*
-   *persona-profile.md*
-   *botprofile.yaml*
-   *embedding_index.yaml*
-   *mp3-Fallbacks* für Fehler
-   ggf. Exportformat

## ? EMPFOHLENER WORKFLOW

*\# Schritt 1: Repository-Struktur kopieren*

*cp -r bots/\_template bots/{{botname}}*

*\# Schritt 2: Pfade und Dateien benennen & ausfüllen*

*\# Schritt 3: Anwendung generieren*

*cl-botgen apply {{botname}}*

*\# Schritt 4: Start vorbereiten*

*echo \"ready\" \> bots/{{botname}}/.status*

*\# Schritt 5: Starten*

*systemctl start crownland@{{botname}}*

*\# Schritt 6: Validieren*

*python3 scripts/verify_bot.py {{botname}}*

## ✅ ERFOLGSKRITERIEN

-   *systemctl status crownland@{{botname}}* = *active (running)*
-   */state* zeigt: *embeddings.bound = true*
-   Persona antwortet CAB-konform
-   Voice-Output vorhanden
-   Replay, Interrupt, io_mode reagieren korrekt
-   Export möglich (wenn konfiguriert)
-   *.status = ready*
