NEUROTRUST SAFE REFACTOR CYCLE
Git + Hash + Preflight + Push Workflow

Ziel
Saubere, reproduzierbare Überarbeitung des NeuroTrust-Agents
(Embeddings, Persona, Hashes, Loader, Artefakte)

VOR BEGINN – AUSGANGSLAGE KLÄREN

Aktuellen Status prüfen:

git status
git rev-parse --abbrev-ref HEAD
git log --oneline -n 5


Remote prüfen (optional, nur zur Sicherheit):

git remote -v


Aktuellen Stand ziehen (nur wenn Working Tree sauber ist):

git pull


Optional, aber empfohlen für größere Änderungen:

git switch -c neurotrust-refactor-YYYYMMDD


ARBEITSPHASE (REFACTOR / KONSOLIDIERUNG)

Beispiele:

Embeddings zusammenfassen

Alte Embeddings löschen

Persona MD entfernen

YAML Persona aktivieren

Deprecated Artefakte entfernen

Während der Arbeit regelmäßig prüfen:

git diff
git diff --stat


HASHES / INDEX / ARTEFAKTE AKTUALISIEREN

Nach strukturellen Änderungen immer:

Preflight ausführen:

scripts/ops/preflight.sh neurotrust


Wenn Hash-Fehler gemeldet werden (z.B. missing hash keys):

→ Hash-Update-Skript im Repo verwenden
(nicht raten – Repo nach Hash-Mechanismus durchsuchen)

Beispiel Suche:

rg -n "sha256|hash" scripts


Nach Hash-Update erneut:

scripts/ops/preflight.sh neurotrust


Preflight muss vollständig grün sein.

FINALER CHECK VOR COMMIT

Alles stagen (inkl. Löschungen!):

git add -A


Prüfen, was tatsächlich im Commit landet:

git status
git diff --cached


COMMIT

Beispiel Commit:

git commit -m "neurotrust: consolidate embeddings; switch persona to YAML; remove deprecated artifacts"


PUSH (REMOTE AKTUALISIEREN)

git push -u origin neurotrust-refactor-YYYYMMDD


Wenn direkt auf main gearbeitet wird:

git push


VERSIONEN VERGLEICHEN

Commits anzeigen:

git log --oneline


Zwei Commits vergleichen:

git diff <commit1>..<commit2>


Datei aus altem Commit anzeigen:

git show <commit-id>:path/zur/datei


Datei aus altem Commit wiederherstellen:

git checkout <commit-id> -- path/zur/datei


WICHTIGE REGELN FÜR EUER SERVER-SETUP

• Vor Beginn immer git pull
• Während Umbauphase kein Pull
• Erst pushen, wenn Preflight grün
• Keine parallele Bearbeitung derselben Dateien
• Bei großen strukturellen Änderungen: eigener Branch

MENTALES MODELL

Working Tree = aktuelle Dateien
Stage = was in den nächsten Snapshot kommt
Commit = Snapshot
Push = Snapshot im Remote
Diff = Unterschiedsanalyse
Log = Zeitlinie aller Zustände